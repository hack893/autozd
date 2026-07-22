"""
AGENT 主循环（大脑）
===================
事件驱动的脉冲循环：感知 → 决策 → 执行 → 通知 → 记忆
"""

import logging, time, threading
from datetime import datetime
from typing import Optional

from src.config.loader import get_settings
from src import database as db

logger = logging.getLogger("agent")


class BillingAgent:
    """账单 AGENT 主控"""

    def __init__(self):
        self._running = False
        self._thread: Optional[threading.Thread] = None
        self._sensors = []
        self._feishu_handler = None
        self._stats = {
            "started_at": None,
            "files_scanned": 0,
            "bills_auto_confirmed": 0,
            "bills_pending_review": 0,
            "alerts_sent": 0,
            "reports_sent": 0,
            "feishu_quotes": 0,
        }

    # ===== 生命周期 =====

    def start(self):
        """前台启动"""
        self._running = True
        self._stats["started_at"] = datetime.now().isoformat()
        cfg = get_settings()
        agent_cfg = cfg.get("agent", {})
        logger.info("=" * 50)
        logger.info("  Billing AGENT 启动")
        logger.info(f"  账单目录: {cfg.get('paths', {}).get('bills_dir', '未设置')}")
        logger.info(f"  飞书通知: {'已启用' if cfg.get('feishu', {}).get('webhook_url') else '未配置'}")
        if agent_cfg.get("morning_report"):
            logger.info(f"  早报时间: 每天 {agent_cfg['morning_report']}")
        logger.info("=" * 50)
        self._start_feishu_bot(cfg)
        self._init_sensors(cfg)
        self._run_loop()

    def start_async(self):
        """后台线程启动"""
        self._thread = threading.Thread(target=self.start, daemon=True)
        self._thread.start()

    def stop(self):
        """停止"""
        self._running = False
        for s in self._sensors:
            s.cancel()
        if self._feishu_handler:
            try:
                self._feishu_handler.stop()
            except Exception:
                pass
        logger.info("AGENT 已停止")

    @property
    def is_running(self) -> bool:
        return self._running

    @property
    def stats(self) -> dict:
        return dict(self._stats)

    # ===== 飞书Bot =====

    def _start_feishu_bot(self, cfg: dict):
        """启动飞书群聊机器人（报价/查账/对账/今日）"""
        agent_cfg = cfg.get("agent", {})
        if not agent_cfg.get("feishu_bot", True):
            return
        app = cfg.get("feishu", {}).get("app", {})
        if not all([app.get("app_id"), app.get("app_secret"), app.get("group_chat_id")]):
            logger.info("  飞书Bot: 跳过（App配置不完整）")
            return
        try:
            from src.feishu_poller import FeishuQuoteHandler
            wh = cfg.get("feishu", {}).get("webhook_url", "")
            p = __import__('yaml').safe_load(
                open(__import__('pathlib').Path(__file__).parent.parent.parent / "config" / "pricing.yml", encoding="utf-8"))
            self._feishu_handler = FeishuQuoteHandler(
                app["app_id"], app["app_secret"],
                app.get("group_chat_id"), wh,
                cfg.get("llm", {}), p, cfg.get("quoting", {}))
            threading.Thread(target=self._run_feishu, daemon=True).start()
            logger.info("  飞书Bot: 已启动（报价/查账/对账/今日）")
        except Exception as e:
            logger.warning(f"  飞书Bot启动失败: {e}")

    def _run_feishu(self):
        lt = str(int(time.time()))
        while self._running and self._feishu_handler:
            try:
                lt = self._feishu_handler.poll_once(lt)
                time.sleep(10)
            except Exception as e:
                logger.debug(f"飞书轮询异常: {e}")
                time.sleep(20)

    # ===== 感知器 =====

    def _init_sensors(self, cfg: dict):
        from src.agent.sensors import FileSensor, SchedulerSensor
        agent_cfg = cfg.get("agent", {})
        bills_dir = cfg.get("paths", {}).get("bills_dir", "")
        if bills_dir:
            fs = FileSensor(bills_dir, self._handle_event, interval=agent_cfg.get("poll_interval", 10))
            self._sensors.append(fs)
            logger.info(f"  文件监控: {bills_dir}")
        self._sensors.append(SchedulerSensor(self._handle_event))
        logger.info(f"  定时日结: {cfg.get('schedule', {}).get('daily_time', '20:00')}")
        if agent_cfg.get("morning_report"):
            logger.info(f"  日报推送: 每天 {agent_cfg['morning_report']}")

    # ===== 主循环 =====

    def _run_loop(self):
        while self._running:
            try:
                self._pulse()
            except Exception as e:
                logger.error(f"脉冲异常: {e}", exc_info=True)
            time.sleep(2)

    def _pulse(self):
        from src.agent.sensors import drain_events
        for event in drain_events():
            self._handle_event(event)

    def _handle_event(self, event: dict):
        etype = event.get("type", "")
        handler = {
            "file_new": self._on_new_file,
            "schedule_daily": self._on_daily_schedule,
            "schedule_monthly": self._on_monthly_schedule,
            "morning_report": self._on_morning_report,
        }.get(etype)
        if handler:
            handler(event)

    # ===== 事件处理 =====

    def _on_new_file(self, event: dict):
        logger.info(f"新文件: {event.get('file_name', '?')}")
        from src.agent.decider import process_new_file
        result = process_new_file(event)
        self._stats["files_scanned"] += 1
        if result.get("auto_confirmed"):
            self._stats["bills_auto_confirmed"] += 1
        elif result.get("needs_review"):
            self._stats["bills_pending_review"] += 1
        self._notify(result)

    def _on_daily_schedule(self, event: dict = None):
        logger.info("定时日结执行...")
        # 先执行扫描
        from main import cmd_daily
        class FA:
            date = None; source = None; force = False; dry_run = False
        try:
            cmd_daily(FA())
            logger.info("定时日结完成")
            self._stats["reports_sent"] += 1
            # 扫描完推送异常告警
            self._check_anomalies()
        except Exception as e:
            logger.error(f"定时日结失败: {e}")
            self._push_alert(f"⚠️ 日结异常: {e}")

    def _on_monthly_schedule(self, event: dict):
        month = event.get("month", datetime.now().strftime("%Y-%m"))
        logger.info(f"定时月结: {month}")
        from main import cmd_monthly
        class FA:
            month = month
        try:
            cmd_monthly(FA())
            logger.info(f"{month} 对账单已生成")
        except Exception as e:
            logger.error(f"月结失败: {e}")

    def _on_morning_report(self, event: dict = None):
        """每天早上推送昨日简报"""
        logger.info("推送昨日简报...")
        from src.agent.notifier import send_morning_report
        try:
            send_morning_report()
            self._stats["reports_sent"] += 1
            logger.info("简报已推送")
        except Exception as e:
            logger.error(f"简报推送失败: {e}")

    def _check_anomalies(self):
        """检查异常并推送"""
        try:
            db.init_db()
            critical = db.get_anomalies(level="critical", limit=10)
            warnings = db.get_anomalies(level="high", limit=10)
            for a in critical + warnings:
                self._push_alert(a.get("reason", "?"), level=a.get("level", "warning"))
        except Exception as e:
            logger.debug(f"异常检查异常: {e}")

    def _push_alert(self, message: str, level: str = "warning"):
        """推送告警到飞书"""
        cfg = get_settings()
        wh = cfg.get("feishu", {}).get("webhook_url", "")
        if wh:
            from src.feishu_bot import send_text
            icon = "🚨" if level == "critical" else "⚠️"
            send_text(wh, f"{icon} {message}")
            self._stats["alerts_sent"] += 1

    def _notify(self, result: dict):
        from src.agent.notifier import notify_result
        notify_result(result)
        if result.get("alerts"):
            self._stats["alerts_sent"] += sum(1 for a in result["alerts"] if a.get("level") != "auto_confirm")

    # ===== 状态 =====

    @property
    def status_text(self) -> str:
        s = self._stats
        parts = [
            "📊 AGENT 状态",
            f"  运行中: {'✅' if self._running else '❌'}",
            f"  已扫描: {s['files_scanned']} 文件",
            f"  自动确认: {s['bills_auto_confirmed']} 条",
            f"  待审核: {s['bills_pending_review']} 条",
            f"  告警推送: {s['alerts_sent']} 次",
            f"  报告推送: {s['reports_sent']} 次",
        ]
        if self._feishu_handler:
            parts.append(f"  飞书Bot: ✅ 运行中")
        if s["started_at"]:
            parts.append(f"  启动时间: {s['started_at']}")
        return "\n".join(parts)
