"""
Bills API routes - 账单增删改查及缩略图
"""
import base64
import io
import logging
import os
import tempfile
from pathlib import Path
from datetime import datetime

from PIL import Image as PilImage
# 允许大尺寸图片（禁用解压炸弹检测，用内存限制替代）
PilImage.MAX_IMAGE_PIXELS = None

from flask import Blueprint, jsonify, request, send_file

from src import database as db
from src.web.services import (
    load_settings, safe_thumbnail, reconstruct_image_path,
    resolve_output_dir, resolve_bills_dir,
)

logger = logging.getLogger(__name__)
bp = Blueprint('api_bills', __name__)


@bp.route("/api/bills/create", methods=["POST"])
def bill_create():
    """手动添加账单"""
    db.init_db()
    try:
        data = request.get_json()
        if not data:
            return jsonify({"success": False, "error": "无数据"})

        customer = data.get("customer", "").strip()
        if not customer:
            return jsonify({"success": False, "error": "客户名不能为空"})

        bill_id = db.create_bill(
            bill_date=data.get("bill_date", datetime.now().strftime("%Y-%m-%d")),
            customer_name=customer,
            material_process=data.get("material_process", ""),
            width_cm=data.get("width_cm"),
            height_cm=data.get("height_cm"),
            thickness_mm=data.get("thickness_mm"),
            quantity=data.get("quantity", 1),
            unit_price=data.get("unit_price"),
            amount=data.get("amount", 0),
            area_cm2=data.get("area_cm2"),
        )
        if bill_id:
            return jsonify({"success": True, "id": bill_id, "message": f"账单 #{bill_id} 已创建"})
        return jsonify({"success": False, "error": "创建失败"})
    except Exception as e:
        return jsonify({"success": False, "error": str(e)})


@bp.route("/api/bills/recalc", methods=["POST"])
def bill_recalc_new():
    """为新订单按尺寸算价（不需要 bill_id）"""
    db.init_db()
    try:
        data = request.get_json()
        w = float(data.get("width_cm", 0))
        h = float(data.get("height_cm", 0))
        qty = int(data.get("quantity", 1))
        mp = data.get("material_process", "")
        thick = data.get("thickness_mm")

        parsed = {
            "material_process": mp,
            "width_cm": w, "height_cm": h,
            "thickness_mm": thick, "quantity": qty,
        }
        from src.pricing_engine import calculate, load_materials, load_processes
        result = calculate(parsed, load_materials(), load_processes())

        return jsonify({
            "success": True,
            "amount": result.get("amount", 0),
            "unit_price": result.get("unit_price", 0),
            "material_name": result.get("material_name"),
            "process_name": result.get("process_name"),
            "material_fee": result.get("material_fee"),
            "process_fee": result.get("process_fee"),
            "area_cm2": result.get("area_cm2"),
        })
    except Exception as e:
        return jsonify({"success": False, "error": str(e)})


@bp.route("/api/customers/search")
def api_customers_search():
    """客户名搜索（用于手动下单自动补全）"""
    db.init_db()
    q = request.args.get("q", "")
    customers = db.search_customers(q)
    return jsonify({
        "success": True,
        "customers": [{"id": c["id"], "name": c["name"]} for c in customers],
    })


@bp.route("/bills/<int:bid>/confirm", methods=["POST"])
def bill_confirm(bid):
    """确认单条账单"""
    db.init_db()
    ok = db.confirm_bill(bid)
    return jsonify({"success": ok})


@bp.route("/bills/<int:bid>/reset", methods=["POST"])
def bill_reset(bid):
    """重置单条账单为待确认"""
    db.init_db()
    ok = db.reset_bill_status(bid)
    return jsonify({"success": ok})


@bp.route("/bills/<int:bid>/delete", methods=["POST"])
def bill_delete(bid):
    """删除单条账单"""
    db.init_db()
    ok = db.delete_bill(bid)
    return jsonify({"success": ok})


