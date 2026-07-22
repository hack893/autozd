"""
飞书消息处理 - 确认检测 + 对话报价
"""

import json
import logging
import os
import time
from datetime import datetime, timedelta
from pathlib import Path

import requests

logger = logging.getLogger(__name__)


def run_polling_for_date(date_str: str, app_id: str, app_secret: str,
                          chat_id: str, webhook_url: str, db) -> bool:
    """轮询群聊等待确认（供 main.py cmd_daily 调用）"""
    poller = FeishuConfirmationPoller(
        app_id=app_id, app_secret=app_secret, chat_id=chat_id,
        webhook_url=webhook_url, interval=30, timeout_min=120
    )
    return poller.poll(date_str, db)


class FeishuClient:
    """飞书API客户端（获取token，发送消息）"""

    API_BASE = "https://open.feishu.cn/open-apis"

    def __init__(self, app_id: str, app_secret: str, webhook_url: str = ""):
        self.app_id = app_id
        self.app_secret = app_secret
        self.webhook_url = webhook_url
        self._token = None
        self._token_expires = 0
        self._bot_id = None  # 机器人自己的open_id，用于过滤自己的消息

    def get_token(self):
        """获取tenant_access_token"""
        if self._token and time.time() < self._token_expires:
            return self._token
        try:
            r = requests.post(f"{self.API_BASE}/auth/v3/tenant_access_token/internal",
                              json={"app_id": self.app_id, "app_secret": self.app_secret},
                              timeout=15)
            d = r.json()
            if d.get("code") == 0:
                self._token = d["tenant_access_token"]
                self._token_expires = time.time() + d.get("expire", 7200) - 60
                logger.info("飞书token获取成功")
                return self._token
            logger.error(f"飞书token获取失败: code={d.get('code')}, msg={d.get('msg')}")
        except requests.exceptions.Timeout:
            logger.error("飞书token请求超时")
        except requests.exceptions.ConnectionError:
            logger.error("飞书token连接失败，请检查网络")
        except Exception as e:
            logger.error(f"飞书token异常: {e}")
        return None

    def send_msg(self, chat_id: str, text: str) -> bool:
        """通过API发送消息到群"""
        token = self.get_token()
        if not token:
            return False
        try:
            r = requests.post(
                f"{self.API_BASE}/im/v1/messages",
                params={"receive_id_type": "chat_id"},
                json={
                    "receive_id": chat_id,
                    "msg_type": "text",
                    "content": json.dumps({"text": text}),
                },
                headers={"Authorization": f"Bearer {token}"},
                timeout=10,
            )
            return r.json().get("code") == 0
        except Exception as e:
            logger.error(f"飞书发送失败: {e}")
            return False

    def send_webhook(self, text: str) -> bool:
        """通过Webhook发送消息（后备）"""
        if not self.webhook_url:
            return False
        try:
            r = requests.post(self.webhook_url,
                              json={"msg_type": "text", "content": {"text": text}}, timeout=10)
            return r.json().get("code") == 0
        except Exception:
            return False


class FeishuConfirmationPoller:
    """轮询飞书群消息，检测确认"""

    def __init__(self, app_id: str, app_secret: str, chat_id: str,
                 webhook_url: str, interval: int = 30, timeout_min: int = 120):
        self.client = FeishuClient(app_id, app_secret, webhook_url)
        self.chat_id = chat_id
        self.interval = interval
        self.deadline = timedelta(minutes=timeout_min)

    def poll(self, date_str: str, db) -> bool:
        """轮询直到收到确认或超时"""
        start = str(int(time.time()))
        deadline = datetime.now() + self.deadline
        logger.info(f"轮询确认: {date_str}")

        while datetime.now() < deadline:
            for msg in self._list_msgs(start):
                content = self._get_text(msg)
                if "确认" in content and msg.get("msg_type") == "text":
                    cnt = db.confirm_date(date_str)
                    self.client.send_webhook(f"{date_str} 已确认！{cnt}条记录已归档")
                    return True
            start = str(int(time.time()))
            time.sleep(self.interval)

        self.client.send_webhook(f"确认超时，请运行: python main.py confirm {date_str}")
        return False

    def _list_msgs(self, start_time: str) -> list:
        token = self.client.get_token()
        if not token:
            return []
        try:
            r = requests.get(f"{self.client.API_BASE}/im/v1/messages", params={
                "container_id_type": "chat", "container_id": self.chat_id,
                "page_size": 50, "sort_type": "ByCreateTimeAsc", "start_time": start_time
            }, headers={"Authorization": f"Bearer {token}"}, timeout=10)
            return r.json().get("data", {}).get("items", [])
        except Exception as e:
            logger.error(f"飞书拉取消息异常: {e}")
            return []

    @staticmethod
    def _get_text(msg: dict) -> str:
        content = msg.get("body", {}).get("content", "")
        if content.startswith("{"):
            try:
                return json.loads(content).get("text", "")
            except Exception:
                pass
        return content


