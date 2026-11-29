import base64
import hashlib
import hmac
import io
import os
import re
import secrets
import smtplib
import struct
import time
import warnings
from contextlib import closing
from urllib.parse import urlsplit

from cryptography.fernet import Fernet, InvalidToken
from flask import Blueprint, Response, abort, current_app, flash, redirect, render_template, request, session, url_for
from PIL import Image, ImageOps
from werkzeug.security import check_password_hash

from database.db import get_db
from .access import login_required
from .bootstrap import cached_preferences
from .notifications import mail_configured, send_email

bp = Blueprint("account_security", __name__)


def account_state(user_id):
    with closing(get_db()) as db:
        row = db.execute("SELECT * FROM account_security WHERE user_id = ?", (user_id,)).fetchone()
    return dict(row) if row else {}


def password_verified(user_id, password, db=None):
    if db is None:
        with closing(get_db()) as connection:
            return password_verified(user_id, password, connection)
    row = db.execute("SELECT password_hash FROM users WHERE id = ?", (user_id,)).fetchone()
    return bool(row and 0 < len(password) <= 1024 and check_password_hash(row[0], password))


def email_available():
    try:
        address = urlsplit(os.getenv("SPENDLY_PUBLIC_URL", ""))
        return bool(mail_configured() and address.scheme == "https" and address.hostname
                    and not address.username and not address.query and not address.fragment
                    and address.path in ("", "/"))
    except ValueError:
        return False


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def account_page(mode, **context):
    return render_template("settings_account.html", mode=mode, **context)


@bp.route("/settings/email", methods=["GET", "POST"])
def manage_email():
    if response := login_required():
        return response
    user_id = session["user_id"]
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        if not email_available():
            flash("Email delivery is unavailable. Your sign-in email was kept.", "error")
        elif not password_verified(user_id, request.form.get("password", "")):
            flash("Current password is incorrect.", "error")
        elif len(email) > 254 or not re.fullmatch(r"[^\s@<>]+@[^\s@<>.]+(?:\.[^\s@<>.]+)+", email):
            flash("Enter a valid email address.", "error")
        else:
            token = secrets.token_urlsafe(32)
            path = url_for("account_security.verify_email", token=token)
            link = os.environ["SPENDLY_PUBLIC_URL"].rstrip("/") + path
            with closing(get_db()) as db, db:
                db.execute("BEGIN IMMEDIATE")
                if db.execute("SELECT 1 FROM users WHERE email = ? COLLATE NOCASE AND id <> ?", (email, user_id)).fetchone():
                    flash("That email is already in use.", "error")
                else:
                    try:
                        send_email(email, "Verify your Spendly email", f"Open this link within 30 minutes and confirm while signed in:\n{link}")
                    except (OSError, RuntimeError, ValueError, smtplib.SMTPException):
                        flash("The verification email could not be sent. Try again later.", "error")
                    else:
                        db.execute("""
                            INSERT INTO account_security (user_id, pending_email, email_token_hash, email_expires)
                            VALUES (?, ?, ?, ?) ON CONFLICT(user_id) DO UPDATE SET
                            pending_email=excluded.pending_email, email_token_hash=excluded.email_token_hash,
                            email_expires=excluded.email_expires
                        """, (user_id, email, digest(token), int(time.time()) + 1800))
                        flash("Verification email sent. Confirm the link to update your address.", "success")
                        return redirect(url_for("settings.settings"))
    return account_page("email", available=email_available())


@bp.route("/settings/email/verify/<token>", methods=["GET", "POST"])
def verify_email(token):
    if response := login_required():
        return response
    user_id = session["user_id"]
    with closing(get_db()) as db, db:
        if request.method == "POST":
            db.execute("BEGIN IMMEDIATE")
        record = db.execute("""
            SELECT pending_email FROM account_security
            WHERE user_id=? AND email_token_hash=? AND email_expires>=?
        """, (user_id, digest(token), int(time.time()))).fetchone()
        if not record:
            abort(404)
        email = record["pending_email"]
        if request.method == "POST":
            if db.execute("SELECT 1 FROM users WHERE email=? COLLATE NOCASE AND id<>?", (email, user_id)).fetchone():
                flash("That email is already in use.", "error")
                return redirect(url_for(".manage_email"))
            db.execute("UPDATE users SET email=? WHERE id=?", (email, user_id))
            db.execute("""
                UPDATE account_security SET verified_email=?, pending_email=NULL,
                email_token_hash=NULL, email_expires=NULL WHERE user_id=?
            """, (email, user_id))
            db.execute("UPDATE user_sessions SET revoked=1 WHERE user_id=? AND token<>?",
                       (user_id, session.get("session_id", "")))
            flash("Email verified and updated.", "success")
            return redirect(url_for("settings.settings"))
    return account_page("verify", email=email)


