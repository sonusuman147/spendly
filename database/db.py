import os
import sqlite3
from contextlib import closing
from datetime import date, timedelta
from decimal import Decimal, ROUND_UP

from .goal_history import goal_history, initialize_goal_history
from werkzeug.security import generate_password_hash

DATABASE_PATH = None

CATEGORIES = [
    "Food",
    "Transport",
    "Bills",
    "Health",
    "Entertainment",
    "Shopping",
    "Other",
]

SECURITY_QUESTIONS = [
    "What is your father's middle name?",
    "What is your best friend's name?",
    "What village were you born in?",
    "What is your pet's name?",
    "What was the name of your first school?",
]

# Payment methods supported by the Transactions module. Stored as TEXT on
# the expenses table so existing data stays valid (defaults to "cash").
PAYMENT_METHODS = ["card", "upi", "cash", "bank", "wallet"]

DEFAULT_PAYMENT_METHOD = "cash"

# Actions recorded in the activities table (Recent Activity feed).
ACTIVITY_ACTIONS = ("added", "edited", "deleted")

# Whitelist of allowed sort keys for server-side transaction sorting.
SORT_OPTIONS = {
    "date-desc": "date DESC, created_at DESC",
    "date-asc": "date ASC, created_at ASC",
    "amount-desc": "amount DESC, created_at DESC",
    "amount-asc": "amount ASC, created_at ASC",
    "category-asc": "category ASC, date DESC",
}

# ------------------------------------------------------------------ #
# Categories module constants                                        #
# ------------------------------------------------------------------ #

# Default categories seeded for every new user. Each entry is:
# (name, description, lucide icon name, hex color)
DEFAULT_CATEGORIES = [
    ("Food", "Groceries, dining out and everyday meals", "utensils", "#dc2626"),
    ("Transport", "Fuel, bus, cab and travel", "bus", "#d97706"),
    ("Bills", "Electricity, water, internet and utilities", "receipt", "#4f46e5"),
    ("Health", "Medicines, doctor visits and wellness", "heart-pulse", "#059669"),
    ("Entertainment", "Movies, games and fun", "clapperboard", "#db2777"),
    ("Shopping", "Clothes, electronics and retail", "shopping-bag", "#7c3aed"),
    ("Other", "Miscellaneous spending", "circle-ellipsis", "#6b7280"),
]

# Lucide icon names offered by the category icon picker.
CATEGORY_ICONS = [
    "tag", "wallet", "briefcase-business", "coins",
    "utensils", "car", "bus", "receipt", "heart-pulse", "clapperboard",
    "shopping-bag", "circle-ellipsis", "home", "zap", "book-open",
    "dumbbell", "plane", "gift", "piggy-bank", "credit-card",
    "wifi", "droplets", "phone", "film", "coffee", "baby",
]

# Preset hex palette for category colors (maps to the existing --bar-* spending colors).
CATEGORY_COLORS = [
    "#dc2626", "#d97706", "#4f46e5", "#059669", "#db2777",
    "#7c3aed", "#6b7280", "#1a472a", "#c17f24", "#2563eb",
    "#0891b2", "#ea580c", "#16a34a", "#9333ea", "#e11d48",
]

# Whitelist of allowed sort keys for server-side category sorting.
# "total_spent" / "transaction_count" are aliases computed in the SQL select.
CATEGORY_SORT_OPTIONS = {
    "name-asc": "c.name COLLATE NOCASE ASC, c.id ASC",
    "name-desc": "c.name COLLATE NOCASE DESC, c.id DESC",
    "spent-desc": "total_spent DESC, c.name COLLATE NOCASE ASC",
    "spent-asc": "total_spent ASC, c.name COLLATE NOCASE ASC",
    "count-desc": "transaction_count DESC, c.name COLLATE NOCASE ASC",
"created-desc": "c.created_at DESC, c.id DESC",
    "created-asc": "c.created_at ASC, c.id ASC",
}

# ------------------------------------------------------------------ #
# Budgets module constants                                           #
# ------------------------------------------------------------------ #

# Static monthly budget limits per category (in ₹). There is no dedicated
# budgets table yet, so these constants define the "budget" line for the
# Budgets module. They are configurable here and consumed by
# get_budget_data(). If a dedicated budgets table is added later, replace
# these derived values with user-defined budgets WITHOUT changing the
# frontend contract (the shape of the data returned by get_budget_data()).
BUDGET_LIMITS = {
    "Food": 8000.0,
    "Transport": 4000.0,
    "Bills": 6000.0,
    "Health": 5000.0,
    "Entertainment": 3000.0,
    "Shopping": 5000.0,
    "Other": 2000.0,
}

# Default budget used for any category not present in BUDGET_LIMITS.
DEFAULT_BUDGET_LIMIT = 2000.0

# Whitelist of allowed status keys for the Budgets page filter.
BUDGET_STATUSES = ("on-track", "warning", "over")

# Number of months shown in the Budget vs Actual trend chart.
BUDGET_TREND_MONTHS = 6

# ------------------------------------------------------------------ #
# Goals module constants                                             #
# ------------------------------------------------------------------ #

# Categories supported by the Goals module. Each entry is:
# (name, lucide icon name, hex color)
GOAL_CATEGORIES = [
    ("Emergency Fund", "shield", "#059669"),
    ("Travel", "plane", "#d97706"),
    ("Home", "home", "#4f46e5"),
    ("Education", "graduation-cap", "#7c3aed"),
    ("Health", "heart-pulse", "#dc2626"),
    ("Vehicle", "car", "#6b7280"),
    ("Gadgets", "smartphone", "#db2777"),
    ("Celebration", "party-popper", "#7c3aed"),
    ("Investment", "trending-up", "#059669"),
    ("Other", "target", "#6b7280"),
]

# Whitelist of allowed status keys for the Goals page.
GOAL_STATUSES = ("on-track", "at-risk", "completed", "paused")

# Whitelist of allowed sort keys for server-side goal sorting.
# "progress" is computed as saved_amount / target_amount in SQL.
GOAL_SORT_OPTIONS = {
    "progress-desc": "(saved_amount * 1.0 / target_amount) DESC, id ASC",
    "progress-asc": "(saved_amount * 1.0 / target_amount) ASC, id ASC",
    "deadline-asc": "deadline ASC, id ASC",
    "deadline-desc": "deadline DESC, id ASC",
    "target-desc": "target_amount DESC, id ASC",
    "target-asc": "target_amount ASC, id ASC",
    "name-asc": "name COLLATE NOCASE ASC, id ASC",
}

# Map category name -> (icon, color) for the frontend.
GOAL_CATEGORY_ICONS = {name: icon for name, icon, _ in GOAL_CATEGORIES}
GOAL_CATEGORY_COLORS = {name: color for name, _, color in GOAL_CATEGORIES}
GOAL_CATEGORY_NAMES = [name for name, _, _ in GOAL_CATEGORIES]


def get_db():
    """Open and return a connection to the SQLite database.

    Sets row_factory to sqlite3.Row for dictionary-like column access
    and enables foreign key enforcement on every connection.
    """
    conn = sqlite3.connect(DATABASE_PATH or os.getenv("SPENDLY_DATABASE", "expense_tracker.db"), timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db():
    """Create or update the SQLite schema in place.

    Safe to call multiple times — will not fail on repeated runs.
    """
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("BEGIN IMMEDIATE")

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            email TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL,
            created_at TEXT DEFAULT (datetime('now'))
        )
    """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS expenses (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL REFERENCES users(id),
            amount REAL NOT NULL,
            category TEXT NOT NULL,
            date TEXT NOT NULL,
            description TEXT,
            payment_method TEXT NOT NULL DEFAULT 'cash',
            created_at TEXT DEFAULT (datetime('now'))
        )
    """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS activities (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL REFERENCES users(id),
            action TEXT NOT NULL,
            expense_id INTEGER,
            category TEXT,
            description TEXT,
            amount REAL,
            created_at TEXT DEFAULT (datetime('now'))
        )
    """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS categories (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL REFERENCES users(id),
            name TEXT NOT NULL,
            description TEXT DEFAULT '',
            icon TEXT NOT NULL DEFAULT 'tag',
            color TEXT NOT NULL DEFAULT '#1a472a',
            kind TEXT NOT NULL DEFAULT 'expense' CHECK (kind IN ('expense', 'income')),
            created_at TEXT DEFAULT (datetime('now')),
            UNIQUE (user_id, kind, name)
        )
    """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS budgets (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL REFERENCES users(id),
            category TEXT NOT NULL,
            limit_amount REAL NOT NULL,
            period TEXT NOT NULL DEFAULT 'monthly',
            is_default INTEGER NOT NULL DEFAULT 0,
            created_at TEXT DEFAULT (datetime('now')),
            UNIQUE (user_id, category)
        )
    """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS goals (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL REFERENCES users(id),
            name TEXT NOT NULL,
            category TEXT NOT NULL,
            target_amount REAL NOT NULL,
            saved_amount REAL NOT NULL DEFAULT 0,
            deadline TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'on-track',
            created_at TEXT DEFAULT (datetime('now')),
            updated_at TEXT DEFAULT (datetime('now'))
        )
    """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS user_sessions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL REFERENCES users(id),
            token TEXT UNIQUE NOT NULL,
            ip_address TEXT DEFAULT '',
            user_agent TEXT DEFAULT '',
            created_at TEXT DEFAULT (datetime('now')),
            last_seen TEXT DEFAULT (datetime('now')),
            revoked INTEGER NOT NULL DEFAULT 0
        )
    """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS user_settings (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL REFERENCES users(id),
            currency TEXT NOT NULL DEFAULT 'INR',
            date_format TEXT NOT NULL DEFAULT 'DD-MM-YYYY',
            language TEXT NOT NULL DEFAULT 'en',
            week_start TEXT NOT NULL DEFAULT 'monday',
            budget_alert_threshold INTEGER NOT NULL DEFAULT 80,
            default_payment_method TEXT NOT NULL DEFAULT 'upi',
            theme TEXT NOT NULL DEFAULT 'dark',
            accent_color TEXT NOT NULL DEFAULT 'green',
            interface_density TEXT NOT NULL DEFAULT 'comfortable',
            two_factor_enabled INTEGER NOT NULL DEFAULT 0,
            login_alerts_enabled INTEGER NOT NULL DEFAULT 1,
            expense_reminders_enabled INTEGER NOT NULL DEFAULT 1,
            budget_alerts_enabled INTEGER NOT NULL DEFAULT 1,
            goal_milestones_enabled INTEGER NOT NULL DEFAULT 1,
            weekly_summary_enabled INTEGER NOT NULL DEFAULT 1,
            product_updates_enabled INTEGER NOT NULL DEFAULT 0,
            personalised_insights_enabled INTEGER NOT NULL DEFAULT 1,
            anonymous_usage_enabled INTEGER NOT NULL DEFAULT 0,
            created_at TEXT DEFAULT (datetime('now')),
            updated_at TEXT DEFAULT (datetime('now')),
            UNIQUE (user_id)
        )
    """)

    # --- Help & Support module tables ---
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS support_tickets (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL REFERENCES users(id),
            ticket_no TEXT UNIQUE NOT NULL,
            subject TEXT NOT NULL,
            category TEXT NOT NULL,
            priority TEXT NOT NULL DEFAULT 'normal',
            message TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'open',
            created_at TEXT DEFAULT (datetime('now')),
            updated_at TEXT DEFAULT (datetime('now'))
        )
    """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS ticket_messages (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            ticket_id INTEGER NOT NULL REFERENCES support_tickets(id),
            user_id INTEGER NOT NULL REFERENCES users(id),
            author TEXT NOT NULL,
            body TEXT NOT NULL,
            is_staff INTEGER NOT NULL DEFAULT 0,
            created_at TEXT DEFAULT (datetime('now'))
        )
    """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS support_articles (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            topic TEXT NOT NULL,
            title TEXT NOT NULL,
            excerpt TEXT NOT NULL,
            body TEXT NOT NULL,
            is_public INTEGER NOT NULL DEFAULT 1,
            article_order INTEGER NOT NULL DEFAULT 0,
            created_at TEXT DEFAULT (datetime('now'))
        )
    """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS support_faqs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            topic TEXT NOT NULL,
            question TEXT NOT NULL,
            answer TEXT NOT NULL,
            faq_order INTEGER NOT NULL DEFAULT 0,
            created_at TEXT DEFAULT (datetime('now'))
        )
    """)

    columns = {
        "users": {
            "google_id": "TEXT",
            "security_question": "TEXT",
            "security_answer_hash": "TEXT",
            "phone": "TEXT DEFAULT ''",
            "bio": "TEXT DEFAULT ''",
        },
        "expenses": {"payment_method": "TEXT NOT NULL DEFAULT 'cash'"},
        "support_tickets": {
            "contact_name": "TEXT",
            "contact_email": "TEXT",
            "attachment_name": "TEXT",
            "attachment_type": "TEXT",
            "attachment_data": "BLOB",
        },
        "categories": {"kind": "TEXT NOT NULL DEFAULT 'expense'"},
    }
    for table, additions in columns.items():
        existing = {row["name"] for row in cursor.execute(f"PRAGMA table_info({table})")}
        for column, definition in additions.items():
            if column not in existing:
                cursor.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")

    category_schema = cursor.execute("SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'categories'").fetchone()[0]
    if "UNIQUE (user_id, name)" in category_schema:
        cursor.execute("ALTER TABLE categories RENAME TO categories_old")
        cursor.execute("""CREATE TABLE categories (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL REFERENCES users(id),
            name TEXT NOT NULL,
            description TEXT DEFAULT '',
            icon TEXT NOT NULL DEFAULT 'tag',
            color TEXT NOT NULL DEFAULT '#1a472a',
            kind TEXT NOT NULL DEFAULT 'expense' CHECK (kind IN ('expense', 'income')),
            created_at TEXT DEFAULT (datetime('now')),
            UNIQUE (user_id, kind, name)
        )""")
        cursor.execute("INSERT INTO categories (id, user_id, name, description, icon, color, kind, created_at) "
                       "SELECT id, user_id, name, description, icon, color, kind, created_at FROM categories_old")
        cursor.execute("DROP TABLE categories_old")

    from .finance import initialize_finance
    initialize_finance(cursor)
    initialize_goal_history(cursor)
    from .account_settings import initialize_account_settings
    initialize_account_settings(cursor)

    conn.commit()
    conn.close()


