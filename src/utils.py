"""
工具函数 - main.py 中提取的通用功能
"""

import logging
import os
import time
from datetime import datetime
from pathlib import Path

logger = logging.getLogger(__name__)

# ===== 并发锁 =====

_RUN_LOCK_DIR = None


def _get_lock_dir():
    global _RUN_LOCK_DIR
    if _RUN_LOCK_DIR is None:
        _RUN_LOCK_DIR = Path(__file__).parent.parent / "data" / ".locks"
    return _RUN_LOCK_DIR


def acquire_run_lock(date_str: str, force: bool = False) -> str | None:
    """获取运行锁，防止并发执行。返回锁持有者ID，None表示已被锁"""
    lock_dir = _get_lock_dir()
    lock_dir.mkdir(parents=True, exist_ok=True)
    lock_file = lock_dir / f"daily_{date_str}.lock"
    my_id = f"{os.getpid()}_{datetime.now().timestamp():.0f}"

    try:
        if lock_file.exists():
            holder = lock_file.read_text(encoding="utf-8")
            age = datetime.now().timestamp() - lock_file.stat().st_mtime
            if age < 120:
                if force:
                    logger.warning(f"并发锁仍有效（{age:.0f}s），但 --force 强制覆盖")
                else:
                    logger.warning(f"并发锁冲突: {date_str} 被 {holder} 持有（{age:.0f}s 前创建）")
                    return None
            else:
                logger.warning(f"检测到过期锁 ({age:.0f}s)，强制释放")
        lock_file.write_text(my_id, encoding="utf-8")
        return my_id
    except Exception as e:
        logger.error(f"获取锁失败: {e}")
        return None


def release_run_lock(date_str: str, expected_id: str | None):
    """释放运行锁"""
    if expected_id is None:
        return
    lock_file = _get_lock_dir() / f"daily_{date_str}.lock"
    try:
        if lock_file.exists() and lock_file.read_text(encoding="utf-8") == expected_id:
            lock_file.unlink(missing_ok=True)
    except Exception as e:
        logger.error(f"释放锁失败: {e}")


# ===== 重试工具 =====


def retry(max_retries: int = 3, delay: float = 2, backoff: float = 2):
    """重试装饰器，指数退避"""
    def decorator(func):
        def wrapper(*args, **kwargs):
            last_err = None
            for attempt in range(1, max_retries + 1):
                try:
                    return func(*args, **kwargs)
                except Exception as e:
                    last_err = e
                    if attempt < max_retries:
                        wait = delay * (backoff ** (attempt - 1))
                        logger.warning(f"{func.__name__} 失败 (尝试{attempt}/{max_retries}): {e}，{wait:.0f}s后重试")
                        time.sleep(wait)
            raise last_err
        return wrapper
    return decorator


# ===== 预览输出 =====


def print_dry_run(records: list[dict], fails_raw: list[str]):
    """打印预览结果"""
    print(f"\n{'='*60}")
    print(f"  📋 预览模式（未入库）")
    print(f"{'='*60}")
    total = 0
    for i, r in enumerate(records, 1):
        amt = r.get("amount", 0)
        sf = r.get("source_file", "?")
        llm_tag = " 🤖" if r.get("llm_matched") else ""
        total += amt
        print(f"  #{i:3d} {sf:35s}  ¥{amt:>8.2f}{llm_tag}")
    print(f"{'='*60}")
    print(f"  合计: {len(records)}条  ¥{total:.2f}")
    if fails_raw:
        print(f"  ⚠️ 解析失败 {len(fails_raw)}个:")
        for f in fails_raw[:5]:
            print(f"     - {f}")
    print(f"{'='*60}\n")


# ===== 配置校验 =====


