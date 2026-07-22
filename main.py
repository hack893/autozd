#!/usr/bin/env python3
"""
自动账单系统 - 智能报价 + 智能做账

用法:
  # 日常账单
  python main.py daily [date] --source <目录>   处理账单（可指定源目录）
  python main.py confirm [date]                 确认账单
  python main.py monthly [month]                生成月度PDF对账单
  python main.py status [date]                  查看状态
  python main.py list-drafts                    列出待确认日期
  python main.py init-db                        初始化数据库

  # 智能报价
  python main.py quote "亚克力60x90x3mm做5个"   自然语言智能报价
  python main.py quote-list                     查看报价历史
  python main.py quote-pdf <id>                 导出报价单PDF
  python main.py quote-accept <id>              接受报价

  # 智能做账
  python main.py payment add 客户名 金额         记录收款
  python main.py payment list                   查看收款记录
  python main.py report receivables             应收报表
  python main.py report monthly 2026-06         月度财务汇总

  # 定时 & Web UI
  python main.py schedule-setup                 创建Windows定时任务
  python main.py ui                             启动本地管理面板
"""

import sys, os, logging, shutil, argparse, threading
from datetime import datetime
from pathlib import Path

# 确保终端能显示中文和emoji
if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import yaml
from PIL import Image as PilImage
# 允许大尺寸图片（禁用解压炸弹检测，用内存限制替代）
PilImage.MAX_IMAGE_PIXELS = None
from src import database as db, scanner, billing, report_excel, report_pdf, feishu_bot
from src.parser import SmartParser
from src.llm_parser import LLMFilenameParser
from src.quoting import QuoteEngine
from src.anomaly_detector import BillingAnomalyDetector
from src.report_quote import generate_quote_pdf
from src.utils import acquire_run_lock, release_run_lock, print_dry_run, validate_pricing, validate_settings, safe_thumbnail

# 项目根目录（便携：整个文件夹随便拷到哪都行）
ROOT = Path(__file__).parent

LOG_DIR = ROOT / "logs"
LOG_DIR.mkdir(exist_ok=True)
from logging.handlers import TimedRotatingFileHandler

logging.basicConfig(level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    handlers=[
        TimedRotatingFileHandler(str(LOG_DIR / "billing.log"), when="midnight",
                                 encoding="utf-8", backupCount=90),
        logging.StreamHandler()])
logger = logging.getLogger("main")
CFG = ROOT / "config"


def load_settings():
    with open(CFG / "settings.yml", encoding="utf-8") as f:
        return yaml.safe_load(f)


def load_pricing():
    with open(CFG / "pricing.yml", encoding="utf-8") as f:
        return yaml.safe_load(f)


def resolve_bills_dir(source_arg=None):
    """解析账单源目录：优先 --source 参数，其次 settings.yml"""
    if source_arg:
        p = Path(source_arg)
        if p.is_absolute() or str(source_arg).startswith("\\\\"):
            return str(p)
        return str(p.resolve())
    s = load_settings()
    default = s.get("paths", {}).get("bills_dir", "./bills")
    if default.startswith("\\\\") or Path(default).is_absolute():
        return default
    return str((ROOT / default).resolve())


def resolve_output_dir():
    s = load_settings()
    default = s.get("paths", {}).get("output_dir", "./output")
    return str((ROOT / default).resolve())


def to_date(s=None):
    if not s: return datetime.now().strftime("%Y-%m-%d")
    c = s.replace("-", "").replace("/", "")
    return f"{c[:4]}-{c[4:6]}-{c[6:8]}" if len(c) == 8 else s


def to_month(s=None):
    if not s: return datetime.now().strftime("%Y-%m")
    c = s.replace("-", "").replace("/", "")
    return f"{c[:4]}-{c[4:6]}" if len(c) == 6 else s


def build_summary(bills, warns=None):
    custs = {}
    for b in bills:
        n = b["customer_name"]
        custs.setdefault(n, {"name": n, "count": 0, "amount": 0})
        custs[n]["count"] += 1
        custs[n]["amount"] += b.get("amount", 0)
    return {"total_amount": round(sum(b.get("amount", 0) for b in bills), 2),
            "total_count": len(bills), "customer_count": len(custs),
            "customers": sorted(custs.values(), key=lambda x: x["amount"], reverse=True),
            "warnings": warns or []}


# ===== 命令实现 =====