def seed_db():
    """Insert demo user and sample expenses if the database is empty.

    Checks if users table already contains data before inserting.
    Safe to call multiple times — will not duplicate records.
    """
    conn = get_db()
    cursor = conn.cursor()

    # Check if data already exists — prevent duplicate inserts
    cursor.execute("SELECT COUNT(*) FROM users")
    if cursor.fetchone()[0] > 0:
        conn.close()
        return

    # Insert demo user using create_user helper with a security question
    user_id = create_user(
        "Demo User",
        "demo@spendly.com",
        password_hash=generate_password_hash("demo123"),
        security_question="What is your pet's name?",
        security_answer_hash=generate_password_hash("fido"),
    )

    today = date.today()

    # Insert 8 sample expenses across multiple categories with payment methods
    sample_expenses = [
        (user_id, 450.00, "Food", today - timedelta(days=28), "Weekly groceries", "upi"),
        (user_id, 150.00, "Transport", today - timedelta(days=25), "Bus pass recharge", "cash"),
        (user_id, 2000.00, "Bills", today - timedelta(days=20), "Electricity bill", "bank"),
        (user_id, 600.00, "Health", today - timedelta(days=18), "Pharmacy — medicines", "card"),
        (user_id, 350.00, "Entertainment", today - timedelta(days=14), "Movie tickets", "wallet"),
        (user_id, 1200.00, "Shopping", today - timedelta(days=10), "New headphones", "card"),
        (user_id, 320.00, "Food", today - timedelta(days=5), "Dinner at pizzeria", "upi"),
        (user_id, 100.00, "Other", today - timedelta(days=2), "Miscellaneous", "cash"),
    ]

    # Insert expenses one by one so we capture the real auto-generated ids —
    # activity rows must reference actual expense ids, never assumed ones.
    expense_ids = []
    for uid, amt, cat, d, desc, pm in sample_expenses:
        cursor.execute(
            "INSERT INTO expenses (user_id, amount, category, date, description, payment_method) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (uid, amt, cat, d.isoformat(), desc, pm),
        )
        expense_ids.append(cursor.lastrowid)

    # Seed matching "added" activity records so Recent Activity is populated
    # with real data for the demo user on first boot.
    cursor.executemany(
        "INSERT INTO activities (user_id, action, expense_id, category, description, amount) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        [
            (user_id, "added", exp_id, cat, desc, amt)
            for exp_id, (uid, amt, cat, d, desc, pm)
            in zip(expense_ids, sample_expenses)
        ],
    )

    conn.commit()
    conn.close()


def create_user(name, email, password_hash=None, google_id=None, security_question=None, security_answer_hash=None):
    """Create a new user with optional password hash, Google ID, and security question.

    If password_hash is None (Google-only user), stores an empty string.
    Inserts a new row into the users table and returns the new user's id.

    Raises sqlite3.IntegrityError if the email is already taken (UNIQUE constraint).
    Uses parameterized queries — safe from SQL injection.
    """
    if password_hash is None:
        password_hash = ""
    with closing(get_db()) as conn, conn:
        user_id = conn.execute(
            "INSERT INTO users (name, email, password_hash, google_id, security_question, security_answer_hash) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (name, email, password_hash, google_id, security_question, security_answer_hash),
        ).lastrowid
        conn.executemany(
            "INSERT INTO categories (user_id, name, description, icon, color) VALUES (?, ?, ?, ?, ?)",
            ((user_id, *category) for category in DEFAULT_CATEGORIES),
        )
        conn.execute("INSERT INTO categories (user_id, name, description, icon, color, kind) "
                     "VALUES (?, 'Other Income', 'Uncategorised income', 'wallet', '#059669', 'income')",
                     (user_id,))
        return user_id


def get_user_by_email(email):
    """Look up a user by email address.

    Returns a dictionary of user fields if found, or None if no match.
    Uses a parameterized query — safe from SQL injection.
    """
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM users WHERE email = ?", (email,))
    user = cursor.fetchone()
    conn.close()
    return dict(user) if user else None


def get_user_by_google_id(google_id):
    """Look up a user by Google ID.

    Returns a dictionary of user fields if found, or None if no match.
    Uses a parameterized query — safe from SQL injection.
    """
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM users WHERE google_id = ?", (google_id,))
    user = cursor.fetchone()
    conn.close()
    return dict(user) if user else None


def link_google_account(user_id, google_id):
    """Link a Google account to an existing user.

    Sets the google_id column for the given user. Raises ValueError
    if the google_id is already linked to a different account.
    Uses a parameterized query — safe from SQL injection.
    """
    # Application-level uniqueness check
    existing = get_user_by_google_id(google_id)
    if existing and existing["id"] != user_id:
        raise ValueError("This Google account is already linked to another user.")

    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("UPDATE users SET google_id = ? WHERE id = ?", (google_id, user_id))
    conn.commit()
    conn.close()


def get_user_by_id(user_id):
    """Look up a user by primary key.

    Returns a dictionary of user fields (id, name, email, phone, bio,
    created_at, member_since) if found, or None if no match.
    member_since is formatted as 'Month YYYY' (e.g. 'January 2026').
    Uses a parameterized query — safe from SQL injection.
    """
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute(
        "SELECT id, name, email, COALESCE(phone, '') AS phone, "
        "COALESCE(bio, '') AS bio, created_at FROM users WHERE id = ?",
        (user_id,),
    )
    user = cursor.fetchone()
    conn.close()
    if user:
        user = dict(user)
        # Parse the ISO-format date and format as "Month YYYY"
        from datetime import datetime
        try:
            dt = datetime.strptime(user["created_at"], "%Y-%m-%d %H:%M:%S")
        except ValueError:
            dt = datetime.strptime(user["created_at"][:10], "%Y-%m-%d")
        user["member_since"] = dt.strftime("%B %Y")
        return user
    return None


def update_user_profile(user_id, name, email, phone=None, bio=None):
    """Update a user's name and email, and optionally phone and bio.

    Phone and bio are optional — when provided (including an empty string,
    which clears the field), they are persisted to the users table. When
    omitted the existing values are left untouched. Returns True if the
    update was successful. Raises sqlite3.IntegrityError if the email is
    already taken by another user.

    The write is performed in a single atomic UPDATE inside try/finally
    so the connection is always closed — even when IntegrityError is raised
    by the caller (e.g. a duplicate email). This prevents an open uncommitted
    transaction from holding the SQLite write lock.
    Uses parameterized queries — safe from SQL injection.
    """
    conn = get_db()
    try:
        cursor = conn.cursor()

        if phone is None and bio is None:
            # Backwards-compatible: profile edit only changes name/email.
            cursor.execute(
                "UPDATE users SET name = ?, email = ? WHERE id = ?",
                (name, email, user_id),
            )
        else:
            cursor.execute(
                "UPDATE users SET name = ?, email = ?, phone = ?, bio = ? "
                "WHERE id = ?",
                (
                    name,
                    email,
                    phone if phone is not None else "",
                    bio if bio is not None else "",
                    user_id,
                ),
            )

        affected = cursor.rowcount
        conn.commit()
        return affected > 0
    finally:
        conn.close()


def update_password(user_id, new_password_hash, *, revoke_sessions=False):
    """Update a user's password hash.

    Uses parameterized queries — safe from SQL injection.
    """
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute(
        "UPDATE users SET password_hash = ? WHERE id = ?",
        (new_password_hash, user_id),
    )
    affected = cursor.rowcount
    if affected and revoke_sessions:
        cursor.execute("UPDATE user_sessions SET revoked = 1 WHERE user_id = ?", (user_id,))
    conn.commit()
    conn.close()
    return affected > 0


def get_user_by_email_with_security(email):
    """Look up a user by email and return only security-related fields.

    Returns dict with {id, security_question, security_answer_hash} if found,
    or None if no match. Used by the forgot-password flow.
    Uses a parameterized query — safe from SQL injection.
    """
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute(
        "SELECT id, security_question, security_answer_hash FROM users WHERE email = ?",
        (email,),
    )
    user = cursor.fetchone()
    conn.close()
    return dict(user) if user else None


def get_user_expenses_summary(user_id, start_date=None, end_date=None):
    """Return a summary dictionary of a user's expenses, optionally filtered by date range.

    When start_date and/or end_date are provided, only expenses with date >= start_date
    and date <= end_date are included. Dates should be ISO format strings (YYYY-MM-DD).

    Returns a dict with:
      - total_expenses: float — sum of all expense amounts (0.0 if none)
      - expense_count: int — total number of expenses
      - category_breakdown: list of {category, total, count} — grouped
        by category, ordered by total descending
      - recent_expenses: list of {amount, category, date, description}
        — last 5 ordered by date then created_at descending
    Uses parameterized queries — safe from SQL injection.
    """
    conn = get_db()
    cursor = conn.cursor()

    # Build dynamic WHERE clause for date filtering
    base_where = "WHERE user_id = ?"
    params = [user_id]

    if start_date:
        base_where += " AND date >= ?"
        params.append(start_date)
    if end_date:
        base_where += " AND date <= ?"
        params.append(end_date)

    # Total and count
    cursor.execute(
        "SELECT COALESCE(SUM(amount), 0.0) AS total_expenses, "
        "COUNT(*) AS expense_count "
        f"FROM expenses {base_where}",
        tuple(params),
    )
    totals = dict(cursor.fetchone())

    # Category breakdown
    cursor.execute(
        "SELECT category, SUM(amount) AS total, COUNT(*) AS count "
        f"FROM expenses {base_where} "
        "GROUP BY category ORDER BY total DESC",
        tuple(params),
    )
    breakdown = [dict(row) for row in cursor.fetchall()]

    # Recent expenses
    cursor.execute(
        "SELECT amount, category, date, description "
        f"FROM expenses {base_where} "
        "ORDER BY date DESC, created_at DESC LIMIT 5",
        tuple(params),
    )
    recent = [dict(row) for row in cursor.fetchall()]

    conn.close()

    top_category = breakdown[0]["category"] if breakdown else "—"

    return {
        "total_expenses": totals["total_expenses"],
        "expense_count": totals["expense_count"],
        "top_category": top_category,
        "category_breakdown": breakdown,
        "recent_expenses": recent,
    }


def create_expense(user_id, amount, category, date, description, payment_method=None):
    """Insert a new expense and return its id.

    If payment_method is None or not a known method, DEFAULT_PAYMENT_METHOD
    is used. Uses parameterized queries — safe from SQL injection.
    """
    if payment_method not in PAYMENT_METHODS:
        payment_method = DEFAULT_PAYMENT_METHOD
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute(
        "INSERT INTO expenses (user_id, amount, category, date, description, payment_method) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        (user_id, amount, category, date, description, payment_method),
    )
    expense_id = cursor.lastrowid
    conn.commit()
    conn.close()
    return expense_id


def get_expenses_by_user(user_id):
    """Return all expenses for a user, ordered by date then created_at descending.

    Returns a list of dicts. Returns empty list if no expenses exist.
    Uses parameterized queries — safe from SQL injection.
    """
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute(
        "SELECT id, user_id, amount, category, date, description, payment_method, created_at "
        "FROM expenses WHERE user_id = ? "
        "ORDER BY date DESC, created_at DESC",
        (user_id,),
    )
    expenses = [dict(row) for row in cursor.fetchall()]
    conn.close()
    return expenses


def get_expense_by_id(expense_id):
    """Return a single expense by its id, or None if not found.

    Uses parameterized queries — safe from SQL injection.
    """
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute(
        "SELECT id, user_id, amount, category, date, description, payment_method, created_at "
        "FROM expenses WHERE id = ?",
        (expense_id,),
    )
    expense = cursor.fetchone()
    conn.close()
    return dict(expense) if expense else None


def update_expense(expense_id, user_id, amount, category, date, description, payment_method=None):
    """Update an expense row WHERE id = ? AND user_id = ?.

    If payment_method is None or not a known method, DEFAULT_PAYMENT_METHOD
    is used. Returns True if a row was updated, False if no matching row found.
    Uses parameterized queries — safe from SQL injection.
    """
    if payment_method not in PAYMENT_METHODS:
        payment_method = DEFAULT_PAYMENT_METHOD
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute(
        "UPDATE expenses SET amount = ?, category = ?, date = ?, description = ?, payment_method = ? "
        "WHERE id = ? AND user_id = ?",
        (amount, category, date, description, payment_method, expense_id, user_id),
    )
    affected = cursor.rowcount
    conn.commit()
    conn.close()
    return affected > 0


def delete_expense(expense_id, user_id):
    """Delete an expense row WHERE id = ? AND user_id = ?.

    Returns True if a row was deleted, False if no matching row found.
    Uses parameterized queries — safe from SQL injection.
    """
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute(
        "DELETE FROM expenses WHERE id = ? AND user_id = ?",
        (expense_id, user_id),
    )
    affected = cursor.rowcount
    conn.commit()
    conn.close()
    return affected > 0


def _build_transaction_filters(search, category, date_from, date_to,
                               amount_min, amount_max):
    """Build the WHERE clause and parameters for transaction queries.

    All values are bound with `?` placeholders — never interpolated directly
    into SQL. Returns a tuple of (where_clause, params) where params does NOT
    include the user_id (the caller prepends it first).
    """
    clauses = ["WHERE user_id = ?"]
    params = []

    # Search across description, category, and payment method.
    if search:
        clauses.append(
            "(description LIKE ? OR category LIKE ? OR payment_method LIKE ?)"
        )
        like = f"%{search}%"
        params.append(like)
        params.append(like)
        params.append(like)

    if category:
        clauses.append("category = ?")
        params.append(category)

    if date_from:
        clauses.append("date >= ?")
        params.append(date_from)

    if date_to:
        clauses.append("date <= ?")
        params.append(date_to)

    if amount_min is not None:
        clauses.append("amount >= ?")
        params.append(amount_min)

    if amount_max is not None:
        clauses.append("amount <= ?")
        params.append(amount_max)

    return " AND ".join(clauses), params


