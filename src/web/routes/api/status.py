"""
Status API routes - 系统状态
"""
import logging
from datetime import datetime
from flask import Blueprint, jsonify

from src import database as db
import src.web as web_module

logger = logging.getLogger(__name__)
bp = Blueprint('api_status', __name__)


@bp.route("/api/status")
def api_system_status():
    """系统状态概览"""
    db.init_db()
    today = datetime.now().strftime("%Y-%m-%d")
    month = today[:7]

    today_bills = db.get_bills_by_date(today)
    unconfirmed = db.get_unconfirmed_dates()
    receivables = db.get_receivables_report(month=month)

    return jsonify({
        "feishu_running": web_module._feishu_running,
        "today_bills": len(today_bills),
        "today_amount": sum(b.get("amount", 0) for b in today_bills),
        "today_confirmed": all(b.get("status") == "confirmed" for b in today_bills) if today_bills else False,
        "unconfirmed_dates": [d["bill_date"] for d in unconfirmed],
        "month_outstanding": sum(r["outstanding"] for r in receivables),
    })


@bp.route("/api/agent/status")
def api_agent_status():
    """AGENT 运行状态"""
    import src.web as web_module
    agent = web_module._agent
    if agent and agent.is_running:
        return jsonify({
            "running": True,
            "stats": agent.stats,
            "status_text": agent.status_text,
        })
    return jsonify({"running": False, "stats": None})


@bp.route("/api/agent/start", methods=["POST"])
def api_agent_start():
    """启动 AGENT 后台线程"""
    import src.web as web_module
    if web_module._agent and web_module._agent.is_running:
        return jsonify({"success": True, "message": "AGENT 已在运行中"})
    from src.agent import BillingAgent
    web_module._agent = BillingAgent()
    web_module._agent.start_async()
    return jsonify({"success": True, "message": "AGENT 已启动"})


@bp.route("/api/agent/stop", methods=["POST"])
def api_agent_stop():
    """停止 AGENT"""
    import src.web as web_module
    if web_module._agent:
        web_module._agent.stop()
        web_module._agent = None
    return jsonify({"success": True, "message": "AGENT 已停止"})


@bp.route("/api/status/system")
def api_system_detail():
    """详细系统状态"""
    db.init_db()
    today = datetime.now().strftime("%Y-%m-%d")
    month = today[:7]

    today_bills = db.get_bills_by_date(today)
    receivables = db.get_receivables_report(month=month)

    return jsonify({
        "feishu_running": web_module._feishu_running,
        "scan_running": web_module._scan_status.get("running", False),
        "today_bills": len(today_bills),
        "today_amount": sum(b.get("amount", 0) for b in today_bills),
        "month_outstanding": sum(r["outstanding"] for r in receivables),
    })
