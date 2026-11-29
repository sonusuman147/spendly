from calendar import monthrange
from contextlib import closing
from datetime import date, timedelta

from .db import get_db


def initialize_finance(cursor):
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS income (
            id INTEGER PRIMARY KEY,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            amount_cents INTEGER NOT NULL CHECK (amount_cents > 0),
            date TEXT NOT NULL,
            category TEXT NOT NULL DEFAULT 'Other Income',
            description TEXT NOT NULL
        )
    """)
    columns = {row["name"] for row in cursor.execute("PRAGMA table_info(income)")}
    if "category" not in columns:
        cursor.execute("ALTER TABLE income ADD COLUMN category TEXT NOT NULL DEFAULT 'Other Income'")
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS recurring_transactions (
            id INTEGER PRIMARY KEY,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            amount_cents INTEGER NOT NULL CHECK (amount_cents > 0),
            category TEXT NOT NULL,
            description TEXT NOT NULL,
            next_date TEXT NOT NULL,
            anchor_day INTEGER NOT NULL,
            kind TEXT NOT NULL CHECK (kind IN ('expense', 'income')),
            frequency TEXT NOT NULL CHECK (frequency IN ('weekly', 'monthly'))
        )
    """)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS auth_attempts (
            scope TEXT NOT NULL,
            client TEXT NOT NULL,
            bucket INTEGER NOT NULL,
            attempts INTEGER NOT NULL,
            PRIMARY KEY (scope, client, bucket)
        )
    """)
    for statement in (
        "CREATE INDEX IF NOT EXISTS income_user_date ON income(user_id, date DESC, id DESC)",
        "CREATE INDEX IF NOT EXISTS recurring_user_date ON recurring_transactions(user_id, next_date)",
        "CREATE INDEX IF NOT EXISTS recurring_due_date ON recurring_transactions(next_date, id)",
        "CREATE INDEX IF NOT EXISTS expenses_user_date ON expenses(user_id, date DESC, created_at DESC)",
        "CREATE INDEX IF NOT EXISTS expenses_user_category_date ON expenses(user_id, category, date)",
        "CREATE INDEX IF NOT EXISTS activities_user_date ON activities(user_id, created_at DESC, id DESC)",
        "CREATE INDEX IF NOT EXISTS auth_attempts_bucket ON auth_attempts(bucket)",
    ):
        cursor.execute(statement)


def income_entries(user_id, limit=None, offset=0):
    query = "SELECT * FROM income WHERE user_id = ? ORDER BY date DESC, id DESC"
    with closing(get_db()) as db:
        if limit is None:
            return db.execute(query, (user_id,)).fetchall()
        return db.execute(query + " LIMIT ? OFFSET ?", (user_id, limit, offset)).fetchall()


def income_total(user_id, start_date=None, end_date=None):
    filters = ["user_id = ?"]
    params = [user_id]
    if start_date:
        filters.append("date >= ?")
        params.append(start_date)
    if end_date:
        filters.append("date <= ?")
        params.append(end_date)
    with closing(get_db()) as db:
        return db.execute(
            "SELECT COALESCE(SUM(amount_cents), 0) FROM income WHERE " + " AND ".join(filters),
            params,
        ).fetchone()[0]


def save_income(user_id, amount_cents, posted_date, description, entry_id=None, category="Other Income"):
    with closing(get_db()) as db, db:
        if entry_id is None:
            db.execute(
                "INSERT INTO income (user_id, amount_cents, date, description, category) VALUES (?, ?, ?, ?, ?)",
                (user_id, amount_cents, posted_date, description, category),
            )
            return True
        result = db.execute(
            "UPDATE income SET amount_cents = ?, date = ?, description = ?, category = ? WHERE id = ? AND user_id = ?",
            (amount_cents, posted_date, description, category, entry_id, user_id),
        )
        return bool(result.rowcount)


def delete_income(user_id, entry_id):
    with closing(get_db()) as db, db:
        return bool(db.execute("DELETE FROM income WHERE id = ? AND user_id = ?", (entry_id, user_id)).rowcount)


def recurring_rules(user_id):
    with closing(get_db()) as db:
        return db.execute(
            "SELECT * FROM recurring_transactions WHERE user_id = ? ORDER BY next_date, id", (user_id,)
        ).fetchall()


def save_recurring(user_id, amount_cents, first_date, description, category, frequency, rule_id=None, *, kind="expense"):
    fields = (amount_cents, first_date.isoformat(), first_date.day, description, category, frequency, kind)
    with closing(get_db()) as db, db:
        if rule_id is None:
            db.execute(
                "INSERT INTO recurring_transactions "
                "(amount_cents, next_date, anchor_day, description, category, frequency, kind, user_id) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (*fields, user_id),
            )
            return True
        result = db.execute(
            "UPDATE recurring_transactions SET amount_cents = ?, "
            "anchor_day = CASE WHEN next_date = ? THEN anchor_day ELSE ? END, next_date = ?, "
            "description = ?, category = ?, frequency = ?, kind = ? WHERE user_id = ? AND id = ? "
            "AND next_date <= ?",
            (amount_cents, fields[1], first_date.day, fields[1], description, category, frequency, kind,
             user_id, rule_id, fields[1]),
        )
        return bool(result.rowcount)


def delete_recurring(user_id, rule_id):
    with closing(get_db()) as db, db:
        return bool(db.execute(
            "DELETE FROM recurring_transactions WHERE id = ? AND user_id = ?", (rule_id, user_id)
        ).rowcount)


def next_occurrence(current, frequency, anchor_day):
    if frequency == "weekly":
        return current + timedelta(days=7)
    year = current.year + (current.month == 12)
    month = current.month % 12 + 1
    return date(year, month, min(anchor_day, monthrange(year, month)[1]))


def post_due_transactions(today, user_id=None, limit=250):
    """Atomically post due items to the income or expense ledger."""
    with closing(get_db()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        query = "SELECT * FROM recurring_transactions WHERE next_date <= ?"
        params = [today.isoformat()]
        if user_id is not None:
            query += " AND user_id = ?"
            params.append(user_id)
        count = 0
        while count < limit:
            rule = db.execute(query + " ORDER BY next_date, id LIMIT 1", params).fetchone()
            if rule is None:
                break
            owner = rule["user_id"]
            posted = rule["next_date"]
            if rule["kind"] == "income":
                category = rule["category"] or "Other Income"
                if not db.execute("SELECT 1 FROM categories WHERE user_id = ? AND name = ? AND kind = 'income'",
                                  (owner, category)).fetchone():
                    category = "Other Income"
                db.execute(
                    "INSERT INTO income (user_id, amount_cents, date, description, category) VALUES (?, ?, ?, ?, ?)",
                    (owner, rule["amount_cents"], posted, rule["description"], category),
                )
            else:
                post_scheduled_expense(db, rule)
            upcoming = next_occurrence(date.fromisoformat(posted), rule["frequency"], rule["anchor_day"])
            db.execute("UPDATE recurring_transactions SET next_date = ? WHERE id = ?", (
                upcoming.isoformat(), rule["id"],
            ))
            count += 1
        return count


def post_scheduled_expense(db, rule):
    owner = rule["user_id"]
    category = rule["category"]
    if not db.execute(
        "SELECT 1 FROM categories WHERE user_id = ? AND name = ? AND kind = 'expense'", (owner, category)
    ).fetchone():
        category = "Other"
    amount = rule["amount_cents"] / 100
    description = rule["description"]
    expense_id = db.execute(
        "INSERT INTO expenses (user_id, amount, category, date, description) VALUES (?, ?, ?, ?, ?)",
        (owner, amount, category, rule["next_date"], description),
    ).lastrowid
    db.execute(
        "INSERT INTO activities (user_id, action, expense_id, category, description, amount) "
        "VALUES (?, 'added', ?, ?, ?, ?)",
        (owner, expense_id, category, description, amount),
    )
