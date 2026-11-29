from contextlib import closing


def initialize_goal_history(cursor):
    """Record goal changes in the same SQLite transaction as the goal."""
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS goal_activity (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            goal_id INTEGER NOT NULL,
            goal_name TEXT NOT NULL,
            action TEXT NOT NULL,
            amount REAL,
            created_at TEXT NOT NULL DEFAULT (datetime('now'))
        )
    """)
    cursor.execute("CREATE INDEX IF NOT EXISTS goal_activity_user ON goal_activity(user_id, id DESC)")
    cursor.execute("""
        CREATE TRIGGER IF NOT EXISTS record_new_goal AFTER INSERT ON goals
        BEGIN
            INSERT INTO goal_activity (user_id, goal_id, goal_name, action, amount)
            VALUES (NEW.user_id, NEW.id, NEW.name, 'created', NEW.target_amount);
            INSERT INTO goal_activity (user_id, goal_id, goal_name, action, amount)
            SELECT NEW.user_id, NEW.id, NEW.name, 'completed', NEW.target_amount
            WHERE NEW.saved_amount >= NEW.target_amount;
        END
    """)
    cursor.execute("""
        CREATE TRIGGER IF NOT EXISTS record_goal_changes AFTER UPDATE ON goals
        BEGIN
            INSERT INTO goal_activity (user_id, goal_id, goal_name, action, amount)
            SELECT NEW.user_id, NEW.id, NEW.name, 'funded', NEW.saved_amount - OLD.saved_amount
            WHERE NEW.saved_amount > OLD.saved_amount;
            INSERT INTO goal_activity (user_id, goal_id, goal_name, action, amount)
            SELECT NEW.user_id, NEW.id, NEW.name, 'target', NEW.target_amount
            WHERE NEW.target_amount <> OLD.target_amount;
            INSERT INTO goal_activity (user_id, goal_id, goal_name, action)
            SELECT NEW.user_id, NEW.id, NEW.name, CASE WHEN NEW.status = 'paused' THEN 'paused' ELSE 'resumed' END
            WHERE (NEW.status = 'paused') <> (OLD.status = 'paused') AND NEW.saved_amount < NEW.target_amount;
            INSERT INTO goal_activity (user_id, goal_id, goal_name, action, amount)
            SELECT NEW.user_id, NEW.id, NEW.name, 'completed', NEW.target_amount
            WHERE NEW.saved_amount >= NEW.target_amount AND OLD.saved_amount < OLD.target_amount;
        END
    """)


def goal_history(user_id, goal_id=None, limit=8):
    from .db import get_db

    where = "user_id = ?"
    params = [user_id]
    if goal_id is not None:
        where += " AND goal_id = ?"
        params.append(goal_id)
    with closing(get_db()) as conn:
        return conn.execute(
            "SELECT * FROM goal_activity WHERE " + where + " ORDER BY id DESC LIMIT ?",
            (*params, limit),
        ).fetchall()
