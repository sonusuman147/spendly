import io
import re
import shutil
from concurrent.futures import ThreadPoolExecutor
from datetime import date

import pytest
from PIL import Image, ImageDraw, ImageFont

from database.finance import income_entries, post_due_transactions, recurring_rules, save_recurring
from spendly_web.forecast import forecast_spending
from spendly_web.receipts import extract_suggestions


def csrf(client, path):
    response = client.get(path)
    assert response.status_code == 200
    return re.search(rb'name="_csrf" value="([^"]+)"', response.data)[1].decode()


def sign_in(client):
    token = csrf(client, "/login")
    response = client.post("/login", data={
        "_csrf": token, "email": "demo@spendly.com", "password": "demo123",
    })
    assert response.location == "/dashboard"
    return token


def test_csrf_rotation_and_json(app, client, monkeypatch):
    monkeypatch.setitem(app.config, "CSRF_ENABLED", True)
    assert client.post("/login", data={"email": "demo@spendly.com"}).status_code == 400
    old = sign_in(client)
    token = csrf(client, "/cash-flow")
    assert old != token
    assert client.post("/settings/theme", json={"theme": "light"}).status_code == 400
    assert client.post("/help/tickets", json={
        "topic": "other", "subject": "Invoice question", "message": "Where is my transaction export?",
    }, headers={"X-CSRF-Token": token}).status_code == 200
    assert client.get("/logout").status_code == 200
    assert client.get("/dashboard").status_code == 200
    assert client.post("/logout", data={"_csrf": token}).status_code == 302
    assert client.get("/dashboard").location == "/login"


def test_shared_login_limit(app, client, monkeypatch):
    monkeypatch.setitem(app.config, "RATE_LIMIT_ENABLED", True)
    from spendly_web import security
    monkeypatch.setattr(security, "time", lambda: 100)
    for _ in range(15):
        assert client.post("/login").status_code == 200
    response = app.test_client().post("/login")
    assert response.status_code == 429
    assert response.headers["Retry-After"] == "800"


def test_income_ownership_export_and_delete(app, client, db, monkeypatch):
    monkeypatch.setitem(app.config, "CSRF_ENABLED", True)
    sign_in(client)
    token = csrf(client, "/cash-flow")
    values = {"_csrf": token, "amount": "1234.56", "date": "2026-02-28", "description": "Contract"}
    assert client.post("/income", data=values).status_code == 302
    record = income_entries(1)[0]
    assert record["amount_cents"] == 123456
    assert b"Contract" in client.get("/settings/export").data
    other = db.create_user("Other", "other@example.org", password_hash="unused")
    with client.session_transaction() as session:
        session.clear()
        session["user_id"] = other
    assert client.get("/cash-flow").status_code == 200
    values["_csrf"] = csrf(client, "/cash-flow")
    assert client.post(f"/income/{record['id']}", data=values).status_code == 404
    assert client.post(f"/income/{record['id']}/delete", data=values).status_code == 404
    assert income_entries(1)[0]["amount_cents"] == 123456


def test_month_end_schedule_and_concurrent_posting(db):
    save_recurring(1, 1234, date(2025, 1, 31), "Gym", "Health", "monthly")
    with ThreadPoolExecutor(max_workers=2) as executor:
        counts = list(executor.map(lambda _: post_due_transactions(date(2025, 3, 31), 1), range(2)))
    assert sorted(counts) == [0, 3]
    items = [row for row in db.get_expenses_by_user(1) if row["description"] == "Gym"]
    assert [row["date"] for row in reversed(items)] == ["2025-01-31", "2025-02-28", "2025-03-31"]
    rule = recurring_rules(1)[0]
    assert rule["next_date"] == "2025-04-30"
    assert save_recurring(1, 2000, date(2025, 4, 30), "Gym", "Health", "monthly", rule["id"])
    assert post_due_transactions(date(2025, 4, 30), 1) == 1
    assert recurring_rules(1)[0]["next_date"] == "2025-05-31"
    db.clear_user_data(1)
    assert not recurring_rules(1)
    assert not income_entries(1)


def test_forecast_trains_on_completed_months_for_one_user(db):
    other = db.create_user("Other", "other@example.org", password_hash="unused")
    today = date(2024, 7, 10)
    for month in range(1, 7):
        db.create_expense(1, month * 100, "Food", f"2024-{month:02d}-10", "Shopping")
    db.create_expense(other, 99999, "Food", "2024-03-10", "Other user")
    db.create_expense(1, 99999, "Food", "2024-07-01", "Incomplete month")
    result = forecast_spending(1, today)
    assert result["model"] == "Linear regression"
    assert result["estimate"] == 700
    assert result["backtest_error"] == 0
    assert forecast_spending(other, today)["estimate"] is None


def test_receipt_suggestions_ignore_subtotal():
    assert extract_suggestions("SUBTOTAL 1,000.00\nGRAND TOTAL 1,200.50\n2025/01/31") == {
        "amount": "1200.50", "date": "2025-01-31",
    }


@pytest.mark.skipif(not shutil.which("tesseract"), reason="Tesseract OCR is not installed")
def test_receipt_photo_is_a_suggestion_only(client, db):
    sign_in(client)
    image = Image.new("RGB", (850, 240), "white")
    draw = ImageDraw.Draw(image)
    draw.multiline_text(
        (25, 20), "STORE RECEIPT\n2025-01-31\nGRAND TOTAL 48.90",
        fill="black", font=ImageFont.load_default(size=48), spacing=10,
    )
    contents = io.BytesIO()
    image.save(contents, format="PNG")
    contents.seek(0)
    before = len(db.get_expenses_by_user(1))
    response = client.post(
        "/expenses/scan-receipt", data={"receipt": (contents, "receipt.png")},
        headers={"Accept": "application/json"},
    )
    assert response.status_code == 200
    assert response.json == {"amount": "48.90", "date": "2025-01-31"}
    assert len(db.get_expenses_by_user(1)) == before


def test_recurring_income_posts_to_income_history(client, db):
    sign_in(client)
    form = {
        "amount": "1250.00", "date": date.today().isoformat(),
        "description": "Weekly payment", "frequency": "weekly", "kind": "income",
    }
    assert client.post("/recurring", data=form).status_code == 302
    assert client.post("/recurring/post", follow_redirects=True).status_code == 200
    assert [row["amount_cents"] for row in income_entries(1)] == [125000]
    assert post_due_transactions(date.today(), 1) == 0
    assert all(row["description"] != "Weekly payment" for row in db.get_expenses_by_user(1))