@bp.route("/api/bills/<int:bid>/update", methods=["POST"])
def bill_update(bid):
    """编辑单条账单字段（仅 draft 状态可编辑）"""
    db.init_db()
    try:
        data = request.get_json()
        if not data:
            return jsonify({"success": False, "error": "无数据"})
        ok = db.update_bill(bid, **data)
        if ok:
            return jsonify({"success": True})
        return jsonify({"success": False, "error": "更新失败，可能账单不是草稿状态"})
    except Exception as e:
        return jsonify({"success": False, "error": str(e)})


@bp.route("/api/bills/<int:bid>/recalc", methods=["POST"])
def bill_recalc(bid):
    """根据修改后的尺寸重新算价（不改数据库，只返回新价格）"""
    db.init_db()
    bill = db.get_bill_by_id(bid)
    if not bill:
        return jsonify({"success": False, "error": "账单不存在"})
    try:
        data = request.get_json()
        w = float(data.get("width_cm", bill.get("width_cm") or 0))
        h = float(data.get("height_cm", bill.get("height_cm") or 0))
        qty = int(data.get("quantity", bill.get("quantity", 1)))
        mp = data.get("material_process", bill.get("material_process", ""))
        thick = data.get("thickness_mm", bill.get("thickness_mm"))

        parsed = {
            "material_process": mp,
            "width_cm": w,
            "height_cm": h,
            "thickness_mm": thick,
            "quantity": qty,
        }
        from src.pricing_engine import calculate, load_materials, load_processes
        result = calculate(parsed, load_materials(), load_processes())

        return jsonify({
            "success": True,
            "amount": result.get("amount", 0),
            "unit_price": result.get("unit_price", 0),
            "material_name": result.get("material_name"),
            "process_name": result.get("process_name"),
            "material_fee": result.get("material_fee"),
            "process_fee": result.get("process_fee"),
            "area_cm2": result.get("area_cm2"),
        })
    except Exception as e:
        return jsonify({"success": False, "error": str(e)})


@bp.route("/api/bills/<int:bid>/thumbnail", methods=["GET", "POST", "DELETE"])
def bill_thumbnail(bid):
    """返回/上传/删除账单缩略图（120px宽）
    GET: 返回缩略图（优先本地缓存）
    POST: 上传/粘贴截图作为缩略图
    DELETE: 删除缩略图
    """
    if request.method == "POST":
        return _upload_thumbnail(bid)
    if request.method == "DELETE":
        return _delete_thumbnail(bid)

    # === GET: 返回缩略图 ===
    # 优先读取本地缩略图（扫描时生成的缓存）
    s = load_settings()
    output_dir = resolve_output_dir()
    local_thumb = Path(output_dir) / "thumbnails" / f"{bid}.jpg"
    if local_thumb.exists():
        return send_file(str(local_thumb), mimetype="image/jpeg", max_age=86400)

    # 兜底：从源路径生成（保留向下兼容）
    bill = db.get_bill_by_id(bid)
    if not bill:
        logger.warning(f"缩略图 [{bid}]: 账单不存在")
        return "", 404
    img_path = reconstruct_image_path(bill)
    if not img_path:
        return "", 404
    try:
        img = safe_thumbnail(img_path)
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=70)
        buf.seek(0)
        return send_file(buf, mimetype="image/jpeg", max_age=86400)
    except Exception as e:
        logger.warning(f"缩略图生成失败 [{bid}]: {e}", exc_info=True)
        return "", 404


