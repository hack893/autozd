"""
数据库管理模块 - SQLite 存储账单数据
管理状态: draft(草稿) / confirmed(已确认)
"""

import logging, shutil, sqlite3
from datetime import datetime
from pathlib import Path

logger = logging.getLogger(__name__)

DB_DIR = Path(__file__).parent.parent / "data"
DB_PATH = DB_DIR / "bills.db"
_MIGRATED = False


def _resolve_db_path() -> Path:
    """获取数据库路径：优先 settings.yml 中的 data_dir，否则默认 data/"""
    global _MIGRATED
    try:
        from src.config.loader import get_settings
        cfg = get_settings()
        data_dir = cfg.get("paths", {}).get("data_dir", "")
        if not data_dir:
            return DB_PATH
        new_path = Path(data_dir) / "bills.db"
        # 自动迁移：旧文件存在且新目录没有 → 拷贝过去
        if not _MIGRATED and DB_PATH.exists() and not new_path.exists():
            new_path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(str(DB_PATH), str(new_path))
            logger.info(f"📦 数据库已自动迁移: {DB_PATH} → {new_path}")
            _MIGRATED = True
        return new_path
    except Exception:
        pass
    return DB_PATH


def get_connection():
    db_path = _resolve_db_path()
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def init_db():
    """初始化数据库表结构"""
    with get_connection() as conn:
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS customers (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT UNIQUE NOT NULL,
                phone TEXT DEFAULT '',
                company TEXT DEFAULT '',
                notes TEXT DEFAULT '',
                created_at DATETIME DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS bills (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                bill_date TEXT NOT NULL,
                customer_id INTEGER NOT NULL,
                material_process TEXT,
                width_cm REAL,
                height_cm REAL,
                thickness_mm REAL,
                quantity INTEGER DEFAULT 1,
                area_cm2 REAL,
                unit_price REAL,
                amount REAL,
                source_file TEXT,
                status TEXT DEFAULT 'draft',
                created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                confirmed_at DATETIME,
                quote_id INTEGER,
                FOREIGN KEY (customer_id) REFERENCES customers(id)
            );

            CREATE TABLE IF NOT EXISTS quotes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                quote_date TEXT NOT NULL,
                customer_name TEXT NOT NULL,
                source_text TEXT DEFAULT '',
                material_process TEXT,
                width_cm REAL,
                height_cm REAL,
                thickness_mm REAL,
                quantity INTEGER DEFAULT 1,
                area_cm2 REAL,
                unit_price REAL,
                amount REAL,
                pricing_type TEXT DEFAULT 'area',
                status TEXT DEFAULT 'pending',
                valid_until TEXT,
                notes TEXT DEFAULT '',
                created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                accepted_at DATETIME
            );

            CREATE TABLE IF NOT EXISTS payments (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                customer_id INTEGER NOT NULL,
                amount REAL NOT NULL,
                payment_date TEXT NOT NULL,
                month TEXT NOT NULL,
                method TEXT DEFAULT '现金',
                notes TEXT DEFAULT '',
                created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (customer_id) REFERENCES customers(id)
            );

            CREATE TABLE IF NOT EXISTS monthly_settlements (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                month TEXT NOT NULL,
                customer_id INTEGER NOT NULL,
                total_amount REAL NOT NULL,
                paid_amount REAL DEFAULT 0,
                status TEXT DEFAULT 'pending',
                settled_at DATETIME,
                updated_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (customer_id) REFERENCES customers(id),
                UNIQUE(month, customer_id)
            );

            CREATE INDEX IF NOT EXISTS idx_bills_date ON bills(bill_date);
            CREATE INDEX IF NOT EXISTS idx_bills_status ON bills(status);
            CREATE INDEX IF NOT EXISTS idx_bills_customer ON bills(customer_id);
            CREATE INDEX IF NOT EXISTS idx_quotes_date ON quotes(quote_date);
            CREATE INDEX IF NOT EXISTS idx_quotes_status ON quotes(status);
            CREATE INDEX IF NOT EXISTS idx_payments_customer ON payments(customer_id);
            CREATE INDEX IF NOT EXISTS idx_payments_date ON payments(payment_date);
            CREATE TABLE IF NOT EXISTS anomalies (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                bill_id INTEGER,
                field TEXT NOT NULL DEFAULT '',
                level TEXT NOT NULL DEFAULT 'info',
                reason TEXT DEFAULT '',
                suggestion TEXT DEFAULT '',
                created_at DATETIME DEFAULT CURRENT_TIMESTAMP
            );

            CREATE INDEX IF NOT EXISTS idx_anomalies_bill ON anomalies(bill_id);
            CREATE INDEX IF NOT EXISTS idx_anomalies_level ON anomalies(level);

            -- 迁移旧版 anomalies (bill_id NOT NULL + FOREIGN KEY)
            -- 检测是否需要迁移
        """)

        # 检查 anomalies 是否有外键约束（旧版），有则迁移数据
        has_fk = any(
            "REFERENCES" in (row["sql"] or "")
            for row in conn.execute(
                "SELECT sql FROM sqlite_master WHERE type='table' AND name='anomalies'"
            ).fetchall()
        )
        if has_fk:
            conn.executescript("""
                CREATE TABLE anomalies_new (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    bill_id INTEGER,
                    field TEXT NOT NULL DEFAULT '',
                    level TEXT NOT NULL DEFAULT 'info',
                    reason TEXT DEFAULT '',
                    suggestion TEXT DEFAULT '',
                    created_at DATETIME DEFAULT CURRENT_TIMESTAMP
                );
                INSERT INTO anomalies_new SELECT * FROM anomalies;
                DROP TABLE anomalies;
                ALTER TABLE anomalies_new RENAME TO anomalies;
                CREATE INDEX IF NOT EXISTS idx_anomalies_bill ON anomalies(bill_id);
                CREATE INDEX IF NOT EXISTS idx_anomalies_level ON anomalies(level);
            """)

        # 剩余表结构
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS customer_credit (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                customer_id INTEGER NOT NULL UNIQUE,
                payment_type TEXT DEFAULT 'unknown',
                payment_confidence REAL DEFAULT 0,
                risk_level TEXT DEFAULT 'normal',
                risk_reason TEXT DEFAULT '',
                health_score INTEGER DEFAULT 0,
                credit_limit REAL DEFAULT 0,
                current_balance REAL DEFAULT 0,
                last_assessed_at TEXT,
                assessed_by TEXT DEFAULT 'system',
                notes TEXT DEFAULT '',
                FOREIGN KEY (customer_id) REFERENCES customers(id)
            );

            CREATE TABLE IF NOT EXISTS credit_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                customer_id INTEGER NOT NULL,
                field TEXT NOT NULL,
                old_value TEXT DEFAULT '',
                new_value TEXT DEFAULT '',
                reason TEXT DEFAULT '',
                operator TEXT DEFAULT 'system',
                created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (customer_id) REFERENCES customers(id)
            );

            CREATE INDEX IF NOT EXISTS idx_credit_history_customer ON credit_history(customer_id);
            CREATE INDEX IF NOT EXISTS idx_payments_month ON payments(month);
        """)


