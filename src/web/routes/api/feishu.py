"""
Feishu API routes - 飞书机器人控制
"""
import logging
import threading
from flask import Blueprint, jsonify, request

from src.web.services import load_settings
import src.web as web_module

logger = logging.getLogger(__name__)
bp = Blueprint('api_feishu', __name__)


@bp.route("/api/feishu/start", methods=["POST"])
def api_feishu_start():
    """启动飞书报价监听"""
    if web_module._feishu_running:
        return jsonify({"success": True, "status": "already_running"})

    web_module._feishu_running = True
    web_module._feishu_thread = threading.Thread(
        target=web_module._feishu_worker, daemon=True
    )
    web_module._feishu_thread.start()
    return jsonify({"success": True, "status": "started"})


@bp.route("/api/feishu/stop", methods=["POST"])
def api_feishu_stop():
    """停止飞书报价监听"""
    web_module._feishu_running = False
    return jsonify({"success": True, "status": "stopped"})


@bp.route("/api/feishu/status")
def api_feishu_status():
    """飞书报价监听状态"""
    return jsonify({
        "running": web_module._feishu_running,
        "thread_alive": web_module._feishu_thread and web_module._feishu_thread.is_alive() if web_module._feishu_thread else False,
    })


@bp.route("/api/feishu/test")
def api_feishu_test():
    """测试飞书API联通性"""
    s = load_settings()
    app_cfg = s.get("feishu", {}).get("app", {})
    chat_id = app_cfg.get("group_chat_id", "")
    app_id = app_cfg.get("app_id", "")
    app_secret = app_cfg.get("app_secret", "")
    wh = s.get("feishu", {}).get("webhook_url", "")

    results = []

    # 1. 测试Webhook
    if wh:
        try:
            import requests
            r = requests.post(wh, json={"msg_type": "text", "content": {"text": "飞书联通测试 OK"}}, timeout=10)
            code = r.json().get("code", -1)
            results.append({"test": "webhook", "ok": code == 0, "detail": f"code={code}"})
        except Exception as e:
            results.append({"test": "webhook", "ok": False, "detail": str(e)})
    else:
        results.append({"test": "webhook", "ok": False, "detail": "未配置webhook_url"})

    # 2. 测试Token
    if app_id and app_secret:
        try:
            from src.feishu_poller import FeishuClient
            client = FeishuClient(app_id, app_secret, wh)
            token = client.get_token()
            results.append({"test": "token", "ok": bool(token), "detail": "获取成功" if token else "获取失败"})
        except Exception as e:
            results.append({"test": "token", "ok": False, "detail": str(e)})
    else:
        results.append({"test": "token", "ok": False, "detail": "app_id或app_secret未配置"})

    # 3. 测试群ID
    if chat_id:
        if "xxxxxxxxx" in chat_id:
            results.append({"test": "chat_id", "ok": False, "detail": "群ID是占位符，不是真实ID"})
        else:
            results.append({"test": "chat_id", "ok": True, "detail": chat_id})
    else:
        results.append({"test": "chat_id", "ok": False, "detail": "未配置群ID"})

    return jsonify({"results": results})