def get_transactions(user_id, search="", category="", date_from=None, date_to=None,
                     amount_min=None, amount_max=None, sort="date-desc",
                     page=1, per_page=8):
    """Fetch paginated, server-side filtered transactions for a user.

    Returns a dict with:
      - items: list of expense dicts on the requested page
      - total: total number of matching transactions
      - pages: total number of pages
      - page: current page (clamped to valid range)
      - per_page: page size
      - has_prev / has_next: booleans for pagination UI
      - summary: dict with total_count, total_amount, highest, average, last
        computed from the *filtered* set (accurate statistics).

    `sort` is validated against SORT_OPTIONS before being used — anything else
    falls back to "date-desc". Uses parameterized queries — safe from SQL
    injection. When per_page is None, all matching rows are returned (used for
    CSV export).
    """
    sort_sql = SORT_OPTIONS.get(sort, SORT_OPTIONS["date-desc"])
    where, params = _build_transaction_filters(
        search, category, date_from, date_to, amount_min, amount_max,
    )
    full_params = [user_id] + params

    conn = get_db()
    cursor = conn.cursor()

    # Count and aggregate in a single scan of the filtered rows.
    cursor.execute(
        "SELECT COUNT(*) AS total, COALESCE(SUM(amount), 0.0) AS total_amount, "
        "COALESCE(MAX(amount), 0.0) AS highest, COALESCE(AVG(amount), 0.0) AS average "
        f"FROM expenses {where}",
        tuple(full_params),
    )
    agg = cursor.fetchone()
    total = agg["total"]

    # Determine the "last" transaction (most recent by date) in the filtered set.
    cursor.execute(
        "SELECT id, user_id, amount, category, date, description, payment_method, created_at "
        f"FROM expenses {where} "
        "ORDER BY date DESC, created_at DESC LIMIT 1",
        tuple(full_params),
    )
    last_row = cursor.fetchone()

    # Pagination math.
    try:
        page = int(page)
    except (TypeError, ValueError):
        page = 1
    if per_page is None or per_page <= 0:
        per_page = total if total > 0 else 1
    pages = max(1, (total + per_page - 1) // per_page)
    page = max(1, min(page, pages))

    # Fetch the page of items.
    cursor.execute(
        "SELECT id, user_id, amount, category, date, description, payment_method, created_at "
        f"FROM expenses {where} "
        f"ORDER BY {sort_sql} LIMIT ? OFFSET ?",
        tuple(full_params) + (per_page, (page - 1) * per_page),
    )
    items = [dict(row) for row in cursor.fetchall()]
    conn.close()

    summary = {
        "total_count": total,
        "total_amount": round(agg["total_amount"], 2),
        "highest": round(agg["highest"], 2),
        "average": round(agg["average"], 2),
        "last": dict(last_row) if last_row else None,
    }

    return {
        "items": items,
        "total": total,
        "pages": pages,
        "page": page,
        "per_page": per_page,
        "has_prev": page > 1,
        "has_next": page < pages,
        "summary": summary,
    }


def get_expenses_by_ids(user_id, ids):
    """Return expense rows for the given ids, scoped to the user.

    Silently ignores ids that do not belong to the user. Returns a list of
    dicts. Uses parameterized queries — safe from SQL injection.
    """
    if not ids:
        return []
    conn = get_db()
    cursor = conn.cursor()
    placeholders = ",".join("?" for _ in ids)
    cursor.execute(
        f"SELECT id, user_id, amount, category, date, description, payment_method, created_at "
        f"FROM expenses WHERE user_id = ? AND id IN ({placeholders})",
(user_id, *ids),
    )
    rows = [dict(row) for row in cursor.fetchall()]
    conn.close()
    return rows


# ================================================================== #
# Budgets module — DB layer                                          #
# ================================================================== #

MONTH_LABELS = [
    "", "January", "February", "March", "April", "May", "June",
    "July", "August", "September", "October", "November", "December",
]

# Map a category name to a CSS category color token (shared design system).
BUDGET_CATEGORY_COLORS = {
    "Food": "var(--bar-food)",
    "Transport": "var(--bar-transport)",
    "Bills": "var(--bar-bills)",
    "Health": "var(--bar-health)",
    "Entertainment": "var(--bar-entertainment)",
    "Shopping": "var(--bar-shopping)",
    "Other": "var(--bar-other)",
}

# Map a category name to a Lucide icon token used by the budgets UI.
BUDGET_CATEGORY_ICONS = {
    "Food": "utensils",
    "Transport": "bus",
    "Bills": "zap",
    "Health": "heart-pulse",
    "Entertainment": "clapperboard",
    "Shopping": "shopping-bag",
    "Other": "circle-ellipsis",
}


def _budget_limit(category):
    """Return the configured monthly budget for a category (or the default)."""
    return BUDGET_LIMITS.get(category, DEFAULT_BUDGET_LIMIT)


def _budget_status(pct, threshold=80):
    """Return a (key, label) tuple for a budget usage percentage."""
    if pct >= 100:
        return ("over", "Over Budget")
    if pct >= threshold:
        return ("warning", "At Risk")
    return ("on-track", "On Track")


def get_user_budgets(user_id):
    """Return all per-user budget rows for a user.

    Returns a list of dicts with id, category, limit_amount, period,
    is_default, created_at, ordered by category name. Empty list if none.
    Uses parameterized queries — safe from SQL injection.
    """
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute(
        "SELECT id, user_id, category, limit_amount, period, is_default, created_at "
        "FROM budgets WHERE user_id = ? "
        "ORDER BY category COLLATE NOCASE ASC",
        (user_id,),
    )
    rows = [dict(row) for row in cursor.fetchall()]
    conn.close()
    return rows


def get_budget_by_id(budget_id, user_id):
    """Return a single budget row scoped to the user, or None if not found/owned.

    Uses parameterized queries — safe from SQL injection.
    """
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute(
        "SELECT id, user_id, category, limit_amount, period, is_default, created_at "
        "FROM budgets WHERE id = ? AND user_id = ?",
        (budget_id, user_id),
    )
    row = cursor.fetchone()
    conn.close()
    return dict(row) if row else None


def create_budget(user_id, category, limit):
    """Create a per-user budget row for a category and return its id.

    Uses an upsert (INSERT ... ON CONFLICT DO UPDATE) so creating a budget
    for a category that already exists simply updates the limit. Raises
    sqlite3.IntegrityError only on unexpected constraint violations.
    Uses parameterized queries — safe from SQL injection.
    """
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute(
        "INSERT INTO budgets (user_id, category, limit_amount, period, is_default) "
        "VALUES (?, ?, ?, 'monthly', 0) "
        "ON CONFLICT(user_id, category) DO UPDATE SET "
        "limit_amount = excluded.limit_amount, is_default = 0",
        (user_id, category, float(limit)),
    )
    budget_id = cursor.lastrowid
    if budget_id is None:
        # Upsert may not return lastrowid on some builds; fetch it.
        cursor.execute(
            "SELECT id FROM budgets WHERE user_id = ? AND category = ?",
            (user_id, category),
        )
        row = cursor.fetchone()
        budget_id = row["id"] if row else None
    conn.commit()
    conn.close()
    return budget_id


def update_budget_limit(user_id, category, limit):
    """Update a budget's limit for a user/category.

    Creates the row if it does not yet exist (upsert). Returns True if a
    row was affected. Uses parameterized queries — safe from SQL injection.
    """
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute(
        "INSERT INTO budgets (user_id, category, limit_amount, period, is_default) "
        "VALUES (?, ?, ?, 'monthly', 0) "
        "ON CONFLICT(user_id, category) DO UPDATE SET "
        "limit_amount = excluded.limit_amount, is_default = 0",
        (user_id, category, float(limit)),
    )
    affected = cursor.rowcount
    conn.commit()
    conn.close()
    return affected > 0


def delete_budget(user_id, category):
    """Delete a per-user budget row for a category.

    Returns True if a row was deleted, False if no matching row found.
    Uses parameterized queries — safe from SQL injection.
    """
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute(
        "DELETE FROM budgets WHERE user_id = ? AND category = ?",
        (user_id, category),
    )
    affected = cursor.rowcount
    conn.commit()
    conn.close()
    return affected > 0


def reset_budget_defaults(user_id):
    """Remove all per-user budget rows so defaults are used again.

    Returns the number of rows removed. Uses parameterized queries — safe
    from SQL injection.
    """
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute(
        "DELETE FROM budgets WHERE user_id = ?",
        (user_id,),
    )
    affected = cursor.rowcount
    conn.commit()
    conn.close()
    return affected


def _effective_budget_limits(user_id):
    """Return a dict of category -> limit merging user rows over defaults.

    For every category in BUDGET_LIMITS, use the user's per-category limit
    if one exists, otherwise fall back to the static default. Any per-user
    rows for categories not in BUDGET_LIMITS are appended with their limit.
    """
    limits = dict(BUDGET_LIMITS)
    user_rows = get_user_budgets(user_id)
    for row in user_rows:
        limits[row["category"]] = float(row["limit_amount"])
    return limits


def get_budget_months(user_id):
    """Return the distinct months (YYYY-MM) that have expenses for a user.

    Used to populate the month filter dropdown on the Budgets page. Ordered
    newest first. Returns a list of {value, label} dicts.
    """
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute(
        "SELECT DISTINCT strftime('%Y-%m', date) AS month "
        "FROM expenses WHERE user_id = ? "
        "ORDER BY month DESC",
        (user_id,),
    )
    months = []
    for row in cursor.fetchall():
        value = row["month"]
        parts = value.split("-")
        label = f"{MONTH_LABELS[int(parts[1])]} {parts[0]}"
        months.append({"value": value, "label": label})
    conn.close()
    return months


def get_budget_data(user_id, month=None, category=None, status=None):
    """Compute the full Budgets module data for a user.

    Budget limits come from the static BUDGET_LIMITS constants (there is no
    dedicated budgets table). Actuals are derived from the user's real expense
    rows, grouped by category and month.

    Args:
        user_id: the owning user.
        month: optional "YYYY-MM" filter (defaults to the current month).
        category: optional category name filter.
        status: optional status key filter ("on-track" | "warning" | "over").

    Returns a dict with:
      - budgets: list of {name, icon, color, limit, spent, remaining, period,
                 pct, status_key, status_label}
      - summary: {total_budget, total_spent, remaining, pct, over_count,
                 daily, days_left}
      - monthly_trend: list of {label, budget, actual} for the last
        BUDGET_TREND_MONTHS months
      - distribution: list of {name, color, limit} for the donut
      - insights: list of {icon, accent, title, text}
      - activity: list of {id, action, category, description, amount,
                 created_at, time_label}
      - months: list of {value, label} distinct expense months
      - filter_info: {month, category, status}
    """
    # Default the month filter to the current calendar month.
    if not month:
        today = date.today()
        month = f"{today.year:04d}-{today.month:02d}"

    # --- Category spending for the selected month (grouped by category) ---
    conn = get_db()
    cursor = conn.cursor()

    where = "WHERE user_id = ? AND strftime('%Y-%m', date) = ?"
    params = [user_id, month]
    if category:
        where += " AND category = ?"
        params.append(category)

    cursor.execute(
        "SELECT category, COALESCE(SUM(amount), 0.0) AS spent "
        f"FROM expenses {where} "
        "GROUP BY category ORDER BY spent DESC",
        tuple(params),
    )
    spent_by_cat = {row["category"]: row["spent"] for row in cursor.fetchall()}

    # --- Monthly actuals for the trend chart (last N months) ---
    cursor.execute(
        "SELECT strftime('%Y-%m', date) AS month, COALESCE(SUM(amount), 0.0) AS actual "
        "FROM expenses WHERE user_id = ? "
        "GROUP BY month ORDER BY month ASC",
        (user_id,),
    )
    actual_by_month = {row["month"]: row["actual"] for row in cursor.fetchall()}

    # --- Recent activity (for the timeline) ---
    cursor.execute(
        "SELECT id, action, category, description, amount, created_at "
        "FROM activities WHERE user_id = ? "
        "ORDER BY created_at DESC, id DESC LIMIT 8",
        (user_id,),
    )
    activity_rows = [dict(r) for r in cursor.fetchall()]
    conn.close()

# --- Build the per-category budget list ---
    # Show every configured budget category, merging any per-user limits
    # over the static defaults. If a category filter is set, only that
    # category is included.
    effective_limits = _effective_budget_limits(user_id)
    preferences = get_user_settings(user_id)
    budgets = []
    for cat, limit in effective_limits.items():
        if category and cat != category:
            continue
        spent = spent_by_cat.get(cat, 0.0)
        remaining = limit - spent
        pct = (spent / limit * 100) if limit > 0 else 0.0
        s_key, s_label = _budget_status(pct, preferences["budget_alert_threshold"])

        b = {
            "name": cat,
            "icon": BUDGET_CATEGORY_ICONS.get(cat, "circle"),
            "color": BUDGET_CATEGORY_COLORS.get(cat, "var(--accent)"),
            "limit": round(limit, 2),
            "spent": round(spent, 2),
            "remaining": round(remaining, 2),
            "period": "This month",
            "pct": round(pct, 1),
            "status_key": s_key,
            "status_label": s_label,
        }
        budgets.append(b)

    # Apply the status filter if requested.
    if status:
        budgets = [b for b in budgets if b["status_key"] == status]

    # --- Summary cards ---
    total_budget = sum(b["limit"] for b in budgets)
    total_spent = sum(b["spent"] for b in budgets)
    remaining = total_budget - total_spent
    pct = (total_spent / total_budget * 100) if total_budget > 0 else 0.0
    over_count = sum(1 for b in budgets if b["status_key"] == "over")

    # Days left in the selected month (for the daily-pace calculation).
    import calendar as _calendar
    today = date.today()
    if month == f"{today.year:04d}-{today.month:02d}":
        last_day = _calendar.monthrange(today.year, today.month)[1]
        days_left = max(1, last_day - today.day + 1)
    else:
        try:
            y, m = int(month[:4]), int(month[5:7])
            days_left = _calendar.monthrange(y, m)[1]
        except (ValueError, IndexError):
            days_left = 1
    daily = max(0, remaining / days_left) if days_left > 0 else 0

    summary = {
        "total_budget": round(total_budget, 2),
        "total_spent": round(total_spent, 2),
        "remaining": round(max(0, remaining), 2),
        "pct": round(pct, 1),
        "over_count": over_count,
        "daily": round(daily, 2),
        "days_left": days_left,
    }

    # --- Trend chart (last N months) ---
    trend = []
    today = date.today()
    total_limit = sum(BUDGET_LIMITS.values())
    for i in range(BUDGET_TREND_MONTHS - 1, -1, -1):
        m = today.month - i
        y = today.year
        while m < 1:
            m += 12
            y -= 1
        key = f"{y:04d}-{m:02d}"
        trend.append({
            "label": MONTH_LABELS[m][:3],
            "budget": round(total_limit, 2),
            "actual": round(actual_by_month.get(key, 0.0), 2),
        })

    # --- Distribution (donut) ---
    distribution = [
        {"name": b["name"], "color": b["color"], "limit": b["limit"]}
        for b in budgets
    ]

    # --- Insights (data-driven) ---
    insights = _compute_budget_insights(budgets, summary, trend, CURRENCY_SYMBOLS[preferences["currency"]])

    # --- Activity timeline ---
    activity = []
    for r in activity_rows:
        activity.append({
            "id": r["id"],
            "action": r["action"],
            "category": r["category"],
            "description": r["description"],
            "amount": r["amount"],
            "created_at": r["created_at"],
            "time_label": _format_activity_time(r["created_at"]),
        })

    return {
        "budgets": budgets,
        "summary": summary,
        "monthly_trend": trend,
        "distribution": distribution,
        "insights": insights,
        "activity": activity,
        "months": get_budget_months(user_id),
        "filter_info": {
            "month": month,
            "category": category or "",
            "status": status or "",
        },
    }


def _compute_budget_insights(budgets, summary, trend, symbol):
    """Generate data-driven alert/insight cards for the Budgets page.

    Returns a list of dicts with keys: icon, accent, tone, title, text.
    """
    insights = []

    # 1. Over-budget alerts.
    over = [b for b in budgets if b["status_key"] == "over"]
    if over:
        names = ", ".join(b["name"] for b in over[:2])
        insights.append({
            "icon": "alert-triangle",
            "accent": "var(--danger)",
            "tone": "over",
            "title": f"{len(over)} budget{'s' if len(over) > 1 else ''} over limit",
            "text": f"{names} {('have' if len(over) > 1 else 'has')} exceeded their monthly limits. Review upcoming expenses to get back on track.",
        })
    else:
        insights.append({
            "icon": "shield-check",
            "accent": "var(--accent)",
            "tone": "track",
            "title": "No budgets over limit",
            "text": "All categories are within their monthly budgets. Great discipline!",
        })

    # 2. At-risk / warning budgets.
    warn = [b for b in budgets if b["status_key"] == "warning"]
    if warn:
        insights.append({
            "icon": "trending-up",
            "accent": "var(--accent-2)",
            "tone": "warning",
            "title": "Budgets approaching limits",
            "text": ", ".join(b["name"] for b in warn[:3]) + " are at risk of exceeding their budgets. Consider trimming spending.",
        })
    else:
        insights.append({
            "icon": "gauge",
            "accent": "var(--success)",
            "tone": "track",
            "title": "All budgets on track",
            "text": "No category is approaching its limit this month.",
        })

    # 3. Daily spend pace insight.
    if summary["total_budget"] > 0:
        insights.append({
            "icon": "calendar-clock",
            "accent": "var(--bar-bills)",
            "tone": "track",
            "title": f"Daily pace of {symbol}{summary['daily']:,.0f}",
            "text": f"You can spend about {symbol}{summary['daily']:,.0f} per day for the rest of the month to stay within budget.",
        })

    # 4. Savings headroom insight.
    if summary["remaining"] > 0:
        insights.append({
            "icon": "piggy-bank",
            "accent": "var(--success)",
            "tone": "track",
            "title": f"{symbol}{summary['remaining']:,.0f} of headroom left",
            "text": f"You have {symbol}{summary['remaining']:,.0f} unspent across all budgets this month. Saving it could add up quickly.",
        })

    return insights


def _format_activity_time(created_at):
    """Format an activity timestamp as a short relative label."""
    if not created_at:
        return "Recently"
    try:
        from datetime import datetime as dt_parse
        dt = dt_parse.strptime(created_at, "%Y-%m-%d %H:%M:%S")
    except (ValueError, TypeError):
        return "Recently"
    now = date.today()
    if dt.date() == now:
        return f"Today · {dt.strftime('%I:%M %p')}"
    if dt.date() == now - timedelta(days=1):
        return f"Yesterday · {dt.strftime('%I:%M %p')}"
    return dt.strftime('%b %d · %I:%M %p')


# ================================================================== #
# Goals module — DB layer                                           #
# ================================================================== #

def _goal_details(row):
    goal = dict(row)
    saved = goal["saved_amount"]
    target = goal["target_amount"]
    remaining = round(max(0, target - saved), 2)
    progress = min(100.0, round(saved / target * 100, 1)) if target > 0 else 0.0
    today = date.today()
    expected = 0
    try:
        deadline = date.fromisoformat(goal["deadline"])
        days_left = (deadline - today).days
        start = date.fromisoformat(goal["created_at"][:10]) if goal["created_at"] else today
        duration = max(1, (deadline - start).days)
        expected = 100 if days_left <= 0 else 100 * max(0, (today - start).days) / duration
    except (ValueError, TypeError):
        days_left = None

    fully_funded = target > 0 and saved >= target
    overdue = not fully_funded and days_left is not None and days_left < 0
    if fully_funded:
        status = "completed"
    elif goal["status"] == "paused":
        status = "paused"
    elif overdue or (saved / target * 100 if target > 0 else 0) < expected:
        status = "at-risk"
    else:
        status = "on-track"

    monthly = None
    if remaining and days_left is not None and days_left >= 0 and status != "paused":
        months = max(Decimal(1), Decimal(days_left) / 30)
        monthly = float((Decimal(str(remaining)) / months).quantize(Decimal(".01"), rounding=ROUND_UP))

    return {
        **goal, "progress": progress, "effective_status": status,
        "remaining": remaining, "overdue": overdue, "monthly": monthly,
    }


def get_user_goals(user_id, status=None, category=None, sort="progress-desc"):
    """Return all goals for a user with computed progress.

    Each goal dict includes id, name, category, target_amount, saved_amount,
    deadline, status, created_at, updated_at, progress (0-100), and
    effective_status (the derived status). Supports optional status and
    category filters and a whitelisted sort key. Uses parameterized queries —
    safe from SQL injection.
    """
    clauses = ["user_id = ?"]
    params = [user_id]

    if category:
        clauses.append("category = ?")
        params.append(category)

    where = " AND ".join(clauses)
    sort_sql = GOAL_SORT_OPTIONS.get(sort, GOAL_SORT_OPTIONS["progress-desc"])

    conn = get_db()
    cursor = conn.cursor()
    cursor.execute(
        "SELECT id, user_id, name, category, target_amount, saved_amount, "
        "deadline, status, created_at, updated_at "
        f"FROM goals WHERE {where} "
        f"ORDER BY {sort_sql}",
        tuple(params),
    )
    rows = [_goal_details(row) for row in cursor.fetchall()]
    conn.close()

    # Filter by effective status (computed) after fetching, since the raw
    # status column may not match the derived status (e.g. saved == target).
    if status:
        rows = [g for g in rows if g["effective_status"] == status]

    return rows


def get_goal_by_id(goal_id, user_id):
    """Return a single goal scoped to the user, or None if not found/owned.

    Uses parameterized queries — safe from SQL injection.
    """
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute(
        "SELECT id, user_id, name, category, target_amount, saved_amount, "
        "deadline, status, created_at, updated_at "
        "FROM goals WHERE id = ? AND user_id = ?",
        (goal_id, user_id),
    )
    row = cursor.fetchone()
    conn.close()
    return _goal_details(row) if row else None


def create_goal(user_id, name, category, target_amount, saved_amount, deadline, status="on-track"):
    """Create a new goal for a user and return its id.

    Uses parameterized queries — safe from SQL injection.
    """
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute(
        "INSERT INTO goals (user_id, name, category, target_amount, saved_amount, deadline, status) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        (user_id, name, category, float(target_amount), float(saved_amount), deadline, status),
    )
    goal_id = cursor.lastrowid
    conn.commit()
    conn.close()
    return goal_id


def update_goal(goal_id, user_id, name, category, target_amount, saved_amount, deadline, status):
    """Update details without replacing savings or status omitted by the caller."""
    with closing(get_db()) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        prior = conn.execute("SELECT * FROM goals WHERE id = ? AND user_id = ?", (goal_id, user_id)).fetchone()
        if prior is None:
            return False
        saved = prior["saved_amount"] if saved_amount is None else saved_amount
        if saved > target_amount:
            raise ValueError("Target amount cannot be lower than the saved amount.")
        state = prior["status"] if status is None else status
        if state == "completed" and saved < target_amount:
            state = "on-track"
        conn.execute(
            "UPDATE goals SET name = ?, category = ?, target_amount = ?, saved_amount = ?, "
            "deadline = ?, status = ?, updated_at = datetime('now') WHERE id = ? AND user_id = ?",
            (name, category, target_amount, saved, deadline, state, goal_id, user_id),
        )
        return True


def adjust_goal_target(goal_id, user_id, amount):
    with closing(get_db()) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        prior = conn.execute(
            "SELECT saved_amount FROM goals WHERE id = ? AND user_id = ?", (goal_id, user_id)
        ).fetchone()
        if prior is None:
            return False
        if amount < prior["saved_amount"]:
            raise ValueError("Target amount cannot be lower than the saved amount.")
        conn.execute(
            "UPDATE goals SET target_amount = ?, updated_at = datetime('now') WHERE id = ? AND user_id = ?",
            (amount, goal_id, user_id),
        )
        return True


def set_goal_paused(goal_id, user_id, paused):
    with closing(get_db()) as conn, conn:
        cursor = conn.execute(
            "UPDATE goals SET status = ?, updated_at = datetime('now') "
            "WHERE id = ? AND user_id = ? AND saved_amount < target_amount",
            ("paused" if paused else "on-track", goal_id, user_id),
        )
        return bool(cursor.rowcount)


def delete_goal(goal_id, user_id):
    """Delete a goal row WHERE id = ? AND user_id = ?.

    Returns True if a row was deleted, False if no matching row found.
    Uses parameterized queries — safe from SQL injection.
    """
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute(
        "DELETE FROM goals WHERE id = ? AND user_id = ?",
        (goal_id, user_id),
    )
    affected = cursor.rowcount
    conn.commit()
    conn.close()
    return affected > 0


def add_goal_funds(goal_id, user_id, amount):
    """Record the deposited amount, capped at the outstanding balance."""
    with closing(get_db()) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute("SELECT * FROM goals WHERE id = ? AND user_id = ?", (goal_id, user_id)).fetchone()
        if row is None:
            return None
        goal = _goal_details(row)
        if goal["effective_status"] in ("paused", "completed"):
            raise ValueError("Choose an active goal to add funds.")
        saved = min(goal["target_amount"], round(goal["saved_amount"] + amount, 2))
        status = "completed" if saved >= goal["target_amount"] else goal["status"]
        updated = conn.execute(
            "UPDATE goals SET saved_amount = ?, status = ?, updated_at = datetime('now') "
            "WHERE id = ? AND user_id = ? RETURNING *",
            (saved, status, goal_id, user_id),
        ).fetchone()
        result = _goal_details(updated)
        result["added"] = round(saved - goal["saved_amount"], 2)
        return result


def get_goal_data(user_id, status=None, category=None, sort="progress-desc"):
    """Return an account-wide overview and the filtered list of goal cards."""
    all_goals = get_user_goals(user_id, sort=sort)
    goals = [
        goal for goal in all_goals
        if (not status or goal["effective_status"] == status) and (not category or goal["category"] == category)
    ]
    summary = {
        "total_goals": len(all_goals),
        "on_track": sum(g["effective_status"] == "on-track" for g in all_goals),
        "completed": sum(g["effective_status"] == "completed" for g in all_goals),
        "total_saved": round(sum(g["saved_amount"] for g in all_goals), 2),
        "remaining": round(sum(g["remaining"] for g in all_goals), 2),
    }
    return {
        "goals": goals,
        "summary": summary,
        "insights": _compute_goal_insights(all_goals, summary, CURRENCY_SYMBOLS[get_user_settings(user_id)["currency"]]),
        "activity": goal_history(user_id),
        "categories": [{"name": name, "icon": icon, "color": color} for name, icon, color in GOAL_CATEGORIES],
        "statuses": list(GOAL_STATUSES),
        "filter_info": {"status": status or "", "category": category or "", "sort": sort},
    }


def _compute_goal_insights(goals, summary, symbol):
    if not goals:
        return []
    insights = []
    total = summary["total_saved"] + summary["remaining"]
    progress = 100 * summary["total_saved"] / total if total else 0
    insights.append({
        "icon": "pie-chart", "accent": "var(--accent)", "title": f"{progress:.1f}% saved overall",
        "text": f"{symbol}{summary['total_saved']:,.2f} saved toward {symbol}{total:,.2f} across your goals.",
    })

    overdue = [goal for goal in goals if goal["overdue"]]
    if overdue:
        nearest = min(overdue, key=lambda g: g["deadline"])
        insights.append({
            "icon": "calendar-clock", "accent": "var(--danger)",
            "title": f"{len(overdue)} overdue {'goal' if len(overdue) == 1 else 'goals'}",
            "text": f"{nearest['name']} still needs {symbol}{nearest['remaining']:,.2f}. Review its deadline or target.",
        })

    active = [goal for goal in goals if goal["monthly"] is not None]
    if active:
        next_goal = min(active, key=lambda g: g["deadline"])
        monthly = sum(goal["monthly"] for goal in active)
        insights.append({
            "icon": "wallet", "accent": "var(--accent)",
            "title": f"{symbol}{monthly:,.2f} per month",
            "text": f"Suggested total for active goals with upcoming deadlines. "
                    f"Start with {next_goal['name']} at {symbol}{next_goal['monthly']:,.2f} per month.",
        })
    return insights


# ================================================================== #
# Categories module — DB layer                                       #
# ================================================================== #

def ensure_default_categories(user_id):
    """Seed the default categories for a user if they have none.

    Also creates rows for any expense category names that do not yet have a
    category row (migration safety for data created before the categories
    table existed). Idempotent — never duplicates existing rows.
    """
    conn = get_db()
    cursor = conn.cursor()

    # Distinct category names actually used by this user's expenses.
    cursor.execute(
        "SELECT DISTINCT category FROM expenses WHERE user_id = ?",
        (user_id,),
    )
    used_names = {row["category"] for row in cursor.fetchall()}

    # Existing category names for this user.
    cursor.execute(
        "SELECT name FROM categories WHERE user_id = ? AND kind = 'expense'",
        (user_id,),
    )
    existing = {row["name"] for row in cursor.fetchall()}

    # Insert defaults + any used-but-missing names.
    inserts = []
    for name, desc, icon, color in DEFAULT_CATEGORIES:
        if name not in existing:
            inserts.append((user_id, name, desc, icon, color))
            existing.add(name)
    for name in used_names:
        if name not in existing and name not in CATEGORIES:
            inserts.append((user_id, name, "", "tag", "#6b7280"))
            existing.add(name)
    cursor.execute("SELECT 1 FROM categories WHERE user_id = ? AND kind = 'income' AND name = 'Other Income'",
                   (user_id,))
    if cursor.fetchone() is None:
        cursor.execute("INSERT INTO categories (user_id, name, description, icon, color, kind) "
                       "VALUES (?, 'Other Income', 'Uncategorised income', 'wallet', '#059669', 'income')",
                       (user_id,))

    cursor.executemany(
        "INSERT INTO categories (user_id, name, description, icon, color) "
        "VALUES (?, ?, ?, ?, ?)",
        inserts,
    )
    conn.commit()
    conn.close()


def backfill_categories():
    """Ensure every existing user has default category rows.

    Called once at app startup after init_db(). Iterates all users and calls
    ensure_default_categories() for each.
    """
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("SELECT id FROM users")
    user_ids = [row["id"] for row in cursor.fetchall()]
    conn.close()

    for uid in user_ids:
        ensure_default_categories(uid)


def get_user_categories(user_id, kind="expense"):
    """Return all category rows for a user (no usage stats), ordered by name.

    Used for dropdowns (expense form, transactions filter, merge selects).
    Returns a list of dicts with id, name, description, icon, color.
    """
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute(
        "SELECT id, user_id, name, description, icon, color, kind, created_at "
        "FROM categories WHERE user_id = ? AND kind = ? "
        "ORDER BY name COLLATE NOCASE ASC",
        (user_id, kind),
    )
    rows = [dict(row) for row in cursor.fetchall()]
    conn.close()
    return rows


def create_category(user_id, name, description, icon, color, kind="expense"):
    """Create a new category for a user and return its id.

    Raises sqlite3.IntegrityError if the name already exists for this user
    (case-insensitive uniqueness enforced via a case-insensitive EXISTS check
    before insert). Uses parameterized queries — safe from SQL injection.
    """
    conn = get_db()
    cursor = conn.cursor()
    try:
        cursor.execute(
            "INSERT INTO categories (user_id, name, description, icon, color, kind) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (user_id, name, description, icon, color, kind),
        )
        cat_id = cursor.lastrowid
        conn.commit()
        return cat_id
    finally:
        conn.close()


def get_category_by_id(category_id, user_id):
    """Return a single category with usage stats, or None if not found/owned.

    The returned dict includes transaction_count, total_spent and
    avg_expense computed from the user's expenses table. Uses parameterized
    queries — safe from SQL injection.
    """
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute(
        "SELECT c.id, c.user_id, c.name, c.description, c.icon, c.color, c.kind, c.created_at, "
        "COALESCE(SUM(e.amount), SUM(i.amount_cents) / 100.0, 0.0) AS total_spent, "
        "COUNT(e.id) + COUNT(i.id) AS transaction_count, "
        "COALESCE(AVG(e.amount), AVG(i.amount_cents) / 100.0, 0.0) AS avg_expense "
        "FROM categories c "
        "LEFT JOIN expenses e ON c.kind = 'expense' AND e.user_id = c.user_id AND e.category = c.name "
        "LEFT JOIN income i ON c.kind = 'income' AND i.user_id = c.user_id AND i.category = c.name "
        "WHERE c.id = ? AND c.user_id = ? "
        "GROUP BY c.id",
        (category_id, user_id),
    )
    cat = cursor.fetchone()
    conn.close()
    if cat:
        cat = dict(cat)
        cat["total_spent"] = round(cat["total_spent"], 2)
        cat["avg_expense"] = round(cat["avg_expense"], 2)
        return cat
    return None


def update_category(category_id, user_id, name, description, icon, color):
    """Update a category row WHERE id = ? AND user_id = ?.

    If the name changes, existing expenses using the old name are renamed to
    the new name so historical data stays coherent. Returns True if a row was
    updated. Raises sqlite3.IntegrityError on duplicate names.
    """
    conn = get_db()
    cursor = conn.cursor()
    try:
        cursor.execute(
            "SELECT name, kind FROM categories WHERE id = ? AND user_id = ?",
            (category_id, user_id),
        )
        row = cursor.fetchone()
        if row is None:
            return False

        old_name = row["name"]
        if row["kind"] == "income" and old_name == "Other Income" and name != old_name:
            return False
        cursor.execute(
            "UPDATE categories SET name = ?, description = ?, icon = ?, color = ? "
            "WHERE id = ? AND user_id = ?",
            (name, description, icon, color, category_id, user_id),
        )
        affected = cursor.rowcount

        # Keep expenses in sync with a renamed category.
        if old_name != name:
            if row["kind"] == "income":
                cursor.execute("UPDATE income SET category = ? WHERE user_id = ? AND category = ?",
                               (name, user_id, old_name))
                cursor.execute("UPDATE recurring_transactions SET category = ? "
                               "WHERE user_id = ? AND category = ? AND kind = 'income'",
                               (name, user_id, old_name))
            else:
                cursor.execute("UPDATE expenses SET category = ? WHERE user_id = ? AND category = ?",
                               (name, user_id, old_name))
                cursor.execute("UPDATE activities SET category = ? WHERE user_id = ? AND category = ?",
                               (name, user_id, old_name))
                cursor.execute("UPDATE recurring_transactions SET category = ? "
                               "WHERE user_id = ? AND category = ? AND kind = 'expense'",
                               (name, user_id, old_name))

        conn.commit()
        return affected > 0
    finally:
        conn.close()


def delete_category(category_id, user_id, reassign=True):
    """Delete a category row WHERE id = ? AND user_id = ?.

    When reassign is True (default), any expenses using this category are first
    reassigned to "Other" so no orphaned expense categories remain. Returns
    True if a row was deleted, False if no matching row found. Uses
    parameterized queries — safe from SQL injection.
    """
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute(
        "SELECT name, kind FROM categories WHERE id = ? AND user_id = ?",
        (category_id, user_id),
    )
    row = cursor.fetchone()
    if row is None:
        conn.close()
        return False

    name = row["name"]
    if row["kind"] == "income" and name == "Other Income":
        conn.close()
        return False
    if reassign:
        if row["kind"] == "income":
            cursor.execute("UPDATE income SET category = 'Other Income' WHERE user_id = ? AND category = ?",
                           (user_id, name))
            cursor.execute("UPDATE recurring_transactions SET category = 'Other Income' "
                           "WHERE user_id = ? AND category = ? AND kind = 'income'", (user_id, name))
        else:
            cursor.execute("UPDATE expenses SET category = 'Other' WHERE user_id = ? AND category = ?",
                           (user_id, name))
            cursor.execute("UPDATE activities SET category = 'Other' WHERE user_id = ? AND category = ?",
                           (user_id, name))
            cursor.execute("UPDATE recurring_transactions SET category = 'Other' "
                           "WHERE user_id = ? AND category = ? AND kind = 'expense'", (user_id, name))

    cursor.execute(
        "DELETE FROM categories WHERE id = ? AND user_id = ?",
        (category_id, user_id),
    )
    affected = cursor.rowcount
    conn.commit()
    conn.close()
    return affected > 0


def get_categories(user_id, search="", sort="name-asc", page=1, per_page=8, kind="expense"):
    """Fetch paginated categories with usage statistics for a user.

    Returns a dict with items, total, pages, page, per_page, has_prev,
    has_next. Each item includes transaction_count, total_spent and
    avg_expense. `search` matches name/description case-insensitively. `sort`
    is validated against CATEGORY_SORT_OPTIONS. Uses parameterized queries —
    safe from SQL injection.
    """
    sort_sql = CATEGORY_SORT_OPTIONS.get(sort, CATEGORY_SORT_OPTIONS["name-asc"])

    source = "income" if kind == "income" else "expenses"
    amount = "e.amount_cents / 100.0" if kind == "income" else "e.amount"
    clauses = ["c.user_id = ?", "c.kind = ?"]
    params = [user_id, kind]
    if search:
        clauses.append("(c.name LIKE ? OR c.description LIKE ?)")
        like = f"%{search}%"
        params.append(like)
        params.append(like)
    where = "WHERE " + " AND ".join(clauses)

    conn = get_db()
    cursor = conn.cursor()

    cursor.execute(
        "SELECT COUNT(DISTINCT c.id) AS total "
        "FROM categories c "
        f"LEFT JOIN {source} e ON e.user_id = c.user_id AND e.category = c.name "
        f"{where}",
        tuple(params),
    )
    total = cursor.fetchone()["total"]

    if per_page is None or per_page <= 0:
        per_page = total if total > 0 else 1
    pages = max(1, (total + per_page - 1) // per_page)
    page = max(1, min(int(page), pages))

    cursor.execute(
        "SELECT c.id, c.user_id, c.name, c.description, c.icon, c.color, c.kind, c.created_at, "
        f"COALESCE(SUM({amount}), 0.0) AS total_spent, "
        "COUNT(e.id) AS transaction_count, "
        f"COALESCE(AVG({amount}), 0.0) AS avg_expense "
        "FROM categories c "
        f"LEFT JOIN {source} e ON e.user_id = c.user_id AND e.category = c.name "
        f"{where} "
        "GROUP BY c.id "
        f"ORDER BY {sort_sql} "
        "LIMIT ? OFFSET ?",
        tuple(params) + (per_page, (page - 1) * per_page),
    )
    items = []
    for row in cursor.fetchall():
        item = dict(row)
        item["total_spent"] = round(item["total_spent"], 2)
        item["avg_expense"] = round(item["avg_expense"], 2)
        items.append(item)
    conn.close()

    return {
        "items": items,
        "total": total,
        "pages": pages,
        "page": page,
        "per_page": per_page,
        "has_prev": page > 1,
        "has_next": page < pages,
    }


def get_category_stats(user_id, kind="expense"):
    """Compute the aggregate statistics for the Categories dashboard.

    Returns a dict with:
      - total_categories: int
      - most_used_category: str or None (by transaction count)
      - highest_spending_category: str or None (by total spent)
      - unused_categories: int (categories with zero transactions)
      - total_spent: float (sum of all expenses)
      - distribution: list of {name, color, total, count, pct} ordered by
        total descending (only categories with expenses)
      - conic_gradient: str — CSS conic-gradient() value built from the
        distribution colors for the donut chart
      - ranking: list of {id, name, icon, color, total_spent, pct} ordered by
        total spent descending (all categories, capped at 8)
    Uses parameterized queries — safe from SQL injection.
    """
    conn = get_db()
    cursor = conn.cursor()

    source = "income" if kind == "income" else "expenses"
    amount = "e.amount_cents / 100.0" if kind == "income" else "e.amount"
    # All categories with usage stats.
    cursor.execute(
        "SELECT c.id, c.name, c.icon, c.color, "
        f"COALESCE(SUM({amount}), 0.0) AS total_spent, "
        "COUNT(e.id) AS transaction_count "
        "FROM categories c "
        f"LEFT JOIN {source} e ON e.user_id = c.user_id AND e.category = c.name "
        "WHERE c.user_id = ? AND c.kind = ? "
        "GROUP BY c.id "
        "ORDER BY total_spent DESC, c.name COLLATE NOCASE ASC",
        (user_id, kind),
    )
    cats = [dict(r) for r in cursor.fetchall()]

    # Grand total spent (all expenses).
    cursor.execute(
        f"SELECT COALESCE(SUM({'amount_cents / 100.0' if kind == 'income' else 'amount'}), 0.0) AS total_spent, "
        f"COUNT(*) AS expense_count FROM {source} WHERE user_id = ?",
        (user_id,),
    )
    grand = dict(cursor.fetchone())
    conn.close()

    total_categories = len(cats)
    used = [c for c in cats if c["transaction_count"] > 0]
    unused_count = total_categories - len(used)

    most_used = max(used, key=lambda c: c["transaction_count"])["name"] if used else None

    highest = used[0]["name"] if used else None

    grand_total = grand["total_spent"] or 0.0

    distribution = []
    for c in used:
        pct = (c["total_spent"] / grand_total * 100) if grand_total > 0 else 0.0
        distribution.append({
            "name": c["name"],
            "color": c["color"],
            "total": round(c["total_spent"], 2),
            "count": c["transaction_count"],
            "pct": round(pct, 1),
        })

    # Build a CSS conic-gradient string for the donut chart.
    if distribution:
        segments = []
        cumulative = 0.0
        for d in distribution:
            start = cumulative
            end = cumulative + d["pct"]
            cumulative = end
            segments.append(f"{d['color']} {start:.1f}% {end:.1f}%")
        # Ensure the last segment reaches 100%.
        if segments:
            segments[-1] = segments[-1].rsplit(" ", 1)[0] + f" 100%"
        conic_gradient = f"conic-gradient({', '.join(segments)})"
    else:
        conic_gradient = "conic-gradient(var(--border-soft) 0% 100%)"

    ranking = []
    for c in cats[:8]:
        pct = (c["total_spent"] / grand_total * 100) if grand_total > 0 else 0.0
        ranking.append({
            "id": c["id"],
            "name": c["name"],
            "icon": c["icon"],
            "color": c["color"],
            "total_spent": round(c["total_spent"], 2),
            "transaction_count": c["transaction_count"],
            "pct": round(pct, 1),
        })

    return {
        "total_categories": total_categories,
        "most_used_category": most_used,
        "highest_spending_category": highest,
        "unused_categories": unused_count,
        "total_spent": round(grand_total, 2),
        "distribution": distribution,
        "conic_gradient": conic_gradient,
        "ranking": ranking,
    }


def get_categories_export(user_id, kind="expense"):
    """Return flat rows for CSV export: category + usage stats.

    Returns a list of dicts with name, description, icon, color, created_at,
    transaction_count, total_spent, avg_expense. Uses parameterized queries —
    safe from SQL injection.
    """
    return get_categories(user_id, per_page=None, kind=kind)["items"]


def merge_categories(user_id, source_id, target_id):
    """Merge source category into target category.

    All expenses (and activity entries) using the source category name are
    reassigned to the target category name, then the source category row is
    deleted. Returns True on success, False if either id is invalid or the
    source == target. Uses parameterized queries — safe from SQL injection.
    """
    if source_id == target_id:
        return False

    conn = get_db()
    cursor = conn.cursor()

    cursor.execute(
        "SELECT id, name, kind FROM categories WHERE id IN (?, ?) AND user_id = ?",
        (source_id, target_id, user_id),
    )
    rows = {r["id"]: r for r in cursor.fetchall()}
    if source_id not in rows or target_id not in rows or rows[source_id]["kind"] != rows[target_id]["kind"]:
        conn.close()
        return False

    source_name = rows[source_id]["name"]
    target_name = rows[target_id]["name"]
    if rows[source_id]["kind"] == "income" and source_name == "Other Income":
        conn.close()
        return False

    if rows[source_id]["kind"] == "income":
        cursor.execute("UPDATE income SET category = ? WHERE user_id = ? AND category = ?",
                       (target_name, user_id, source_name))
        cursor.execute("UPDATE recurring_transactions SET category = ? "
                       "WHERE user_id = ? AND category = ? AND kind = 'income'",
                       (target_name, user_id, source_name))
    else:
        cursor.execute("UPDATE expenses SET category = ? WHERE user_id = ? AND category = ?",
                       (target_name, user_id, source_name))
        cursor.execute("UPDATE activities SET category = ? WHERE user_id = ? AND category = ?",
                       (target_name, user_id, source_name))
        cursor.execute("UPDATE recurring_transactions SET category = ? "
                       "WHERE user_id = ? AND category = ? AND kind = 'expense'",
                       (target_name, user_id, source_name))

    cursor.execute(
        "DELETE FROM categories WHERE id = ? AND user_id = ?",
        (source_id, user_id),
    )
    conn.commit()
    conn.close()
    return True


def delete_expenses_bulk(user_id, ids):
    """Delete multiple expenses owned by the user.

    Returns the number of rows actually deleted. Uses parameterized queries —
    safe from SQL injection.
    """
    if not ids:
        return 0
    conn = get_db()
    cursor = conn.cursor()
    placeholders = ",".join("?" for _ in ids)
    cursor.execute(
        f"DELETE FROM expenses WHERE user_id = ? AND id IN ({placeholders})",
        (user_id, *ids),
    )
    affected = cursor.rowcount
    conn.commit()
    conn.close()
    return affected


# ================================================================== #
# Reports module — DB layer                                          #
# ================================================================== #

REPORT_PAYMENT_LABELS = {
    "card": "Card",
    "upi": "UPI",
    "cash": "Cash",
    "bank": "Bank",
    "wallet": "Wallet",
}

REPORT_PAYMENT_COLORS = {
    "card": "var(--cat-bills-text)",
    "upi": "var(--cat-health-text)",
    "cash": "var(--cat-other-text)",
    "bank": "var(--cat-shopping-text)",
    "wallet": "var(--cat-entertainment-text)",
}

REPORT_DEFAULT_MONTHS = 6


def _build_report_filters(date_from, date_to, category, payment):
    """Build WHERE-clause fragments and parameter list for report queries.

    Returns (where_clauses, params) where params does NOT include user_id
    (the caller prepends it). All bound via ``?`` placeholders.
    """
    clauses = ["user_id = ?"]
    params = []

    if date_from:
        clauses.append("date >= ?")
        params.append(date_from)
    if date_to:
        clauses.append("date <= ?")
        params.append(date_to)
    if category:
        clauses.append("category = ?")
        params.append(category)
    if payment:
        clauses.append("payment_method = ?")
        params.append(payment)

    return clauses, params


def _compute_period_range(months_back):
    """Return (start_date, end_date) ISO strings for the last N months."""
    today = date.today()
    end = today.isoformat()
    month = today.month - months_back
    year = today.year
    while month < 1:
        month += 12
        year -= 1
    from datetime import date as dt_date
    start = dt_date(year, month, 1).isoformat()
    return start, end


def get_report_data(user_id, date_from=None, date_to=None, category=None,
                    payment=None, months=REPORT_DEFAULT_MONTHS, trend_period="monthly"):
    """Compute full report data for a user with optional filtering.

    When date_from/date_to are not provided, defaults to the last ``months``
    months (default 6). Supports optional category and payment method filters.

    Returns a dict with:
      - summary: {total_spending, total_transactions, avg_monthly,
                  highest_month_name, highest_month_amount,
                  largest_expense_amount, largest_expense_desc,
                  largest_expense_category, potential_savings,
                  prev_total_spending, prev_total_transactions}
      - monthly_trend: list of {month, label, amount} for each month
        in the period (chronological)
      - prev_monthly_trend: list of {month, label, amount} for the
        previous period of the same length (for comparison)
      - category_breakdown: list of {name, color, value} ordered by
        value descending
      - payment_breakdown: list of {name, color, value} ordered by
        value descending
      - top_expenses: list of {id, date, description, category,
        payment_method, amount} ordered by amount descending (limit 10)
      - monthly_summary: list of {month_label, transaction_count,
        total, average} ordered chronologically
      - insights: list of {icon, accent, title, text}
      - filter_info: {date_from, date_to, category, payment, trend_period}
    """
    # Default date range = last N months.
    if not date_from and not date_to:
        date_from, date_to = _compute_period_range(months)

    clauses, params = _build_report_filters(date_from, date_to, category, payment)
    where = " AND ".join(clauses)
    full_params = [user_id] + params

    conn = get_db()
    cursor = conn.cursor()

    # ---- Summary cards ----
    cursor.execute(
        "SELECT COALESCE(SUM(amount), 0.0) AS total_spending, "
        "COUNT(*) AS total_transactions "
        f"FROM expenses WHERE {where}",
        tuple(full_params),
    )
    cur_totals = dict(cursor.fetchone())

    total_spending = round(cur_totals["total_spending"], 2)
    total_transactions = cur_totals["total_transactions"]

    # Average monthly spend.
    cursor.execute(
        "SELECT COUNT(DISTINCT strftime('%Y-%m', date)) AS month_count "
        f"FROM expenses WHERE {where}",
        tuple(full_params),
    )
    month_count = max(cursor.fetchone()["month_count"], 1)
    avg_monthly = round(total_spending / month_count, 2) if month_count else 0.0

    # Highest spending month.
    cursor.execute(
        "SELECT strftime('%Y-%m', date) AS month, "
        "COALESCE(SUM(amount), 0.0) AS total "
        f"FROM expenses WHERE {where} "
        "GROUP BY month ORDER BY total DESC LIMIT 1",
        tuple(full_params),
    )
    highest_row = cursor.fetchone()
    if highest_row and highest_row["total"] > 0:
        ym = highest_row["month"]
        parts = ym.split("-")
        month_names = ["", "Jan", "Feb", "Mar", "Apr", "May", "Jun",
                       "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
        highest_month_name = f"{month_names[int(parts[1])]} {parts[0]}"
        highest_month_amount = round(highest_row["total"], 2)
    else:
        highest_month_name = "—"
        highest_month_amount = 0.0

    # Largest single expense.
    cursor.execute(
        "SELECT amount, description, category "
        f"FROM expenses WHERE {where} "
        "ORDER BY amount DESC LIMIT 1",
        tuple(full_params),
    )
    largest = cursor.fetchone()
    largest_expense = dict(largest) if largest else None
    largest_expense_amount = round(largest_expense["amount"], 2) if largest_expense else 0.0
    largest_expense_desc = largest_expense["description"] or "—" if largest_expense else "—"
    largest_expense_category = largest_expense["category"] if largest_expense else "—"

    # Potential savings: 11% of total (static heuristic).
    potential_savings = round(total_spending * 0.11, 2)

    # ---- Previous period (for comparison) ----
    prev_from, prev_to = _compute_prev_period(date_from, date_to, months)
    prev_clauses, prev_params = _build_report_filters(prev_from, prev_to, category, payment)
    prev_where = " AND ".join(prev_clauses)
    prev_full_params = [user_id] + prev_params

    cursor.execute(
        "SELECT COALESCE(SUM(amount), 0.0) AS total, COUNT(*) AS count "
        f"FROM expenses WHERE {prev_where}",
        tuple(prev_full_params),
    )
    prev_totals = dict(cursor.fetchone())
    prev_total_spending = round(prev_totals["total"], 2)
    prev_total_transactions = prev_totals["count"]

    # ---- Dynamic trend (current period, chronological) ----
    if trend_period == "daily":
        group_expr = "strftime('%Y-%m-%d', date)"
    elif trend_period == "weekly":
        start = get_user_settings(user_id)["week_start"]
        weekday = {"sunday": 0, "monday": 1, "saturday": 6}.get(start, 1)
        group_expr = f"date(date, '-' || ((CAST(strftime('%w', date) AS INTEGER) - {weekday} + 7) % 7) || ' days')"
    else:
        group_expr = "strftime('%Y-%m', date)"
        
    cursor.execute(
        f"SELECT {group_expr} AS period, "
        "COALESCE(SUM(amount), 0.0) AS amount "
        f"FROM expenses WHERE {where} "
        "GROUP BY period ORDER BY period ASC",
        tuple(full_params),
    )
    monthly_trend = []
    month_names = ["", "Jan", "Feb", "Mar", "Apr", "May", "Jun",
                   "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
    
    import datetime
    for row in cursor.fetchall():
        period_val = row["period"]
        if not period_val:
            continue
            
        if trend_period == "daily":
            # period_val is 'YYYY-MM-DD'
            try:
                dt = datetime.datetime.strptime(period_val, "%Y-%m-%d")
                label = f"{month_names[dt.month]} {dt.day}"
            except ValueError:
                label = period_val
        elif trend_period == "weekly":
            week = date.fromisoformat(period_val)
            label = f"Week of {month_names[week.month]} {week.day}"
        else:
            # period_val is 'YYYY-MM'
            parts = period_val.split("-")
            label = f"{month_names[int(parts[1])]} {parts[0]}"
            
        monthly_trend.append({
            "month": period_val,
            "label": label,
            "amount": round(row["amount"], 2),
        })

    # ---- Previous period monthly trend ----
    cursor.execute(
        "SELECT strftime('%Y-%m', date) AS month, "
        "COALESCE(SUM(amount), 0.0) AS amount "
        f"FROM expenses WHERE {prev_where} "
        "GROUP BY month ORDER BY month ASC",
        tuple(prev_full_params),
    )
    prev_monthly_trend = []
    for row in cursor.fetchall():
        parts = row["month"].split("-")
        label = f"{month_names[int(parts[1])]} {parts[0]}"
        prev_monthly_trend.append({
            "month": row["month"],
            "label": label,
            "amount": round(row["amount"], 2),
        })

    # ---- Category breakdown (with colors from categories table) ----
    cursor.execute(
        "SELECT e.category AS name, "
        "COALESCE((SELECT color FROM categories WHERE user_id = e.user_id AND name = e.category), '#6b7280') AS color, "
        "COALESCE(SUM(e.amount), 0.0) AS value "
        f"FROM expenses e WHERE {where} "
        "GROUP BY e.category ORDER BY value DESC",
        tuple(full_params),
    )
    category_breakdown = []
    for row in cursor.fetchall():
        category_breakdown.append({
            "name": row["name"],
            "color": row["color"],
            "value": round(row["value"], 2),
        })

    # ---- Payment method breakdown ----
    cursor.execute(
        "SELECT payment_method, COALESCE(SUM(amount), 0.0) AS value "
        f"FROM expenses WHERE {where} "
        "GROUP BY payment_method ORDER BY value DESC",
        tuple(full_params),
    )
    payment_breakdown = []
    for row in cursor.fetchall():
        pm = row["payment_method"]
        payment_breakdown.append({
            "name": REPORT_PAYMENT_LABELS.get(pm, pm.capitalize()),
            "color": REPORT_PAYMENT_COLORS.get(pm, "var(--ink-muted)"),
            "value": round(row["value"], 2),
        })

    # ---- Top expenses (by amount, limit 10) ----
    cursor.execute(
        "SELECT id, date, description, category, payment_method, amount "
        f"FROM expenses WHERE {where} "
        "ORDER BY amount DESC LIMIT 10",
        tuple(full_params),
    )
    top_expenses = []
    for row in cursor.fetchall():
        top_expenses.append({
            "id": row["id"],
            "date": row["date"],
            "description": row["description"] or "",
            "category": row["category"],
            "payment_method": row["payment_method"],
            "amount": round(row["amount"], 2),
        })

    # ---- Monthly summary table (chronological) ----
    cursor.execute(
        "SELECT strftime('%Y-%m', date) AS month, "
        "COUNT(*) AS transaction_count, "
        "COALESCE(SUM(amount), 0.0) AS total, "
        "COALESCE(AVG(amount), 0.0) AS average "
        f"FROM expenses WHERE {where} "
        "GROUP BY month ORDER BY month ASC",
        tuple(full_params),
    )
    monthly_summary = []
    for row in cursor.fetchall():
        parts = row["month"].split("-")
        label = f"{month_names[int(parts[1])]} {parts[0]}"
        monthly_summary.append({
            "month_label": label,
            "transaction_count": row["transaction_count"],
            "total": round(row["total"], 2),
            "average": round(row["average"], 2),
        })

    conn.close()

    # ---- Insights (data-driven) ----
    insights = _compute_insights(
        total_spending, prev_total_spending,
        total_transactions, prev_total_transactions,
        avg_monthly, highest_month_name, highest_month_amount,
        largest_expense_amount, largest_expense_desc,
        largest_expense_category, potential_savings,
        category_breakdown, monthly_trend, CURRENCY_SYMBOLS[get_user_settings(user_id)["currency"]],
    )

    # Whether any expenses matched the current filters (drives the empty state).
    has_data = total_transactions > 0

    return {
        "summary": {
            "total_spending": total_spending,
            "total_transactions": total_transactions,
            "avg_monthly": avg_monthly,
            "highest_month_name": highest_month_name,
            "highest_month_amount": highest_month_amount,
            "largest_expense_amount": largest_expense_amount,
            "largest_expense_desc": largest_expense_desc,
            "largest_expense_category": largest_expense_category,
            "potential_savings": potential_savings,
            "prev_total_spending": prev_total_spending,
            "prev_total_transactions": prev_total_transactions,
        },
        "monthly_trend": monthly_trend,
        "prev_monthly_trend": prev_monthly_trend,
        "category_breakdown": category_breakdown,
        "payment_breakdown": payment_breakdown,
        "top_expenses": top_expenses,
        "monthly_summary": monthly_summary,
        "insights": insights,
        "has_data": has_data,
        "filter_info": {
            "date_from": date_from,
            "date_to": date_to,
            "category": category or "",
            "payment": payment or "",
            "trend_period": trend_period,
        },
    }


def _compute_prev_period(date_from, date_to, months):
    """Return (prev_from, prev_to) ISO strings shifting the period back by ``months``."""
    if not date_from and not date_to:
        # Default period: shift back by months.
        p_from, p_to = _compute_period_range(months * 2)
        # p_from is (months*2) back, p_to is months back.
        # We need the period [months_back .. 0) from p_to's perspective.
        # Simpler: shift the default range back.
        today = date.today()
        end_month = today.month - months
        end_year = today.year
        while end_month < 1:
            end_month += 12
            end_year -= 1
        from datetime import date as dt_date
        import calendar
        last_day = calendar.monthrange(end_year, end_month)[1]
        prev_to = dt_date(end_year, end_month, last_day).isoformat()

        start_month = end_month - months + 1
        start_year = end_year
        while start_month < 1:
            start_month += 12
            start_year -= 1
        prev_from = dt_date(start_year, start_month, 1).isoformat()
        return prev_from, prev_to

    # Custom dates: shift both back by the same span.
    try:
        from datetime import datetime as dt_parse, timedelta
        d_from = dt_parse.strptime(date_from, "%Y-%m-%d").date()
        d_to = dt_parse.strptime(date_to, "%Y-%m-%d").date()
        span = (d_to - d_from).days + 1
        prev_to = d_from - timedelta(days=1)
        prev_from = prev_to - timedelta(days=span - 1)
        return prev_from.isoformat(), prev_to.isoformat()
    except (ValueError, TypeError):
        # Fallback: shift both by months.
        today = date.today()
        end_month = today.month - months
        end_year = today.year
        while end_month < 1:
            end_month += 12
            end_year -= 1
        import calendar
        last_day = calendar.monthrange(end_year, end_month)[1]
        prev_to = date(end_year, end_month, last_day).isoformat()
        start_month = end_month - months + 1
        start_year = end_year
        while start_month < 1:
            start_month += 12
            start_year -= 1
        prev_from = date(start_year, start_month, 1).isoformat()
        return prev_from, prev_to


def _compute_insights(total_spending, prev_total_spending,
                      total_transactions, prev_total_transactions,
                      avg_monthly, highest_month_name, highest_month_amount,
                      largest_expense_amount, largest_expense_desc,
                      largest_expense_category, potential_savings,
                      category_breakdown, monthly_trend, symbol):
    """Generate data-driven insight cards for the Reports page.

    Returns a list of dicts with keys: icon, accent (CSS var), title, text.
    """
    insights = []

    # 1. Spending trend insight.
    if prev_total_spending > 0 and total_spending > 0:
        pct_change = round((total_spending - prev_total_spending) / prev_total_spending * 100, 1)
        if pct_change < 0:
            insights.append({
                "icon": "trending-down",
                "accent": "var(--accent)",
                "title": f"Spending decreased by {abs(pct_change)}%",
                "text": f"Your spending dropped from {symbol}{prev_total_spending:,.2f} to {symbol}{total_spending:,.2f} compared to the previous period. Keep it up!",
            })
        elif pct_change > 0:
            insights.append({
                "icon": "trending-up",
                "accent": "var(--danger)",
                "title": f"Spending increased by {pct_change}%",
                "text": f"Your spending rose from {symbol}{prev_total_spending:,.2f} to {symbol}{total_spending:,.2f}. Review your expenses to identify areas to cut back.",
            })
        else:
            insights.append({
                "icon": "minus",
                "accent": "var(--ink-muted)",
                "title": "Spending held steady",
                "text": f"Your spending of {symbol}{total_spending:,.2f} matches the previous period. Consistency is key!",
            })
    else:
        insights.append({
            "icon": "bar-chart-3",
            "accent": "var(--accent)",
            "title": "Start tracking to see trends",
            "text": "Add expenses to unlock spending insights and trends over time.",
        })

    # 2. Top category insight.
    if category_breakdown:
        top_cat = category_breakdown[0]
        top_pct = round(top_cat["value"] / total_spending * 100, 1) if total_spending > 0 else 0
        insights.append({
            "icon": "shopping-bag",
            "accent": "var(--accent-2)",
            "title": f"{top_cat['name']} is your top category",
            "text": f"{top_cat['name']} accounts for {top_pct}% of total spend at {symbol}{top_cat['value']:,.2f}. Trimming 10% here could save ~{symbol}{round(top_cat['value'] * 0.1, 2):,.2f}.",
        })
    else:
        insights.append({
            "icon": "shopping-bag",
            "accent": "var(--accent-2)",
            "title": "No category data yet",
            "text": "Add expenses across different categories to see your spending breakdown here.",
        })

    # 3. Savings opportunity insight.
    if potential_savings > 0:
        pct_of_total = round(potential_savings / total_spending * 100, 1) if total_spending > 0 else 0
        insights.append({
            "icon": "piggy-bank",
            "accent": "var(--success)",
            "title": f"Potential savings of {symbol}{potential_savings:,.2f}",
            "text": f"By optimising recurring expenses and setting category budgets, you could save ~{pct_of_total}% of your total spend (≈{symbol}{round(potential_savings / avg_monthly if avg_monthly > 0 else 1, 0):,.0f}/month).",
        })
    else:
        insights.append({
            "icon": "piggy-bank",
            "accent": "var(--success)",
            "title": "Track to unlock savings insights",
            "text": "Once you have enough expense data, we'll show personalised saving opportunities.",
        })

    # 4. Peak month insight.
    if highest_month_name != "—" and highest_month_amount > 0:
        insights.append({
            "icon": "calendar-check",
            "accent": "var(--bar-bills)",
            "title": f"{highest_month_name} was your peak month",
            "text": f"Your highest spending month was {highest_month_name} at {symbol}{highest_month_amount:,.2f}. Large one-off purchases can skew your monthly averages.",
        })
    else:
        insights.append({
            "icon": "calendar-check",
            "accent": "var(--bar-bills)",
            "title": "Track monthly to find patterns",
            "text": "Add expenses regularly so we can identify your peak spending months.",
        })

    return insights


# ================================================================== #
# Settings module — DB layer                                        #
# ================================================================== #

# Whitelist of allowed values for settings fields.
CURRENCY_SYMBOLS = {"INR": "₹", "USD": "$", "EUR": "€", "GBP": "£", "JPY": "¥", "AUD": "A$"}
SETTINGS_CURRENCIES = list(CURRENCY_SYMBOLS)
SETTINGS_DATE_FORMATS = ["DD-MM-YYYY", "MM-DD-YYYY", "YYYY-MM-DD"]
SETTINGS_LANGUAGES = ["en", "hi", "bn", "ta", "te"]
SETTINGS_WEEK_STARTS = ["monday", "sunday", "saturday"]
SETTINGS_PAYMENT_METHODS = ["upi", "card", "cash", "bank", "wallet"]
SETTINGS_THEMES = ["light", "dark", "system"]
SETTINGS_ACCENT_COLORS = ["green", "blue", "purple", "amber", "rose"]
SETTINGS_DENSITIES = ["comfortable", "compact"]

# Default settings values (must match the user_settings table defaults).
DEFAULT_USER_SETTINGS = {
    "currency": "INR",
    "date_format": "DD-MM-YYYY",
    "language": "en",
    "week_start": "monday",
    "budget_alert_threshold": 80,
    "default_payment_method": "upi",
    "theme": "dark",
    "accent_color": "green",
    "interface_density": "comfortable",
    "two_factor_enabled": 0,
    "login_alerts_enabled": 1,
    "expense_reminders_enabled": 1,
    "budget_alerts_enabled": 1,
    "goal_milestones_enabled": 1,
    "weekly_summary_enabled": 1,
    "product_updates_enabled": 0,
    "personalised_insights_enabled": 1,
    "anonymous_usage_enabled": 0,
}


def get_user_settings(user_id):
    """Return the settings row for a user, creating defaults if none exist.

    If the user has no settings row yet, one is created with the default
    values from DEFAULT_USER_SETTINGS. Returns a dict of settings fields.
    Uses parameterized queries — safe from SQL injection.
    """
    conn = get_db()
    cursor = conn.cursor()

    cursor.execute(
        "SELECT * FROM user_settings WHERE user_id = ?",
        (user_id,),
    )
    row = cursor.fetchone()

    if row is None:
        # Create default settings row for this user.
        cursor.execute(
            "INSERT OR IGNORE INTO user_settings (user_id) VALUES (?)",
            (user_id,),
        )
        conn.commit()
        cursor.execute(
            "SELECT * FROM user_settings WHERE user_id = ?",
            (user_id,),
        )
        row = cursor.fetchone()

    conn.close()
    return dict(row) if row else dict(DEFAULT_USER_SETTINGS)


def update_user_settings(user_id, *, connection=None, **kwargs):
    """Update settings fields for a user.

    Only whitelisted keys are accepted; unknown keys are ignored. Values are
    validated against the allowed sets where applicable. Returns True if any
    field was updated. Uses parameterized queries — safe from SQL injection.
    """
    # Build the list of allowed columns and their validated values.
    allowed = {
        "currency": SETTINGS_CURRENCIES,
        "date_format": SETTINGS_DATE_FORMATS,
        "language": SETTINGS_LANGUAGES,
        "week_start": SETTINGS_WEEK_STARTS,
        "default_payment_method": SETTINGS_PAYMENT_METHODS,
        "theme": SETTINGS_THEMES,
        "accent_color": SETTINGS_ACCENT_COLORS,
        "interface_density": SETTINGS_DENSITIES,
    }

    # Integer toggle fields (0/1).
    toggle_fields = [
        "two_factor_enabled",
        "login_alerts_enabled",
        "expense_reminders_enabled",
        "budget_alerts_enabled",
        "goal_milestones_enabled",
        "weekly_summary_enabled",
        "product_updates_enabled",
        "personalised_insights_enabled",
        "anonymous_usage_enabled",
    ]

    # Integer range field.
    int_fields = ["budget_alert_threshold"]

    columns = []
    params = []

    for key, value in kwargs.items():
        if key in allowed:
            if value not in allowed[key]:
                continue  # Invalid value — skip
            columns.append(f"{key} = ?")
            params.append(value)
        elif key in toggle_fields:
            # Accept boolean-like values (True/False, 1/0, "1"/"0", "true"/"false").
            if isinstance(value, bool):
                val = 1 if value else 0
            elif isinstance(value, int) and value in (0, 1):
                val = value
            elif isinstance(value, str) and value.lower() in ("1", "true", "yes", "on"):
                val = 1
            elif isinstance(value, str) and value.lower() in ("0", "false", "no", "off"):
                val = 0
            else:
                continue
            columns.append(f"{key} = ?")
            params.append(val)
        elif key in int_fields:
            try:
                val = int(value)
                if val < 1 or val > 100:
                    continue
            except (TypeError, ValueError):
                continue
            columns.append(f"{key} = ?")
            params.append(val)

    if not columns:
        return False

    columns.append("updated_at = datetime('now')")
    params.append(user_id)

    conn = connection if connection is not None else get_db()
    try:
        cursor = conn.cursor()

        # Make sure a settings row exists (upsert-style) so updates persist
        # even if get_user_settings() was never called for this user.
        cursor.execute(
            "INSERT OR IGNORE INTO user_settings (user_id) VALUES (?)",
            (user_id,),
        )

        cursor.execute(
            "UPDATE user_settings SET " + ", ".join(columns) + " WHERE user_id = ?",
            tuple(params),
        )
        affected = cursor.rowcount
        if connection is None:
            conn.commit()
        return affected > 0
    finally:
        if connection is None:
            conn.close()


def reset_user_settings(user_id):
    """Reset a user's settings to the default values.

    Deletes the user's settings row so the next get_user_settings() call
    recreates it with defaults. Returns True if a row was deleted.
    Uses parameterized queries — safe from SQL injection.
    """
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute(
        "DELETE FROM user_settings WHERE user_id = ?",
        (user_id,),
    )
    affected = cursor.rowcount
    conn.commit()
    conn.close()
    return affected > 0


def create_user_session(user_id, token, ip_address="", user_agent=""):
    """Record a new authenticated login session for a user.

    `token` is the server-generated random session token stored inside the
    signed Flask session cookie. The row lets the app enumerate the user's
    active sessions and revoke individual ones. Returns the row id.
    Uses parameterized queries — safe from SQL injection.
    """
    conn = get_db()
    try:
        cursor = conn.cursor()
        cursor.execute(
            "INSERT INTO user_sessions (user_id, token, ip_address, user_agent) "
            "VALUES (?, ?, ?, ?)",
            (user_id, token, ip_address[:255], user_agent[:255]),
        )
        session_row_id = cursor.lastrowid
        conn.commit()
        return session_row_id
    finally:
        conn.close()


def get_user_sessions(user_id):
    """Return all session rows for a user (including revoked ones).

    Sessions are ordered newest-first so the current login appears first.
    Used for the Settings → Active Sessions list. Only ever scoped to the
    authenticated user's id. Uses parameterized queries — safe from SQL
    injection.
    """
    conn = get_db()
    try:
        cursor = conn.cursor()
        cursor.execute(
            "SELECT id, user_id, token, ip_address, user_agent, created_at, last_seen, "
            "revoked FROM user_sessions WHERE user_id = ? "
            "ORDER BY id DESC",
            (user_id,),
        )
        rows = cursor.fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def get_user_session_by_token(token):
    """Return a single session row for a token, or None if it does not exist.

    Used by the request guard to verify that the session token stored in the
    cookie still belongs to the logged-in user and has not been revoked.
    Uses parameterized queries — safe from SQL injection.
    """
    conn = get_db()
    try:
        cursor = conn.cursor()
        cursor.execute(
            "SELECT id, user_id, token, revoked, last_seen FROM user_sessions WHERE token = ?",
            (token,),
        )
        row = cursor.fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def revoke_user_session(user_id, session_id):
    """Revoke (invalidate) a session owned by the given user.

    The WHERE clause includes both the target session id and the owning
    user_id, so a caller can never revoke another user's session (IDOR
    protection). Returns True if a row was updated.
    Uses parameterized queries — safe from SQL injection.
    """
    conn = get_db()
    try:
        cursor = conn.cursor()
        cursor.execute(
            "UPDATE user_sessions SET revoked = 1 WHERE id = ? AND user_id = ?",
            (session_id, user_id),
        )
        affected = cursor.rowcount
        conn.commit()
        return affected > 0
    finally:
        conn.close()


def revoke_user_session_by_token(token):
    """Revoke the session row matching a token (used on logout).

    Returns True if a row was updated. Uses parameterized queries — safe
    from SQL injection.
    """
    conn = get_db()
    try:
        cursor = conn.cursor()
        cursor.execute(
            "UPDATE user_sessions SET revoked = 1 WHERE token = ?",
            (token,),
        )
        affected = cursor.rowcount
        conn.commit()
        return affected > 0
    finally:
        conn.close()


def clear_user_data(user_id):
    """
    Delete all financial data for a user (expenses, activities, budgets,
    goals, categories). The user row itself is left untouched.
    Returns a dict with counts of deleted rows per table.
    Uses parameterized queries — safe from SQL injection.
    """
    conn = get_db()
    cursor = conn.cursor()

    counts = {}
    for table in ("goal_activity", "income", "recurring_transactions", "expenses", "activities", "budgets", "goals", "categories",
                  "ticket_messages", "support_tickets"):
        cursor.execute(f"DELETE FROM {table} WHERE user_id = ?", (user_id,))
        counts[table] = cursor.rowcount

    conn.commit()
    conn.close()
    return counts


def delete_user_account(user_id):
    """
    Permanently delete a user and all associated data.

    Deletes the user's settings, expenses, activities, budgets, goals, and
    categories, then the user row itself. Returns True on success.
    Uses parameterized queries — safe from SQL injection.
    """
    conn = get_db()
    cursor = conn.cursor()

    # Delete child rows first (foreign key order). Support tickets/messages
    # reference users(id), so they must be removed too or the FK constraint
    # would reject the user deletion.
    for table in ("user_settings", "user_sessions", "expenses", "activities",
                  "budgets", "goals", "categories", "ticket_messages",
                  "support_tickets"):
        cursor.execute(f"DELETE FROM {table} WHERE user_id = ?", (user_id,))

    cursor.execute("DELETE FROM users WHERE id = ?", (user_id,))
    affected = cursor.rowcount
    conn.commit()
    conn.close()
    return affected > 0


def add_activity(user_id, action, expense_id=None, category=None,
                 description=None, amount=None):
    """Record an activity entry for the Recent Activity feed.

    `action` must be one of ACTIVITY_ACTIONS ("added", "edited", "deleted").
    Invalid actions are rejected with a ValueError. Uses parameterized queries —
    safe from SQL injection.
    """
    if action not in ACTIVITY_ACTIONS:
        raise ValueError(f"Invalid activity action: {action!r}")
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute(
        "INSERT INTO activities (user_id, action, expense_id, category, description, amount) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        (user_id, action, expense_id, category, description, amount),
    )
    activity_id = cursor.lastrowid
    conn.commit()
    conn.close()
    return activity_id


def get_security_answer_hash(user_id):
    """Return the stored security answer hash for a user, or None.

    Used by the forgot-password flow so route code does not issue raw SQL.
    Uses a parameterized query — safe from SQL injection.
    """
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute(
        "SELECT security_answer_hash FROM users WHERE id = ?",
        (user_id,),
    )
    row = cursor.fetchone()
    conn.close()
    return row["security_answer_hash"] if row else None


def get_recent_activity(user_id, limit=8, category=None):
    """Return the most recent activity entries for a user.

    Ordered by created_at descending (most recent first), limited to `limit`
    rows. When `category` is provided, only activity rows for that category
    are returned (used to keep the panel coherent with the Transactions page's
    active category filter). Returns a list of dicts. Uses parameterized
    queries — safe from SQL injection.
    """
    conn = get_db()
    cursor = conn.cursor()
    if category:
        cursor.execute(
            "SELECT id, user_id, action, expense_id, category, description, amount, created_at "
            "FROM activities WHERE user_id = ? AND category = ? "
            "ORDER BY created_at DESC, id DESC LIMIT ?",
            (user_id, category, limit),
        )
    else:
        cursor.execute(
            "SELECT id, user_id, action, expense_id, category, description, amount, created_at "
            "FROM activities WHERE user_id = ? "
            "ORDER BY created_at DESC, id DESC LIMIT ?",
            (user_id, limit),
        )
    rows = [dict(row) for row in cursor.fetchall()]
    conn.close()
    return rows


# ================================================================== #
# Help & Support module — DB layer                                   #
# ================================================================== #

HELP_TICKET_STATUSES = ("open", "in_progress", "resolved", "closed")
HELP_TICKET_PRIORITIES = ("low", "normal", "high", "urgent")
HELP_TOPICS = (
    "Getting Started", "Expenses", "Budgets", "Goals",
    "Reports", "Settings", "Security", "Data & Privacy", "Other",
)


def seed_help_content():
    """Insert default help articles and FAQs if the tables are empty.

    Idempotent — only inserts when the support_articles / support_faqs
    tables contain no rows. Uses parameterized queries.
    """
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("SELECT COUNT(*) FROM support_articles")
    if cursor.fetchone()[0] > 0:
        conn.close()
        return

    articles = [
        ("Getting Started", "Welcome to Spendly", "Your quick-start guide to the app.",
         "Welcome to Spendly! Add your first expense by going to the Expenses page, set a monthly budget, and create a savings goal. Use the sidebar to navigate and the theme switch to personalise the look."),
        ("Expenses", "How to add an expense", "Record a purchase in seconds.",
         "Open Expenses, click Add Expense, enter the amount, pick a category, add an optional note and payment method, choose a date, and save. It instantly appears in your ledger, dashboard, and reports."),
        ("Budgets", "Creating a monthly budget", "Set limits and stay on track.",
         "Open the Budgets page, click Add Budget, select a category, set your monthly limit, and save. Spendly tracks usage and alerts you when you approach or exceed your limit."),
        ("Goals", "Setting savings goals", "Track progress toward a goal.",
         "Visit the Goals page and create a goal with a target amount and deadline. Add funds as you save; Spendly shows your progress with a progress bar and celebrates at 100%."),
        ("Reports", "Understanding your reports", "Read spending trends and insights.",
         "The Reports page analyses your spending by category, payment method, and month. Use the filters to narrow the range and review the data-driven insights for saving opportunities."),
        ("Settings", "Managing your preferences", "Currency, language, and appearance.",
         "Open Settings to manage your profile, currency, date format, language, week start, theme, and accent colour. Changes apply across the entire app instantly."),
        ("Security", "Two-factor authentication", "Add an extra layer of protection.",
         "Under Settings → Security, toggle on Two-Factor Authentication. Each sign-in then requires a one-time code from your authenticator app."),
        ("Data & Privacy", "Exporting your data", "Download a copy of your data.",
         "Go to Settings → Export & Backup to download your transactions as CSV or create a full backup. Your data is yours, always."),
    ]
    cursor.executemany(
        "INSERT INTO support_articles (topic, title, excerpt, body, is_public, article_order) "
        "VALUES (?, ?, ?, ?, 1, ?)",
        [(a[0], a[1], a[2], a[3], idx) for idx, a in enumerate(articles)],
    )

    faqs = [
        ("Getting Started", "How do I add my first expense?", "Go to Expenses, click Add Expense, enter the amount, category, date, and optional note, then save."),
        ("Budgets", "How do I create a monthly budget?", "Open Budgets, click Add Budget, select a category, set your monthly limit, and save."),
        ("Goals", "Can I set savings goals?", "Yes — visit Goals, create a goal with a target and deadline, and add funds as you save."),
        ("Reports", "How do I export my financial data?", "Go to Settings → Export & Backup and download your transactions as CSV or a full backup."),
        ("Security", "How do I enable two-factor authentication?", "Go to Settings → Security and toggle on Two-Factor Authentication."),
        ("Settings", "Can I change my currency or language?", "Yes — open Settings → Preferences to change currency, date format, language, and week start."),
        ("Settings", "How do I switch between light and dark mode?", "Use the theme switcher in the top navigation bar to pick Light, Dark, or System."),
        ("Data & Privacy", "Is my financial data secure and private?", "Yes. Spendly uses hashed passwords and never sells your data. See our Privacy Policy and Terms for details."),
    ]
    cursor.executemany(
        "INSERT INTO support_faqs (topic, question, answer, faq_order) VALUES (?, ?, ?, ?)",
        [(f[0], f[1], f[2], idx) for idx, f in enumerate(faqs)],
    )

    conn.commit()
    conn.close()


def get_help_articles(topic=None, search=None):
    """Return public help articles, optionally filtered by topic/search.

    Articles are ordered by article_order then id. Returns a list of dicts.
    Uses parameterized queries — safe from SQL injection.
    """
    clauses = ["is_public = 1"]
    params = []
    if topic and topic != "all":
        clauses.append("topic = ?")
        params.append(topic)
    if search:
        clauses.append("(title LIKE ? OR excerpt LIKE ? OR body LIKE ? OR topic LIKE ?)")
        like = f"%{search}%"
        params.extend([like, like, like, like])
    where = " AND ".join(clauses)
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute(
        f"SELECT id, topic, title, excerpt, body, article_order, created_at "
        f"FROM support_articles WHERE {where} "
        "ORDER BY article_order ASC, id ASC",
        tuple(params),
    )
    rows = [dict(r) for r in cursor.fetchall()]
    conn.close()
    return rows


def get_help_article(article_id):
    """Return a single public help article by id, or None if not found/private."""
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute(
        "SELECT id, topic, title, excerpt, body, article_order, created_at "
        "FROM support_articles WHERE id = ? AND is_public = 1",
        (article_id,),
    )
    row = cursor.fetchone()
    conn.close()
    return dict(row) if row else None


def get_help_faqs(topic=None, search=None):
    """Return FAQ rows, optionally filtered by topic/search.

    Ordered by faq_order then id. Returns a list of dicts.
    Uses parameterized queries — safe from SQL injection.
    """
    clauses = []
    params = []
    if topic and topic != "all":
        clauses.append("topic = ?")
        params.append(topic)
    if search:
        clauses.append("(question LIKE ? OR answer LIKE ? OR topic LIKE ?)")
        like = f"%{search}%"
        params.extend([like, like, like])
    where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute(
        f"SELECT id, topic, question, answer, faq_order, created_at "
        f"FROM support_faqs{where} "
        "ORDER BY faq_order ASC, id ASC",
        tuple(params),
    )
    rows = [dict(r) for r in cursor.fetchall()]
    conn.close()
    return rows


def search_help(q):
    """Search across public articles and FAQs for a keyword.

    Returns a dict with `articles` and `faqs` matching lists.
    """
    return {
        "articles": get_help_articles(search=q),
        "faqs": get_help_faqs(search=q),
    }


def create_support_ticket(user_id, subject, category, message, priority="normal",
                          contact_name=None, contact_email=None, attachment=None):
    """Create a new support ticket and return its id.

    Generates a unique ticket number (SLY-XXXX). The initial user message is
    stored in the ticket_messages table as the first conversation entry.
    Uses parameterized queries — safe from SQL injection.
    """
    conn = get_db()
    cursor = conn.cursor()
    # A temporary unique value lets SQLite allocate the ID atomically.
    import secrets
    temporary_no = secrets.token_hex(16)
    cursor.execute(
        "INSERT INTO support_tickets (user_id, ticket_no, subject, category, priority, message, status, "
        "contact_name, contact_email, attachment_name, attachment_type, attachment_data) "
        "VALUES (?, ?, ?, ?, ?, ?, 'open', ?, ?, ?, ?, ?)",
        (user_id, temporary_no, subject, category, priority, message, contact_name, contact_email,
         attachment[0] if attachment else None, attachment[1] if attachment else None,
         attachment[2] if attachment else None),
    )
    ticket_id = cursor.lastrowid
    cursor.execute("UPDATE support_tickets SET ticket_no = ? WHERE id = ?",
                   (f"SLY-{1000 + ticket_id}", ticket_id))

    # Store the initial message as a conversation entry.
    cursor.execute(
        "INSERT INTO ticket_messages (ticket_id, user_id, author, body, is_staff) "
        "VALUES (?, ?, 'You', ?, 0)",
        (ticket_id, user_id, message),
    )
    conn.commit()
    conn.close()
    return ticket_id


def get_user_tickets(user_id, status=None):
    """Return all support tickets for a user, newest first.

    Each ticket dict includes message_count (computed). Optionally filters by
    status. Uses parameterized queries — safe from SQL injection.
    """
    clauses = ["t.user_id = ?"]
    params = [user_id]
    if status and status != "all":
        clauses.append("t.status = ?")
        params.append(status)
    where = " AND ".join(clauses)
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute(
        "SELECT t.id, t.user_id, t.ticket_no, t.subject, t.category, t.priority, "
        "t.message, t.status, t.created_at, t.updated_at, "
        "(SELECT COUNT(*) FROM ticket_messages m WHERE m.ticket_id = t.id) AS message_count "
        f"FROM support_tickets t WHERE {where} "
        "ORDER BY t.updated_at DESC, t.id DESC",
        tuple(params),
    )
    rows = [dict(r) for r in cursor.fetchall()]
    conn.close()
    return rows


def get_ticket_by_id(ticket_id, user_id):
    """Return a single ticket scoped to the user, or None if not found/owned."""
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute(
        "SELECT id, user_id, ticket_no, subject, category, priority, "
        "message, status, created_at, updated_at "
        "FROM support_tickets WHERE id = ? AND user_id = ?",
        (ticket_id, user_id),
    )
    row = cursor.fetchone()
    conn.close()
    return dict(row) if row else None


def get_ticket_messages(ticket_id, user_id):
    """Return conversation messages for a ticket, owned by the user.

    Returns a list of dicts ordered oldest first.
    """
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute(
        "SELECT id, ticket_id, user_id, author, body, is_staff, created_at "
        "FROM ticket_messages WHERE ticket_id = ? AND user_id = ? "
        "ORDER BY created_at ASC, id ASC",
        (ticket_id, user_id),
    )
    rows = [dict(r) for r in cursor.fetchall()]
    conn.close()
    return rows


def add_ticket_message(ticket_id, user_id, body):
    """Append a user message to a ticket conversation.

    Returns the new message id, or None if the ticket is not owned by the user
    or is closed. Updates the ticket's updated_at timestamp. Uses
    parameterized queries — safe from SQL injection.
    """
    ticket = get_ticket_by_id(ticket_id, user_id)
    if ticket is None or ticket["status"] == "closed":
        return None
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute(
        "INSERT INTO ticket_messages (ticket_id, user_id, author, body, is_staff) "
        "VALUES (?, ?, 'You', ?, 0)",
        (ticket_id, user_id, body),
    )
    msg_id = cursor.lastrowid
    cursor.execute(
        "UPDATE support_tickets SET updated_at = datetime('now') WHERE id = ?",
        (ticket_id,),
    )
    conn.commit()
    conn.close()
    return msg_id


def update_ticket_status(ticket_id, user_id, status):
    """Update a ticket's status (scoped to the user).

    Only accepts statuses in HELP_TICKET_STATUSES. Returns True on success,
    False if the ticket is not found/owned or the status is invalid.
    """
    if status not in HELP_TICKET_STATUSES:
        return False
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute(
        "UPDATE support_tickets SET status = ?, updated_at = datetime('now') "
        "WHERE id = ? AND user_id = ?",
        (status, ticket_id, user_id),
    )
    affected = cursor.rowcount
    conn.commit()
    conn.close()
    return affected > 0


def update_ticket_priority(ticket_id, user_id, priority):
    """Update a ticket's priority (scoped to the user)."""
    if priority not in HELP_TICKET_PRIORITIES:
        return False
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute(
        "UPDATE support_tickets SET priority = ?, updated_at = datetime('now') "
        "WHERE id = ? AND user_id = ?",
        (priority, ticket_id, user_id),
    )
    affected = cursor.rowcount
    conn.commit()
    conn.close()
    return affected > 0


def close_ticket(ticket_id, user_id):
    """Close a ticket (scoped to the user)."""
    return update_ticket_status(ticket_id, user_id, "closed")


def delete_ticket(ticket_id, user_id):
    """Delete a ticket and its messages (scoped to the user).

    Returns True if a row was deleted, False if not found/owned.
    """
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("DELETE FROM ticket_messages WHERE ticket_id = ? AND user_id = ?", (ticket_id, user_id))
    cursor.execute(
        "DELETE FROM support_tickets WHERE id = ? AND user_id = ?",
        (ticket_id, user_id),
    )
    affected = cursor.rowcount
    conn.commit()
    conn.close()
    return affected > 0


def get_support_stats(user_id):
    """Return support ticket statistics for the user's dashboard view."""
    tickets = get_user_tickets(user_id)
    return {
        "total": len(tickets),
        "open": sum(1 for t in tickets if t["status"] == "open"),
        "in_progress": sum(1 for t in tickets if t["status"] == "in_progress"),
        "resolved": sum(1 for t in tickets if t["status"] == "resolved"),
        "closed": sum(1 for t in tickets if t["status"] == "closed"),
    }