def cmd_daily(args):
    """处理某天账单"""
    s = load_settings()
    p = load_pricing()
    pc = s.get("filename_parser", {})
    bills_dir = resolve_bills_dir(args.source)
    output_dir = resolve_output_dir()
    wh = s.get("feishu", {}).get("webhook_url", "")
    date_str = to_date(args.date)
    is_dry_run = getattr(args, "dry_run", False)
    is_force = getattr(args, "force", False)

    logger.info(f"=== {date_str} {'[DRY-RUN]' if is_dry_run else ''} ===")
    logger.info(f"源目录: {bills_dir}")
    if is_dry_run:
        logger.info("预览模式：只计算不入库")

    files = scanner.scan_date_folder(bills_dir, date_str)
    if not files:
        msg = f"{date_str} 在 {bills_dir} 中未找到JPG文件"
        logger.warning(msg)
        if wh and not is_dry_run:
            feishu_bot.send_text(wh, f"⚠️ {msg}")
        return

    # --- LLM 文件名智能解析 ---
    llm_cfg = s.get("llm", {})
    parser = LLMFilenameParser(llm_cfg, pc.get("dimension_unit", "cm"))
    items, fails_raw = [], []
    for f in files:
        r = parser.parse(f["filename"])
        if r is None:
            fails_raw.append(f["filename"])
            continue
        r["customer"] = f["customer"]
        r["bill_date"] = date_str
        items.append(r)

    if fails_raw:
        logger.warning(f"解析失败 {len(fails_raw)}个: {fails_raw[:3]}...")
    if not items:
        logger.error("所有文件解析失败")
        return

    eng = billing.BillingEngine(p, llm_config=llm_cfg)
    records = [eng.calculate(it) for it in items]

    # --- 打印扫描结果 ---
    logger.info(f" 扫描 {len(records)}条")
    for r in records:
        sf = r.get("source_file", "?")
        amt = r.get("amount", 0)
        mat = r.get("material_name", "无")
        proc = r.get("process_name", "无")
        tag = " [LLM]" if r.get("llm_matched") else ""
        logger.info(f"  {sf} -> {amt:.2f} ({mat}/{proc}){tag}")

    # --- 收集 LLM 识别的新品 ---
    llm_matched_records = [r for r in records if r.get("llm_matched")]

    # --- DRY-RUN: 预览模式，只展示不入库 ---
    if is_dry_run:
        print_dry_run(records, fails_raw)
        return

    db.init_db()
    # === 并发锁 (P0-2) ===
    lock_holder = acquire_run_lock(date_str, force=is_force)
    if not lock_holder:
        print(f"🔒 {date_str} 正在被其他进程处理，跳过（加 --force 强制覆盖）")
        return
    try:
        saved = db.save_bills(records, force_replace=is_force)

        # --- 生成本地缩略图（Web UI从此不再依赖网络路径） ---
        if saved > 0:
            try:
                thumb_dir = Path(output_dir) / "thumbnails"
                thumb_dir.mkdir(parents=True, exist_ok=True)
                for bill in db.get_bills_by_date(date_str, "draft"):
                    sf = bill.get("source_file", "")
                    cname = bill.get("customer_name", "")
                    bdate = bill.get("bill_date", "")
                    bid = bill.get("id")
                    if not sf or not cname or not bdate:
                        logger.warning(f"缩略图 [{bid}]: 跳过（sf={sf} cname={cname} date={bdate}）")
                        continue
                    name, ext = os.path.splitext(sf)
                    raw_name_done = f"{name}_done{ext}"
                    date_path = scanner.resolve_date_path(Path(bills_dir), bdate)
                    # 尝试带 _done 和原始文件名
                    img_path_candidates = [
                        date_path / cname / raw_name_done,
                        date_path / cname / sf,
                    ]
                    img_path = None
                    for cand in img_path_candidates:
                        if cand.exists():
                            img_path = cand
                            break
                    if not img_path:
                        logger.warning(f"缩略图 [{bid}]: 源文件不存在（{date_path / cname / raw_name_done}）")
                        continue
                    img = safe_thumbnail(str(img_path))
                    img.save(str(thumb_dir / f"{bid}.jpg"), format="JPEG", quality=70)
                logger.info(f"缩略图: 已生成至 {thumb_dir}")
            except Exception as e:
                logger.warning(f"缩略图生成失败: {e}")

        # --- 记录 LLM 新品异常（提示用户在Web UI确认） ---
        anomalies = []
        if llm_matched_records:
            for r in llm_matched_records:
                customer = r.get("customer", "") or ""
                anomalies.append({
                    "bill_id": None,
                    "level": "info",
                    "reason": f"[{customer}] LLM识别新品: {r.get('source_file','?')} → 材料={r.get('material_name','无')} 工艺={r.get('process_name','无')}",
                    "date": date_str,
                })
            if anomalies:
                db.save_anomalies(anomalies)
                logger.info(f"LLM新品提示: {len(anomalies)}条，请到Web UI确认")

        # --- LLM 账单异常检测（可按设置关闭） ---
        llm_anomaly_enabled = s.get("llm", {}).get("anomaly_detection", True)
        if llm_cfg.get("api_key") and llm_anomaly_enabled:
            try:
                draft_bills = db.get_bills_by_date(date_str, "draft")
                # 建立 bill_id → customer_name 映射
                bill_customers = {b["id"]: b.get("customer_name", "") for b in draft_bills}

                detector = BillingAnomalyDetector(llm_cfg)
                extra = detector.check_bills(draft_bills)
                for a in extra:
                    cname = bill_customers.get(a.get("bill_id"), "")
                    prefix = f"[{cname}] " if cname else ""
                    a["reason"] = prefix + a.get("reason", "")
                    logger.warning(f"异常检测 [{a['level']}]: {a.get('reason', '?')}")
                    a.setdefault("date", date_str)
                db.save_anomalies(extra)
                anomalies.extend(extra)
            except Exception as e:
                logger.error(f"异常检测失败: {e}")

        draft_dir = Path(output_dir) / "drafts"
        draft_dir.mkdir(parents=True, exist_ok=True)
        excel_path = draft_dir / f"{date_str}_草稿.xlsx"

        saved_bills = db.get_bills_by_date(date_str, "draft")
        report_excel.generate_daily_excel(saved_bills, str(excel_path))

        if wh:
            warnings = []
            if fails_raw:
                warnings.append(f"{len(fails_raw)}个文件解析失败")
            for a in anomalies:
                if a.get("level") in ("high", "critical"):
                    warnings.append(f"异常: {a.get('reason', '?')[:50]}")
            feishu_bot.send_daily_report(wh, date_str, build_summary(saved_bills, warnings), False)
            critical = [a for a in anomalies if a.get("level") == "critical"]
            if critical:
                lines = ["🚨 异常检测警告："] + [f"  #{a.get('bill_id', '?')} {a.get('reason', '?')}" for a in critical]
                feishu_bot.send_text(wh, "\n".join(lines))

        logger.info(f"完成: {len(files)}文件 → {saved}条账单 → {excel_path}")
        if anomalies:
            logger.info(f"异常检测: {len(anomalies)}条异常")
        if fails_raw:
            logger.info(f"解析失败: {len(fails_raw)}个文件")

        # 可选：飞书轮询确认（后台线程，不阻塞扫描完成）
        app = s.get("feishu", {}).get("app", {})
        if app.get("enabled"):
            logger.info("启动飞书确认轮询（后台线程）...")
            from src import feishu_poller
            threading.Thread(
                target=feishu_poller.run_polling_for_date,
                args=(date_str, app["app_id"], app["app_secret"],
                      app["group_chat_id"], wh, db),
                daemon=True,
            ).start()

        # 自动触发月度PDF（每月25号以后）
        _auto_generate_monthly_pdf(date_str, s, output_dir, wh)
    finally:
        release_run_lock(date_str, lock_holder)


