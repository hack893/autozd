"""
Anomalies API routes - 异常检测
"""
import logging
import re
from flask import Blueprint, jsonify, request

from src import database as db
from src.pricing_engine import load_materials, save_materials, load_processes, save_processes

logger = logging.getLogger(__name__)
bp = Blueprint('api_anomalies', __name__)


@bp.route("/api/anomalies")
def api_anomalies():
    """异常检测记录"""
    db.init_db()
    level = request.args.get("level")
    bill_id = request.args.get("bill_id", type=int)
    anomalies = db.get_anomalies(bill_id=bill_id, level=level, limit=100)
    return jsonify(anomalies)


@bp.route("/api/anomalies/<int:aid>/dismiss", methods=["POST"])
def api_anomaly_dismiss(aid):
    """忽略单条异常"""
    db.init_db()
    db.delete_anomaly(aid)
    return jsonify({"success": True})


@bp.route("/api/anomalies/clear", methods=["POST"])
def api_anomalies_clear():
    """批量清除异常：level 参数可选(info/warning/critical)，不传则清除所有"""
    db.init_db()
    level = request.json.get("level") if request.is_json else None
    cnt = db.delete_anomalies_by_level(level)
    return jsonify({"success": True, "count": cnt})


@bp.route("/api/anomalies/<int:aid>/add-rule", methods=["POST"])
def api_anomaly_add_rule(aid):
    """从异常记录中提取材料/工艺关键词，添加到YAML匹配规则"""
    db.init_db()
    anomaly = db.get_anomaly_by_id(aid)
    if not anomaly:
        return jsonify({"success": False, "error": "异常记录不存在"})

    reason = anomaly.get("reason", "")

    # 跳过与匹配规则无关的异常类型
    skip_prefixes = ["单价为0", "金额计算逻辑可疑", "不同尺寸的"]
    for prefix in skip_prefixes:
        if reason.strip().startswith(prefix):
            return jsonify({"success": False, "error": "此异常与匹配规则无关，请在价格管理页调整价格"})

    # 尝试多种格式提取材料/工艺名
    names = []

    # 格式1: "材料工艺描述异常：'xxx'" 或 "材料工艺描述异常: 'xxx'"
    desc_match = re.search(r"材料工艺描述异常[：:]\s*['\"](.+?)['\"]", reason)
    if desc_match:
        names.append(desc_match.group(1).strip())

    # 格式2: "LLM识别新品: xxx → 材料=xxx 工艺=xxx"
    mat_match = re.search(r"材料=(\S+)", reason)
    if mat_match:
        name = mat_match.group(1)
        if name not in ("无", ""):
            names.append(name)
    proc_match = re.search(r"工艺=(\S+)", reason)
    if proc_match:
        name = proc_match.group(1)
        if name not in ("无", ""):
            names.append(name)

    # 格式3: 其他异常引号内的内容作为后备
    if not names:
        quote_match = re.findall(r"['\"](.+?)['\"]", reason)
        for q in quote_match:
            q = q.strip()
            if q and len(q) < 50:
                names.append(q)

    if not names:
        return jsonify({"success": False, "error": "无法从该异常中解析材料或工艺"})

    added = []

    # --- 添加材料规则 ---
    for name in names:
        mc = load_materials()
        rules = mc.setdefault("material_match_rules", [])
        exists = any(r.get("material") == name for r in rules)
        if not exists:
            rules.append({"keywords": [name], "material": name})
            save_materials(mc)
            added.append(f"材料「{name}」")

    # --- 添加工艺规则（如有工艺匹配则也加） ---
    if proc_match:
        name = proc_match.group(1)
        if name not in ("无", ""):
            pc = load_processes()
            rules = pc.setdefault("process_match_rules", [])
            exists = any(r.get("process") == name for r in rules)
            if not exists:
                rules.append({"keywords": [name], "process": name})
                save_processes(pc)
                added.append(f"工艺「{name}」")

    if not added:
        return jsonify({"success": False, "error": "规则已存在或名称为空"})

    # 删除已处理的异常
    db.delete_anomaly(aid)

    return jsonify({
        "success": True,
        "message": "已添加关键词规则: " + ", ".join(added),
    })
