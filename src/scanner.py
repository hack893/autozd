"""
文件夹扫描模块 - 只读扫描源目录
============================================================
【安全声明】本模块对源目录仅有 READ 操作:
  - Path.exists()        检查目录是否存在
  - Path.iterdir()       列出文件和子目录
  - Path.is_dir()        判断是否文件夹
  - Path.is_file()       判断是否文件
  - Path.suffix          读取扩展名
  - Path.name            读取文件名

不会对源目录进行任何 写入/删除/改名/复制 操作
支持: 本地路径、UNC路径(双反斜杠开头)、映射驱动器(Z:)
============================================================
"""

import logging
import re
from pathlib import Path

logger = logging.getLogger(__name__)

VALID_EXTENSIONS = {".jpg", ".jpeg"}


def resolve_date_path(base: Path, date_str: str) -> Path:
    """根据 YYYY-MM-DD 找到实际存在的日期目录（支持多种格式 fallback）

    Args:
        base: 源目录根路径
        date_str: 日期 YYYY-MM-DD

    Returns:
        实际存在的日期目录 Path（如果都不存在则返回 YYYY-MM-DD 格式的路径）
    """
    date_path = base / date_str
    if date_path.exists() or len(date_str) != 10:
        return date_path

    y, m, d = date_str[:4], date_str[5:7], date_str[8:10]
    m_lstrip = m.lstrip("0") or "0"
    d_lstrip = d.lstrip("0") or "0"
    candidates = [
        f"{m}-{d}",                         # 06-30
        f"{m_lstrip}-{d}",                  # 6-30
        f"{m}-{d_lstrip}",                  # 06-3
        f"{m_lstrip}-{d_lstrip}",           # 6-30
        f"{m}.{d}",                         # 06.30
        f"{m_lstrip}.{d}",                  # 6.30
        f"{m}.{d_lstrip}",                  # 06.3
        f"{m_lstrip}.{d_lstrip}",           # 6.3
        f"{y}{m}{d}",                       # 20260630
        f"{y}.{m}.{d}",                     # 2026.06.30
        f"{y}_{m}_{d}",                     # 2026_06_30
        f"{y}年{m}月{d}日",                 # 2026年06月30日
        f"{m}月{d}日",                      # 06月30日
        f"{m}月{d}",                        # 06月30
        f"{m}{d}",                          # 0630
        f"{m_lstrip}{d_lstrip}",            # 630
    ]
    for alt in candidates:
        if alt == date_str:
            continue
        alt_path = base / alt
        if alt_path.exists():
            logger.info(f"使用替代日期格式目录: {alt_path}")
            return alt_path
    return date_path


def scan_date_folder(bills_dir: str, date_str: str) -> list[dict]:
    """
    扫描指定日期的文件夹（只读操作）

    Args:
        bills_dir: 源目录（本地路径 / UNC路径 / 映射驱动器）
        date_str: 日期 YYYY-MM-DD

    Returns:
        [{customer, file_path, filename}, ...]
    """
    # 统一处理路径格式（支持 UNC: \\server\share 和 / 混合）
    source_path = bills_dir.replace("/", "\\") if "\\\\" in bills_dir else bills_dir
    base = Path(source_path)

    date_path = resolve_date_path(base, date_str)

    try:
        if not date_path.exists():
            logger.warning(f"目录不存在或无法访问: {date_path}")
            return []
    except PermissionError:
        logger.error(f"无权限访问: {date_path}")
        return []
    except OSError as e:
        logger.error(f"访问网络路径失败: {date_path} - {e}")
        return []

    results = []
    try:
        for cust_dir in sorted(date_path.iterdir()):
            if not cust_dir.is_dir():
                continue
            customer_name = cust_dir.name
            for img_file in sorted(cust_dir.iterdir()):
                if not img_file.is_file():
                    continue
                if img_file.suffix.lower() not in VALID_EXTENSIONS:
                    continue
                # 只处理文件名包含 _done 的做账文件，保留原文件名（去除 _done 标记）
                raw_stem = img_file.stem
                if "_done" not in raw_stem:
                    continue
                # 去除 _done 标记及其前面的分隔符，保留原文件名
                clean_stem = re.sub(r"[_\-\s]*_done$", "", raw_stem)
                original_name = clean_stem + img_file.suffix
                results.append({
                    "customer": customer_name,
                    "file_path": str(img_file),
                    "filename": original_name,
                    "raw_filename": img_file.name,
                })
    except PermissionError:
        logger.error(f"无权限读取子目录: {date_path}")
        return []
    except OSError as e:
        logger.error(f"读取网络路径中断: {date_path} - {e}")
        return []

    logger.info(f"{date_str}: {len(results)} 文件, "
                f"{len(set(r['customer'] for r in results))} 客户 "
                f"[来源: {date_path}]")
    return results


def check_source_available(bills_dir: str) -> tuple[bool, str]:
    """
    检查源目录是否可访问（用于运行前预检）

    Returns:
        (是否可用, 状态描述)
    """
    source_path = bills_dir.replace("/", "\\") if "\\\\" in bills_dir else bills_dir
    base = Path(source_path)

    try:
        if not base.exists():
            return False, f"目录不存在: {base}"
        if not base.is_dir():
            return False, f"路径不是目录: {base}"

        # 尝试列出根目录（验证读取权限）
        try:
            next(base.iterdir(), None)
        except (PermissionError, OSError):
            return False, f"无权限读取: {base}"

        return True, "正常"
    except PermissionError:
        return False, f"无权限访问: {base}"
    except OSError as e:
        return False, f"网络连接失败: {e}"


def get_available_dates(bills_dir: str) -> list[str]:
    """列出源目录下所有日期文件夹"""
    source_path = bills_dir.replace("/", "\\") if "\\\\" in bills_dir else bills_dir
    base = Path(source_path)
    if not base.exists():
        return []
    return sorted(
        d.name for d in base.iterdir()
        if d.is_dir() and _is_date_folder(d.name)
    )


def _is_date_folder(name: str) -> bool:
    parts = name.split("-")
    if len(parts) != 3:
        return False
    if not all(p.isdigit() for p in parts):
        return False
    y, m, d = parts
    return len(y) == 4 and 1 <= int(m) <= 12 and 1 <= int(d) <= 31
