import hmac
import secrets
from contextlib import closing
from time import time

from flask import abort, current_app, request, session
from werkzeug.exceptions import TooManyRequests

from database.db import get_db


def csrf_token():
    if "_csrf" not in session:
        session["_csrf"] = secrets.token_urlsafe(32)
    return session["_csrf"]


def protect_csrf():
    if not current_app.config["CSRF_ENABLED"] or request.method in {"GET", "HEAD", "OPTIONS"}:
        return
    expected = session.get("_csrf")
    supplied = request.headers.get("X-CSRF-Token") or request.form.get("_csrf", "")
    if not expected or not hmac.compare_digest(expected.encode(), supplied.encode()):
        abort(400, "Your form expired. Reload the page and try again.")


def rate_limit_requests():
    """Share rate limits between workers using the application's database."""
    if request.method != "POST" or not current_app.config["RATE_LIMIT_ENABLED"]:
        return
    policies = {
        "accounts.login": ("login", 15),
        "accounts.register": ("register", 10),
        "accounts.forgot_password": ("recovery", 10),
        "accounts.reset_password": ("recovery", 10),
        "receipts.scan_receipt": ("receipt", 12),
    }
    policy = policies.get(request.endpoint)
    if not policy:
        return

    scope, limit = policy
    seconds = int(time())
    bucket = seconds // 900
    client = str(session["user_id"]) if scope == "receipt" and "user_id" in session else request.remote_addr or "unknown"
    with closing(get_db()) as db, db:
        attempts = db.execute("""
            INSERT INTO auth_attempts (scope, client, bucket, attempts) VALUES (?, ?, ?, 1)
            ON CONFLICT (scope, client, bucket) DO UPDATE SET attempts = min(attempts + 1, ?)
            RETURNING attempts
        """, (scope, client, bucket, limit + 1)).fetchone()[0]
        db.execute("DELETE FROM auth_attempts WHERE bucket < ?", (bucket - 1,))
    if attempts > limit:
        raise TooManyRequests(retry_after=900 - seconds % 900)
