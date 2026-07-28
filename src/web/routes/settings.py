"""
Settings routes - 系统设置
"""
import logging
import time
import threading
from flask import Blueprint, render_template, request

from src.web import app as web_app
from src.web.services import load_settings, save_settings

logger = logging.getLogger(__name__)
bp = Blueprint('settings', __name__)


@bp.route("/settings", methods=["GET", "POST"])
def settings_page():
    s = load_settings()
    message = ""
    if request.method == "POST":
        # 保存所有设置字段
        s.setdefault("schedule", {})
        s["schedule"]["daily_time"] = request.form.get("daily_time", "20:00")
        s.setdefault("paths", {})
        if request.form.get("bills_dir"):
            s["paths"]["bills_dir"] = request.form.get("bills_dir")
        if request.form.get("data_dir"):
            s["paths"]["data_dir"] = request.form.get("data_dir")
        s.setdefault("feishu", {})
        s["feishu"]["webhook_url"] = request.form.get("webhook_url", "")
        s["feishu"]["app"] = s["feishu"].get("app", {})
        s["feishu"]["app"]["app_id"] = request.form.get("feishu_app_id", "")
        s["feishu"]["app"]["app_secret"] = request.form.get("feishu_app_secret", "")
        s["feishu"]["app"]["group_chat_id"] = request.form.get("feishu_group_chat_id", "")
        s["feishu"]["app"]["enabled"] = request.form.get("feishu_enabled") == "on"
        s.setdefault("llm", {})
        s["llm"]["anomaly_detection"] = request.form.get("llm_anomaly_detection") == "on"
        s["llm"]["provider"] = request.form.get("llm_provider", "deepseek")
        s["llm"]["api_key"] = request.form.get("llm_api_key", "")
        s["llm"]["model"] = request.form.get("llm_model", "deepseek-chat")
        s.setdefault("quoting", {})
        s["quoting"]["valid_days"] = int(request.form.get("valid_days", 7))
        s.setdefault("company", {})
        s["company"]["name"] = request.form.get("company_name", "")
        s["company"]["phone"] = request.form.get("company_phone", "")
        s["costs"] = {
            "annual_rent": float(request.form.get("cost_annual_rent", 0) or 0),
            "monthly_electricity": float(request.form.get("cost_monthly_electricity", 0) or 0),
            "ink_per_sqm": float(request.form.get("cost_ink_per_sqm", 0) or 0),
            "monthly_labor": float(request.form.get("cost_monthly_labor", 0) or 0),
            "monthly_other": float(request.form.get("cost_monthly_other", 0) or 0),
        }
        save_settings(s)
        message = "设置已保存"

        # 重启飞书
        import src.web as web_module
        was_running = web_module._feishu_running
        web_module._feishu_running = False
        time.sleep(0.5)
        s2 = load_settings()
        app_cfg = s2.get("feishu", {}).get("app", {})
        if app_cfg.get("enabled") and app_cfg.get("app_id") and app_cfg.get("app_secret") and app_cfg.get("group_chat_id"):
            if "xxxxxxxxx" not in app_cfg.get("group_chat_id", ""):
                web_module._feishu_running = True
                threading.Thread(target=web_module._feishu_worker, daemon=True).start()
                message += "，飞书机器人已重启"
        if was_running and not web_module._feishu_running:
            message += "，飞书机器人已停止"

    return render_template("settings.html", s=s, message=message)