def _get_or_create_customer(conn, name):
    cur = conn.execute("SELECT id FROM customers WHERE name = ?", (name,))
    row = cur.fetchone()
    if row:
        return row["id"]
    conn.execute("INSERT INTO customers (name) VALUES (?)", (name,))
    return conn.execute(
        "SELECT id FROM customers WHERE name = ?", (name,)
    ).fetchone()["id"]


def create_bill(bill_date: str, customer_name: str, material_process: str = "",
                width_cm: float = None, height_cm: float = None,
                thickness_mm: float = None, quantity: int = 1,
                unit_price: float = None, amount: float = 0,
                area_cm2: float = None, source_file: str = "") -> int | None:
    """手动创建一条账单，返回新账单ID"""
    if not customer_name or not bill_date:
        return None
    with get_connection() as conn:
        cust_id = _get_or_create_customer(conn, customer_name)
        conn.execute("""
            INSERT INTO bills
                (bill_date, customer_id, material_process, width_cm, height_cm,
                 thickness_mm, quantity, area_cm2, unit_price, amount,
                 source_file, status)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'draft')
        """, (
            bill_date, cust_id,
            material_process or None,
            width_cm, height_cm, thickness_mm,
            quantity or 1, area_cm2, unit_price, amount,
            source_file or None,
        ))
        row = conn.execute("SELECT last_insert_rowid()").fetchone()
        return row[0] if row else None


