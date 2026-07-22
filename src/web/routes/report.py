"""
Report routes - 财务报表
"""
import logging
from datetime import datetime
from flask import Blueprint, render_template, request
from pathlib import Path

from src import database as db
from src.report_pdf import generate_monthly_pdf
from src.web.services import load_settings, resolve_bills_dir, resolve_output_dir

logger = logging.getLogger(__name__)
bp = Blueprint('report', __name__)


@bp.route("/report")
def report_page():
    db.init_db()
    month = request.args.get("month", datetime.now().strftime("%Y-%m"))
    receivables = db.get_receivables_report(month=month)
    total_billed = sum(r["total_billed"] for r in receivables)
    total_paid = sum(r["total_paid"] for r in receivables)
    total_outstanding = sum(r["outstanding"] for r in receivables)
    bills = db.get_bills_by_month(month)
    payments = db.get_payments(month=month)

    receivables_chart = {
        "labels": [r["customer_name"][:6] for r in receivables[:15]],
        "billed": [r["total_billed"] for r in receivables[:15]],
        "paid": [r["total_paid"] for r in receivables[:15]],
        "outstanding": [r["outstanding"] for r in receivables[:15]],
    }

    monthly_labels, monthly_billed, monthly_paid = [], [], []
    y, m = datetime.now().year, datetime.now().month
    for i in range(11, -1, -1):
        ym = m - i
        cy = y
        while ym < 1:
            ym += 12
            cy -= 1
        ym_str = f"{cy}-{ym:02d}"
        r = db.get_receivables_report(month=ym_str)
        monthly_labels.append(ym_str[-5:])
        monthly_billed.append(sum(x["total_billed"] for x in r))
        monthly_paid.append(sum(x["total_paid"] for x in r))

    return render_template("report.html", month=month,
        receivables=receivables, total_billed=total_billed,
        total_paid=total_paid, total_outstanding=total_outstanding,
        bill_count=len(bills), payment_count=len(payments),
        receivables_chart=receivables_chart,
        monthly_labels=monthly_labels, monthly_billed=monthly_billed, monthly_paid=monthly_paid,
    )


@bp.route("/report/monthly-pdf")
def monthly_pdf():
    db.init_db()
    month = request.args.get("month", datetime.now().strftime("%Y-%m"))
    bills = db.get_bills_by_month(month)
    if not bills:
        return f"{month} 无数据", 404
    output_dir = resolve_output_dir()
    pdf_dir = Path(output_dir) / "monthly" / month
    pdf_dir.mkdir(parents=True, exist_ok=True)
    s = load_settings()
    customers = {}
    for b in bills:
        n = b["customer_name"]
        customers.setdefault(n, []).append(b)
    payments = db.get_payments(month=month)
    paid_map = {}
    for p in payments:
        paid_map[p["customer_name"]] = paid_map.get(p["customer_name"], 0) + p["amount"]
    for cn in sorted(customers):
        path = pdf_dir / f"{cn}_{month}_对账单.pdf"
        ci = dict(s.get("company", {}))
        ci["bills_dir"] = resolve_bills_dir()
        generate_monthly_pdf(month, cn, customers[cn], str(path), paid_map.get(cn, 0), ci)
    return f"已生成 {len(customers)} 份对账单，请到 output/monthly/{month}/ 查看"
