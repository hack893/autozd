"""
飞书通知模块 - 推送日报卡片到飞书群

支持双通道：
  1. Bot API（优先）— 用 app_id + app_secret 发消息，支持卡片
  2. Webhook（后备）— 简单的 POST 到 webhook URL
"""

import json
import logging
import time
from datetime import datetime
from pathlib import Path

import requests

logger = logging.getLogger(__name__)

_RETRIES = 3
_RETRY_DELAY = 2

_API_BASE = "https://open.feishu.cn/open-apis"


class FeishuSender:
    """飞书统一发信器：Bot API 优先，Webhook 后备"""

    def __init__(self, app_id: str = "", app_secret: str = "",
                 chat_id: str = "", webhook_url: str = ""):
        self.app_id = app_id
        self.app_secret = app_secret
        self.chat_id = chat_id
        self.webhook_url = webhook_url
        self._token = None
        self._token_expires = 0

    def _get_token(self) -> str | None:
        """获取 tenant_access_token（带缓存）"""
        if self._token and time.time() < self._token_expires:
            return self._token
        if not self.app_id or not self.app_secret:
            return None
        try:
            r = requests.post(f"{_API_BASE}/auth/v3/tenant_access_token/internal",
                              json={"app_id": self.app_id, "app_secret": self.app_secret},
                              timeout=15)
            d = r.json()
            if d.get("code") == 0:
                self._token = d["tenant_access_token"]
                self._token_expires = time.time() + d.get("expire", 7200) - 60
                return self._token
            logger.warning(f"飞书token失败: code={d.get('code')}, msg={d.get('msg')}")
        except Exception as e:
            logger.warning(f"飞书token异常: {e}")
        return None

    def send_text(self, text: str) -> bool:
        """发送文本消息 — Bot API 优先，webhook 降级"""
        payload = json.dumps({"text": text})
        if self._send_api("text", payload):
            return True
        return self._send_webhook({"msg_type": "text", "content": {"text": text}})

    def send_card(self, card: dict) -> bool:
        """发送卡片消息 — Bot API 优先，webhook 降级"""
        if self._send_api("interactive", json.dumps(card)):
            return True
        return self._send_webhook({"msg_type": "interactive", "card": card})

    def _send_api(self, msg_type: str, content: str) -> bool:
        """通过 Bot API 发送"""
        token = self._get_token()
        if not token or not self.chat_id:
            return False
        try:
            r = requests.post(
                f"{_API_BASE}/im/v1/messages",
                params={"receive_id_type": "chat_id"},
                json={"receive_id": self.chat_id, "msg_type": msg_type, "content": content},
                headers={"Authorization": f"Bearer {token}"},
                timeout=15,
            )
            data = r.json()
            if data.get("code") == 0:
                return True
            code = data.get("code")
            if code == 19007:
                logger.error("飞书Bot未启用(code=19007)：请在飞书开发者后台 → 应用 → 添加「机器人」能力")
            elif code == 230002:
                logger.error("飞书机器人不在群聊中(code=230002)：请将应用添加到群聊")
            else:
                logger.warning(f"飞书API发送失败: code={code}, msg={data.get('msg')}")
        except Exception as e:
            logger.warning(f"飞书API发送异常: {e}")
        return False

    def _send_webhook(self, payload: dict) -> bool:
        """通过 Webhook 发送（后备）"""
        if not self.webhook_url:
            return False
        last_err = ""
        for attempt in range(1, _RETRIES + 1):
            try:
                r = requests.post(
                    self.webhook_url, json=payload,
                    timeout=15, headers={"Content-Type": "application/json"}
                )
                data = r.json()
                if data.get("code") == 0:
                    return True
                code = data.get("code")
                if code == 19007:
                    logger.error("飞书webhook未启用(code=19007)：请在飞书群里添加自定义机器人")
                    return False  # 永久性错误，不重试
                last_err = r.text[:200]
            except Exception as e:
                last_err = str(e)
            if attempt < _RETRIES:
                time.sleep(_RETRY_DELAY)
        logger.warning(f"飞书webhook发送失败，已重试{_RETRIES}次: {last_err}")
        return False


# ---- 全局单例（模块级别使用） ----

_sender = FeishuSender()


def configure(app_id: str = "", app_secret: str = "",
              chat_id: str = "", webhook_url: str = ""):
    """配置全局发送器（启动时调用一次）"""
    _sender.app_id = app_id
    _sender.app_secret = app_secret
    _sender.chat_id = chat_id
    _sender.webhook_url = webhook_url


def load_settings_and_configure() -> dict:
    """从 settings.yml 加载飞书配置并配置发送器"""
    import yaml
    cfg_dir = Path(__file__).parent.parent / "config"
    with open(cfg_dir / "settings.yml", encoding="utf-8") as f:
        s = yaml.safe_load(f)
    fs = s.get("feishu", {})
    app = fs.get("app", {})
    configure(
        app_id=app.get("app_id", ""),
        app_secret=app.get("app_secret", ""),
        chat_id=app.get("group_chat_id", ""),
        webhook_url=fs.get("webhook_url", ""),
    )
    return s