def save_bills(bills_data, force_replace: bool = False):
    """保存账单到数据库（自动去重，同一日期+客户+源文件不重复插入）

    Args:
        bills_data: 账单数据列表
        force_replace: 如果为True，先删掉同日期+客户的旧记录再插入
    """
    with get_connection() as conn:
        customer_ids = {}
        saved = 0

        for bill in bills_data:
            cust_name = bill["customer"]
            if cust_name not in customer_ids:
                customer_ids[cust_name] = _get_or_create_customer(conn, cust_name)

            if force_replace:
                # 先删旧记录（含关联的 anomalies）
                conn.execute("""
                    DELETE FROM anomalies WHERE bill_id IN (
                        SELECT id FROM bills
                        WHERE bill_date = ? AND customer_id = ? AND source_file = ?
                    )
                """, (bill["bill_date"], customer_ids[cust_name], bill.get("source_file")))
                conn.execute("""
                    DELETE FROM bills
                    WHERE bill_date = ? AND customer_id = ? AND source_file = ?
                """, (bill["bill_date"], customer_ids[cust_name], bill.get("source_file")))

            # 去重检查：同一日期+同一客户+同一源文件视为重复
            existing = conn.execute("""
                SELECT id FROM bills
                WHERE bill_date = ? AND customer_id = ? AND source_file = ?
            """, (bill["bill_date"], customer_ids[cust_name], bill.get("source_file"))).fetchone()
            if existing:
                continue
            conn.execute("""
                INSERT INTO bills
                    (bill_date, customer_id, material_process, width_cm, height_cm,
                     thickness_mm, quantity, area_cm2, unit_price, amount,
                     source_file, status)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'draft')
            """, (
                bill["bill_date"], customer_ids[cust_name],
                bill.get("material_process"), bill.get("width_cm"),
                bill.get("height_cm"), bill.get("thickness_mm"),
                bill.get("quantity", 1), bill.get("area_cm2"),
                bill.get("unit_price"), bill.get("amount"),
                bill.get("source_file"),
            ))
            saved += 1
        return saved


def get_bill_by_id(bill_id: int) -> dict | None:
    """按ID获取单条账单（含客户名）"""
    with get_connection() as conn:
        row = conn.execute("""
            SELECT b.*, c.name as customer_name
            FROM bills b JOIN customers c ON b.customer_id = c.id
            WHERE b.id = ?
        """, (bill_id,)).fetchone()
        return dict(row) if row else None


def get_bills_by_date(date_str, status=None):
    """获取某天的账单"""
    with get_connection() as conn:
        query = """
            SELECT b.*, c.name as customer_name
            FROM bills b JOIN customers c ON b.customer_id = c.id
            WHERE b.bill_date = ?
        """
        params = [date_str]
        if status:
            query += " AND b.status = ?"
            params.append(status)
        query += " ORDER BY c.name, b.id"
        return [dict(row) for row in conn.execute(query, params).fetchall()]


def get_bills_by_month(month_str):
    """获取某月的账单"""
    with get_connection() as conn:
        rows = conn.execute("""
            SELECT b.*, c.name as customer_name
            FROM bills b JOIN customers c ON b.customer_id = c.id
            WHERE b.bill_date LIKE ?
            ORDER BY c.name, b.bill_date, b.id
        """, (f"{month_str}%",)).fetchall()
        return [dict(row) for row in rows]