def _auto_generate_monthly_pdf(today_str: str, settings: dict, output_dir: str, webhook_url: str):
    """月底自动触发月度PDF生成（25号以后每天检查一次，已生成则跳过）"""
    try:
        day = int(today_str[8:10])
        if day < 25:
            return

        month = today_str[:7]
        pdf_dir = Path(output_dir) / "monthly" / month

        # 已生成过则跳过（有文件就认为生成过）
        if pdf_dir.exists() and any(pdf_dir.iterdir()):
            logger.debug(f"{month} 对账单已存在，跳过")
            return

        logger.info(f"自动触发 {month} 月度对账单生成")
        db.init_db()
        bills = db.get_bills_by_month(month)
        if not bills:
            logger.warning(f"{month} 无数据，跳过对账单")
            return

        custs = {}
        for b in bills:
            custs.setdefault(b["customer_name"], []).append(b)

        payments = db.get_payments(month=month)
        paid_map = {}
        for p in payments:
            paid_map[p["customer_name"]] = paid_map.get(p["customer_name"], 0) + p["amount"]

        pdf_dir.mkdir(parents=True, exist_ok=True)
        generated = 0
        for cn in sorted(custs):
            path = pdf_dir / f"{cn}_{month}_对账单.pdf"
            ci = dict(settings.get("company", {}))
            ci["bills_dir"] = resolve_bills_dir()
            report_pdf.generate_monthly_pdf(month, cn, custs[cn], str(path),
                                            paid_map.get(cn, 0), ci)
            generated += 1

        logger.info(f"{month}: 自动生成 {generated} 份对账单")
        if webhook_url:
            total = sum(b.get("amount", 0) for b in bills)
            feishu_bot.send_text(webhook_url,
                f"📄 {month}对账单已自动生成 | {generated}家客户 | 总额¥{total:.2f}")
    except Exception as e:
        logger.error(f"自动生成月度PDF失败: {e}")




def cmd_confirm(args):
    """确认某天账单"""
    d = to_date(args.date)
    db.init_db()
    s = load_settings()
    if not db.get_bills_by_date(d, "draft"):
        existing = db.get_bills_by_date(d)
        if existing:
            logger.info(f"{d} 已确认，无需重复操作")
        else:
            logger.warning(f"{d} 无待确认账单")
        return

    cnt = db.confirm_date(d)
    logger.info(f"{d} 已确认 {cnt}条")

    output_dir = resolve_output_dir()
    src_path = Path(output_dir) / "drafts" / f"{d}_草稿.xlsx"
    confirm_dir = Path(output_dir) / "confirmed"
    confirm_dir.mkdir(parents=True, exist_ok=True)
    dst_path = confirm_dir / f"{d}_已确认.xlsx"
    if src_path.exists():
        shutil.copy2(str(src_path), str(dst_path))

    bills = db.get_bills_by_date(d, "confirmed")
    report_excel.generate_daily_excel(bills, str(dst_path))

    wh = s.get("feishu", {}).get("webhook_url", "")
    if wh:
        feishu_bot.send_daily_report(wh, d, build_summary(bills), True)


def cmd_monthly(args):
    """生成月度PDF对账单"""
    m = to_month(args.month)
    s = load_settings()
    output_dir = resolve_output_dir()
    wh = s.get("feishu", {}).get("webhook_url", "")
    db.init_db()

    bills = db.get_bills_by_month(m)
    if not bills:
        logger.warning(f"{m} 无数据")
        return

    custs = {}
    for b in bills:
        custs.setdefault(b["customer_name"], []).append(b)

    pdf_dir = Path(output_dir) / "monthly" / m
    pdf_dir.mkdir(parents=True, exist_ok=True)
    generated = []

    for cn in sorted(custs):
        path = pdf_dir / f"{cn}_{m}_对账单.pdf"
        ci = {"name": "（请填写公司名）", "phone": "（请填电话）", "bills_dir": resolve_bills_dir()}
        report_pdf.generate_monthly_pdf(m, cn, custs[cn], str(path), 0, ci)
        generated.append(str(path))

    logger.info(f"{m}: {len(custs)}客户 {len(generated)}份PDF")
    if wh:
        total = sum(b.get("amount", 0) for b in bills)
        feishu_bot.send_text(wh, f"{m}对账单已生成 | 客户{len(custs)}家 | 总额¥{total:.2f}")


def cmd_status(args):
    d = to_date(args.date)
    db.init_db()
    bills = db.get_bills_by_date(d)
    if not bills:
        print(f"{d}: 无数据")
        return
    st = {}
    for b in bills:
        st[b["status"]] = st.get(b["status"], 0) + 1
    total = sum(b.get("amount", 0) for b in bills)
    print(f"\n[账单] {d}  总额: {total:.2f}")
    for s, c in st.items():
        print(f"  {'[ok]' if s == 'confirmed' else '[..]'} {s}: {c}条")


def cmd_list_drafts(args=None):
    db.init_db()
    dates = db.get_unconfirmed_dates()
    if not dates:
        print("无待确认账单")
        return
    print("\n待确认的日期:")
    for d in dates:
        print(f"  {d['bill_date']} - {d['cnt']}条记录")


def cmd_init_db(args=None):
    db.init_db()
    logger.info("数据库已初始化")


