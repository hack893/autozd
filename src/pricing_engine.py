"""
材料费+加工费分离计价引擎 - 排版算法
====================================
算法与 kkup.cn 报价网站一致：

1. 排版计算：算每张标准板能切几个产品 → 算出实际用板量
2. 面积计算：使用面积 = 产品面积×数量，消耗面积 = 实际板数×板面积
3. 材料费：使用面积均价 + 余料处理费
4. 加工费：使用面积 × 工艺单价（按面积/按个/按米）
5. 边界保护：小于起步面积阈值走起步价，否则 max(材料+加工, 起步价)
"""

import logging
from pathlib import Path

import yaml

logger = logging.getLogger(__name__)

ROOT = Path(__file__).parent.parent
CFG = ROOT / "config"


# ===== 配置加载 =====

def load_materials():
    """加载材料价格表"""
    path = CFG / "materials.yml"
    if not path.exists():
        logger.warning("材料价格表不存在，使用空配置")
        return {"standard_sheet": {"width": 1.2, "height": 2.4}, "materials": {}, "material_match_rules": []}
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


def load_processes():
    """加载加工费率表"""
    path = CFG / "processes.yml"
    if not path.exists():
        logger.warning("加工费率表不存在，使用空配置")
        return {"processes": {}, "process_match_rules": []}
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


def save_materials(data: dict):
    """保存材料价格表"""
    path = CFG / "materials.yml"
    with open(path, "w", encoding="utf-8") as f:
        yaml.dump(data, f, allow_unicode=True, default_flow_style=False)


def save_processes(data: dict):
    """保存加工费率表"""
    path = CFG / "processes.yml"
    with open(path, "w", encoding="utf-8") as f:
        yaml.dump(data, f, allow_unicode=True, default_flow_style=False)


# ===== 匹配逻辑 =====

def _best_match(text: str, rules: list[dict], key_field: str) -> str | None:
    """关键词最长匹配：从 text 中找最匹配的规则"""
    text_lower = text.lower()
    best_value = None
    best_len = 0
    for rule in rules:
        for kw in rule.get("keywords", []):
            if kw.lower() in text_lower and len(kw) > best_len:
                best_value = rule[key_field]
                best_len = len(kw)
    return best_value


def match_material(material_process_str: str, material_cfg: dict) -> str | None:
    """从材料工艺字符串中匹配材料"""
    rules = material_cfg.get("material_match_rules", [])
    return _best_match(material_process_str, rules, "material")


def match_process(material_process_str: str, process_cfg: dict) -> str | None:
    """从材料工艺字符串中匹配工艺"""
    rules = process_cfg.get("process_match_rules", [])
    return _best_match(material_process_str, rules, "process")


# ===== 计价计算 =====

def get_standard_sheet_area(material_cfg: dict) -> float:
    """获取标准板材面积（平方米）"""
    ss = material_cfg.get("standard_sheet", {})
    w = ss.get("width", 1.2)
    h = ss.get("height", 2.4)
    return w * h


def calc_material_fee(area_sqm: float, material_name: str, material_cfg: dict) -> float:
    """计算材料费"""
    materials = material_cfg.get("materials", {})
    mat = materials.get(material_name)
    if not mat:
        return 0.0

    cost = mat.get("cost", 0)
    if cost <= 0:
        return 0.0

    waste = mat.get("waste", 1.0)
    sheet_area = get_standard_sheet_area(material_cfg)
    if sheet_area <= 0:
        return 0.0

    return round((area_sqm / sheet_area) * cost * waste, 2)


def calc_process_fee(area_sqm: float, length_cm: float, quantity: int,
                     process_name: str, process_cfg: dict) -> tuple[float, float]:
    """计算加工费和起步价

    Returns:
        (加工费, 起步价)
    """
    processes = process_cfg.get("processes", {})
    proc = processes.get(process_name)
    if not proc:
        return 0.0, 0.0

    unit_price = proc.get("unit_price", 0)
    min_charge = proc.get("min_charge", 0)
    unit = proc.get("unit", "sqm")

    if unit == "piece":
        fee = round(unit_price * quantity, 2)
    elif unit == "meter":
        meters = length_cm / 100.0
        fee = round(unit_price * meters * quantity, 2)
    else:
        fee = round(unit_price * area_sqm * quantity, 2)

    return fee, min_charge


