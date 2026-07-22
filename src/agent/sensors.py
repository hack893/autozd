"""
AGENT 感知器
FileSensor: 文件监控（定时轮询）
SchedulerSensor: 定时任务（日结/月结/早报）
事件队列: push_event → drain_events → orchestrator
"""

import logging, threading, time
from datetime import datetime, timedelta
from pathlib import Path

from src.config.loader import get_settings

logger = logging.getLogger("agent.sensors")

_events_lock = threading.Lock()
_events = []


def push_event(event: dict):
    with _events_lock:
        _events.append(event)


def drain_events() -> list[dict]:
    with _events_lock:
        r = list(_events)
        _events.clear()
    return r


# ===== FileSensor =====

class FileSensor:
    """文件监控（定时轮询）"""

    def __init__(self, bills_dir: str, callback, interval: int = 10):
        self._bills_dir = bills_dir
        self._callback = callback
        self._cancel = False
        self._processed = set()
        self._interval = interval
        self._thread = threading.Thread(target=self._poll_loop, daemon=True)
        self._thread.start()

    def cancel(self):
        self._cancel = True

    def _poll_loop(self):
        while not self._cancel:
            try:
                self._poll_once()
            except Exception as e:
                logger.debug(f"轮询异常: {e}")
            time.sleep(self._interval)

    def _poll_once(self):
        src = Path(self._bills_dir)
        if not src.exists():
            return
        today = datetime.now().strftime("%Y-%m-%d")
        yesterday = (datetime.now() - timedelta(days=1)).strftime("%Y-%m-%d")
        for d in [today, yesterday]:
            date_dir = src / d
            if not date_dir.exists():
                continue
            for cust_dir in date_dir.iterdir():
                if not cust_dir.is_dir():
                    continue
                for f in cust_dir.glob("*.jpg"):
                    if "_done" in f.name:
                        continue
                    key = str(f)
                    if key in self._processed:
                        continue
                    self._processed.add(key)
                    push_event({
                        "type": "file_new",
                        "path": key,
                        "file_name": f.name,
                        "customer": cust_dir.name,
                        "bill_date": d,
                    })


# ===== SchedulerSensor =====

class SchedulerSensor:
    """定时任务调度：日结/月结/早报"""

    def __init__(self, callback):
        self._callback = callback
        self._cancel = False
        self._last_daily = ""
        self._last_monthly = ""
        self._last_report = ""
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def cancel(self):
        self._cancel = True

    def _run(self):
        while not self._cancel:
            try:
                self._check()
            except Exception as e:
                logger.debug(f"调度异常: {e}")
            time.sleep(30)

    def _check(self):
        now = datetime.now()
        today = now.strftime("%Y-%m-%d")
        cfg = get_settings()
        agent_cfg = cfg.get("agent", {})

        # 每日日结
        daily_time = cfg.get("schedule", {}).get("daily_time", "20:00")
        h, m = map(int, daily_time.split(":"))
        if now.hour == h and now.minute == m and self._last_daily != today:
            self._last_daily = today
            push_event({"type": "schedule_daily"})

        # 月度对账单（25号后每天检查一次）
        month = now.strftime("%Y-%m")
        if now.day >= 25 and self._last_monthly != month:
            self._last_monthly = month
            push_event({"type": "schedule_monthly", "month": month})

        # 每日早报
        report_time = agent_cfg.get("morning_report", "")
        if report_time and ":" in report_time:
            rh, rm = map(int, report_time.split(":"))
            if now.hour == rh and now.minute == rm and self._last_report != today:
                self._last_report = today
                push_event({"type": "morning_report"})