def cmd_check_source(args):
    """检测源目录是否可访问（用于排障网络路径）"""
    bills_dir = resolve_bills_dir(args.source)
    print(f"\n检测源目录: {bills_dir}")
    print("-" * 50)

    ok, msg = scanner.check_source_available(bills_dir)
    if ok:
        print(f"  [OK] 可访问: {msg}")
        dates = scanner.get_available_dates(bills_dir)
        if dates:
            print(f"  [DIR] 已有 {len(dates)} 个日期文件夹:")
            for d in dates[-5:]:
                print(f"     {d}")
            if len(dates) > 5:
                print(f"     ...及另 {len(dates)-5} 个")
        else:
            print(f"  [DIR] 暂无日期文件夹")
    else:
        print(f"  [FAIL] {msg}")
        print()
        print("  常见原因:")
        print("    - 网络路径不通: 检查电脑能否访问该共享文件夹")
        print("    - 权限不足: 检查共享文件夹的读取权限")
        print("    - 路径格式: \\\\server\\share\\folder 或 Z:\\folder")
        print("    - 未映射: 网络路径需先映射驱动器或输入完整UNC路径")
    print()


# ===== 智能报价命令 =====

def _get_quote_engine():
    s = load_settings()
    p = load_pricing()
    return QuoteEngine(
        s.get("llm", {}),
        p,
        s.get("quoting", {}),
    )


def cmd_quote(args):
    """智能报价：自然语言 -> 报价"""
    engine = _get_quote_engine()
    text = args.text
    customer = args.customer

    print(f"\n[解析] 正在解析: {text}")
    result = engine.quick_quote(text, customer_name=customer)

    if not result["success"]:
        print(f"\n[失败] {result['error']}")
        return

    quote = result["quote"]
    print(f"\n{engine.format_quote_text(quote)}")

    if result.get("debt_warning"):
        print(f"  ⚠️ 该客户有未清欠款 ¥{result['debt_warning']:.2f}（建议先收款）\n")

    # 可选生成PDF
    if args.pdf:
        output_dir = resolve_output_dir()
        pdf_dir = Path(output_dir) / "quotes"
        pdf_dir.mkdir(parents=True, exist_ok=True)
        pdf_path = pdf_dir / f"报价单_{quote.get('id', 'N/A')}.pdf"
        s = load_settings()
        generate_quote_pdf(quote, str(pdf_path), s.get("company", {}))
        print(f"\n[PDF] 报价单已导出: {pdf_path}")

    # 飞书推送
    wh = load_settings().get("feishu", {}).get("webhook_url", "")
    if wh:
        feishu_bot.send_quote_notification(wh, quote)


def cmd_quote_list(args):
    """查看报价历史"""
    db.init_db()
    quotes = db.get_quotes(customer_name=args.customer, status=args.status)

    if not quotes:
        print("\n暂无报价记录")
        return

    print(f"\n📋 报价历史 ({len(quotes)}条)")
    print("-" * 70)
    for q in quotes:
        status_icon = {"pending": "⏳", "accepted": "✅", "rejected": "❌", "expired": "⌛"}
        icon = status_icon.get(q["status"], "⏳")
        w = q.get("width_cm", "?")
        h = q.get("height_cm", "?")
        print(f"  #{q['id']:04d} {icon} {q['customer_name']:8s} | "
              f"{q['material_process']:8s} {w}x{h} | "
              f"¥{q['amount']:>8.2f} | {q['quote_date']} | {q['status']}")


def cmd_quote_pdf(args):
    """导出报价单PDF"""
    db.init_db()
    quote = db.get_quote(args.id)
    if not quote:
        print(f"\n❌ 报价 #{args.id} 不存在")
        return

    output_dir = resolve_output_dir()
    pdf_dir = Path(output_dir) / "quotes"
    pdf_dir.mkdir(parents=True, exist_ok=True)
    pdf_path = pdf_dir / f"报价单_{quote['id']:04d}.pdf"
    s = load_settings()
    generate_quote_pdf(quote, str(pdf_path), s.get("company", {}))
    print(f"\n📄 报价单已导出: {pdf_path}")


def cmd_quote_accept(args):
    """接受报价"""
    db.init_db()
    if db.update_quote_status(args.id, "accepted"):
        quote = db.get_quote(args.id)
        print(f"\n✅ 报价 #{args.id} 已接受！")
        if quote:
            print(f"   {quote.get('material_process')} | ¥{quote.get('amount', 0):.2f}")
    else:
        print(f"\n❌ 报价 #{args.id} 不存在或状态无法变更")


# ===== 智能做账命令 =====

def cmd_payment_add(args):
    """记录收款"""
    db.init_db()
    date_str = args.date or datetime.now().strftime("%Y-%m-%d")
    month_str = date_str[:7]

    ok = db.save_payment(args.customer, args.amount, date_str, month_str, args.method)
    if ok:
        print(f"\n✅ 收款已记录: {args.customer} ¥{args.amount:.2f} ({date_str})")
        # 飞书推送
        wh = load_settings().get("feishu", {}).get("webhook_url", "")
        if wh:
            feishu_bot.send_text(wh, f"💰 收款确认: {args.customer} ¥{args.amount:.2f}")
    else:
        print(f"\n❌ 记录失败，请检查客户名是否正确")


def cmd_payment_list(args):
    """查看收款记录"""
    db.init_db()
    payments = db.get_payments(customer_name=args.customer, month=args.month)

    if not payments:
        print("\n暂无收款记录")
        return

    total = sum(p["amount"] for p in payments)
    print(f"\n💰 收款记录 ({len(payments)}条, 合计 ¥{total:.2f})")
    if args.month:
        print(f"   月份: {args.month}")
    print("-" * 70)
    for p in payments:
        print(f"  {p['payment_date']} | {p['customer_name']:8s} | "
              f"¥{p['amount']:>8.2f} | {p['method']}")


# ===== 报表命令 =====

