"""
AGENT 决策引擎
=============
严格本地匹配，不调用 LLM：
  1. 用正则解析文件名 → 得到 材料工艺+尺寸+数量
  2. 在 materials.yml / processes.yml 中匹配
  3. 匹配成功 + 价格稳定 + 客户正常 → 自动确认
  4. 匹配失败 → 推给人工（不猜）
"""

import logging
from datetime import datetime

from src.config.loader import get_settings, get_materials, get_processes
from src.parser import SmartParser
from src.pricing_engine import match_material, match_process, calculate
from src import database as db

logger = logging.getLogger("agent.decider")


def process_new_file(event: dict) -> dict:
    result = {
        "auto_confirmed": False,
        "needs_review": False,
        "bill": None,
        "review_reason": "",
        "alerts": [],
    }

    file_name = event.get("file_name", "")
    customer = event.get("customer", "")
    bill_date = event.get("bill_date", "")

    try:
        # 第一步：正则解析文件名（不用 LLM）
        parsed = _parse_filename_regex(file_name, bill_date, customer)
        if not parsed:
            result["needs_review"] = True
            result["review_reason"] = "文件名格式无法解析"
            return result

        mp = parsed.get("material_process", "")
        mc = get_materials()
        pc = get_processes()

        # 第二步：本地配置匹配
        mat_name = match_material(mp, mc)
        proc_name = match_process(mp, pc)
        has_material = bool(mat_name)
        has_process = bool(proc_name)

        if not has_material or not has_process:
            # 配不上的 → 推给人工，不猜
            missing = []
            if not has_material:
                missing.append("材料")
            if not has_process:
                missing.append("工艺")
            result["needs_review"] = True
            result["review_reason"] = f"本地配置未匹配: {'/'.join(missing)} ({mp})"
            result["alerts"].append({
                "level": "info",
                "message": f"[{customer}] 新材料/工艺: {mp}，建议到价格管理页添加匹配规则",
            })
            return result

        # 第三步：算价
        billed = calculate(parsed, mc, pc)

        # 第四步：综合判断
        price_ok = _check_price_stable(billed, customer)
        risk_ok = _check_customer_risk(customer)

        if price_ok and risk_ok:
            # 自动确认
            db.init_db()
            saved = db.save_bills([billed])
            if saved:
                result["auto_confirmed"] = True
                result["bill"] = {
                    "customer_name": customer,
                    "amount": billed.get("amount", 0),
                    "source_file": file_name,
                }
                msg = f"自动确认 [{customer}] {file_name} ¥{billed.get('amount',0):.2f}"
                logger.info(msg)
                # 只在飞书推送时才带alert（无异常时）
                result["alerts"].append({
                    "level": "auto_confirm",
                    "message": msg,
                })
        else:
            reasons = []
            if not price_ok:
                reasons.append("价格偏离历史")
            if not risk_ok:
                reasons.append("客户风控异常")
            result["needs_review"] = True
            result["review_reason"] = "; ".join(reasons)
            logger.info(f"需审核 [{customer}] {file_name} - {result['review_reason']}")

    except Exception as e:
        logger.error(f"处理异常 {file_name}: {e}", exc_info=True)
        result["needs_review"] = True
        result["review_reason"] = f"系统异常: {e}"

    return result


def _parse_filename_regex(file_name: str, bill_date: str, customer: str) -> dict | None:
    """正则解析文件名（不调用 LLM）"""
    parser = SmartParser()
    parsed = parser.parse(file_name)
    if parsed is None:
        return None
    parsed["customer"] = customer
    parsed["bill_date"] = bill_date
    parsed["source_file"] = file_name
    return parsed


def _check_price_stable(billed: dict, customer: str) -> bool:
    """检查价格是否与历史一致（偏差不超过20%）"""
    amount = billed.get("amount", 0)
    if amount <= 0:
        return False

    db.init_db()
    month = datetime.now().strftime("%Y-%m")
    all_bills = db.get_bills_by_month(month)
    cust_bills = [
        b for b in all_bills
        if b.get("customer_name") == customer and (b.get("amount", 0) or 0) > 0
    ]

    if not cust_bills:
        return True  # 新客户，算价正常即可

    avg = sum(b["amount"] for b in cust_bills) / len(cust_bills)
    ratio = amount / avg if avg > 0 else 1
    return 0.8 <= ratio <= 1.2


def _check_customer_risk(customer: str) -> bool:
    """检查客户风控：红线客户不自动确认"""
    db.init_db()
    custs = db.search_customers(customer)
    if not custs:
        return True
    credit = db.get_or_create_credit(custs[0]["id"])
    risk = credit.get("risk_level", "normal")
    return risk != "red"
