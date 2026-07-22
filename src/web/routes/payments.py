"""
Payments routes - 收款管理
"""
import logging
from datetime import datetime
from flask import Blueprint, render_template, request, redirect, url_for

from src import database as db

logger = logging.getLogger(__name__)
bp = Blueprint('payments', __name__)


@bp.route("/payments", methods=["GET", "POST"])
def payments_page():
    db.init_db()
    if request.method == "POST":
        customer = request.form.get("customer", "")
        amount = request.form.get("amount", 0)
        date = request.form.get("date", datetime.now().strftime("%Y-%m-%d"))
        method = request.form.get("method", "现金")
        notes = request.form.get("notes", "")
        try:
            db.save_payment(customer, float(amount), date, date[:7], method, notes)
        except Exception as e:
            payments = db.get_payments()
            total = sum(p["amount"] for p in payments)
            return render_template("payments.html", error=str(e),
                payments=payments, total=total, customers=db.search_customers())

    month_filter = request.args.get("month")
    customer_filter = request.args.get("customer")
    payments = db.get_payments()
    if month_filter:
        payments = db.get_payments(month=month_filter)
    if customer_filter:
        payments = db.get_payments(customer_name=customer_filter)

    total = sum(p["amount"] for p in payments)
    method_totals = {}
    for p in payments:
        m = p.get("method", "其他")
        method_totals[m] = method_totals.get(m, 0) + p["amount"]

    return render_template("payments.html",
        payments=payments, total=total, method_totals=method_totals,
        customers=db.search_customers(),
        receivables=db.get_receivables_report(),
        customers_outstanding=db.get_customers_outstanding(),
    )


@bp.route("/payments/<int:pid>/delete", methods=["POST"])
def payment_delete(pid):
    db.init_db()
    db.delete_payment(pid)
    return redirect(url_for("payments.payments_page"))