class FeishuQuoteHandler:
    """飞书对话报价 - 检测报价关键词，自动回复"""

    # 机器人回复中可能包含这些关键词，需要额外过滤
    _BOT_RESPONSE_KEYWORDS = ["我可以帮你", "应收欠款报表", "总欠款", "财务汇总", "概况",
                               "报价失败", "暂无应收", "未找到客户", "暂无报价"]

    def __init__(self, app_id: str, app_secret: str, chat_id: str,
                 webhook_url: str, llm_config: dict, pricing_config: dict,
                 quoting_config: dict = None):
        self.client = FeishuClient(app_id, app_secret, webhook_url)
        self.chat_id = chat_id
        self.webhook_url = webhook_url
        self.llm_config = llm_config
        self._known_bot_msg_ids = set()
        self._processed_msg_ids = set()
        self._smart_reply = SmartFeishuReply(llm_config) if llm_config and llm_config.get("api_key") else None
        self._cursor_file = Path(__file__).parent.parent / "data" / "feishu_cursor.txt"
        self._cursor_file.parent.mkdir(parents=True, exist_ok=True)
        from src.quoting import QuoteEngine
        self.engine = QuoteEngine(llm_config, pricing_config, quoting_config)

    def _load_settings(self) -> dict:
        import yaml
        cfg_dir = Path(__file__).parent.parent / "config"
        with open(cfg_dir / "settings.yml", encoding="utf-8") as f:
            return yaml.safe_load(f)

    def handle_message(self, content: str) -> str:
        """先LLM判定意图，再分发到对应处理函数"""
        text = content.strip()

        # 帮助/报价这种极简命令直接走关键字，省一次LLM调用
        if text.strip() in ["帮助", "help", "?", "？"]:
            return self._handle_help()
        if text.startswith("报价") and len(text) < 30:
            return self._handle_quote(text)

        # —— 先问 LLM 这是什么意图 ——
        if self._smart_reply:
            try:
                intent = self._smart_reply.classify(text)
                if intent:
                    action = intent.get("action", "")
                    query = intent.get("query", text)
                    if action == "quote":
                        return self._handle_quote(f"报价 {query}")
                    elif action == "receivables":
                        return self._handle_receivables(query)
                    elif action == "credit_query":
                        return self._handle_credit_query(query)
                    elif action == "payments_query":
                        return self._handle_payments_query(query)
                    elif action == "payments_add":
                        return self._handle_payment_add(f"收款 {query}")
                    elif action == "monthly":
                        return self._handle_monthly(text)
                    elif action == "today":
                        return self._handle_today(text)
                    elif action == "customer_query":
                        return self._handle_customer_query(query)
                    elif action == "customer_add":
                        return self._handle_customer_add(f"新增客户 {query}")
                    elif action == "customer_delete":
                        return self._handle_customer_delete(query)
                    elif action == "customer_update":
                        return self._handle_customer_update(query)
                    elif action == "scan":
                        return self._handle_scan()
                    elif action == "confirm":
                        return self._handle_confirm()
                    elif action == "generate_pdf":
                        return self._handle_generate_pdf(query)
                    elif action == "anomalies":
                        return self._handle_anomalies()
                    elif action == "chat":
                        return self._smart_reply.chat(text)
            except Exception as e:
                logger.warning(f"LLM意图识别异常: {e}")

        # —— LLM 不可用或失败时，降级到关键字匹配 ——
        if text.startswith("报价"):
            return self._handle_quote(text)
        if any(kw in text for kw in ["欠款", "欠多少钱", "欠了多少钱", "应收", "谁还欠钱", "欠"]):
            return self._handle_receivables(text)
        if any(kw in text for kw in ["信用", "信用度", "信誉", "风控"]):
            return self._handle_credit_query(text)
        if text.startswith("收款") and any(c.isdigit() for c in text):
            # "收款 华为 5000" -> 录入; "已收款 华为" -> 查询
            if any(kw in text for kw in ["已收款", "收款记录", "收款列表"]):
                return self._handle_payments_query(text)
            return self._handle_payment_add(text)
        if any(kw in text for kw in ["已收款", "收款记录", "回款"]):
            return self._handle_payments_query(text)
        if any(kw in text for kw in ["对账", "月报", "汇总"]):
            return self._handle_monthly(text)
        if any(kw in text for kw in ["今日", "今天"]):
            return self._handle_today(text)
        if any(kw in text for kw in ["查客户", "客户信息", "查询客户", "找客户", "有哪些客户",
                                      "几个客户", "所有客户", "客户列表", "客户名单", "客户"]):
            return self._handle_customer_query(text)
        if text.startswith("新增客户") or text.startswith("添加客户"):
            return self._handle_customer_add(text)
        if text.startswith("删除客户") or text.startswith("移除客户"):
            return self._handle_customer_delete(text)
        if any(kw in text for kw in ["修改", "更新客户"]):
            return self._handle_customer_update(text)
        if any(kw in text for kw in ["扫描", "跑一下"]):
            return self._handle_scan()
        if any(kw in text for kw in ["确认", "确认账单", "确认今天"]):
            return self._handle_confirm()
        if any(kw in text for kw in ["生成对账", "对账单", "导出对账"]):
            return self._handle_generate_pdf(text)
        if any(kw in text for kw in ["异常", "异常记录", "异常检测"]):
            return self._handle_anomalies()
        return self._handle_help()

    def _extract_customer_name(self, text: str) -> str:
        """从文本中智能提取客户名：优先匹配已知客户，再试关键词剥离"""
        from src import database as db
        # 先查所有客户名，找原文中最长的匹配
        all_cust = db.search_customers()
        best = ""
        for c in all_cust:
            if c["name"] in text and len(c["name"]) > len(best):
                best = c["name"]
        if best:
            return best
        # 后备：去标点后返回
        import re
        return re.sub(r'[？?!！。，,、\s]+', '', text).strip()

    def _handle_quote(self, text: str) -> str:
        """处理报价请求"""
        text = text.replace("报价", "", 1).strip()
        if not text:
            return "请告诉我你需要什么，例如：\n报价 亚克力60x90x3mm做5个"

        result = self.engine.quick_quote(text)
        if not result["success"]:
            return f"报价失败：{result['error']}"

        q = result["quote"]
        lines = [
            f"报价 #{q['id']}",
            f"工艺: {q['material_process']}",
            f"规格: {self._fmt_dim(q)}",
            f"数量: {q['quantity']}",
            f"金额: {q['amount']:.2f} 元",
            f"有效期至: {q['valid_until']}",
        ]
        if result.get("debt_warning"):
            lines.append(f"⚠️ 该客户有未清欠款 ¥{result['debt_warning']:.2f}（建议先收款）")
        lines.append("--- 回复「报价 其他需求」继续 ---")
        return "\n".join(lines)

    def _handle_receivables(self, text: str) -> str:
        """处理欠款查询"""
        from src import database as db
        db.init_db()

        customer = self._extract_customer_name(text)

        report = db.get_receivables_report()
        if not report:
            return "暂无应收数据"

        if customer:
            matched = [r for r in report if customer in r["customer_name"]]
            if not matched:
                # 查一下客户是否存在但账单未确认
                custs = db.search_customers(customer)
                if custs:
                    draft_total = custs[0].get("total_draft", 0)
                    if draft_total > 0:
                        return (f"「{customer}」当前有 ¥{draft_total:.0f} 待确认账单，"
                                f"确认后即可查看欠款")
                    return f"「{customer}」暂无交易记录"
                return f"未找到客户「{customer}」"
            report = matched

        lines = ["应收欠款报表："]
        total_outstanding = 0
        for r in report:
            if r["outstanding"] > 0:
                lines.append(f"  {r['customer_name']}: 欠款 {r['outstanding']:.2f} 元")
                total_outstanding += r["outstanding"]
            elif r["outstanding"] < 0:
                lines.append(f"  {r['customer_name']}: 已多付 {abs(r['outstanding']):.2f} 元")
            else:
                lines.append(f"  {r['customer_name']}: 已结清")

        if total_outstanding > 0:
            lines.append(f"---\n总欠款: {total_outstanding:.2f} 元")
        return "\n".join(lines)

    def _handle_monthly(self, text: str) -> str:
        """处理月度对账查询"""
        from src import database as db
        db.init_db()
        from datetime import datetime
        month = datetime.now().strftime("%Y-%m")

        bills = db.get_bills_by_month(month)
        payments = db.get_payments(month=month)

        total_billed = sum(b.get("amount", 0) for b in bills)
        total_paid = sum(p["amount"] for p in payments)
        total_outstanding = round(total_billed - total_paid, 2)

        return (
            f"{month} 财务汇总：\n"
            f"  应收: {total_billed:.2f} 元 ({len(bills)}笔)\n"
            f"  已收: {total_paid:.2f} 元\n"
            f"  未收: {total_outstanding:.2f} 元"
        )

    def _handle_today(self, text: str) -> str:
        """处理今日查询"""
        from src import database as db
        db.init_db()
        from datetime import datetime
        today = datetime.now().strftime("%Y-%m-%d")

        bills = db.get_bills_by_date(today)
        amount = sum(b.get("amount", 0) for b in bills)
        status = "已确认" if all(b.get("status") == "confirmed" for b in bills) else "待确认" if bills else "无数据"

        return (
            f"{today} 概况：\n"
            f"  订单: {len(bills)} 笔\n"
            f"  金额: {amount:.2f} 元\n"
            f"  状态: {status}"
        )

    def _handle_customer_query(self, text: str) -> str:
        """处理客户信息查询"""
        from src import database as db
        db.init_db()

        name = self._extract_customer_name(text)

        # 如果没提取到名字，查全部
        if not name:
            customers = db.search_customers()
            if not customers:
                return "数据库中暂无客户"
            lines = [f"共 {len(customers)} 个客户："]
            for c in customers:
                lines.append(f"  {c['name']}")
            return "\n".join(lines)

        customers = db.search_customers(name)

        if not customers:
            return f"未找到客户" + (f"「{name}」" if name else "")

        lines = [f"共找到 {len(customers)} 个客户："]
        for c in customers:
            info = f"  {c['name']}"
            if c.get("phone"):
                info += f"  📞{c['phone']}"
            if c.get("company"):
                info += f"  🏢{c['company']}"
            # 信用信息
            credit = db.get_or_create_credit(c["id"])
            pt = credit.get("payment_type", "?")
            pt_icon = {"cash": "💵", "monthly": "📅", "yearly": "📆", "观察": "👀"}.get(pt, "")
            rl = credit.get("risk_level", "normal")
            rl_tag = {"red": "🔴", "yellow": "🟡", "normal": "🟢"}.get(rl, "⚪")
            hs = credit.get("health_score", 0)
            if pt != "unknown" and pt != "":
                info += f"  {pt_icon}{pt} {rl_tag}健康{hs}"
            # 财务状况
            if c["total_billed"] > 0 or c["total_paid"] > 0:
                if c["outstanding"] > 0:
                    info += f"  ⚠️欠款 {c['outstanding']:.2f}"
                elif c["outstanding"] < 0:
                    info += f"  ✅多付 {abs(c['outstanding']):.2f}"
                else:
                    info += f"  ✅已结清"
            if c["total_draft"] > 0:
                info += f"  📋{c['total_draft']:.0f}元待确认"
            lines.append(info)

        return "\n".join(lines)

    def _handle_credit_query(self, text: str) -> str:
        """处理信用查询"""
        from src import database as db
        from src.credit_analyzer import CreditAnalyzer
        db.init_db()

        name = self._extract_customer_name(text)

        if not name:
            # 没指定客户名就列出所有
            all_credit = db.get_all_credit()
            if not all_credit:
                return "暂无客户信用数据"
            lines = ["📊 客户信用概览："]
            for c in all_credit:
                pt_icon = {"cash": "💵", "monthly": "📅", "yearly": "📆", "观察": "👀"}.get(c["payment_type"], "❓")
                rl_tag = {"red": "🔴", "yellow": "🟡", "normal": "🟢"}.get(c["risk_level"], "⚪")
                lines.append(f"  {c['customer_name']:6s} {pt_icon}{c['payment_type']:4s} "
                             f"{rl_tag} 健康{c['health_score']}")
            return "\n".join(lines)

        customers = db.search_customers(name)
        if not customers:
            return f"未找到客户「{name}」"

        c = customers[0]
        analyzer = CreditAnalyzer()
        detail = analyzer.get_detail(c["id"])
        pt = detail["payment_type"]
        hs = detail["health_score"]
        rk = detail["risk"]

        lines = [
            f"📋 {c['name']} 信用评估",
            f"  账期: {pt['payment_type']} (置信度 {pt['confidence']}%)",
        ]
        for e in pt.get("evidence", []):
            lines.append(f"    ├ {e}")
        lines.append(f"  健康分: {hs['score']}/100")
        lines.append(f"  风险: {rk['level']} — {rk.get('reason', '正常')}")
        return "\n".join(lines)

    def _handle_payments_query(self, text: str) -> str:
        """处理收款查询"""
        from src import database as db
        db.init_db()

        name = self._extract_customer_name(text)

        if name:
            customers = db.search_customers(name)
            if not customers:
                return f"未找到客户「{name}」"
            payments = db.get_payments(customer_name=customers[0]["name"])
            title = f"💰 {customers[0]['name']} 收款记录"
        else:
            payments = db.get_payments()
            title = "💰 近期收款记录"

        if not payments:
            return f"{title}\n  暂无收款记录"

        total = sum(p["amount"] for p in payments)
        lines = [title, f"  共 {len(payments)} 笔，合计 ¥{total:.2f}", ""]
        for p in payments[:10]:
            lines.append(f"  {p['payment_date']} {p['customer_name']:6s} "
                         f"+¥{p['amount']:>8.2f} {p.get('method', '')}")
        if len(payments) > 10:
            lines.append(f"  ...及另 {len(payments)-10} 笔")
        return "\n".join(lines)

    def _handle_scan(self) -> str:
        """处理手动扫描请求"""
        import sys
        from pathlib import Path
        root = Path(__file__).parent.parent
        sys.path.insert(0, str(root))
        from main import cmd_daily

        class FakeArgs:
            date = None
            source = None

        try:
            cmd_daily(FakeArgs())
            return "✅ 扫描完成！今日账单已生成。\n回复「确认」确认，或「查看今日」看概况"
        except Exception as e:
            return f"❌ 扫描失败: {e}"

    def _handle_confirm(self) -> str:
        """处理账单确认"""
        from src import database as db
        from datetime import datetime
        db.init_db()
        today = datetime.now().strftime("%Y-%m-%d")

        bills = db.get_bills_by_date(today, "draft")
        if not bills:
            existing = db.get_bills_by_date(today)
            if existing:
                return f"{today} 已确认，无需重复操作"
            return f"{today} 无待确认账单"

        cnt = db.confirm_date(today)
        return f"✅ {today} 已确认 {cnt} 条账单"

    def _handle_payment_add(self, text: str) -> str:
        """录入收款：收款 华为 5000 [方式] [日期]"""
        parts = text.split()
        if len(parts) < 3:
            return "格式：收款 客户名 金额 [方式] [日期]\n例如：收款 华为 5000 微信"

        customer = parts[1]
        try:
            amount = float(parts[2])
        except ValueError:
            return f"金额格式不对：{parts[2]}，例：收款 华为 5000"

        from datetime import datetime
        method = parts[3] if len(parts) > 3 else "现金"
        date_str = parts[4] if len(parts) > 4 else datetime.now().strftime("%Y-%m-%d")

        from src import database as db
        db.init_db()
        try:
            ok = db.save_payment(customer, amount, date_str, date_str[:7], method, "")
            if ok:
                # 推送webhook通知
                s = self._load_settings()
                wh = s.get("feishu", {}).get("webhook_url", "")
                if wh:
                    try:
                        from src import feishu_bot
                        feishu_bot.send_text(wh, f"💰 飞书收款确认: {customer} ¥{amount:.2f}")
                    except Exception:
                        pass
                return f"✅ 收款已记录: {customer} ¥{amount:.2f} ({method})"
            return f"❌ 记录失败，请检查客户名「{customer}」是否正确（可用「查客户」确认）"
        except Exception as e:
            return f"❌ 录入失败: {e}"

    def _handle_customer_add(self, text: str) -> str:
        """新增客户"""
        parts = text.split(maxsplit=1)
        name = parts[1] if len(parts) > 1 else ""
        name = name.strip() or self._extract_customer_name(text)
        if not name:
            return "请提供客户名，例如：新增客户 华为技术"

        from src import database as db
        db.init_db()
        with db.get_connection() as conn:
            result = db.get_or_create_customer_name(conn, name)
        if result:
            return f"✅ 客户「{name}」已存在"
        return f"✅ 客户「{name}」已添加"

    def _handle_customer_delete(self, text: str) -> str:
        """删除客户"""
        name = self._extract_customer_name(text)
        if not name:
            return "请指定要删除的客户名"

        from src import database as db
        db.init_db()
        customers = db.search_customers(name)
        if not customers:
            return f"未找到客户「{name}」"

        c = customers[0]
        db.delete_customer(c["id"])
        return f"✅ 客户「{c['name']}」已删除"

    def _handle_customer_update(self, text: str) -> str:
        """修改客户信息：客户名 新电话 新公司"""
        from src import database as db
        db.init_db()

        # 提取客户名
        name = self._extract_customer_name(text)
        if not name:
            return "请指定要修改的客户，例如：修改李明电话13800138000"

        customers = db.search_customers(name)
        if not customers:
            return f"未找到客户「{name}」"

        c = customers[0]
        import re
        phone = re.search(r'(电话|phone|tel)[:\s]*(\d{7,15})', text)
        phone = phone.group(2) if phone else None
        company = re.search(r'(公司|company)[:\s]*([^\s\d]+)', text)
        company = company.group(2) if company else None
        notes = re.search(r'(备注|note)[:\s]*(.+)', text)
        notes = notes.group(2) if notes else None

        if not any([phone, company, notes]):
            return "请提供要修改的信息，如：修改李明的电话为13800138000"

        db.update_customer(c["id"], phone=phone, company=company, notes=notes)

        changes = []
        if phone: changes.append(f"电话→{phone}")
        if company: changes.append(f"公司→{company}")
        if notes: changes.append(f"备注→{notes}")
        return f"✅ 客户「{c['name']}」已修改：{'，'.join(changes)}"

    def _handle_generate_pdf(self, text: str) -> str:
        """生成月度对账单PDF"""
        import re
        from datetime import datetime

        month_match = re.search(r'(\d{4}[-/]\d{1,2})', text)
        month = month_match.group(1).replace('/', '-') if month_match else datetime.now().strftime("%Y-%m")

        from src import database as db
        from src.report_pdf import generate_monthly_pdf
        db.init_db()

        bills = db.get_bills_by_month(month)
        if not bills:
            return f"{month} 无数据，无法生成对账单"

        s = self._load_settings()
        output_dir = Path(__file__).parent.parent / "output" / "monthly" / month
        output_dir.mkdir(parents=True, exist_ok=True)

        customers = {}
        for b in bills:
            n = b["customer_name"]
            customers.setdefault(n, []).append(b)

        payments = db.get_payments(month=month)
        paid_map = {}
        for p in payments:
            paid_map[p["customer_name"]] = paid_map.get(p["customer_name"], 0) + p["amount"]

        for cn in sorted(customers):
            path = output_dir / f"{cn}_{month}_对账单.pdf"
            ci = dict(s.get("company", {}))
            bills_dir = s.get("paths", {}).get("bills_dir", "")
            if bills_dir:
                ci["bills_dir"] = bills_dir
            generate_monthly_pdf(month, cn, customers[cn], str(path),
                                 paid_map.get(cn, 0), ci)

        return f"✅ {month} 对账单已生成！共 {len(customers)} 份PDF，在 output/monthly/{month}/ 目录"

    def _handle_anomalies(self) -> str:
        """查看异常记录"""
        from src import database as db
        db.init_db()

        anomalies = db.get_anomalies(limit=20)
        if not anomalies:
            return "✅ 暂无异常记录"

        level_icon = {"critical": "🔴", "high": "🟠", "medium": "🟡", "low": "🟢"}
        lines = ["📋 最近异常记录："]
        for a in anomalies[:15]:
            icon = level_icon.get(a.get("level", ""), "⚪")
            reason = (a.get("reason", "") or "")[:60]
            lines.append(f"  {icon} #{a.get('bill_id', '?')} {reason}")
        return "\n".join(lines)

    def _handle_help(self) -> str:
        return (
            "我可以帮你做这些：\n"
            "  「报价 亚克力60x90x3mm做5个」 - 智能报价\n"
            "  「华为欠多少钱」 - 查客户欠款\n"
            "  「信用 华为」 - 查客户信用评估\n"
            "  「已收款 华为」 - 查客户收款记录\n"
            "  「收款 华为 5000」 - 录入收款\n"
            "  「查客户 华为」 - 客户信息查询\n"
            "  「新增客户 华为」 - 添加客户\n"
            "  「删除客户 华为」 - 删除客户\n"
            "  「修改华为电话138xxx」 - 修改客户\n"
            "  「扫描」 - 立即扫描今日账单\n"
            "  「确认」 - 确认今日账单\n"
            "  「对账」 - 本月汇总\n"
            "  「生成对账单 2026-06」 - 月度PDF\n"
            "  「今日」 - 今日概况\n"
            "  「异常」 - 查看异常记录\n"
            "  「帮助」 - 显示此消息"
        )

    def _load_cursor(self) -> str | None:
        """从文件加载上次轮询位置"""
        try:
            if self._cursor_file.exists():
                return self._cursor_file.read_text(encoding="utf-8").strip()
        except Exception:
            pass
        return None

    def _save_cursor(self, cursor: str):
        """保存轮询位置到文件"""
        try:
            self._cursor_file.write_text(cursor, encoding="utf-8")
        except Exception as e:
            logger.debug(f"保存轮询位置失败: {e}")

    def poll_once(self, last_time: str) -> str:
        """轮询一次，检测消息并回复，返回最新时间戳"""
        now_s = int(time.time())
        now_s_str = str(now_s)
        # 从持久化光标恢复位置（正常增量轮询模式）
        persisted = self._load_cursor()
        if persisted:
            age = now_s - int(persisted)
            if age > 600:  # 光标超过10分钟，视为过期，重新从当前时刻开始
                logger.info(f"光标已过期（{age}秒前），跳过旧消息，从现在开始")
                last_time = now_s_str
                self._save_cursor(now_s_str)
            else:
                if last_time != persisted:
                    logger.debug(f"恢复轮询位置: {last_time} -> {persisted}")
                last_time = persisted
        else:
            # 首次启动：从当前时刻开始，不翻旧账
            last_time = now_s_str

        msgs = self._list_msgs(last_time)
        if msgs is None:
            return now_s_str  # 永久性错误（bot不在群），不再重复拉取
        if not msgs:
            return now_s_str  # 没有消息时用当前时间作为下次起始

        handled = 0
        for msg in msgs:
            msg_id = msg.get("message_id", "")

            # 跳过已处理过的消息（跨轮次去重）
            if not msg_id:
                continue
            if msg_id in self._processed_msg_ids:
                continue
            if msg_id in self._known_bot_msg_ids:
                continue

            # 跳过所有应用/机器人发的消息
            sender = msg.get("sender", {})
            if sender.get("sender_type") == "app":
                # 标记为已处理，下次不再拉取
                self._processed_msg_ids.add(msg_id)
                continue

            if msg.get("msg_type") != "text":
                self._processed_msg_ids.add(msg_id)
                continue
            content = self._get_text(msg)
            if not content:
                self._processed_msg_ids.add(msg_id)
                continue

            # 跳过自己的 bot 回复（根据内容特征，兜底）
            content_stripped = content.strip()
            if any(kw in content_stripped for kw in self._BOT_RESPONSE_KEYWORDS):
                self._processed_msg_ids.add(msg_id)
                continue

            # 检测有关键词才回复
            keywords = ["报价", "欠", "对账", "月报", "今日", "今天",
                        "帮助", "help", "?", "？",
                        "客户", "查客户", "查询客户", "找客户", "有哪些客户",
                        "扫描", "跑一下", "运行日结",
                        "确认", "确认账单", "确认今天",
                        "收款", "已收款", "回款",
                        "新增客户", "删除客户", "修改", "更新客户",
                        "生成对账", "对账单", "导出",
                        "异常", "异常记录"]
            if any(kw in content_stripped for kw in keywords):
                logger.info(f"飞书处理消息: {content_stripped[:50]}")
                reply = self.handle_message(content_stripped)
                self._send(reply)
                handled += 1

            # 标记为已处理（无论是否匹配关键词）
            self._processed_msg_ids.add(msg_id)

        if handled:
            logger.info(f"本轮处理了 {handled} 条消息")
        else:
            logger.debug("飞书轮询中，暂无新消息")

        # 限制集合大小
        if len(self._processed_msg_ids) > 2000:
            self._processed_msg_ids = set(list(self._processed_msg_ids)[-1000:])

        # ---- 光标推进逻辑 ----
        # 用本轮拉取到的消息中最新时间（毫秒转秒+1），确保处理期间到达的消息下次能拉到
        next_cursor = last_time
        for msg in msgs:
            ct = msg.get("create_time", "")
            if ct:
                try:
                    ct_s = str(int(int(ct) / 1000) + 1)
                    if ct_s > next_cursor:
                        next_cursor = ct_s
                except (ValueError, TypeError):
                    pass
        # 兜底：至少前进到当前时间
        if next_cursor < now_s_str:
            next_cursor = now_s_str
        self._save_cursor(next_cursor)
        return next_cursor

    def run_forever(self, interval: int = 10):
        """持续轮询"""
        logger.info("飞书报价监听已启动...")
        last_time = str(int(time.time()))

        # 先检测机器人是否在群里
        test_msgs = self._list_msgs(str(int(time.time()) - 60))
        if test_msgs is None:
            logger.warning("飞书API返回异常，请检查配置")
        elif not test_msgs:
            logger.info("飞书消息列表为空（正常，等待新消息）")

        while True:
            try:
                last_time = self.poll_once(last_time)
                time.sleep(interval)
            except KeyboardInterrupt:
                logger.info("飞书报价监听已停止")
                break
            except Exception as e:
                logger.error(f"轮询异常: {e}")
                time.sleep(interval * 2)

    def _list_msgs(self, start_time: str) -> list:
        token = self.client.get_token()
        if not token:
            logger.warning("飞书token为空，跳过本轮轮询")
            return None
        all_items = []
        page_token = None
        page_count = 0
        try:
            while page_count < 5:  # 最多拉5页（250条），避免死循环
                params = {
                    "container_id_type": "chat", "container_id": self.chat_id,
                    "page_size": 50, "sort_type": "ByCreateTimeAsc", "start_time": start_time,
                }
                if page_token:
                    params["page_token"] = page_token
                r = requests.get(
                    f"{self.client.API_BASE}/im/v1/messages", params=params,
                    headers={"Authorization": f"Bearer {token}"}, timeout=15,
                )
                data = r.json()
                code = data.get("code")
                if code == 230002:
                    logger.error("✋ 机器人不在群聊中！请在飞书群里手动@机器人将其加入（在群设置中添加应用）")
                    return None  # 永久性错误
                if code == 19007:
                    logger.error("✋ 飞书Bot未启用(code=19007)！请到 https://open.feishu.cn/app 打开应用，添加「机器人」能力")
                    return None  # 永久性错误
                if code != 0:
                    logger.error(f"飞书拉取消息失败: code={code}, msg={data.get('msg')}")
                    if page_count == 0:
                        return []
                    break  # 部分失败时返回已拉取的数据
                items = data.get("data", {}).get("items", [])
                all_items.extend(items)
                page_count += 1
                if not data.get("data", {}).get("has_more"):
                    break
                page_token = data.get("data", {}).get("page_token")
                if not page_token:
                    break
            if all_items:
                logger.debug(f"飞书拉取到 {len(all_items)} 条消息（{page_count}页）")
            return all_items
        except requests.exceptions.Timeout:
            logger.error("飞书拉取消息超时")
        except requests.exceptions.ConnectionError:
            logger.error("飞书拉取消息连接失败")
        except Exception as e:
            logger.error(f"飞书拉取消息异常: {e}")
        return []

    @staticmethod
    def _get_text(msg: dict) -> str:
        content = msg.get("body", {}).get("content", "")
        if content.startswith("{"):
            try:
                return json.loads(content).get("text", "")
            except Exception:
                pass
        return content

    def _send(self, text: str):
        """发送消息并记录消息ID到已知集合，避免自回复"""
        token = self.client.get_token()
        if not token:
            self.client.send_webhook(text)
            return
        try:
            r = requests.post(
                f"{self.client.API_BASE}/im/v1/messages",
                params={"receive_id_type": "chat_id"},
                json={
                    "receive_id": self.chat_id,
                    "msg_type": "text",
                    "content": json.dumps({"text": text}),
                },
                headers={"Authorization": f"Bearer {token}"},
                timeout=10,
            )
            data = r.json()
            if data.get("code") == 0:
                msg_id = data.get("data", {}).get("message_id", "")
                if msg_id:
                    self._known_bot_msg_ids.add(msg_id)
                    # 限制集合大小避免内存泄漏
                    if len(self._known_bot_msg_ids) > 1000:
                        self._known_bot_msg_ids = set(list(self._known_bot_msg_ids)[-500:])
                logger.info(f"飞书消息已发送: {text[:50]}")
            else:
                logger.error(f"飞书发送失败: {data}")
                # 降级到 webhook
                self.client.send_webhook(text)
        except Exception as e:
            logger.error(f"飞书发送异常: {e}")
            self.client.send_webhook(text)

    @staticmethod
    def _fmt_dim(q: dict) -> str:
        w, h, t = q.get("width_cm"), q.get("height_cm"), q.get("thickness_mm")
        dim = f"{w}x{h}cm" if w and h else "?"
        if t:
            dim += f" x{t}mm"
        return dim


