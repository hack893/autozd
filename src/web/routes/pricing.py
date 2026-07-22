"""
Pricing routes - 价格管理
"""
import logging
import os
from flask import Blueprint, render_template, request, redirect, url_for, jsonify

from src.pricing_engine import (
    load_materials, save_materials,
    load_processes, save_processes,
    preview_all_products, export_to_materials_from_excel,
    get_standard_sheet_area,
)

logger = logging.getLogger(__name__)
bp = Blueprint('pricing', __name__)


@bp.route("/pricing", methods=["GET", "POST"])
def pricing_page():
    """价格管理页：材料价格 + 加工费率 + 产品预览"""
    tab = request.args.get("tab", "materials")
    message = request.args.get("msg", "")
    error = request.args.get("err", "")

    if request.method == "POST":
        action = request.form.get("action", "")

        try:
            if action == "update_material":
                mc = load_materials()
                name = request.form.get("mat_name", "").strip()
                cost_str = request.form.get("mat_cost", "0")
                waste_str = request.form.get("mat_waste", "1.05")
                note = request.form.get("mat_note", "")
                if name and name in mc.get("materials", {}):
                    mc["materials"][name]["cost"] = float(cost_str) if cost_str else 0
                    mc["materials"][name]["waste"] = float(waste_str) if waste_str else 1.05
                    mc["materials"][name]["note"] = note
                    save_materials(mc)
                    message = f"材料「{name}」已更新"

            elif action == "add_material":
                mc = load_materials()
                name = request.form.get("new_mat_name", "").strip()
                if not name:
                    error = "材料名称不能为空"
                elif name in mc.get("materials", {}):
                    error = f"材料「{name}」已存在"
                else:
                    cost = float(request.form.get("new_mat_cost", "0") or 0)
                    waste = float(request.form.get("new_mat_waste", "1.05") or 1.05)
                    note = request.form.get("new_mat_note", "")
                    mc.setdefault("materials", {})[name] = {"cost": cost, "waste": waste, "note": note}
                    save_materials(mc)
                    message = f"材料「{name}」已添加"

            elif action == "delete_material":
                mc = load_materials()
                name = request.form.get("mat_name", "").strip()
                if name and name in mc.get("materials", {}):
                    del mc["materials"][name]
                    save_materials(mc)
                    message = f"材料「{name}」已删除"

            elif action == "update_process":
                pc = load_processes()
                name = request.form.get("proc_name", "").strip()
                price_str = request.form.get("proc_price", "0")
                min_str = request.form.get("proc_min", "5")
                unit = request.form.get("proc_unit", "sqm")
                note = request.form.get("proc_note", "")
                if name and name in pc.get("processes", {}):
                    pc["processes"][name]["unit_price"] = float(price_str) if price_str else 0
                    pc["processes"][name]["min_charge"] = float(min_str) if min_str else 5
                    pc["processes"][name]["unit"] = unit
                    pc["processes"][name]["note"] = note
                    save_processes(pc)
                    message = f"工艺「{name}」已更新"

            elif action == "add_process":
                pc = load_processes()
                name = request.form.get("new_proc_name", "").strip()
                if not name:
                    error = "工艺名称不能为空"
                elif name in pc.get("processes", {}):
                    error = f"工艺「{name}」已存在"
                else:
                    price = float(request.form.get("new_proc_price", "0") or 0)
                    min_ch = float(request.form.get("new_proc_min", "5") or 5)
                    unit = request.form.get("new_proc_unit", "sqm")
                    note = request.form.get("new_proc_note", "")
                    pc.setdefault("processes", {})[name] = {"unit_price": price, "min_charge": min_ch, "unit": unit, "note": note}
                    save_processes(pc)
                    message = f"工艺「{name}」已添加"

            elif action == "delete_process":
                pc = load_processes()
                name = request.form.get("proc_name", "").strip()
                if name and name in pc.get("processes", {}):
                    del pc["processes"][name]
                    save_processes(pc)
                    message = f"工艺「{name}」已删除"

            elif action == "batch_adjust_materials":
                mc = load_materials()
                pct = float(request.form.get("adjust_pct", "100")) / 100.0
                for mat_name, mat_data in mc.get("materials", {}).items():
                    if mat_data.get("cost", 0) > 0:
                        mc["materials"][mat_name]["cost"] = round(mat_data["cost"] * pct, 2)
                save_materials(mc)
                message = f"所有材料价格已调整为 {pct*100:.0f}%"

            elif action == "batch_adjust_processes":
                pc = load_processes()
                pct = float(request.form.get("adjust_pct", "100")) / 100.0
                for proc_name, proc_data in pc.get("processes", {}).items():
                    if proc_data.get("unit_price", 0) > 0:
                        pc["processes"][proc_name]["unit_price"] = round(proc_data["unit_price"] * pct, 2)
                save_processes(pc)
                message = f"所有加工费率已调整为 {pct*100:.0f}%"

            elif action == "update_defaults":
                mc = load_materials()
                mc.setdefault("defaults", {})
                mc["defaults"]["min_price"] = float(request.form.get("min_price", "15") or 15)
                mc["defaults"]["min_area_threshold"] = float(request.form.get("min_area_threshold", "0.5") or 0.5)
                mc["defaults"]["board_width_cm"] = float(request.form.get("board_width_cm", "120") or 120)
                mc["defaults"]["board_height_cm"] = float(request.form.get("board_height_cm", "240") or 240)
                mc["defaults"]["waste_process_price"] = float(request.form.get("waste_process_price", "5") or 5)
                save_materials(mc)
                message = "全局默认设置已保存"

        except (ValueError, TypeError) as e:
            error = f"数据格式错误: {e}"

        if error:
            return redirect(url_for("pricing.pricing_page", tab=tab, err=error))
        return redirect(url_for("pricing.pricing_page", tab=tab, msg=message))

    material_cfg = load_materials()
    process_cfg = load_processes()
    preview_data = preview_all_products()
    sheet_area = get_standard_sheet_area(material_cfg)

    materials = sorted(material_cfg.get("materials", {}).items(), key=lambda x: x[0])
    processes = sorted(process_cfg.get("processes", {}).items(), key=lambda x: x[0])

    return render_template("pricing.html",
        tab=tab, message=message, error=error,
        materials=materials, processes=processes,
        preview_data=preview_data,
        sheet_width=material_cfg.get("standard_sheet", {}).get("width", 1.2),
        sheet_height=material_cfg.get("standard_sheet", {}).get("height", 2.4),
        sheet_area=sheet_area,
        defaults=material_cfg.get("defaults", {}),
    )


@bp.route("/api/pricing/import-excel", methods=["POST"])
def api_pricing_import_excel():
    """从Excel产品列表导入材料价格"""
    excel_path = request.form.get("excel_path", "").strip()
    if not excel_path:
        return jsonify({"success": False, "error": "请选择Excel文件路径"})
    if not os.path.exists(excel_path):
        return jsonify({"success": False, "error": f"文件不存在: {excel_path}"})

    result = export_to_materials_from_excel(excel_path)
    return jsonify(result)