def cmd_report_receivables(args):
    """应收报表"""
    db.init_db()
    report = db.get_receivables_report(month=args.month)

    if not report:
        print("\n暂无应收数据")
        return

    total_billed = sum(r["total_billed"] for r in report)
    total_paid = sum(r["total_paid"] for r in report)
    total_outstanding = sum(r["outstanding"] for r in report)

    title = f"应收报表"
    if args.month:
        title += f" - {args.month}"
    print(f"\n📊 {title}")
    print("=" * 70)
    print(f"  {'客户':12s} {'应收':>10s} {'已收':>10s} {'未收':>10s}")
    print("-" * 70)
    for r in report:
        print(f"  {r['customer_name']:12s} "
              f"¥{r['total_billed']:>8.2f} "
              f"¥{r['total_paid']:>8.2f} "
              f"¥{r['outstanding']:>8.2f}")
    print("-" * 70)
    print(f"  {'合计':12s} ¥{total_billed:>8.2f} ¥{total_paid:>8.2f} ¥{total_outstanding:>8.2f}")
    print()

    # 欠款提醒
    if total_outstanding > 0:
        print(f"  ⚠️  未收总额: ¥{total_outstanding:.2f}")
        for r in report:
            if r["outstanding"] > 0:
                print(f"     {r['customer_name']}: ¥{r['outstanding']:.2f}")

    # 飞书推送
    wh = load_settings().get("feishu", {}).get("webhook_url", "")
    if wh and args.month:
        text = (f"📊 {title}\n"
                f"应收 ¥{total_billed:.2f} | 已收 ¥{total_paid:.2f} | 未收 ¥{total_outstanding:.2f}")
        feishu_bot.send_text(wh, text)


def cmd_report_monthly(args):
    """月度财务汇总"""
    m = args.month or datetime.now().strftime("%Y-%m")
    db.init_db()

    # 获取月度账单
    bills = db.get_bills_by_month(m)
    if not bills:
        print(f"\n{m} 无账单数据")
        return

    # 获取收款
    payments = db.get_payments(month=m)

    total_billed = sum(b.get("amount", 0) for b in bills)
    total_paid = sum(p["amount"] for p in payments)
    total_outstanding = round(total_billed - total_paid, 2)

    cust_billed = {}
    for b in bills:
        n = b["customer_name"]
        cust_billed.setdefault(n, {"billed": 0, "count": 0})
        cust_billed[n]["billed"] += b.get("amount", 0)
        cust_billed[n]["count"] += 1

    cust_paid = {}
    for p in payments:
        n = p["customer_name"]
        cust_paid[n] = cust_paid.get(n, 0) + p["amount"]

    print(f"\n📊 月度财务汇总 - {m}")
    print("=" * 70)
    print(f"  总应收: ¥{total_billed:.2f} ({len(bills)}笔)")
    print(f"  总已收: ¥{total_paid:.2f}")
    print(f"  总未收: ¥{total_outstanding:.2f}")
    print()
    print(f"  {'客户':12s} {'单数':>4s} {'应收':>10s} {'已收':>10s} {'未收':>10s}")
    print("-" * 70)

    sorted_custs = sorted(cust_billed.items(), key=lambda x: x[1]["billed"], reverse=True)
    for name, data in sorted_custs:
        paid = cust_paid.get(name, 0)
        outstanding = round(data["billed"] - paid, 2)
        print(f"  {name:12s} {data['count']:4d} "
              f"¥{data['billed']:>8.2f} ¥{paid:>8.2f} ¥{outstanding:>8.2f}")
    print("-" * 70)
    print(f"  {'合计':12s} {len(bills):4d} "
          f"¥{total_billed:>8.2f} ¥{total_paid:>8.2f} ¥{total_outstanding:>8.2f}")

    # 增强PDF对账单（含已付信息）
    output_dir = resolve_output_dir()
    pdf_dir = Path(output_dir) / "monthly" / m
    pdf_dir.mkdir(parents=True, exist_ok=True)

    for name, data in sorted_custs:
        cust_bills = [b for b in bills if b["customer_name"] == name]
        paid = cust_paid.get(name, 0)
        path = pdf_dir / f"{name}_{m}_对账单.pdf"
        ci = dict(load_settings().get("company", {}))
        ci["bills_dir"] = resolve_bills_dir()
        report_pdf.generate_monthly_pdf(m, name, cust_bills, str(path), paid, ci)

    print(f"\n📄 对账单已生成: {pdf_dir}")


# ===== 定时任务 =====

def cmd_schedule_setup(args=None):
    """创建Windows定时任务（按settings.yml中的schedule.daily_time）"""
    s = load_settings()
    time_str = s.get("schedule", {}).get("daily_time", "20:00")
    if ":" not in time_str:
        print(f"❌ 时间格式错误: {time_str}，应为 HH:MM")
        return

    hour, minute = time_str.split(":")
    script_path = Path(__file__).resolve()
    work_dir = script_path.parent

    # 用PowerShell创建Windows任务计划
    ps_script = f'''
$action = New-ScheduledTaskAction -Execute "python" -Argument "main.py daily" -WorkingDirectory "{work_dir}"
$trigger = New-ScheduledTaskTrigger -Daily -At "{time_str}"
$principal = New-ScheduledTaskPrincipal -UserId "SYSTEM" -LogonType ServiceAccount -RunLevel Highest
Register-ScheduledTask -TaskName "AutoBillingDaily" -Action $action -Trigger $trigger -Principal $principal -Force
'''
    try:
        import subprocess
        result = subprocess.run(
            ["powershell", "-Command", ps_script],
            capture_output=True, text=True, timeout=30
        )
        if result.returncode == 0:
            print(f"✅ 定时任务已创建！每天 {time_str} 自动运行")
            print(f"   任务名: AutoBillingDaily")
            print(f"   命令: python main.py daily")
            print(f"   目录: {work_dir}")
        else:
            print(f"❌ 创建失败: {result.stderr.strip()}")
            print("   尝试以管理员身份运行此命令")
    except FileNotFoundError:
        print("❌ 找不到 PowerShell，请手动创建定时任务")


def cmd_ui(args=None):
    """启动本地管理面板"""
    try:
        from src.web import app
        print("🌐 启动管理面板...")
        print("   浏览器打开: http://localhost:8080")
        print("   按 Ctrl+C 停止")
        app.run(host="0.0.0.0", port=8080, debug=False)
    except ImportError as e:
        print(f"❌ 启动失败: {e}")
        print("   请先安装依赖: pip install flask")
    except Exception as e:
        print(f"❌ 启动失败: {e}")


# ===== 风控命令 =====