class SmartFeishuReply:
    """LLM 智能飞书回复 - 理解自然语言意图并回复

    当用户的问题不匹配任何已知关键词时，用 LLM 理解意图，
    支持：报价、查欠款、对账、查客户、日常对话等。

    用法:
        smart = SmartFeishuReply(llm_config)
        intent = smart.classify("华为还欠我们多少钱")
        # -> {"action": "receivables", "query": "华为"}
        reply = smart.chat("你好呀")
        # -> "你好！有什么可以帮你的？"
    """

    _CLASSIFY_SYSTEM_PROMPT = """你是一个广告制品加工厂的智能客服助手。请分析用户的聊天消息，判断用户的意图。

可识别的意图:
  - quote: 用户想询价/报价（提到材料、尺寸、数量等）
  - receivables: 用户想查欠款/应收/谁还欠钱
  - credit_query: 用户想查客户信用/信誉/风控评估
  - payments_query: 用户想问已收款项/收款记录/回款情况
  - payments_add: 用户想录入一笔收款/记录回款（提到金额+客户名，如"收到华为5000"）
  - monthly: 用户想对账/看月报/月度汇总
  - today: 用户想问今日情况
  - customer_query: 用户想查客户信息/客户列表
  - customer_add: 用户想新增客户
  - customer_delete: 用户想删除客户
  - customer_update: 用户想修改客户信息
  - scan: 用户想手动扫描账单/立即扫描/跑一下今天
  - confirm: 用户想确认账单/确认今日
  - generate_pdf: 用户想生成对账单PDF/导出PDF
  - anomalies: 用户想查看异常记录/异常检测
  - chat: 其他日常对话、问候、闲聊

返回格式必须是JSON（不要加markdown标记）：
{
  "action": "quote/receivables/payments_query/payments_add/monthly/today/customer_query/customer_add/customer_delete/customer_update/scan/confirm/generate_pdf/anomalies/chat",
  "query": "从消息中提取的关键信息（如客户名、材料名、金额、月份等，没有则填空字符串）",
  "reply": "如果是 chat 类型，直接生成友好回复；其他类型填空字符串"
}

注意：
- "华为欠多少钱" -> action=receivables, query="华为"
- "亚克力板多少钱" -> action=quote, query="亚克力板"
- "今天生意怎么样" -> action=today
- "帮我查一下叫李明的客户" -> action=customer_query, query="李明"
- "华为的信誉怎么样" -> action=credit_query, query="华为"
- "查一下龙城的信用度" -> action=credit_query, query="龙城"
- "华为的收款记录" -> action=payments_query, query="华为"
- "收到华为5000块钱" -> action=payments_add, query="华为 5000"
- "录入收款 华为 3000" -> action=payments_add, query="华为 3000"
- "看看回款情况" -> action=payments_query, query=""
- "新增客户 李明" -> action=customer_add, query="李明"
- "删除客户 华为" -> action=customer_delete, query="华为"
- "改成华为电话13800138000" -> action=customer_update, query="华为 13800138000"
- "扫描" -> action=scan, query=""
- "扫描今天" -> action=scan, query=""
- "跑一下今天的" -> action=scan, query=""
- "确认账单" -> action=confirm, query=""
- "确认" -> action=confirm, query=""
- "确认今天" -> action=confirm, query=""
- "生成对账单 2026-06" -> action=generate_pdf, query="2026-06"
- "出一下对账单" -> action=generate_pdf, query=""
- "查异常" -> action=anomalies, query=""
- "异常记录" -> action=anomalies, query=""
- "你好" -> action=chat, reply="你好！我是自动报价系统，可以帮你报价、查欠款、查信用、对账等，有什么可以帮你的？"
- "谢谢" -> action=chat, reply="不客气！有需要随时找我 😊"
- 如果不确定，默认 action=chat"""

    _CHAT_SYSTEM_PROMPT = """你是一个广告制品加工厂的智能客服助手，名叫"小K"。

你可以：
1. 回答关于广告制品工艺的问题（亚克力、PVC、激光切割、UV打印等）
2. 帮助用户了解报价流程
3. 闲聊日常
4. 引导用户使用系统功能（报价、查欠款、对账等）

请用友好、专业的语气回复，简洁为主（不超过100字）。
如果用户问的是业务相关，引导他们使用具体命令：
  「报价 亚克力60x90x3mm做5个」 - 智能报价
  「华为欠多少钱」 - 查客户欠款
  「对账」 - 本月汇总
  「查客户 华为」 - 客户信息"""

    def __init__(self, llm_config: dict):
        self.provider = llm_config.get("provider", "deepseek")
        self.api_key = llm_config.get("api_key", "")
        self.model = llm_config.get("model", "deepseek-chat")
        self.api_base = llm_config.get("api_base", "")
        self.max_tokens = llm_config.get("max_tokens", 1024)
        self.temperature = llm_config.get("temperature", 0.1)
        self._headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self.api_key}",
        }

    def classify(self, text: str) -> dict | None:
        """分析消息意图"""
        if not self.api_key:
            return None
        try:
            return self._call_llm(text, self._CLASSIFY_SYSTEM_PROMPT)
        except Exception as e:
            logger.error(f"意图分类失败: {e}")
            return None

    def chat(self, text: str) -> str:
        """自由对话回复"""
        try:
            result = self._call_llm(text, self._CHAT_SYSTEM_PROMPT, is_chat=True)
            if isinstance(result, dict):
                return result.get("reply", result.get("text", "抱歉，我没理解你的意思，请试试「帮助」查看我能做什么。"))
            return str(result)
        except Exception as e:
            logger.error(f"闲聊回复失败: {e}")
            return "抱歉，我暂时无法回复，请稍后再试。"

    def _call_llm(self, text: str, system_prompt: str, is_chat: bool = False) -> dict | str:
        """调用LLM API"""
        import requests
        base = self.api_base or "https://api.deepseek.com/v1"
        payload = {
            "model": self.model or "deepseek-chat",
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": text},
            ],
            "max_tokens": self.max_tokens,
            "temperature": self.temperature if not is_chat else 0.7,
        }
        if not is_chat:
            payload["response_format"] = {"type": "json_object"}

        resp = requests.post(
            f"{base}/chat/completions", json=payload,
            headers=self._headers, timeout=30,
        )
        resp.raise_for_status()
        data = resp.json()
        content = data["choices"][0]["message"]["content"].strip()

        if is_chat:
            return content

        # JSON 解析
        content = content.replace("```json", "").replace("```", "").strip()
        try:
            return json.loads(content)
        except json.JSONDecodeError:
            return {"action": "chat", "query": "", "reply": content}
