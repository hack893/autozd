"""
自动账单系统 - Web UI 包
=========================
负责所有 Web 管理面板的路由、业务逻辑、后台服务。

用法:
    from src.web import app
    app.run(host="0.0.0.0", port=8080, debug=False)
"""

import logging
import os
import threading
import time

from flask import Flask

logger = logging.getLogger(__name__)

ROOT = __import__('pathlib').Path(__file__).parent.parent.parent


def _load_settings():
    import yaml
    with open(ROOT / "config" / "settings.yml", encoding="utf-8") as f:
        return yaml.safe_load(f)


# ===== Flask App 工厂 =====
app = Flask(__name__,
    template_folder=str(ROOT / "templates"),
    static_folder=str(ROOT / "static"),
)

s = _load_settings()
secret = s.get("web", {}).get("secret_key", "")
if not secret:
    import hashlib, uuid
    secret = hashlib.sha256(uuid.uuid4().bytes).hexdigest()
    logger.warning("web.secret_key 未配置，已自动生成随机密钥")
app.secret_key = secret

app.jinja_env.auto_reload = True
app.config["TEMPLATES_AUTO_RELOAD"] = True

# ===== 全局状态 =====
_feishu_thread = None
_feishu_running = False
_scan_status = {"running": False, "message": "", "error": "", "scan_date": ""}
_agent = None  # BillingAgent 实例

# ===== 注册所有路由（Blueprint 方式） =====
from src.web.routes.dashboard import bp as bp_dashboard
from src.web.routes.bills import bp as bp_bills
from src.web.routes.customers import bp as bp_customers
from src.web.routes.pricing import bp as bp_pricing
from src.web.routes.payments import bp as bp_payments
from src.web.routes.credit import bp as bp_credit
from src.web.routes.profit import bp as bp_profit
from src.web.routes.report import bp as bp_report
from src.web.routes.settings import bp as bp_settings
from src.web.routes.api.bills import bp as bp_api_bills
from src.web.routes.api.anomalies import bp as bp_api_anomalies
from src.web.routes.api.feishu import bp as bp_api_feishu
from src.web.routes.api.scan import bp as bp_api_scan
from src.web.routes.api.status import bp as bp_api_status

app.register_blueprint(bp_dashboard)
app.register_blueprint(bp_bills)
app.register_blueprint(bp_customers)
app.register_blueprint(bp_pricing)
app.register_blueprint(bp_payments)
app.register_blueprint(bp_credit)
app.register_blueprint(bp_profit)
app.register_blueprint(bp_report)
app.register_blueprint(bp_settings)
app.register_blueprint(bp_api_bills)
app.register_blueprint(bp_api_anomalies)
app.register_blueprint(bp_api_feishu)
app.register_blueprint(bp_api_scan)
app.register_blueprint(bp_api_status)

# ===== Flask 过滤器 =====
STATUS_CN = {
    "draft": "待确认", "confirmed": "已确认",
    "pending": "待处理", "accepted": "已接受",
    "rejected": "已拒绝", "expired": "已过期",
}

@app.template_filter("status_cn")
def _status_cn(s):
    return STATUS_CN.get(s, s)


# ===== 后台服务 =====

def auto_start_feishu():
    global _feishu_thread, _feishu_running
    if _feishu_running:
        return
    s = _load_settings()
    app_cfg = s.get("feishu", {}).get("app", {})
    chat_id = app_cfg.get("group_chat_id", "")
    if not app_cfg.get("enabled", False):
        return
    if not chat_id or "xxxxxxxxx" in chat_id:
        return
    if not app_cfg.get("app_id") or not app_cfg.get("app_secret"):
        return
    _feishu_running = True
    _feishu_thread = threading.Thread(target=_feishu_worker, daemon=True)
    _feishu_thread.start()
    logger.info("飞书报价监听已自动启动")


def _feishu_worker():
    global _feishu_running
    s = _load_settings()
    p = __import__('yaml').safe_load(open(ROOT / "config" / "pricing.yml", encoding="utf-8"))
    app_cfg = s.get("feishu", {}).get("app", {})
    wh = s.get("feishu", {}).get("webhook_url", "")
    from src.feishu_poller import FeishuQuoteHandler
    handler = FeishuQuoteHandler(
        app_cfg.get("app_id"), app_cfg.get("app_secret"),
        app_cfg.get("group_chat_id"), wh,
        s.get("llm", {}), p, s.get("quoting", {}))
    logger.info("飞书报价监听已启动（后台线程）")
    lt = str(int(time.time()))
    while _feishu_running:
        try:
            lt = handler.poll_once(lt)
            time.sleep(10)
        except Exception as e:
            logger.error(f"飞书轮询异常: {e}")
            time.sleep(20)


def _daily_scheduler():
    _last_run = ""
    logger.info("定时扫描线程已启动")
    while True:
        try:
            s = _load_settings()
            ts = s.get("schedule", {}).get("daily_time", "20:00")
            hour, minute = map(int, ts.split(":"))

            from datetime import datetime, timedelta
            now = datetime.now()
            today = now.strftime("%Y-%m-%d")
            cur_minutes = now.hour * 60 + now.minute
            target_minutes = hour * 60 + minute

            # 到点了且今天还没扫过 → 立即执行
            if cur_minutes >= target_minutes and _last_run != today:
                _last_run = today
                logger.info(f"定时扫描触发 ({ts})")
                from main import cmd_daily
                class A: date=None; source=None; force=False; dry_run=False
                try:
                    cmd_daily(A())
                    logger.info(f"定时扫描完成 ({today})")
                except Exception as e:
                    logger.error(f"定时扫描失败: {e}")

            # 精确计算到下一个执行时间的秒数，到点精准触发
            target = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
            if now >= target:
                target += timedelta(days=1)
            sleep_seconds = (target - now).total_seconds()
            if sleep_seconds > 1:
                time.sleep(sleep_seconds)
        except Exception as e:
            logger.error(f"定时扫描线程异常: {e}")
            time.sleep(60)


auto_start_feishu()
threading.Thread(target=_daily_scheduler, daemon=True).start()

# 自动启动 AGENT（后台线程）
def auto_start_agent():
    global _agent
    if _agent and _agent.is_running:
        return
    try:
        from src.agent import BillingAgent
        _agent = BillingAgent()
        _agent.start_async()
        logger.info("AGENT 已自动启动（后台线程）")
    except Exception as e:
        logger.warning(f"AGENT 自动启动失败: {e}")

threading.Thread(target=auto_start_agent, daemon=True).start()