def cmd_credit_assess(args):
    """评估所有客户信用"""
    from src.credit_analyzer import CreditAnalyzer
    db.init_db()
    analyzer = CreditAnalyzer()
    results = analyzer.assess_all()
    print(f"\n📊 客户信用评估完成：")
    for r in results:
        pt_icon = {"cash": "💵", "monthly": "📅", "yearly": "📆"}.get(r["payment_type"], "❓")
        rl_tag = {"red": "🔴", "yellow": "🟡", "normal": "🟢"}.get(r["risk_level"], "⚪")
        print(f"  {r.get('customer_name','?'):8s} | {pt_icon}{r['payment_type']:4s} "
              f"({r['confidence']:2d}%) | {rl_tag}{r['risk_level']:4s} "
              f"| 健康{r['health_score']}")


def cmd_credit_report(args):
    """生成信用月度报告"""
    from src.credit_analyzer import CreditAnalyzer
    db.init_db()
    analyzer = CreditAnalyzer()
    report = analyzer.get_monthly_report(args.month)
    print(f"\n📋 月度风控报告 - {report['month']}")
    print("=" * 50)
    print(f"  客户总数: {report['total_customers']}")
    print(f"  🟢 正常: {report['green_count']}")
    print(f"  🟡 关注: {report['yellow_count']}")
    print(f"  🔴 红线: {report['red_count']}")
    print(f"  总应收: ¥{report['total_outstanding']:.2f}")
    print(f"  红线欠款: ¥{report['red_outstanding']:.2f}")
    if report['red_customers']:
        print(f"\n  🔴 红线客户:")
        for c in report['red_customers']:
            print(f"    {c['customer_name']} - {c.get('risk_reason','?')}")


def cmd_credit_detail(args):
    """查看客户信用详情"""
    from src.credit_analyzer import CreditAnalyzer
    db.init_db()
    analyzer = CreditAnalyzer()
    customers = db.search_customers(args.name)
    if not customers:
        print(f"\n❌ 未找到客户: {args.name}")
        return
    c = customers[0]
    detail = analyzer.get_detail(c["id"])
    pt = detail["payment_type"]
    print(f"\n📋 {c['name']} 风控详情")
    print("=" * 50)
    print(f"  账期类型: {pt['payment_type']} (置信度 {pt['confidence']}%)")
    for e in pt.get("evidence", []):
        print(f"    ├ {e}")
    print(f"  风险等级: {detail['risk']['level']}")
    print(f"  风险原因: {detail['risk'].get('reason', '无')}")
    hs = detail["health_score"]
    print(f"  健康分: {hs['score']}/100")
    print(f"    ├ 准时率: {hs['details'].get('punctuality', 0)}")
    print(f"    ├ 频次: {hs['details'].get('frequency', 0)}")
    print(f"    └ 时长: {hs['details'].get('duration', 0)}")


def cmd_credit_redline(args):
    """红线客户清单"""
    from src.credit_analyzer import CreditAnalyzer
    db.init_db()
    analyzer = CreditAnalyzer()
    reds = analyzer.get_redline_customers()
    if not reds:
        print("\n✅ 暂无红线客户")
        return
    print(f"\n🚨 红线客户 ({len(reds)}家)")
    print("=" * 50)
    for c in reds:
        print(f"  🔴 {c['customer_name']}")
        print(f"     原因: {c.get('risk_reason', '?')}")
        if c.get("current_balance"):
            print(f"     欠款: ¥{c['current_balance']:.2f}")


def cmd_credit_correct(args):
    """手动修正客户账期类型"""
    from src.credit_analyzer import CreditAnalyzer
    db.init_db()
    customers = db.search_customers(args.name)
    if not customers:
        print(f"\n❌ 未找到客户: {args.name}")
        return
    c = customers[0]
    analyzer = CreditAnalyzer()
    analyzer.correct_payment_type(c["id"], args.payment_type, args.reason or "CLI手动修正")
    print(f"\n✅ {c['name']} 账期已修正为: {args.payment_type}")


def cmd_feishu_check(args=None):
    """诊断飞书连接状态"""
    s = load_settings()
    fs = s.get("feishu", {})
    app = fs.get("app", {})
    wh = fs.get("webhook_url", "")

    print("=" * 50)
    print("  飞书连接诊断")
    print("=" * 50)

    # 1. 检查配置完整性
    print(f"\n[1/4] 配置检查")
    print(f"  Webhook URL: {'✓ 已配置' if wh else '✗ 未配置'}")
    print(f"  App ID:      {'✓ 已配置' if app.get('app_id') else '✗ 未配置'}")
    print(f"  App Secret:  {'✓ 已配置' if app.get('app_secret') else '✗ 未配置'}")
    print(f"  Chat ID:     {'✓ 已配置' if app.get('group_chat_id') else '✗ 未配置'}")

    has_app = all([app.get("app_id"), app.get("app_secret"), app.get("group_chat_id")])

    # 2. 测试 Bot API
    print(f"\n[2/4] Bot API 测试")
    if has_app:
        import requests, json
        try:
            r = requests.post("https://open.feishu.cn/open-apis/auth/v3/tenant_access_token/internal",
                              json={"app_id": app["app_id"], "app_secret": app["app_secret"]}, timeout=15)
            td = r.json()
            if td.get("code") == 0:
                token = td["tenant_access_token"]
                print(f"  Token: ✓ 获取成功")

                # 测试发消息
                r2 = requests.post(
                    "https://open.feishu.cn/open-apis/im/v1/messages",
                    params={"receive_id_type": "chat_id"},
                    json={"receive_id": app["group_chat_id"], "msg_type": "text",
                          "content": json.dumps({"text": "飞书诊断测试 - 如果看到此消息，Bot API正常 ✅"})},
                    headers={"Authorization": f"Bearer {token}"}, timeout=15)
                sd = r2.json()
                if sd.get("code") == 0:
                    print(f"  发消息: ✓ 成功（请在群里查看）")
                else:
                    code = sd.get("code")
                    if code == 19007:
                        print(f"  发消息: ✗ Bot未启用(code=19007)")
                        print(f"    请到 https://open.feishu.cn/app 打开应用 → 添加「机器人」能力")
                    elif code == 230002:
                        print(f"  发消息: ✗ 机器人不在群聊中(code=230002)")
                        print(f"    请在飞书群里添加应用（群设置 → 群机器人 → 添加机器人）")
                    else:
                        print(f"  发消息: ✗ code={code}, msg={sd.get('msg')}")
            else:
                print(f"  Token: ✗ {td.get('code')} — {td.get('msg')}")
        except Exception as e:
            print(f"  Token: ✗ 网络异常: {e}")
    else:
        print(f"  (跳过：Bot API 配置不完整)")

    # 3. 测试 Webhook
    print(f"\n[3/4] Webhook 测试")
    if wh:
        import requests, json
        try:
            r = requests.post(wh, json={"msg_type": "text", "content": {"text": "飞书诊断测试 - Webhook正常 ✅"}}, timeout=15)
            d = r.json()
            if d.get("code") == 0:
                print(f"  ✓ 成功（请在群里查看）")
            elif d.get("code") == 19007:
                print(f"  ✗ Webhook未启用(code=19007)")
                print(f"    请在飞书群里：群设置 → 群机器人 → 添加机器人 → 自定义机器人")
            else:
                print(f"  ✗ code={d.get('code')}, msg={d.get('msg')}")
        except Exception as e:
            print(f"  ✗ 网络异常: {e}")
    else:
        print(f"  (跳过：未配置 webhook_url)")

    # 4. 总结
    print(f"\n[4/4] 结论")
    if has_app:
        print(f"  推荐方案：使用 Bot API（app_id + app_secret）")
        print(f"  它已经能正常收发消息了 ✅")
    if wh and not has_app:
        print(f"  当前只有 Webhook，需在飞书群里添加自定义机器人")
    if not wh and not has_app:
        print(f"  请先在 settings.yml 中配置 feishu 相关参数")
    print()