@bp.route("/settings/avatar", methods=["GET", "POST"])
def avatar():
    if response := login_required():
        return response
    user_id = session["user_id"]
    if request.method == "POST":
        image = request.files.get("avatar")
        try:
            if not image:
                raise ValueError
            with warnings.catch_warnings():
                warnings.simplefilter("error", Image.DecompressionBombWarning)
                with Image.open(image.stream, formats=("JPEG", "PNG", "WEBP")) as source:
                    if source.width * source.height > 12_000_000:
                        raise ValueError
                    output = io.BytesIO()
                    ImageOps.fit(ImageOps.exif_transpose(source).convert("RGB"), (256, 256)).save(output, "JPEG", quality=87)
        except (OSError, ValueError, Image.DecompressionBombWarning, Image.DecompressionBombError):
            flash("Select a JPEG, PNG or WebP image under 12 megapixels.", "error")
        else:
            with closing(get_db()) as db, db:
                db.execute("""
                    INSERT INTO account_security (user_id, avatar) VALUES (?,?)
                    ON CONFLICT(user_id) DO UPDATE SET avatar=excluded.avatar
                """, (user_id, output.getvalue()))
            flash("Profile photo saved.", "success")
        return redirect(url_for("settings.settings"))
    picture = account_state(user_id)
    if not picture or not picture["avatar"]:
        abort(404)
    return Response(picture["avatar"], mimetype="image/jpeg")


def cipher():
    secret = current_app.secret_key
    if isinstance(secret, str):
        secret = secret.encode()
    return Fernet(base64.urlsafe_b64encode(hmac.digest(secret, b"spendly-authenticator-v1", "sha256")))


def counter_for(secret, code, previous):
    if not re.fullmatch(r"[0-9]{6}", code):
        return None
    now = int(time.time()) // 30
    for counter in range(now - 1, now + 2):
        if counter <= previous:
            continue
        value = hmac.digest(secret, struct.pack(">Q", counter), "sha1")
        offset = value[-1] & 15
        expected = (struct.unpack(">I", value[offset:offset + 4])[0] & 0x7fffffff) % 1_000_000
        if hmac.compare_digest(f"{expected:06d}", code):
            return counter
    return None


def consume_code(db, user_id, code):
    row = db.execute("SELECT totp_secret, totp_counter FROM account_security WHERE user_id=?", (user_id,)).fetchone()
    if not row or not row["totp_secret"]:
        return False
    if db.execute("DELETE FROM account_recovery_codes WHERE user_id=? AND code_hash=?", (user_id, digest(code))).rowcount:
        return True
    try:
        counter = counter_for(cipher().decrypt(row["totp_secret"]), code, row["totp_counter"])
    except InvalidToken:
        return False
    if counter is None:
        return False
    db.execute("UPDATE account_security SET totp_counter=? WHERE user_id=?", (counter, user_id))
    return True


@bp.route("/settings/two-factor", methods=["GET", "POST"])
def two_factor():
    if response := login_required():
        return response
    user_id = session["user_id"]
    enabled = bool(account_state(user_id).get("totp_secret"))
    if request.method == "GET":
        return account_page("otp-manage", enabled=enabled)
    if not password_verified(user_id, request.form.get("password", "")):
        flash("Current password is incorrect.", "error")
        return account_page("otp-manage", enabled=enabled), 400
    cached_preferences()
    action = request.form.get("action")
    with closing(get_db()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        state = db.execute("SELECT totp_secret FROM account_security WHERE user_id=?", (user_id,)).fetchone()
        enabled = bool(state and state[0])
        if action == "start" and not enabled:
            secret = secrets.token_bytes(20)
            db.execute("""
                INSERT INTO account_security (user_id, totp_pending) VALUES (?,?)
                ON CONFLICT(user_id) DO UPDATE SET totp_pending=excluded.totp_pending
                WHERE account_security.totp_secret IS NULL
            """, (user_id, cipher().encrypt(secret)))
            key = base64.b32encode(secret).decode()
            return account_page("otp-setup", key=key)
        if action == "enable" and not enabled:
            pending = db.execute("SELECT totp_pending FROM account_security WHERE user_id=?", (user_id,)).fetchone()
            try:
                secret = cipher().decrypt(pending[0], ttl=600) if pending and pending[0] else None
            except InvalidToken:
                secret = None
            count = counter_for(secret, request.form.get("code", "").strip(), -1) if secret else None
            if count is None:
                flash("Invalid authenticator code. Start setup again.", "error")
                return account_page("otp-manage", enabled=False), 400
            recovery = [secrets.token_hex(10) for _ in range(8)]
            db.execute("UPDATE account_security SET totp_secret=?,totp_pending=NULL,totp_counter=? WHERE user_id=?",
                       (cipher().encrypt(secret), count, user_id))
            db.executemany("INSERT INTO account_recovery_codes VALUES (?,?)", ((user_id, digest(code)) for code in recovery))
            db.execute("UPDATE user_sessions SET revoked=1 WHERE user_id=? AND token<>?", (user_id, session.get("session_id", "")))
            return account_page("otp-recovery", codes=recovery)
        if action == "disable" and enabled and consume_code(db, user_id, request.form.get("code", "").strip()):
            db.execute("DELETE FROM account_recovery_codes WHERE user_id=?", (user_id,))
            db.execute("UPDATE account_security SET totp_secret=NULL,totp_pending=NULL,totp_counter=-1 WHERE user_id=?", (user_id,))
            flash("Two-factor authentication disabled.", "success")
            return redirect(url_for("settings.settings"))
    flash("The two-factor change could not be completed.", "error")
    return account_page("otp-manage", enabled=enabled), 400
