import base64
import hmac
import io
import re
import struct
import time
from zipfile import ZipFile

from PIL import Image

from spendly_web import account_security, notifications


def signed_in(client, user_id=1):
    with client.session_transaction() as session:
        session["user_id"] = user_id


def test_verified_email_changes_only_after_csrf_checked_post(app, client, db, monkeypatch):
    signed_in(client)
    monkeypatch.setitem(app.config, "CSRF_ENABLED", True)
    monkeypatch.setenv("SPENDLY_PUBLIC_URL", "https://spendly.example")
    monkeypatch.setattr(account_security, "mail_configured", lambda: True)
    out = []
    monkeypatch.setattr(account_security, "send_email", lambda *args: out.append(args))
    page = client.get("/settings/email").get_data(as_text=True)
    csrf = re.search(r'name="_csrf" value="([^"]+)"', page)[1]
    values = {"email": "verified@example.org", "password": "demo123", "_csrf": csrf}
    assert client.post("/settings/email", data=values).status_code == 302
    assert out[0][0] == values["email"]
    path = out[0][2].split("https://spendly.example", 1)[1]
    assert client.get(path).status_code == 200
    assert db.get_user_by_id(1)["email"] == "demo@spendly.com"
    assert client.post(path).status_code == 400
    assert client.post(path, data={"_csrf": csrf}).status_code == 302
    assert db.get_user_by_id(1)["email"] == values["email"]
    assert client.get(path).status_code == 404


def test_enrollment_challenge_and_one_use_recovery(client, db, monkeypatch):
    signed_in(client)
    now = int(time.time())
    monkeypatch.setattr(account_security.time, "time", lambda: now)
    start = client.post("/settings/two-factor", data={"action": "start", "password": "demo123"})
    secret = base64.b32decode(re.search(rb"<code>([A-Z2-7]+)</code>", start.data)[1])
    value = hmac.digest(secret, struct.pack(">Q", now // 30), "sha1")
    offset = value[-1] & 15
    code = f"{((int.from_bytes(value[offset:offset+4], 'big') & 0x7fffffff) % 1_000_000):06d}"
    enable = client.post("/settings/two-factor", data={"action": "enable", "password": "demo123", "code": code})
    recovery = re.search(rb"<code>([a-f0-9]{20})</code>", enable.data)[1].decode()

    client.post("/logout")
    sign_in = {"email": "demo@spendly.com", "password": "demo123"}
    assert client.post("/login", data=sign_in).location == "/login/code"
    assert client.get("/dashboard").location == "/login"
    assert client.post("/login/code", data={"code": code}).status_code == 200
    assert client.post("/login/code", data={"code": recovery}).location == "/dashboard"
    client.post("/logout")
    client.post("/login", data=sign_in)
    assert client.post("/login/code", data={"code": recovery}).status_code == 200
    assert client.get("/dashboard").location == "/login"


def test_avatar_and_real_exports_are_scoped(client, db):
    signed_in(client)
    other = db.create_user("Other", "other@example.org")
    db.create_expense(other, 120, "Food", "2026-11-29", "Private expenses")
    image = io.BytesIO()
    Image.new("RGB", (40, 60), "red").save(image, "PNG")
    image.seek(0)
    assert client.post("/settings/avatar", data={"avatar": (image, "photo.png")}).status_code == 302
    photo = client.get("/settings/avatar")
    assert photo.mimetype == "image/jpeg"
    assert Image.open(io.BytesIO(photo.data)).size == (256, 256)
    assert client.get("/settings/export?format=pdf").data.startswith(b"%PDF")
    with ZipFile(io.BytesIO(client.get("/settings/export?format=xlsx").data)) as workbook:
        assert "xl/workbook.xml" in workbook.namelist()
    with ZipFile(io.BytesIO(client.get("/settings/export?format=backup").data)) as backup:
        assert "avatar.jpg" in backup.namelist()
        data = backup.read("spendly-data.json")
        assert b"Private expenses" not in data and b"password_hash" not in data and b'"token"' not in data
    assert client.get("/settings/export?format=personal").json["profile"]["email"] == "demo@spendly.com"
    signed_in(client, other)
    assert client.get("/settings/avatar").status_code == 404


def test_notification_dispatch_filters_preferences_and_deduplicates(app, db, monkeypatch):
    db.update_user_settings(1, product_updates_enabled=True)
    conn = db.get_db()
    conn.execute("INSERT INTO account_security (user_id, verified_email) VALUES (1, 'demo@spendly.com')")
    conn.commit()
    conn.close()
    monkeypatch.setattr(notifications, "mail_configured", lambda: True)
    delivered = []
    monkeypatch.setattr(notifications, "send_email", lambda *args: delivered.append(args))
    runner = app.test_cli_runner()
    args = ["send-notifications", "--announcement", "Product news", "--campaign", "news-1"]
    assert runner.invoke(args=args).exit_code == 0
    initial = len(delivered)
    assert initial > 0
    assert ("demo@spendly.com", "Spendly product news", "Product news") in delivered
    assert runner.invoke(args=args).exit_code == 0
    assert len(delivered) == initial


def test_destructive_action_rejects_missing_confirmation_or_password(client, db):
    signed_in(client)
    client.post("/settings/clear-data", data={"password": "demo123"})
    client.post("/settings/clear-data", data={"password": "bad", "confirmation": "CLEAR"})
    assert db.get_expenses_by_user(1)
    client.post("/settings/delete-account", data={"confirmation": "DELETE"})
    assert db.get_user_by_id(1)
