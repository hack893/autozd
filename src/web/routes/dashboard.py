"""
Dashboard routes - 仪表盘
"""
import logging
from datetime import datetime, timedelta
from flask import Blueprint, render_template, request, redirect, url_for

from src import database as db
from src.web.services import load_settings, enrich_bills_with_cost, calc_daily_cost

logger = logging.getLogger(__name__)
bp = Blueprint('dashboard', __name__)


@bp.route("/")
def index():
    return redirect(url_for("dashboard.dashboard"))


@bp.route("/dashboard")
def dashboard():
    """仪表盘页面 - 关键指标、账单明细、异常提示、风控概览、趋势图"""
    db.init_db()
    today = datetime.now().strftime("%Y-%m-%d")
    month = today[:7]

    today_bills = db.get_bills_by_date(today)
    today_amount = sum(b.get("amount", 0) for b in today_bills)
    today_count = len(today_bills)
    unconfirmed = db.get_unconfirmed_dates()

    receivables = db.get_receivables_report(month=month)
    month_billed = sum(r["total_billed"] for r in receivables)
    month_paid = sum(r["total_paid"] for r in receivables)
    month_outstanding = sum(r["outstanding"] for r in receivables)

    anomalies_critical = db.get_anomalies(level="critical", limit=5)
    anomalies_warning = db.get_anomalies(level="high", limit=20)
    anomalies_info = db.get_anomalies(level="info", limit=50)

    all_credit = db.get_all_credit()
    credit_red = sum(1 for c in all_credit if c.get("risk_level") == "red")
    credit_yellow = sum(1 for c in all_credit if c.get("risk_level") == "yellow")
    credit_green = sum(1 for c in all_credit if c.get("risk_level") == "normal")

    # 风控饼图
    credit_chart = {
        "labels": ["正常", "关注", "红线"],
        "data": [credit_green, credit_yellow, credit_red],
        "colors": ["#059669", "#d97706", "#dc2626"],
    }

    s = load_settings()
    today_area = sum(
        (b.get("width_cm", 0) or 0) * (b.get("height_cm", 0) or 0) / 10000
        for b in today_bills
    )
    today_cost = calc_daily_cost(s, today_area, today_bills)
    today_profit = round(today_amount - today_cost, 2)
    today_margin = round(today_profit / today_amount * 100, 1) if today_amount > 0 else 0

    # 近30日趋势
    daily_labels, daily_data, daily_profit_data = [], [], []
    for i in range(29, -1, -1):
        d = (datetime.now() - timedelta(days=i)).strftime("%Y-%m-%d")
        bills = db.get_bills_by_date(d)
        daily_labels.append(d[-5:])
        amt = sum(b.get("amount", 0) for b in bills)
        daily_data.append(amt)
        area = sum(
            (b.get("width_cm", 0) or 0) * (b.get("height_cm", 0) or 0) / 10000
            for b in bills
        )
        dc = calc_daily_cost(s, area, bills)
        daily_profit_data.append(round(amt - dc, 2))

    db.cleanup_old_anomalies(days=60)

    show_date = request.args.get("show_date", today)
    today_bills_detail = enrich_bills_with_cost(db.get_bills_by_date(show_date))

    return render_template("dashboard.html",
        today=today, today_amount=today_amount, today_count=today_count,
        show_date=show_date, today_bills=today_bills_detail,
        unconfirmed=unconfirmed,
        month=month, month_billed=month_billed, month_paid=month_paid,
        month_outstanding=month_outstanding,
        anomalies_critical=anomalies_critical,
        anomalies_warning=anomalies_warning,
        anomalies_info=anomalies_info,
        credit_red=credit_red, credit_yellow=credit_yellow, credit_green=credit_green,
        credit_chart=credit_chart,
        daily_labels=daily_labels, daily_data=daily_data,
        today_cost=today_cost, today_profit=today_profit, today_margin=today_margin,
        daily_profit_data=daily_profit_data,
    )
