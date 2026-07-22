"""
Customers routes - 客户管理
"""
import logging
from flask import Blueprint, render_template, request

from src import database as db

logger = logging.getLogger(__name__)
bp = Blueprint('customers', __name__)


@bp.route("/customers", methods=["GET", "POST"])
def customers_page():
    db.init_db()
    message = ""
    if request.method == "POST":
        action = request.form.get("action", "")
        cid = request.form.get("customer_id", type=int)
        if action == "update" and cid:
            db.update_customer(cid,
                name=request.form.get("name") or None,
                phone=request.form.get("phone") or None,
                company=request.form.get("company") or None,
                notes=request.form.get("notes") or None,
            )
            message = "客户已更新"
        elif action == "delete" and cid:
            db.delete_customer(cid)
            message = "客户已删除"
        elif action == "add":
            name = request.form.get("name", "").strip()
            if name:
                with db.get_connection() as conn:
                    db.get_or_create_customer_name(conn, name)
                message = "客户已添加"
    keyword = request.args.get("q", "")
    customers = db.search_customers(keyword)
    return render_template("customers.html", customers=customers, keyword=keyword, message=message)