def send_text(webhook_url: str, text: str) -> bool:
    """发送文本（兼容旧接口）—— 有 sender 配置则优先用 Bot API"""
    if _sender.app_id and _sender.chat_id:
        return _sender.send_text(text)
    # 纯 webhook 模式
    if webhook_url:
        return _sender._send_webhook({"msg_type": "text", "content": {"text": text}})
    return False


# ---- 日报卡片 ----

def _build_daily_card(date_str: str, summary: dict, is_confirmed: bool = False):
    """构建飞书消息卡片"""
    status_tag = "✅" if is_confirmed else "⏳"
    status_text = "已确认" if is_confirmed else "待确认"
    customers = summary.get("customers", [])
    total_amount = summary.get("total_amount", 0)
    total_count = summary.get("total_count", 0)
    cust_count = summary.get("customer_count", 0)

    lines = ""
    for i, c in enumerate(customers[:10], 1):
        lines += f"**{i}. {c['name']}**   {c['count']}笔  ¥{c['amount']:.2f}\n"
    if len(customers) > 10:
        lines += f"...及另 {len(customers)-10} 家客户\n"

    warnings = summary.get("warnings", [])
    warn_section = ""
    if warnings:
        items = "\n".join(f"⚠️ {w}" for w in warnings[:5])
        warn_section = f"⚠️ **异常提醒:**\n{items}\n"

    card = {
        "config": {"wide_screen_mode": True},
        "header": {
            "title": {"tag": "plain_text", "content": f"📋 账单日报 - {date_str}"},
            "template": "green" if is_confirmed else "yellow",
        },
        "elements": [
            {"tag": "hr"},
            {
                "tag": "column_set", "flex_mode": "bisect",
                "background_style": "default",
                "columns": [
                    {"tag": "column", "width": "weighted", "weight": 1,
                     "elements": [{"tag": "div", "text": {"tag": "lark_md", "content": f"📌 客户: **{cust_count}**"}}]},
                    {"tag": "column", "width": "weighted", "weight": 1,
                     "elements": [{"tag": "div", "text": {"tag": "lark_md", "content": f"📄 单数: **{total_count}**"}}]},
                    {"tag": "column", "width": "weighted", "weight": 1,
                     "elements": [{"tag": "div", "text": {"tag": "lark_md", "content": f"💰 金额: **¥{total_amount:.2f}**"}}]},
                    {"tag": "column", "width": "weighted", "weight": 1,
                     "elements": [{"tag": "div", "text": {"tag": "lark_md", "content": f"{status_tag} **{status_text}**"}}]},
                ]
            },
            {"tag": "hr"},
            {"tag": "div", "text": {"tag": "lark_md", "content": f"**📊 客户明细**\n{lines}"}},
        ]
    }

    if warn_section:
        card["elements"].append({"tag": "div", "text": {"tag": "lark_md", "content": warn_section}})

    card["elements"].append({"tag": "hr"})
    card["elements"].append({
        "tag": "note",
        "elements": [{"tag": "plain_text", "content": f"自动账单系统 | {datetime.now().strftime('%Y-%m-%d %H:%M')}"}]
    })
    return card


def send_daily_report(webhook_url: str, date_str: str, summary: dict, is_confirmed: bool = False) -> bool:
    """发送日报"""
    card = _build_daily_card(date_str, summary, is_confirmed)
    if _sender.app_id and _sender.chat_id:
        return _sender.send_card(card)
    return _sender._send_webhook({"msg_type": "interactive", "card": card})


def send_quote_notification(webhook_url: str, quote: dict) -> bool:
    """推送报价通知到飞书"""
    if not webhook_url and not _sender.app_id:
        return False

    material = quote.get("material_process", "?")
    w = quote.get("width_cm", "?")
    h = quote.get("height_cm", "?")
    qty = quote.get("quantity", 1)
    amount = quote.get("amount", 0)
    customer = quote.get("customer_name", "未指定")
    qid = quote.get("id", "?")

    dim = f"{w}x{h}cm" if w != "?" and h != "?" else "?"
    thick = quote.get("thickness_mm")
    dim += f" x{thick}mm" if thick else ""

    card = {
        "config": {"wide_screen_mode": True},
        "header": {
            "title": {"tag": "plain_text", "content": f"新报价 Q-{qid}"},
            "template": "blue",
        },
        "elements": [
            {"tag": "hr"},
            {"tag": "div", "text": {"tag": "lark_md", "content":
                f"**客户:** {customer}\n"
                f"**工艺:** {material}\n"
                f"**规格:** {dim}\n"
                f"**数量:** {qty}\n"
            }},
            {"tag": "hr"},
            {"tag": "div", "text": {"tag": "lark_md", "content": f"**报价金额: {amount:.2f}**"}},
            {"tag": "hr"},
            {"tag": "note", "elements": [
                {"tag": "plain_text", "content":
                 f"报价有效期至 {quote.get('valid_until', '?')} | 自动报价系统"}
            ]},
        ],
    }
    if _sender.app_id and _sender.chat_id:
        return _sender.send_card(card)
    return _sender._send_webhook({"msg_type": "interactive", "card": card})