def cmd_agent(args):
    """启动AGENT模式"""
    from src.agent import BillingAgent
    agent = BillingAgent()
    try:
        agent.start()
    except KeyboardInterrupt:
        print("\n⏹ AGENT 已停止")
        agent.stop()


def cmd_feishu_quote(args):
    """启动飞书报价监听"""
    s = load_settings()
    p = load_pricing()
    app = s.get("feishu", {}).get("app", {})
    app_id = app.get("app_id", "")
    app_secret = app.get("app_secret", "")
    chat_id = app.get("group_chat_id", "")
    wh = s.get("feishu", {}).get("webhook_url", "")

    if not all([app_id, app_secret, chat_id]):
        print("❌ 飞书应用配置不完整，请检查 settings.yml 中的 feishu.app 配置")
        print("   需要: app_id, app_secret, group_chat_id")
        return

    from src.feishu_poller import FeishuQuoteHandler
    handler = FeishuQuoteHandler(app_id, app_secret, chat_id, wh,
                                  s.get("llm", {}), p, s.get("quoting", {}))
    print("飞书机器人已启动！群内问我：")
    print("  「报价 亚克力60x90x3mm做5个」  - 智能报价")
    print("  「华为欠多少钱」              - 查欠款")
    print("  「对账」                      - 本月汇总")
    print("  「今日」                      - 今日概况")
    print("  按 Ctrl+C 停止")
    handler.run_forever(interval=args.interval)


# ===== CLI 解析 =====

