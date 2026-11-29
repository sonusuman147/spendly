def initialize_account_settings(cursor):
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS account_security (
            user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
            verified_email TEXT, pending_email TEXT, email_token_hash TEXT, email_expires INTEGER,
            totp_secret BLOB, totp_pending BLOB, totp_counter INTEGER NOT NULL DEFAULT -1,
            avatar BLOB
        )
    """)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS account_mail_log (
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            event TEXT NOT NULL, delivered_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY (user_id, event)
        )
    """)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS usage_totals (
            day TEXT NOT NULL, page TEXT NOT NULL, visits INTEGER NOT NULL,
            PRIMARY KEY (day, page)
        )
    """)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS account_recovery_codes (
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            code_hash TEXT NOT NULL, PRIMARY KEY (user_id, code_hash)
        )
    """)
