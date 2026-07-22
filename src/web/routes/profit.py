"""
Profit routes - 利润分析
"""
import logging
from datetime import datetime
from flask import Blueprint, render_template, request

from src import database as db
from src.web.services import load_settings, calc_monthly_cost

logger = logging.getLogger(__name__)
bp = Blueprint('profit', __name__)


@bp.route("/profit")
def profit_page():
    """利润分析页"""
    db.init_db()
    month = request.args.get("month", datetime.now().strftime("%Y-%m"))
    s = load_settings()
    bills = db.get_bills_by_month(month)

    # 计算当月总面积（用于墨水成本）
    month_area = sum(
        (b.get("width_cm", 0) or 0) * (b.get("height_cm", 0) or 0) / 10000
        for b in bills
    )
    month_cost_items = calc_monthly_cost(s, month_area, bills)

    # 按客户汇总利润（成本按收入占比分摊）
    cust_stats = {}
    total_revenue = sum(b.get("amount", 0) or 0 for b in bills)
    total_cost = month_cost_items["合计"]

    for b in bills:
        revenue = b.get("amount", 0) or 0
        ratio = revenue / total_revenue if total_revenue > 0 else 0
        cost = round(total_cost * ratio, 2)
        profit = round(revenue - cost, 2)

        cn = b["customer_name"]
        if cn not in cust_stats:
            cust_stats[cn] = {"revenue": 0.0, "cost": 0.0, "profit": 0.0, "count": 0}
        cust_stats[cn]["revenue"] += revenue
        cust_stats[cn]["cost"] += cost
        cust_stats[cn]["profit"] += profit
        cust_stats[cn]["count"] += 1

    total_profit = round(total_revenue - total_cost, 2)
    total_margin = round(total_profit / total_revenue * 100, 1) if total_revenue > 0 else 0.0

    # 客户利润排行
    cust_list = []
    for cn, cs in cust_stats.items():
        cs["revenue"] = round(cs["revenue"], 2)
        cs["cost"] = round(cs["cost"], 2)
        cs["profit"] = round(cs["profit"], 2)
        cs["margin"] = round(cs["profit"] / cs["revenue"] * 100, 1) if cs["revenue"] > 0 else 0.0
        cs["name"] = cn
        cust_list.append(cs)
    cust_list.sort(key=lambda x: x["profit"], reverse=True)

    # 近12个月趋势
    monthly_trend = []
    y, m = datetime.now().year, datetime.now().month
    for i in range(11, -1, -1):
        ym = m - i
        cy = y
        while ym < 1:
            ym += 12
            cy -= 1
        ym_str = f"{cy}-{ym:02d}"
        mb = db.get_bills_by_month(ym_str)
        mr = sum(b.get("amount", 0) or 0 for b in mb)
        ma = sum(
            (b.get("width_cm", 0) or 0) * (b.get("height_cm", 0) or 0) / 10000
            for b in mb
        )
        mc_items = calc_monthly_cost(s, ma, mb)
        mc_total = mc_items["合计"]
        monthly_trend.append({
            "month": ym_str[-5:],
            "revenue": round(mr, 2),
            "cost": round(mc_total, 2),
            "profit": round(mr - mc_total, 2),
        })

    # 利润最高的客户 Top 5
    top5 = cust_list[:5]
    profit_chart = {
        "labels": [c["name"][:6] for c in top5],
        "profits": [c["profit"] for c in top5],
    }

    return render_template("profit.html",
        month=month,
        total_revenue=total_revenue,
        total_cost=total_cost,
        total_profit=total_profit,
        total_margin=total_margin,
        bill_count=len(bills),
        cust_list=cust_list,
        monthly_trend=monthly_trend,
        profit_chart=profit_chart,
        cost_items=month_cost_items,
        month_area=round(month_area, 2),
    )