def validate_pricing(pricing: dict) -> list[str]:
    """校验定价配置，返回错误列表（空表示通过）"""
    errors = []
    default = pricing.get("default", {})
    if not isinstance(default, dict):
        errors.append("pricing.default 必须是对象")
    else:
        if "unit_price" not in default:
            errors.append("pricing.default 缺少 unit_price")
        if "type" not in default:
            errors.append("pricing.default 缺少 type")

    rules = pricing.get("rules", {})
    if not isinstance(rules, dict):
        errors.append("pricing.rules 必须是对象")
    else:
        for name, rule in rules.items():
            if not isinstance(rule, dict):
                errors.append(f"规则「{name}」不是对象")
                continue
            if "type" not in rule:
                errors.append(f"规则「{name}」缺少 type")
            if "unit_price" not in rule:
                errors.append(f"规则「{name}」缺少 unit_price")
            rtype = rule.get("type")
            if rtype not in ("area", "per_piece", "length"):
                errors.append(f"规则「{name}」type 无效: {rtype}（应为 area/per_piece/length）")
            up = rule.get("unit_price")
            if up is not None and (not isinstance(up, (int, float)) or up < 0):
                errors.append(f"规则「{name}」unit_price 无效: {up}")
    return errors


def validate_settings(settings: dict) -> list[str]:
    """校验系统配置，返回错误列表（空表示通过）"""
    errors = []
    paths = settings.get("paths", {})
    if not paths.get("bills_dir"):
        errors.append("settings.paths.bills_dir 未配置")
    if not paths.get("output_dir"):
        errors.append("settings.paths.output_dir 未配置")

    feishu = settings.get("feishu", {})
    webhook = feishu.get("webhook_url", "")
    if webhook and not webhook.startswith("https://"):
        errors.append("feishu.webhook_url 应为 https 地址")

    llm = settings.get("llm", {})
    if llm.get("api_key") and not llm.get("provider"):
        errors.append("llm.provider 未配置（已配置 api_key）")

    quoting = settings.get("quoting", {})
    valid_days = quoting.get("valid_days", 7)
    if not isinstance(valid_days, int) or valid_days < 1 or valid_days > 365:
        errors.append(f"quoting.valid_days 无效: {valid_days}（应为 1-365）")

    schedule = settings.get("schedule", {})
    daily_time = schedule.get("daily_time", "20:00")
    import re
    if not re.match(r"^\d{2}:\d{2}$", str(daily_time)):
        errors.append(f"schedule.daily_time 格式无效: {daily_time}（应为 HH:MM）")
    else:
        parts = str(daily_time).split(":")
        h, m = int(parts[0]), int(parts[1])
        if not (0 <= h <= 23 and 0 <= m <= 59):
            errors.append(f"schedule.daily_time 时间无效: {daily_time}（应为 00:00-23:59）")
    return errors


# ===== 缩略图 =====


def safe_thumbnail(img_path: str, target_width: int = 120):
    """安全生成缩略图，处理超大图片避免 OOM

    对超大图片使用两步缩放：
    1. 先缩放到中等尺寸（宽边 2000px）
    2. 再缩放到目标宽度

    Args:
        img_path: 源图片路径
        target_width: 目标缩略图宽度（默认 120px）

    Returns:
        PIL Image 对象（RGB 模式），未保存

    Raises:
        FileNotFoundError: 图片不存在
        Exception: 图片解码失败
    """
    from PIL import Image as PilImage

    img = PilImage.open(img_path)

    # 第一步：超大图片先缩放到中等尺寸
    if img.width > 2000 or img.height > 2000:
        ratio = 2000.0 / max(img.width, img.height)
        intermediate = (int(img.width * ratio), int(img.height * ratio))
        # 对 JPEG 使用 draft 模式加速解码
        if hasattr(img, 'draft') and img.format == 'JPEG':
            try:
                img.draft('RGB', intermediate)
            except Exception:
                pass
        # 确保 RGB 后做中间缩放
        if img.mode != 'RGB':
            img = img.convert('RGB')
        img = img.resize(intermediate, PilImage.LANCZOS)
    else:
        # 小图直接处理
        if img.mode != 'RGB':
            img = img.convert('RGB')

    # 第二步：缩放到目标宽度
    if img.width != target_width:
        w_percent = target_width / img.width
        h_size = int(img.height * w_percent)
        img = img.resize((target_width, h_size), PilImage.LANCZOS)

    return img