def calculate(parsed: dict, material_cfg: dict = None, process_cfg: dict = None,
              llm_config: dict = None) -> dict:
    """计算单条账单金额（排版算法 + LLM 后备识别）

    算法同 kkup.cn 报价系统：
    1. 真实排版计算每张板能切几个 → 算出实际用板量
    2. 材料费 = 使用面积均价 + 余料处理费
    3. 工艺费 = 使用面积 × 工艺单价
    4. 边界保护：小于起步面积阈值走起步价
    5. 关键词匹配失败时尝试 LLM 识别（需传入 llm_config）

    Args:
        parsed: 解析后的数据
        material_cfg: 材料配置（自动加载）
        process_cfg: 工艺配置（自动加载）
        llm_config: LLM配置，启用后备识别

    Returns:
        添加了价格和排版信息的 dict，含 llm_matched 标志
    """
    if material_cfg is None:
        material_cfg = load_materials()
    if process_cfg is None:
        process_cfg = load_processes()

    mp = parsed.get("material_process", "")
    w = parsed.get("width_cm") or 0
    h = parsed.get("height_cm") or 0
    qty = parsed.get("quantity", 1) or 1

    material_name = match_material(mp, material_cfg)
    process_name = match_process(mp, process_cfg)

    # === LLM 后备识别 ===
    llm_matched = False
    need_llm = (not material_name or not process_name) and mp.strip()
    if need_llm and llm_config and llm_config.get("api_key"):
        try:
            from src.llm_parser import resolve_with_llm
            resolved = resolve_with_llm(mp, material_cfg, process_cfg, llm_config)
            if resolved:
                if not material_name and resolved.get("material"):
                    material_name = resolved["material"]
                    llm_matched = True
                if not process_name and resolved.get("process"):
                    process_name = resolved["process"]
                    llm_matched = True
        except Exception as e:
            logger.warning(f"LLM后备识别异常: {e}")

    # === 无尺寸产品（如 冲压-10，按个计价） ===
    if w <= 0 or h <= 0:
        result = _calc_no_dimension(parsed, material_name, process_name, material_cfg, process_cfg)
        result["llm_matched"] = llm_matched
        return result

    # === 获取配置（材料级覆盖全局默认） ===
    defaults = material_cfg.get("defaults", {})
    mat = material_cfg.get("materials", {}).get(material_name, {})

    board_w_cm = mat.get("board_width_cm") or defaults.get("board_width_cm", 120)
    board_h_cm = mat.get("board_height_cm") or defaults.get("board_height_cm", 240)
    min_price = mat.get("min_price") or defaults.get("min_price", 50)
    min_area = mat.get("min_area_threshold") or defaults.get("min_area_threshold", 0.5)
    waste_price = mat.get("waste_process_price") or defaults.get("waste_process_price", 5)
    cost = mat.get("cost", 0)

    # === 1. 排版计算 ===
    long_side = max(w, h)
    short_side = min(w, h)

    # 横排：长边沿着板宽，短边沿着板高
    h_long = int(board_w_cm // long_side)
    h_short = int(board_h_cm // short_side)
    h_count = h_long * h_short

    # 竖排：长边沿着板高，短边沿着板宽
    v_long = int(board_h_cm // long_side)
    v_short = int(board_w_cm // short_side)
    v_count = v_long * v_short

    pieces_per_board = max(h_count, v_count)

    if pieces_per_board <= 0:
        # 产品太大放不进板，一张板做一个
        pieces_per_board = 1
        actual_boards = qty
    else:
        actual_boards = (qty + pieces_per_board - 1) // pieces_per_board  # ceil

    # === 2. 面积计算 ===
    area_sqm = (w * h) / 10000.0           # 单个产品面积（㎡）
    total_area = area_sqm * qty            # 使用总面积（㎡）
    board_area_sqm = (board_w_cm * board_h_cm) / 10000.0
    actual_consume_area = actual_boards * board_area_sqm   # 实际消耗面积（㎡）
    waste_area = max(0, actual_consume_area - total_area)  # 余料面积（㎡）

    # === 3. 材料费 ===
    if cost > 0 and board_area_sqm > 0:
        normal_unit_price = cost / board_area_sqm   # 折合每㎡单价
        use_fee = round(total_area * normal_unit_price, 2)
        waste_fee = round(waste_area * waste_price, 2)
        material_fee = round(use_fee + waste_fee, 2)
    else:
        normal_unit_price = 0
        use_fee = 0
        waste_fee = 0
        material_fee = 0

    # === 4. 加工费 ===
    process_fee = 0.0
    min_charge = 0.0
    unit_price = 0
    unit = "sqm"
    if process_name:
        proc = process_cfg.get("processes", {}).get(process_name, {})
        unit_price = proc.get("unit_price", 0)
        min_charge = proc.get("min_charge", 0)
        unit = proc.get("unit", "sqm")

        if unit == "piece":
            process_fee = round(unit_price * qty, 2)
        elif unit == "meter":
            length_m = (w + h) * 2 / 100.0
            process_fee = round(unit_price * length_m * qty, 2)
        else:
            process_fee = round(unit_price * total_area, 2)

    # === 5. 总价（边界保护） ===
    raw_total = round(material_fee + process_fee, 2)

    if total_area < min_area:
        final_price = min_price
        boundary_note = "小单按起步价收取"
    else:
        final_price = max(raw_total, min_price)
        boundary_note = ""

    result = dict(parsed)
    result.update({
        "unit_price": unit_price if unit == "sqm" else unit_price,
        "area_cm2": round(w * h, 2),
        "amount": round(final_price, 2),
        "material_name": material_name or "无材料",
        "material_fee": material_fee,
        "process_name": process_name or "无工艺",
        "process_fee": process_fee,
        "llm_matched": llm_matched,
        "min_charge": min_charge,
        "pricing_type": "layout",
        # 排版明细
        "pieces_per_board": pieces_per_board,
        "actual_boards": actual_boards,
        "customer_use_area": round(total_area, 4),
        "actual_consume_area": round(actual_consume_area, 4),
        "waste_area": round(waste_area, 4),
        "normal_unit_price": round(normal_unit_price, 2),
        "use_fee": use_fee,
        "waste_fee": waste_fee,
        "raw_total": raw_total,
        "boundary_note": boundary_note,
    })
    logger.debug(f"排版计价 [{mp}] → ¥{final_price} ({pieces_per_board}个/板, {actual_boards}板)")
    return result


def _calc_no_dimension(parsed: dict, material_name: str | None, process_name: str | None,
                        material_cfg: dict, process_cfg: dict) -> dict:
    """无尺寸产品的简单计价（冲压-10 等按个计价的产品）"""
    qty = parsed.get("quantity", 1) or 1
    cost = 0
    if material_name:
        mat = material_cfg.get("materials", {}).get(material_name, {})
        cost = mat.get("cost", 0)
    material_fee = round(cost * qty, 2) if cost > 0 else 0.0

    process_fee = 0.0
    min_charge = 0.0
    if process_name:
        proc = process_cfg.get("processes", {}).get(process_name, {})
        unit_price = proc.get("unit_price", 0)
        min_charge = proc.get("min_charge", 0)
        unit = proc.get("unit", "sqm")
        if unit == "piece":
            process_fee = round(unit_price * qty, 2)
        elif unit == "meter":
            process_fee = round(unit_price * qty, 2)
        else:
            process_fee = round(unit_price * qty, 2)

    total = round(max(material_fee + process_fee, min_charge), 2)

    result = dict(parsed)
    result.update({
        "unit_price": unit_price if process_name else 0,
        "area_cm2": 0,
        "amount": total,
        "material_name": material_name or "无材料",
        "material_fee": material_fee,
        "process_name": process_name or "无工艺",
        "process_fee": process_fee,
        "min_charge": min_charge,
        "pricing_type": "layout",
        "pieces_per_board": 0,
        "actual_boards": 0,
        "customer_use_area": 0,
        "actual_consume_area": 0,
        "waste_area": 0,
    })
    return result


# ===== 预览/工具函数 =====

def preview_all_products() -> list[dict]:
    """预览所有材料+工艺组合的价格（按排版算法，60×90cm 标准样件）"""
    material_cfg = load_materials()
    process_cfg = load_processes()
    defaults = material_cfg.get("defaults", {})
    board_w = defaults.get("board_width_cm", 120)
    board_h = defaults.get("board_height_cm", 240)
    board_area = round((board_w * board_h) / 10000.0, 4)

    combos = [
        ("0.3PVC板", "雕刻"), ("0.5PVC板", "雕刻"),
        ("0.7PVC板", "雕刻"), ("0.9PVC板", "雕刻"),
        ("1.2PVC板", "雕刻"), ("1.5PVC板", "雕刻"),
        ("1.8PVC板", "雕刻"),
        ("0.5PVC板", "UV打印+雕刻"), ("0.7PVC板", "UV打印+雕刻"),
        ("0.9PVC板", "UV打印+雕刻"), ("1.2PVC板", "UV打印+雕刻"),
        ("1.5PVC板", "UV打印+雕刻"),
        ("0.9彩色PVC", "雕刻"),
        ("0.9彩色PVC", "UV打印"),
        ("0.9彩色PVC", "UV打印+膜"),
        ("0.9全彩亚克力", "全彩雕刻"), ("1.2全彩亚克力", "全彩雕刻"),
        ("0.2透明亚克力", "透明亚克力雕刻"),
        ("0.3透明亚克力", "透明亚克力雕刻"),
        ("0.5透明亚克力", "透明亚克力雕刻"),
        ("1.2透明亚克力", "透明亚克力雕刻"),
        ("发光字板", "发光字板雕刻"),
        ("发光字板", "发光字板打印"),
        ("发光字板", "发光字无边板"),
    ]

    results = []
    processes = process_cfg.get("processes", {})
    materials = material_cfg.get("materials", {})
    sample_parsed = {
        "material_process": "",
        "width_cm": 60, "height_cm": 90,
        "thickness_mm": None, "quantity": 1,
        "source_file": "preview",
    }

    for mat_name, proc_name in combos:
        sample_parsed["material_process"] = proc_name
        proc = processes.get(proc_name, {})
        mat = materials.get(mat_name, {})
        try:
            calc = calculate(sample_parsed, material_cfg, process_cfg)
        except Exception:
            continue

        pieces = calc.get("pieces_per_board", 0)
        sample_area = 0.54  # 60×90cm

        proc_unit_price = proc.get("unit_price", 0)
        mat_fee_per_sqm = round(calc.get("normal_unit_price", 0), 2)
        proc_fee_per_sqm = round(proc_unit_price, 2)
        total_per_sqm = round(mat_fee_per_sqm + proc_fee_per_sqm, 2)
        total_per_sample = calc.get("amount", 0)
        # 整张板的总价 ≈ 样本价 × (板面积 / 样本面积)
        per_sheet_ratio = max(board_area / sample_area, 1)
        total_per_sheet = round(total_per_sample * per_sheet_ratio, 2)

        results.append({
            "material": mat_name,
            "process": proc_name,
            "mat_cost": mat.get("cost", 0),
            "mat_fee_per_sqm": mat_fee_per_sqm,
            "proc_fee_per_sqm": proc_fee_per_sqm,
            "total_per_sqm": total_per_sqm,
            "total_per_sheet": total_per_sheet,
            "min_charge": calc.get("min_charge", 0),
            "pieces_per_board": pieces,
            "layout_note": f"{pieces}个/板" if pieces > 0 else "",
        })

    return results


def export_to_materials_from_excel(excel_path: str) -> dict:
    """从Excel产品列表导入材料价格"""
    try:
        import xlrd
    except ImportError:
        return {"success": False, "error": "请安装 xlrd: pip install xlrd"}

    try:
        wb = xlrd.open_workbook(excel_path)
        sh = wb.sheet_by_index(0)
    except Exception as e:
        return {"success": False, "error": f"读取Excel失败: {e}"}

    material_cfg = load_materials()
    process_cfg = load_processes()
    materials = material_cfg.get("materials", {})
    processes = process_cfg.get("processes", {})

    imported_mat = set()
    imported_proc = set()

    for r in range(1, sh.nrows):
        row = [str(sh.cell(r, c).value).strip() for c in range(sh.ncols)]
        if len(row) < 8:
            continue
        if row[7] == "否":
            continue

        name = row[1]
        price_str = row[2]
        ptype = row[5]

        try:
            price = float(price_str) if price_str else 0
        except ValueError:
            price = 0

        mat_name = _extract_material_from_product(name)
        proc_name = _extract_process_from_product(name, ptype)

        if mat_name and mat_name not in materials:
            materials[mat_name] = {"cost": 0, "waste": 1.05, "note": f"来自: {name}"}
            imported_mat.add(mat_name)
        if proc_name and proc_name not in processes:
            processes[proc_name] = {
                "unit_price": price, "min_charge": 5,
                "unit": "sqm", "note": f"来自: {name}",
            }
            imported_proc.add(proc_name)

    material_cfg["materials"] = materials
    process_cfg["processes"] = processes
    save_materials(material_cfg)
    save_processes(process_cfg)

    return {
        "success": True, "imported_materials": len(imported_mat),
        "imported_processes": len(imported_proc), "total_rows": sh.nrows - 1,
    }


def _extract_material_from_product(name: str) -> str | None:
    patterns = ["0.5PVC", "0.7PVC", "0.9PVC", "1.2PVC", "1.5PVC", "1.8PVC",
                "透明亚克力", "亚克力彩色", "全彩", "双色板", "金色",
                "有机板", "水晶板", "不锈钢", "水晶膜", "KT", "双面胶",
                "海绵双面胶", "晶彩格", "亚克力"]
    for p in patterns:
        if p in name:
            return p + ("板" if p.endswith("PVC") else "")
    return None


def _extract_process_from_product(name: str, ptype: str) -> str | None:
    type_map = {"雕刻": "雕刻", "平板UV": "UV打印", "腐蚀牌": "腐蚀牌",
                "冷裱": "冷裱", "喷绘打印": "喷绘", "配件": "配件",
                "条幅旗帜": "条幅", "户外写真": "写真", "喷绘": "喷绘"}
    if ptype in type_map:
        return type_map[ptype]
    patterns = ["UV打印+雕刻", "UV打印", "打印+雕刻", "雕刻", "冷裱", "喷绘", "写真", "腐蚀"]
    for p in patterns:
        if p in name:
            return p
    return ptype if ptype else None
