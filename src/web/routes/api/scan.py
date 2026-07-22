"""
Scan API routes - 扫描控制
"""
import logging
import threading
from datetime import datetime
from flask import Blueprint, jsonify, request

import src.web as web_module

logger = logging.getLogger(__name__)
bp = Blueprint('api_scan', __name__)


def _run_scan_background(date_str: str = ""):
    """后台执行扫描（支持指定日期，确保状态始终更新）"""
    web_module._scan_status = {"running": True, "message": "扫描中...", "error": "", "scan_date": date_str}
    from main import cmd_daily

    class FakeArgs:
        date = date_str or None
        source = None
        force = False
        dry_run = False

    try:
        cmd_daily(FakeArgs())
    except Exception as e:
        web_module._scan_status = {"running": False, "message": "扫描失败", "error": str(e), "scan_date": date_str}
        return

    # 检查扫描结果
    try:
        from src import database as db
        db.init_db()
        target_date = date_str or datetime.now().strftime("%Y-%m-%d")
        bills = db.get_bills_by_date(target_date)
        count = len(bills)
        if count > 0:
            web_module._scan_status = {"running": False, "message": f"扫描完成，共 {count} 条记录", "error": "", "scan_date": date_str}
        else:
            web_module._scan_status = {"running": False, "message": "扫描完成（无新文件或文件不含 _done 标记）", "error": "", "scan_date": date_str}
    except Exception:
        web_module._scan_status = {"running": False, "message": "扫描完成", "error": "", "scan_date": date_str}


@bp.route("/api/run-scan", methods=["POST"])
def api_run_scan():
    """手动扫描：支持指定日期（默认今天），后台执行"""
    if web_module._scan_status.get("running"):
        return jsonify({"success": True, "message": "扫描已在运行中"})
    data = request.get_json(silent=True) or {}
    scan_date = data.get("date", "") or datetime.now().strftime("%Y-%m-%d")
    # 在启动线程前就设 running=true，消除前端轮询的竞态窗口
    web_module._scan_status = {"running": True, "message": "扫描中...", "error": "", "scan_date": scan_date}
    threading.Thread(target=_run_scan_background, args=(scan_date,), daemon=True).start()
    return jsonify({"success": True, "message": f"扫描已启动（{scan_date}）", "date": scan_date})


@bp.route("/api/scan-status")
def api_scan_status():
    """查询扫描状态"""
    return jsonify(web_module._scan_status)


@bp.route("/api/run-confirm", methods=["POST"])
def api_run_confirm():
    """确认今日账单"""
    from main import cmd_confirm

    class FakeArgs:
        date = None

    try:
        cmd_confirm(FakeArgs())
        return jsonify({"success": True, "message": "确认完成"})
    except Exception as e:
        return jsonify({"success": False, "error": str(e)})


@bp.route("/api/run-daily", methods=["POST"])
def api_run_daily():
    """执行日结（后台执行）"""
    from main import cmd_daily

    class FakeArgs:
        date = None
        source = None
        force = False
        dry_run = False

    try:
        cmd_daily(FakeArgs())
        return jsonify({"success": True, "message": "日结完成"})
    except Exception as e:
        logger.exception("日结执行失败")
        return jsonify({"success": False, "error": str(e)})
