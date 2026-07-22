"""
适配器接口定义（Ports）
=====================
抽象文件系统、调度器、通知等平台相关操作。
业务代码只依赖这些接口，不直接调用平台 API。

跨平台时只需替换 Adapter 实现，业务代码不变。
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Callable, Optional
from datetime import datetime


# ===== 文件系统适配器 =====

@dataclass
class FileEvent:
    """文件系统事件"""
    path: str
    file_name: str
    customer: str
    bill_date: str
    is_new: bool = True


class FileSystemAdapter(ABC):
    """文件系统抽象 - 解决Windows UNC / Linux SMB 差异"""

    @abstractmethod
    def list_files(self, directory: str, date_str: str) -> list[FileEvent]:
        ...

    @abstractmethod
    def watch(self, directory: str, callback: Callable[[FileEvent], None]) -> 'WatcherHandle':
        ...

    @abstractmethod
    def read_image(self, path: str) -> Optional[bytes]:
        ...

    @abstractmethod
    def mark_done(self, path: str) -> bool:
        ...

    @abstractmethod
    def thumbnail(self, path: str, size: tuple = (120, 120)) -> Optional[bytes]:
        ...

    @abstractmethod
    def check_available(self, directory: str) -> tuple[bool, str]:
        ...


class WatcherHandle:
    """文件监控句柄"""
    def __init__(self):
        self._cancel = False
    def cancel(self):
        self._cancel = True
    @property
    def is_cancelled(self) -> bool:
        return self._cancel


# ===== 调度器适配器 =====

class JobHandle:
    def __init__(self):
        self._cancel = False
    def cancel(self):
        self._cancel = True


class SchedulerAdapter(ABC):
    """调度器抽象"""

    @abstractmethod
    def add_daily(self, time_str: str, job: Callable, label: str = "") -> JobHandle:
        ...

    @abstractmethod
    def add_interval(self, seconds: int, job: Callable, label: str = "") -> JobHandle:
        ...

    @abstractmethod
    def run_once_at(self, dt: datetime, job: Callable, label: str = "") -> JobHandle:
        ...


# ===== 通知适配器 =====

class NotifierAdapter(ABC):
    """通知抽象"""

    @abstractmethod
    def send_text(self, title: str, body: str, level: str = "info"):
        ...

    @abstractmethod
    def send_bill_summary(self, date_str: str, stats: dict):
        ...

    @abstractmethod
    def send_alert(self, message: str, level: str = "warning"):
        ...


# ===== 持久化适配器（预留） =====

class RepositoryAdapter(ABC):
    @abstractmethod
    def get_bills(self, date_str: str) -> list[dict]:
        ...

    @abstractmethod
    def save_bills(self, bills: list[dict]) -> int:
        ...

    @abstractmethod
    def confirm_bills(self, bill_ids: list[int]) -> int:
        ...
