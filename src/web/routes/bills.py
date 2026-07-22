"""
Bills routes - 账单列表
"""
import logging
from flask import Blueprint, render_template, request

from src import database as db
from src.web.services import enrich_bills_with_cost

logger = logging.getLogger(__name__)
bp = Blueprint('bills', __name__)


@bp.route("/bills")
def bills_page():
    db.init_db()
    date_from = request.args.get("date_from", "")
    date_to = request.args.get("date_to", "")
    customer = request.args.get("customer", "")
    status = request.args.get("status", "")
    page = request.args.get("page", 1, type=int)
    per_page = request.args.get("per_page", 50, type=int)
    if per_page not in (20, 50, 100):
        per_page = 50

    result = db.search_bills(
        date_from=date_from or None,
        date_to=date_to or None,
        customer_keyword=customer or None,
        status=status or None,
        page=page,
        per_page=per_page,
    )

    return render_template("bills.html",
        rows=enrich_bills_with_cost(result["rows"]),
        total=result["total"],
        page=result["page"],
        pages=result["pages"],
        per_page=result["per_page"],
        date_from=date_from, date_to=date_to,
        customer=customer, status=status,
    )