def build_parser():
    parser = argparse.ArgumentParser(
        description="自动账单系统 - 广告制品代工专用",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
示例:
  # 日常账单
  python main.py daily                        # 处理今天
  python main.py daily 2026-06-18             # 处理指定日期
  python main.py confirm 2026-06-18           # 确认
  python main.py monthly 2026-06              # 月度PDF
  python main.py status                       # 状态
  python main.py list-drafts                  # 待确认列表

  # 智能报价
  python main.py quote "亚克力60x90x3mm做5个"      # 自然语言报价
  python main.py quote "..." -c 华为                # 指定客户
  python main.py quote "..." --pdf                 # 同时生成PDF
  python main.py quote-list                        # 报价历史
  python main.py quote-pdf 1                       # 导出PDF
  python main.py quote-accept 1                    # 接受报价

  # 智能做账
  python main.py payment add 华为 5000              # 记录收款
  python main.py payment list -m 2026-06           # 本月收款
  python main.py report receivables                # 应收报表
  python main.py report monthly 2026-06            # 月度财务汇总
        """
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_daily = sub.add_parser("daily", help="处理某天账单")
    p_daily.add_argument("date", nargs="?", default=None, help="日期 YYYY-MM-DD（默认今天）")
    p_daily.add_argument("-s", "--source", default=None,
                         help="JPG源目录（不指定则用 config/settings.yml 中的 bills_dir）")
    p_daily.add_argument("--force", action="store_true",
                         help="强制重新处理（即使当天已有数据）")
    p_daily.add_argument("--dry-run", action="store_true",
                         help="预览模式：只计算不入库")
    p_daily.set_defaults(func=cmd_daily)

    p_confirm = sub.add_parser("confirm", help="确认某天账单")
    p_confirm.add_argument("date", nargs="?", default=None, help="日期 YYYY-MM-DD（默认今天）")
    p_confirm.set_defaults(func=cmd_confirm)

    p_monthly = sub.add_parser("monthly", help="生成月度对账单PDF")
    p_monthly.add_argument("month", nargs="?", default=None, help="月份 YYYY-MM（默认本月）")
    p_monthly.set_defaults(func=cmd_monthly)

    p_status = sub.add_parser("status", help="查看某天账单状态")
    p_status.add_argument("date", nargs="?", default=None, help="日期 YYYY-MM-DD（默认今天）")
    p_status.set_defaults(func=cmd_status)

    sub.add_parser("list-drafts", help="列出待确认日期").set_defaults(func=cmd_list_drafts)
    sub.add_parser("init-db", help="初始化数据库").set_defaults(func=cmd_init_db)

    p_check = sub.add_parser("check-source", help="检测源目录是否可访问（排障用）")
    p_check.add_argument("-s", "--source", default=None,
                         help="要检测的目录（不指定则用 settings.yml 中的 bills_dir）")
    p_check.set_defaults(func=cmd_check_source)

    # ===== 智能报价 =====
    p_quote = sub.add_parser("quote", help="智能报价：自然语言输入")
    p_quote.add_argument("text", help="报价需求，如 \"亚克力60x90x3mm做5个\"")
    p_quote.add_argument("-c", "--customer", default=None, help="客户名")
    p_quote.add_argument("--pdf", action="store_true", help="同时导出PDF报价单")
    p_quote.set_defaults(func=cmd_quote)

    p_ql = sub.add_parser("quote-list", help="查看报价历史")
    p_ql.add_argument("-c", "--customer", default=None, help="按客户筛选")
    p_ql.add_argument("-s", "--status", default=None, help="按状态筛选")
    p_ql.set_defaults(func=cmd_quote_list)

    p_qpdf = sub.add_parser("quote-pdf", help="导出报价单PDF")
    p_qpdf.add_argument("id", type=int, help="报价编号")
    p_qpdf.set_defaults(func=cmd_quote_pdf)

    p_qa = sub.add_parser("quote-accept", help="接受报价")
    p_qa.add_argument("id", type=int, help="报价编号")
    p_qa.set_defaults(func=cmd_quote_accept)

    # ===== 收款管理 =====
    p_pay = sub.add_parser("payment", help="收款管理")
    pay_sub = p_pay.add_subparsers(dest="payment_cmd", required=True)

    p_pay_add = pay_sub.add_parser("add", help="记录收款")
    p_pay_add.add_argument("customer", help="客户名")
    p_pay_add.add_argument("amount", type=float, help="收款金额")
    p_pay_add.add_argument("-d", "--date", default=None, help="收款日期（默认今天）")
    p_pay_add.add_argument("-m", "--method", default="现金", help="收款方式")
    p_pay_add.set_defaults(func=cmd_payment_add)

    p_pay_list = pay_sub.add_parser("list", help="查看收款记录")
    p_pay_list.add_argument("-c", "--customer", default=None, help="按客户筛选")
    p_pay_list.add_argument("-m", "--month", default=None, help="按月份筛选 YYYY-MM")
    p_pay_list.set_defaults(func=cmd_payment_list)

    # ===== 报表 =====
    p_report = sub.add_parser("report", help="财务报表")
    report_sub = p_report.add_subparsers(dest="report_cmd", required=True)

    p_rr = report_sub.add_parser("receivables", help="应收报表")
    p_rr.add_argument("-m", "--month", default=None, help="月份 YYYY-MM（默认全部）")
    p_rr.set_defaults(func=cmd_report_receivables)

    p_rm = report_sub.add_parser("monthly", help="月度财务汇总")
    p_rm.add_argument("month", nargs="?", default=None, help="月份 YYYY-MM（默认本月）")
    p_rm.set_defaults(func=cmd_report_monthly)

    # ===== 风控 =====
    p_credit_assess = sub.add_parser("credit-assess", help="评估所有客户信用")
    p_credit_assess.set_defaults(func=cmd_credit_assess)

    p_credit_report = sub.add_parser("credit-report", help="生成风控月度报告")
    p_credit_report.add_argument("month", nargs="?", default=None, help="月份 YYYY-MM（默认本月）")
    p_credit_report.set_defaults(func=cmd_credit_report)

    p_credit_detail = sub.add_parser("credit-detail", help="查看客户信用详情")
    p_credit_detail.add_argument("name", help="客户名")
    p_credit_detail.set_defaults(func=cmd_credit_detail)

    p_credit_redline = sub.add_parser("credit-redline", help="红线客户清单")
    p_credit_redline.set_defaults(func=cmd_credit_redline)

    p_credit_correct = sub.add_parser("credit-correct", help="手动修正客户账期类型")
    p_credit_correct.add_argument("name", help="客户名")
    p_credit_correct.add_argument("payment_type", choices=["cash", "monthly", "yearly"], help="账期类型")
    p_credit_correct.add_argument("-r", "--reason", default="", help="修正原因")
    p_credit_correct.set_defaults(func=cmd_credit_correct)

    # ===== 定时 & UI =====
    sub.add_parser("schedule-setup", help="创建Windows定时任务").set_defaults(func=cmd_schedule_setup)
    sub.add_parser("ui", help="启动本地管理面板").set_defaults(func=cmd_ui)

    # ===== 飞书 =====
    p_fq = sub.add_parser("feishu-quote", help="启动飞书报价监听（群内回复报价）")
    p_fq.add_argument("-i", "--interval", type=int, default=10, help="轮询间隔秒数")
    p_fq.set_defaults(func=cmd_feishu_quote)

    p_fc = sub.add_parser("feishu-check", help="诊断飞书连接状态")
    p_fc.set_defaults(func=cmd_feishu_check)

    # ===== AGENT =====
    p_agent = sub.add_parser("agent", help="启动AGENT模式（自动扫描+半自主决策）")
    p_agent.add_argument("--status", action="store_true", help="查看AGENT运行状态")
    p_agent.add_argument("--stop", action="store_true", help="停止AGENT")
    p_agent.set_defaults(func=cmd_agent)

    return parser


def main():
    # 配置飞书统一发送器（Bot API 优先）
    try:
        feishu_bot.load_settings_and_configure()
    except Exception as e:
        logger.warning(f"飞书配置失败: {e}")

    # 启动时校验配置
    try:
        _s = load_settings()
        _p = load_pricing()
        s_errs = validate_settings(_s)
        p_errs = validate_pricing(_p)
        for err in s_errs:
            logger.warning(f"配置警告 [settings]: {err}")
        for err in p_errs:
            logger.warning(f"配置警告 [pricing]: {err}")
    except Exception as e:
        logger.error(f"配置加载失败: {e}")

    parser = build_parser()
    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
