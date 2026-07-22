"""
AGENT 通知推送：自动确认 / 需审核 / 每日早报
"""

import logging
from datetime import datetime, timedelta

from src.config.loader import get_settings
from src.feishu_bot import send_text, send_daily_report
from src import database as db

logger = logging.getLogger("agent.notifier")


def notify_result(result: dict):
    """推送单条处理结果"""
    if not result:
        return
    cfg = get_settings()
    wh = cfg.get("feishu", {}).get("webhook_url", "")
    if not wh:
        return

    bill = result.get("bill", {})

    if result.get("auto_confirmed") and bill:
        send_text(wh,
            f"✅ 自动确认\n"
            f"客户: {bill.get('customer_name', '?')}\n"
            f"金额: ¥{bill.get('amount', 0):.2f}\n"
            f"文件: {bill.get('source_file', '?')}")

    if result.get("needs_review"):
        send_text(wh,
            f"👀 需人工确认\n"
            f"原因: {result.get('review_reason', '?')}\n"
            f"文件: {bill.get('source_file', '?') if bill else '?'}")

    for alert in result.get("alerts", []):
        if alert.get("level") == "info":
            send_text(wh, f"💡 {alert.get('message', '?')}")


def send_morning_report():
    """推送昨日简报"""
    cfg = get_settings()
    wh = cfg.get("feishu", {}).get("webhook_url", "")
    if not wh:
        return

    today = datetime.now().strftime("%Y-%m-%d")
    yesterday = (datetime.now() - timedelta(days=1)).strftime("%Y-%m-%d")

    db.init_db()

    # 昨日数据
    today_bills = db.get_bills_by_date(yesterday)
    today_count = len(today_bills)
    today_amount = sum(b.get("amount", 0) for b in today_bills)
    today_confirmed = sum(1 for b in today_bills if b.get("status") == "confirmed")
    today_draft = today_count - today_confirmed

    # 异常
    critical = db.get_anomalies(level="critical", limit=3)
    warnings = db.get_anomalies(level="high", limit=5)
    infos = db.get_anomalies(level="info", limit=5)

    # 待确认日期
    unconfirmed = db.get_unconfirmed_dates()

    # 本月应收
    month = today[:7]
    receivables = db.get_receivables_report(month=month)
    month_billed = sum(r["total_billed"] for r in receivables)
    month_paid = sum(r["total_paid"] for r in receivables)
    month_outstanding = round(month_billed - month_paid, 2)

    lines = [f"📊 昨日简报 ({yesterday})"]
    lines.append(f"")
    lines.append(f"📋 账单")
    lines.append(f"  总数: {today_count} 条")
    if today_count > 0:
        lines.append(f"  金额: ¥{today_amount:.2f}")
        lines.append(f"  已确认: {today_confirmed} | 待确认: {today_draft}")

    lines.append(f"")
    lines.append(f"📅 本月 ({month})")
    lines.append(f"  应收: ¥{month_billed:.2f}")
    lines.append(f"  已收: ¥{month_paid:.2f}")
    lines.append(f"  未收: ¥{month_outstanding:.2f}")

    if critical:
        lines.append(f"")
        lines.append(f"🚨 异常 ({len(critical)}条)")
        for a in critical:
            lines.append(f"  {a.get('reason','?')[:40]}")

    if warnings:
        lines.append(f"")
        lines.append(f"⚠️ 警告 ({len(warnings)}条)")
        for a in warnings[:3]:
            lines.append(f"  {a.get('reason','?')[:40]}")

    if unconfirmed:
        days = [d["bill_date"] for d in unconfirmed[:5]]
        lines.append(f"")
        lines.append(f"⏳ 待确认日期: {', '.join(days)}")

    send_text(wh, "\n".join(lines))
    logger.info(f"昨日简报已推送 ({yesterday})")