def _upload_thumbnail(bid: int):
    """处理缩略图上传/粘贴"""
    bill = db.get_bill_by_id(bid)
    if not bill:
        return jsonify({"success": False, "error": "账单不存在"}), 404

    output_dir = resolve_output_dir()
    thumb_dir = Path(output_dir) / "thumbnails"
    thumb_dir.mkdir(parents=True, exist_ok=True)

    data = request.get_json(silent=True)
    if not data or "image" not in data:
        return jsonify({"success": False, "error": "未提供图片数据"}), 400
    try:
        # 解码 base64 图片（兼容含 data:image 头和不含两种）
        raw = data["image"]
        if "," in raw:
            raw = raw.split(",", 1)[1]
        img_bytes = base64.b64decode(raw)
        # 先存临时文件再用 safe_thumbnail（上传的截图也可能超大）
        with tempfile.NamedTemporaryFile(suffix=".jpg", delete=False) as tmp:
            tmp.write(img_bytes)
            tmp_path = tmp.name
        try:
            img = safe_thumbnail(tmp_path)
        finally:
            Path(tmp_path).unlink(missing_ok=True)
        img.save(str(thumb_dir / f"{bid}.jpg"), format="JPEG", quality=85)
        logger.info(f"缩略图已上传 [{bid}]")
        return jsonify({"success": True})
    except Exception as e:
        logger.warning(f"缩略图上传失败 [{bid}]: {e}")
        return jsonify({"success": False, "error": str(e)}), 400


def _delete_thumbnail(bid: int):
    """删除缩略图"""
    output_dir = resolve_output_dir()
    thumb_path = Path(output_dir) / "thumbnails" / f"{bid}.jpg"
    try:
        if thumb_path.exists():
            thumb_path.unlink()
            logger.info(f"缩略图已删除 [{bid}]")
        return jsonify({"success": True})
    except Exception as e:
        logger.warning(f"缩略图删除失败 [{bid}]: {e}")
        return jsonify({"success": False, "error": str(e)}), 400


@bp.route("/api/bills/<int:bid>/image")
def bill_image(bid):
    """返回账单原图（直接转发）"""
    bill = db.get_bill_by_id(bid)
    if not bill:
        return "", 404
    img_path = reconstruct_image_path(bill)
    if not img_path or not os.path.exists(img_path):
        return "", 404
    try:
        return send_file(img_path, mimetype="image/jpeg", max_age=3600)
    except Exception as e:
        logger.warning(f"图片读取失败 [{bid}]: {e}")
        return "", 404


@bp.route("/api/bills/confirm-batch", methods=["POST"])
def bills_confirm_batch():
    """批量确认账单"""
    db.init_db()
    data = request.get_json()
    ids = data.get("ids", [])
    if not ids:
        return jsonify({"success": False, "error": "no ids"})
    count = db.confirm_bills(ids)
    return jsonify({"success": True, "confirmed": count})


@bp.route("/api/bills/delete-batch", methods=["POST"])
def bills_delete_batch():
    """批量删除账单"""
    db.init_db()
    data = request.get_json()
    ids = data.get("ids", [])
    if not ids:
        return jsonify({"success": False, "error": "no ids"})
    count = db.delete_bills(ids)
    return jsonify({"success": True, "deleted": count})


@bp.route("/api/payments/add", methods=["POST"])
def api_payment_add():
    """快捷收款 (AJAX)"""
    db.init_db()
    customer = request.form.get("customer", "").strip()
    amount = request.form.get("amount", "0")
    date = request.form.get("date", datetime.now().strftime("%Y-%m-%d"))
    method = request.form.get("method", "微信")
    notes = request.form.get("notes", "")

    try:
        amt = float(amount)
        if amt <= 0:
            return jsonify({"success": False, "error": "金额必须大于0"})
        ok = db.save_payment(customer, amt, date, date[:7], method, notes)
        if ok:
            return jsonify({"success": True, "amount": amt, "customer": customer})
        return jsonify({"success": False, "error": "客户不存在或保存失败"})
    except ValueError:
        return jsonify({"success": False, "error": "金额格式错误"})
    except Exception as e:
        return jsonify({"success": False, "error": str(e)})


@bp.route("/customer/<int:cid>/bills")
def customer_bills(cid):
    """查看某客户的所有账单"""
    db.init_db()
    from datetime import datetime
    month = request.args.get("month", datetime.now().strftime("%Y-%m"))
    all_bills = db.get_bills_by_month(month)
    filtered = [b for b in all_bills if b.get("customer_id") == cid]
    customers = db.search_customers()
    cname = next((c["name"] for c in customers if c.get("id") == cid), "")
    return __import__('flask').render_template("customer_bills.html",
        customer_name=cname, bills=filtered, month=month)
