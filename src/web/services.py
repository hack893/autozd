"""
Web 服务层 - 从 web_ui.py 提取的业务逻辑
集中：配置加载、成本计算、缩略图处理、利润分析
"""

import io
import logging
import os
from pathlib import Path

logger = logging.getLogger(__name__)

ROOT = Path(__file__).parent.parent.parent
CFG = ROOT / "config"


def load_settings():
    import yaml
    with open(CFG / "settings.yml", encoding="utf-8") as f:
        return yaml.safe_load(f)


def save_settings(data: dict):
    import yaml
    with open(CFG / "settings.yml", "w", encoding="utf-8") as f:
        yaml.dump(data, f, allow_unicode=True, default_flow_style=False)


def load_pricing():
    import yaml
    with open(CFG / "pricing.yml", encoding="utf-8") as f:
        return yaml.safe_load(f)


def resolve_bills_dir():
    s = load_settings()
    default = s.get("paths", {}).get("bills_dir", "./bills")
    if default.startswith("\\\\") or Path(default).is_absolute():
        return default
    return str((ROOT / default).resolve())


def resolve_output_dir():
    s = load_settings()
    default = s.get("paths", {}).get("output_dir", "./output")
    return str((ROOT / default).resolve())


# ===== 成本计算 =====

def calc_material_cost_for_bills(bills: list) -> float:
    from src.pricing_engine import load_materials, match_material, get_standard_sheet_area
    try:
        mat_cfg = load_materials()
    except Exception:
        return 0.0
    sheet_area = get_standard_sheet_area(mat_cfg)
    if sheet_area <= 0:
        return 0.0
    materials = mat_cfg.get("materials", {})
    total = 0.0
    for b in bills:
        mp = b.get("material_process", "") or ""
        w = b.get("width_cm", 0) or 0
        h = b.get("height_cm", 0) or 0
        qty = b.get("quantity", 1) or 1
        area_sqm = w * h / 10000 * qty
        if area_sqm <= 0 or not mp:
            continue
        mat_name = match_material(mp, mat_cfg)
        if not mat_name or mat_name not in materials:
            continue
        mat = materials[mat_name]
        cost = mat.get("cost", 0)
        if cost <= 0:
            continue
        waste = mat.get("waste", 1.0)
        total += (area_sqm / sheet_area) * cost * waste
    return round(total, 2)


def calc_bill_material_cost(bill: dict) -> float:
    return calc_material_cost_for_bills([bill])


def enrich_bills_with_cost(bills: list) -> list:
    for b in bills:
        mat_cost = calc_bill_material_cost(b)
        b["_mat_cost"] = mat_cost
        b["_profit"] = round((b.get("amount", 0) or 0) - mat_cost, 2)
    return bills


def calc_daily_cost(s: dict, total_area_sqm: float = 0, bills: list = None) -> float:
    c = s.get("costs", {})
    daily = (c.get("annual_rent", 0) / 365
             + c.get("monthly_electricity", 0) / 30
             + c.get("ink_per_sqm", 0) * total_area_sqm
             + c.get("monthly_labor", 0) / 30
             + c.get("monthly_other", 0) / 30)
    if bills:
        daily += calc_material_cost_for_bills(bills)
    return round(daily, 2)


def calc_monthly_cost(s: dict, month_total_area_sqm: float = 0, bills: list = None) -> dict:
    c = s.get("costs", {})
    items = {
        "租金": round(c.get("annual_rent", 0) / 12, 2),
        "电费": round(c.get("monthly_electricity", 0), 2),
        "墨水": round(c.get("ink_per_sqm", 0) * month_total_area_sqm, 2),
        "人工": round(c.get("monthly_labor", 0), 2),
        "其他": round(c.get("monthly_other", 0), 2),
        "板材": 0.0,
    }
    if bills:
        items["板材"] = calc_material_cost_for_bills(bills)
    items["合计"] = round(sum(items.values()), 2)
    return items


# ===== 缩略图 =====

from src.scanner import resolve_date_path


def reconstruct_image_path(bill: dict) -> str | None:
    s = load_settings()
    bills_dir = s.get("paths", {}).get("bills_dir", "")
    if not bills_dir:
        return None
    source_file = bill.get("source_file", "")
    if not source_file:
        return None
    name, ext = os.path.splitext(source_file)
    date_str = bill.get("bill_date", "")
    cname = bill.get("customer_name", "")
    if not date_str or not cname:
        return None
    base = Path(bills_dir)
    date_path = resolve_date_path(base, date_str)
    raw_name_done = f"{name}_done{ext}"
    candidates = [
        date_path / cname / raw_name_done,
        date_path / cname / source_file,
    ]
    for variant in _customer_dir_variants(date_path, cname):
        candidates.append(variant / raw_name_done)
        candidates.append(variant / source_file)
    for p in candidates:
        if p.exists():
            return str(p)
    return None


def _customer_dir_variants(date_path: Path, cname: str) -> list[Path]:
    if not date_path.exists():
        return []
    actual = [d.name for d in date_path.iterdir() if d.is_dir()]
    if not actual:
        return []
    def normalize(s):
        s = s.replace(" ", "").replace("　", "")
        result = []
        for ch in s:
            code = ord(ch)
            if 0xFF01 <= code <= 0xFF5E:
                result.append(chr(code - 0xFEE0))
            else:
                result.append(ch)
        return "".join(result)
    target_norm = normalize(cname)
    matches = []
    for d in actual:
        if d == cname:
            continue
        if normalize(d) == target_norm:
            matches.append(date_path / d)
    return matches


def safe_thumbnail(img_path: str, target_width: int = 120):
    from PIL import Image as PilImage
    img = PilImage.open(img_path)
    if img.width > 2000 or img.height > 2000:
        ratio = 2000.0 / max(img.width, img.height)
        intermediate = (int(img.width * ratio), int(img.height * ratio))
        if hasattr(img, 'draft') and img.format == 'JPEG':
            try:
                img.draft('RGB', intermediate)
            except Exception:
                pass
        if img.mode != 'RGB':
            img = img.convert('RGB')
        img = img.resize(intermediate, PilImage.LANCZOS)
    else:
        if img.mode != 'RGB':
            img = img.convert('RGB')
    if img.width != target_width:
        w_percent = target_width / img.width
        h_size = int(img.height * w_percent)
        img = img.resize((target_width, h_size), PilImage.LANCZOS)
    return img
