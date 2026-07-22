"""
Credit routes - 风控面板
"""
import logging
from flask import Blueprint, render_template, request

from src import database as db
from src.credit_analyzer import CreditAnalyzer

logger = logging.getLogger(__name__)
bp = Blueprint('credit', __name__)


@bp.route("/credit")
def credit_page():
    """风控面板"""
    db.init_db()
    analyzer = CreditAnalyzer()
    message = ""

    # 手动修正账期类型
    correct_id = request.args.get("correct", type=int)
    if correct_id:
        new_type = request.args.get("type", "")
        reason = request.args.get("reason", "")
        if new_type in ("cash", "monthly", "yearly"):
            analyzer.correct_payment_type(correct_id, new_type, reason)
            message = f"已修正客户账期类型为 {new_type}"

    # 查看详情
    detail_id = request.args.get("detail", type=int)
    detail = analyzer.get_detail(detail_id) if detail_id else None

    # 重新评估
    if request.args.get("assess"):
        analyzer.assess_all()
        message = "所有客户已重新评估完成"

    customers = db.get_all_credit()
    report = analyzer.get_monthly_report()

    # 风控图表数据
    # 1. 风险分布饼图
    rc = report or {}
    risk_dist = {
        "labels": ["正常", "关注", "红线"],
        "data": [rc.get("green_count", 0), rc.get("yellow_count", 0), rc.get("red_count", 0)],
        "colors": ["#059669", "#d97706", "#dc2626"],
    }
    # 2. 健康分排行（取前20）
    sorted_custs = sorted(customers, key=lambda c: c.get("health_score", 0))
    health_scores = {
        "labels": [c["customer_name"][:6] for c in sorted_custs],
        "data": [c.get("health_score", 0) for c in sorted_custs],
        "colors": [
            "#dc2626" if c.get("risk_level") == "red"
            else "#d97706" if c.get("risk_level") == "yellow"
            else "#059669"
            for c in sorted_custs
        ],
    }
    # 3. 详情雷达图（有detail时）
    detail_radar = None
    if detail:
        hs = detail.get("health_score", {}).get("details", {})
        detail_radar = {
            "labels": ["准时率", "交易频次", "合作时长"],
            "data": [hs.get("punctuality", 0), hs.get("frequency", 0), hs.get("duration", 0)],
            "max": [50, 30, 20],
        }

    return render_template("credit.html",
        customers=customers, report=report, detail=detail,
        message=message,
        risk_dist=risk_dist, health_scores=health_scores, detail_radar=detail_radar,
    )