def search_bills(date_from: str = None, date_to: str = None,
                 customer_keyword: str = None, status: str = None,
                 page: int = 1, per_page: int = 50) -> dict:
    """通用账单查询，支持多条件筛选+分页

    Returns:
        {"rows": [...], "total": int, "page": int, "per_page": int, "pages": int}
    """
    with get_connection() as conn:
        conditions = []
        params = []
        if date_from:
            conditions.append("b.bill_date >= ?")
            params.append(date_from)
        if date_to:
            conditions.append("b.bill_date <= ?")
            params.append(date_to)
        if customer_keyword:
            conditions.append("c.name LIKE ?")
            params.append(f"%{customer_keyword}%")
        if status:
            conditions.append("b.status = ?")
            params.append(status)

        where = " WHERE " + " AND ".join(conditions) if conditions else ""

        count_row = conn.execute(f"""
            SELECT COUNT(*) as cnt
            FROM bills b JOIN customers c ON b.customer_id = c.id {where}
        """, params).fetchone()
        total = count_row["cnt"] if count_row else 0

        pages = max(1, (total + per_page - 1) // per_page)
        page = max(1, min(page, pages))
        offset = (page - 1) * per_page

        rows = conn.execute(f"""
            SELECT b.*, c.name as customer_name
            FROM bills b JOIN customers c ON b.customer_id = c.id
            {where}
            ORDER BY b.bill_date DESC, b.id DESC
            LIMIT ? OFFSET ?
        """, params + [per_page, offset]).fetchall()

        return {
            "rows": [dict(r) for r in rows],
            "total": total,
            "page": page,
            "per_page": per_page,
            "pages": pages,
        }


def confirm_date(date_str):
    """确认某天的账单"""
    with get_connection() as conn:
        now = datetime.now().isoformat()
        conn.execute("""
            UPDATE bills SET status = 'confirmed', confirmed_at = ?
            WHERE bill_date = ? AND status = 'draft'
        """, (now, date_str))
        return conn.total_changes


def reset_bill_status(bill_id: int) -> bool:
    """将单条账单重置为待确认"""
    with get_connection() as conn:
        cur = conn.execute("""
            UPDATE bills SET status = 'draft', confirmed_at = NULL
            WHERE id = ?
        """, (bill_id,))
        return cur.rowcount > 0


def delete_bill(bill_id: int) -> bool:
    """删除单条账单（同时清理关联的异常记录）"""
    with get_connection() as conn:
        conn.execute("DELETE FROM anomalies WHERE bill_id = ?", (bill_id,))
        cur = conn.execute("DELETE FROM bills WHERE id = ?", (bill_id,))
        return cur.rowcount > 0


def delete_bills(bill_ids: list[int]) -> int:
    """批量删除账单（同时清理关联的异常记录）"""
    if not bill_ids:
        return 0
    with get_connection() as conn:
        placeholders = ",".join("?" for _ in bill_ids)
        conn.execute(f"DELETE FROM anomalies WHERE bill_id IN ({placeholders})", bill_ids)
        cur = conn.execute(f"DELETE FROM bills WHERE id IN ({placeholders})", bill_ids)
        return cur.rowcount


def confirm_bills(bill_ids: list[int]) -> int:
    """批量确认账单"""
    if not bill_ids:
        return 0
    with get_connection() as conn:
        now = datetime.now().isoformat()
        placeholders = ",".join("?" for _ in bill_ids)
        cur = conn.execute(f"""
            UPDATE bills SET status = 'confirmed', confirmed_at = ?
            WHERE id IN ({placeholders}) AND status = 'draft'
        """, [now] + bill_ids)
        return cur.rowcount


def confirm_bill(bill_id: int) -> bool:
    """确认单条账单"""
    with get_connection() as conn:
        now = datetime.now().isoformat()
        cur = conn.execute("""
            UPDATE bills SET status = 'confirmed', confirmed_at = ?
            WHERE id = ? AND status = 'draft'
        """, (now, bill_id))
        return cur.rowcount > 0


def update_bill(bill_id: int, **fields) -> bool:
    """更新单条账单字段（仅 draft 状态可编辑）"""
    allowed = {"material_process", "width_cm", "height_cm", "thickness_mm",
               "quantity", "area_cm2", "unit_price", "amount"}
    updates = {k: v for k, v in fields.items() if k in allowed and v is not None}
    if not updates:
        return False
    set_clause = ", ".join(f"{k} = ?" for k in updates)
    values = list(updates.values()) + [bill_id]
    with get_connection() as conn:
        cur = conn.execute(f"""
            UPDATE bills SET {set_clause}
            WHERE id = ? AND status = 'draft'
        """, values)
        return cur.rowcount > 0


def is_date_confirmed(date_str):
    """检查某天是否已确认"""
    with get_connection() as conn:
        rows = conn.execute(
            "SELECT status, COUNT(*) as cnt FROM bills WHERE bill_date = ? GROUP BY status",
            (date_str,)
        ).fetchall()
        statuses = {row["status"]: row["cnt"] for row in rows}
        total = sum(statuses.values())
        if total == 0:
            return False
        return statuses.get("draft", 0) == 0


def has_bills_for_date(date_str: str) -> bool:
    """检查某天是否已有账单记录"""
    with get_connection() as conn:
        row = conn.execute(
            "SELECT 1 FROM bills WHERE bill_date = ? LIMIT 1",
            (date_str,)
        ).fetchone()
        return row is not None


def get_unconfirmed_dates():
    """获取所有有草稿未确认的日期"""
    with get_connection() as conn:
        rows = conn.execute("""
            SELECT bill_date, COUNT(*) as cnt
            FROM bills WHERE status = 'draft'
            GROUP BY bill_date ORDER BY bill_date
        """).fetchall()
        return [dict(row) for row in rows]


def update_paid_amount(month_str, customer_name, paid_amount):
    """更新月度已付金额"""
    with get_connection() as conn:
        cust = conn.execute(
            "SELECT id FROM customers WHERE name = ?", (customer_name,)
        ).fetchone()
        if not cust:
            return False
        conn.execute("""
            INSERT INTO monthly_settlements (month, customer_id, total_amount, paid_amount)
            VALUES (?, ?, 0, ?)
            ON CONFLICT(month, customer_id) DO UPDATE SET
                paid_amount = ?, updated_at = CURRENT_TIMESTAMP
        """, (month_str, cust["id"], paid_amount, paid_amount))
        return True


# ===== 报价系统 =====

def save_quote(quote: dict) -> int:
    """保存报价记录"""
    with get_connection() as conn:
        conn.execute("""
            INSERT INTO quotes
                (quote_date, customer_name, source_text, material_process,
                 width_cm, height_cm, thickness_mm, quantity,
                 area_cm2, unit_price, amount, pricing_type,
                 status, valid_until, notes)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            quote["quote_date"], quote["customer_name"], quote.get("source_text", ""),
            quote.get("material_process"), quote.get("width_cm"),
            quote.get("height_cm"), quote.get("thickness_mm"),
            quote.get("quantity", 1), quote.get("area_cm2"),
            quote.get("unit_price"), quote.get("amount"),
            quote.get("pricing_type", "area"),
            quote.get("status", "pending"), quote.get("valid_until"),
            quote.get("notes", ""),
        ))
        return conn.execute("SELECT last_insert_rowid()").fetchone()[0]


def get_quote(quote_id: int) -> dict | None:
    """获取单条报价"""
    with get_connection() as conn:
        row = conn.execute("SELECT * FROM quotes WHERE id = ?", (quote_id,)).fetchone()
        return dict(row) if row else None


def get_quotes(customer_name: str = None, status: str = None, date: str = None, limit: int = 50) -> list[dict]:
    """查询报价历史"""
    with get_connection() as conn:
        conditions = []
        params = []
        if customer_name:
            conditions.append("customer_name LIKE ?")
            params.append(f"%{customer_name}%")
        if status:
            conditions.append("status = ?")
            params.append(status)
        if date:
            conditions.append("quote_date = ?")
            params.append(date)
        where = (" WHERE " + " AND ".join(conditions)) if conditions else ""
        rows = conn.execute(f"""
            SELECT * FROM quotes {where}
            ORDER BY created_at DESC LIMIT ?
        """, params + [limit]).fetchall()
        return [dict(row) for row in rows]


def delete_quote(quote_id: int) -> bool:
    """删除报价记录"""
    with get_connection() as conn:
        cur = conn.execute("DELETE FROM quotes WHERE id=?", (quote_id,))
        return cur.rowcount > 0


def update_quote_status(quote_id: int, status: str) -> bool:
    """更新报价状态: pending/accepted/rejected/expired"""
    with get_connection() as conn:
        now = datetime.now().isoformat()
        if status == "accepted":
            conn.execute("""
                UPDATE quotes SET status = ?, accepted_at = ?
                WHERE id = ?
            """, (status, now, quote_id))
        else:
            conn.execute("""
                UPDATE quotes SET status = ? WHERE id = ?
            """, (status, quote_id))
        return conn.total_changes > 0


# ===== 收款管理 =====

def save_payment(customer_name: str, amount: float, payment_date: str,
                 month: str = None, method: str = "现金", notes: str = "") -> bool:
    """记录一笔收款"""
    with get_connection() as conn:
        cust = get_or_create_customer_name(conn, customer_name)
        if not cust:
            return False
        m = month or payment_date[:7]
        conn.execute("""
            INSERT INTO payments (customer_id, amount, payment_date, month, method, notes)
            VALUES (?, ?, ?, ?, ?, ?)
        """, (cust["id"], amount, payment_date, m, method, notes))
        # 同步更新月度结算表
        _sync_monthly_settlement(conn, cust["id"], m)
        return True


def get_payments(customer_name: str = None, month: str = None) -> list[dict]:
    """查询收款记录"""
    with get_connection() as conn:
        conditions = []
        params = []
        if customer_name:
            conditions.append("c.name LIKE ?")
            params.append(f"%{customer_name}%")
        if month:
            conditions.append("p.month = ?")
            params.append(month)
        where = (" WHERE " + " AND ".join(conditions)) if conditions else ""
        rows = conn.execute(f"""
            SELECT p.*, c.name as customer_name
            FROM payments p
            JOIN customers c ON p.customer_id = c.id
            {where} ORDER BY p.payment_date DESC, p.id DESC
        """, params).fetchall()
        return [dict(row) for row in rows]


def delete_payment(payment_id: int) -> bool:
    """删除收款记录"""
    with get_connection() as conn:
        conn.execute("DELETE FROM payments WHERE id = ?", (payment_id,))
        return conn.total_changes > 0


# ===== 应收报表 =====

def get_receivables_report(month: str = None) -> list[dict]:
    """获取所有客户的应收/已付/欠款报表"""
    with get_connection() as conn:
        # 查所有有业务的客户
        cust_rows = conn.execute("""
            SELECT DISTINCT c.id, c.name FROM customers c
            WHERE c.id IN (
                SELECT customer_id FROM bills WHERE status = 'confirmed'
                UNION
                SELECT customer_id FROM payments
            )
            ORDER BY c.name
        """).fetchall()

        result = []
        for cr in cust_rows:
            cid, cname = cr["id"], cr["name"]
            if month:
                billed = conn.execute("""
                    SELECT COALESCE(SUM(amount), 0) FROM bills
                    WHERE customer_id = ? AND status = 'confirmed' AND bill_date LIKE ?
                """, (cid, f"{month}%")).fetchone()[0]
                paid = conn.execute("""
                    SELECT COALESCE(SUM(amount), 0) FROM payments
                    WHERE customer_id = ? AND month = ?
                """, (cid, month)).fetchone()[0]
            else:
                billed = conn.execute("""
                    SELECT COALESCE(SUM(amount), 0) FROM bills
                    WHERE customer_id = ? AND status = 'confirmed'
                """, (cid,)).fetchone()[0]
                paid = conn.execute("""
                    SELECT COALESCE(SUM(amount), 0) FROM payments
                    WHERE customer_id = ?
                """, (cid,)).fetchone()[0]
            if billed > 0 or paid > 0:
                result.append({
                    "customer_id": cid,
                    "customer_name": cname,
                    "total_billed": round(billed, 2),
                    "total_paid": round(paid, 2),
                    "outstanding": round(billed - paid, 2),
                })
        result.sort(key=lambda x: x["total_billed"], reverse=True)
        return result


def _sync_monthly_settlement(conn, customer_id: int, month: str):
    """同步计算某客户某月的结算数据"""
    total = conn.execute("""
        SELECT COALESCE(SUM(amount), 0) FROM bills
        WHERE customer_id = ? AND bill_date LIKE ? AND status = 'confirmed'
    """, (customer_id, f"{month}%")).fetchone()[0]
    paid = conn.execute("""
        SELECT COALESCE(SUM(amount), 0) FROM payments
        WHERE customer_id = ? AND month = ?
    """, (customer_id, month)).fetchone()[0]
    conn.execute("""
        INSERT INTO monthly_settlements (month, customer_id, total_amount, paid_amount)
        VALUES (?, ?, ?, ?)
        ON CONFLICT(month, customer_id) DO UPDATE SET
            total_amount = ?, paid_amount = ?, updated_at = CURRENT_TIMESTAMP
    """, (month, customer_id, total, paid, total, paid))


def get_or_create_customer_name(conn, name: str) -> dict | None:
    """获取或创建客户，返回客户行"""
    cur = conn.execute("SELECT * FROM customers WHERE name = ?", (name,))
    row = cur.fetchone()
    if row:
        return dict(row)
    conn.execute("INSERT INTO customers (name) VALUES (?)", (name,))
    row = conn.execute("SELECT * FROM customers WHERE name = ?", (name,)).fetchone()
    return dict(row) if row else None


def update_customer(customer_id: int, name: str = None, phone: str = None, company: str = None, notes: str = None) -> bool:
    """更新客户信息"""
    with get_connection() as conn:
        fields, vals = [], []
        if name is not None: fields.append("name=?"); vals.append(name)
        if phone is not None: fields.append("phone=?"); vals.append(phone)
        if company is not None: fields.append("company=?"); vals.append(company)
        if notes is not None: fields.append("notes=?"); vals.append(notes)
        if not fields: return False
        vals.append(customer_id)
        cur = conn.execute(f"UPDATE customers SET {','.join(fields)} WHERE id=?", vals)
        return cur.rowcount > 0


def delete_customer(customer_id: int) -> bool:
    """删除客户（同时清空其账单、收款、信用记录）"""
    with get_connection() as conn:
        # 先删 anomalies（关联 bills）
        conn.execute("""
            DELETE FROM anomalies WHERE bill_id IN
            (SELECT id FROM bills WHERE customer_id=?)
        """, (customer_id,))
        conn.execute("DELETE FROM payments WHERE customer_id=?", (customer_id,))
        conn.execute("DELETE FROM bills WHERE customer_id=?", (customer_id,))
        conn.execute("DELETE FROM customer_credit WHERE customer_id=?", (customer_id,))
        conn.execute("DELETE FROM monthly_settlements WHERE customer_id=?", (customer_id,))
        conn.execute("DELETE FROM credit_history WHERE customer_id=?", (customer_id,))
        cur = conn.execute("DELETE FROM customers WHERE id=?", (customer_id,))
        return cur.rowcount > 0


def search_customers(keyword: str = "") -> list[dict]:
    """模糊搜索客户，返回客户列表（含账单摘要）"""
    with get_connection() as conn:
        if keyword:
            rows = conn.execute("""
                SELECT c.*,
                    COALESCE(SUM(CASE WHEN b.status='confirmed' THEN b.amount ELSE 0 END), 0) as total_billed,
                    COALESCE(SUM(CASE WHEN b.status='draft' THEN b.amount ELSE 0 END), 0) as total_draft,
                    (SELECT COALESCE(SUM(p2.amount), 0) FROM payments p2 WHERE p2.customer_id = c.id) as total_paid
                FROM customers c
                LEFT JOIN bills b ON b.customer_id = c.id
                WHERE c.name LIKE ?
                GROUP BY c.id
                ORDER BY c.name
            """, (f"%{keyword}%",)).fetchall()
        else:
            rows = conn.execute("""
                SELECT c.*,
                    COALESCE(SUM(CASE WHEN b.status='confirmed' THEN b.amount ELSE 0 END), 0) as total_billed,
                    COALESCE(SUM(CASE WHEN b.status='draft' THEN b.amount ELSE 0 END), 0) as total_draft,
                    (SELECT COALESCE(SUM(p2.amount), 0) FROM payments p2 WHERE p2.customer_id = c.id) as total_paid
                FROM customers c
                LEFT JOIN bills b ON b.customer_id = c.id
                GROUP BY c.id
                ORDER BY c.name
            """).fetchall()
        result = []
        for row in rows:
            d = dict(row)
            d["outstanding"] = round(d["total_billed"] - d["total_paid"], 2)
            result.append(d)
        return result


# ===== 异常检测记录 =====


def save_anomalies(anomalies: list[dict]) -> int:
    """保存异常检测结果"""
    with get_connection() as conn:
        saved = 0
        for a in anomalies:
            conn.execute("""
                INSERT INTO anomalies (bill_id, field, level, reason, suggestion)
                VALUES (?, ?, ?, ?, ?)
            """, (a.get("bill_id") or None, a.get("field", ""),
                  a.get("level", "info"), a.get("reason", ""),
                  a.get("suggestion", "")))
            saved += 1
        return saved


def get_anomalies(bill_id: int = None, level: str = None, limit: int = 50) -> list[dict]:
    """查询异常记录"""
    with get_connection() as conn:
        conditions = []
        params = []
        if bill_id:
            conditions.append("bill_id = ?")
            params.append(bill_id)
        if level:
            conditions.append("level = ?")
            params.append(level)
        where = (" WHERE " + " AND ".join(conditions)) if conditions else ""
        rows = conn.execute(f"""
            SELECT * FROM anomalies {where}
            ORDER BY created_at DESC LIMIT ?
        """, params + [limit]).fetchall()
        return [dict(row) for row in rows]


def get_anomaly_by_id(anomaly_id: int) -> dict | None:
    """查询单条异常记录"""
    with get_connection() as conn:
        row = conn.execute("SELECT * FROM anomalies WHERE id = ?", (anomaly_id,)).fetchone()
        return dict(row) if row else None


def delete_anomaly(anomaly_id: int) -> bool:
    """删除单条异常记录"""
    with get_connection() as conn:
        cur = conn.execute("DELETE FROM anomalies WHERE id = ?", (anomaly_id,))
        return cur.rowcount > 0


def cleanup_old_anomalies(days: int = 60):
    """自动清理超过指定天数的异常记录"""
    with get_connection() as conn:
        conn.execute(
            "DELETE FROM anomalies WHERE created_at < datetime('now', ?)",
            (f"-{days} days",)
        )


def delete_anomalies_by_level(level: str = None):
    """批量删除指定级别的异常记录"""
    with get_connection() as conn:
        if level:
            conn.execute("DELETE FROM anomalies WHERE level = ?", (level,))
        else:
            conn.execute("DELETE FROM anomalies")
        return conn.total_changes


# ===== 客户信用风控 =====


def get_or_create_credit(customer_id: int) -> dict:
    """获取客户信用记录，不存在则创建"""
    with get_connection() as conn:
        row = conn.execute(
            "SELECT * FROM customer_credit WHERE customer_id = ?",
            (customer_id,)
        ).fetchone()
        if row:
            return dict(row)
        conn.execute("""
            INSERT INTO customer_credit (customer_id, payment_type, risk_level, health_score)
            VALUES (?, 'unknown', 'normal', 0)
        """, (customer_id,))
        row = conn.execute(
            "SELECT * FROM customer_credit WHERE customer_id = ?",
            (customer_id,)
        ).fetchone()
        return dict(row) if row else {}


def save_credit_assessment(customer_id: int, assessment: dict) -> bool:
    """保存信用评估结果"""
    with get_connection() as conn:
        cur = conn.execute("SELECT id FROM customer_credit WHERE customer_id = ?", (customer_id,))
        exists = cur.fetchone()
        if not exists:
            conn.execute("""
                INSERT INTO customer_credit
                    (customer_id, payment_type, payment_confidence, risk_level,
                     risk_reason, health_score, credit_limit, current_balance,
                     last_assessed_at, assessed_by)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, date('now'), ?)
            """, (
                customer_id,
                assessment.get("payment_type", "unknown"),
                assessment.get("confidence", 0),
                assessment.get("risk_level", "normal"),
                assessment.get("risk_reason", ""),
                assessment.get("health_score", 0),
                assessment.get("credit_limit", 0),
                assessment.get("current_balance", 0),
                assessment.get("assessed_by", "system"),
            ))
        else:
            conn.execute("""
                UPDATE customer_credit SET
                    payment_type = ?, payment_confidence = ?, risk_level = ?,
                    risk_reason = ?, health_score = ?, credit_limit = ?,
                    current_balance = ?, last_assessed_at = date('now'),
                    assessed_by = ?
                WHERE customer_id = ?
            """, (
                assessment.get("payment_type", "unknown"),
                assessment.get("confidence", 0),
                assessment.get("risk_level", "normal"),
                assessment.get("risk_reason", ""),
                assessment.get("health_score", 0),
                assessment.get("credit_limit", 0),
                assessment.get("current_balance", 0),
                assessment.get("assessed_by", "system"),
                customer_id,
            ))
        return True


def get_all_credit(risk_level: str = None) -> list[dict]:
    """获取所有客户信用评估"""
    with get_connection() as conn:
        conditions = []
        params = []
        if risk_level:
            conditions.append("cc.risk_level = ?")
            params.append(risk_level)
        where = (" WHERE " + " AND ".join(conditions)) if conditions else ""
        rows = conn.execute(f"""
            SELECT cc.*, c.name as customer_name, c.phone, c.company
            FROM customer_credit cc
            JOIN customers c ON cc.customer_id = c.id
            {where}
            ORDER BY cc.risk_level ASC, cc.health_score DESC
        """, params).fetchall()
        return [dict(row) for row in rows]


def save_credit_history(customer_id: int, field: str,
                        old_value: str, new_value: str,
                        reason: str = "", operator: str = "system"):
    """记录信用变更历史"""
    with get_connection() as conn:
        conn.execute("""
            INSERT INTO credit_history (customer_id, field, old_value, new_value, reason, operator)
            VALUES (?, ?, ?, ?, ?, ?)
        """, (customer_id, field, str(old_value), str(new_value), reason, operator))


def get_credit_history(customer_id: int = None, limit: int = 50) -> list[dict]:
    """查询信用变更历史"""
    with get_connection() as conn:
        if customer_id:
            rows = conn.execute("""
                SELECT ch.*, c.name as customer_name
                FROM credit_history ch
                JOIN customers c ON ch.customer_id = c.id
                WHERE ch.customer_id = ?
                ORDER BY ch.created_at DESC LIMIT ?
            """, (customer_id, limit)).fetchall()
        else:
            rows = conn.execute("""
                SELECT ch.*, c.name as customer_name
                FROM credit_history ch
                JOIN customers c ON ch.customer_id = c.id
                ORDER BY ch.created_at DESC LIMIT ?
            """, (limit,)).fetchall()
        return [dict(row) for row in rows]


def get_customers_outstanding() -> list[dict]:
    """获取所有客户应收余额（含未入payment的draft账单）"""
    with get_connection() as conn:
        rows = conn.execute("""
            SELECT c.id as customer_id, c.name as customer_name,
                   COALESCE(SUM(b.amount), 0) as total_billed,
                   COALESCE(p.total_paid, 0) as total_paid,
                   ROUND(COALESCE(SUM(b.amount), 0) - COALESCE(p.total_paid, 0), 2) as outstanding
            FROM customers c
            LEFT JOIN bills b ON b.customer_id = c.id
            LEFT JOIN (
                SELECT customer_id, SUM(amount) as total_paid
                FROM payments GROUP BY customer_id
            ) p ON p.customer_id = c.id
            GROUP BY c.id
            HAVING total_billed > 0 OR total_paid > 0
            ORDER BY outstanding DESC
        """).fetchall()
        return [dict(row) for row in rows]
