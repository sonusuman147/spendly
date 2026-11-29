from flask import current_app, request, session, flash, redirect, url_for
from database.db import CURRENCY_SYMBOLS, get_user_settings as db_get_user_settings, get_user_session_by_token as db_get_user_session_by_token


def guard_revoked_session():
    """Reject requests whose signed session token has been revoked.

    The app signs sessions client-side, so the only way to invalidate a
    revoked device is to check the stored token against the user_sessions
    table on every request. If the token is missing, belongs to another
    user, or has been revoked, the session is cleared and the user is sent
    back to login. This enforces "revoke session invalidates that session".
    """
    if request.endpoint == "static":
        return
    uid = session.get("user_id")
    token = session.get("session_id")
    if not uid or (not token and current_app.config["ALLOW_LEGACY_SESSIONS"]):
        # Legacy sessions (created before session tracking existed) or
        # anonymous visitors: nothing to validate.
        return
    row = db_get_user_session_by_token(token)
    if row is None or row["user_id"] != uid or row["revoked"]:
        session.clear()
        flash("This session was revoked. Please sign in again.", "error")
        return redirect(url_for("accounts.login"))

    from contextlib import closing
    from database.db import get_db

    # Record activity in five-minute intervals to avoid a write on every page.
    if row["last_seen"]:
        with closing(get_db()) as db, db:
            recent = db.execute("SELECT ? < datetime('now','-5 minutes')", (row["last_seen"],)).fetchone()[0]
            if recent:
                db.execute("UPDATE user_sessions SET last_seen=datetime('now') WHERE id=? AND revoked=0", (row["id"],))


def inject_user_preferences():
    """Expose the authenticated user's theme + accent to every page.

    base.html uses these to mark the correct theme radio as checked and to
    set the accent colour on <body>, so the saved preferences apply
    consistently across every page for the current user only.
    """
    from contextlib import closing
    from database.db import get_db

    uid = session.get("user_id")
    if not uid:
        return {"user_prefs": None, "accent_color_name": "green", "currency_symbol": "₹", "ui_language": "en"}
    prefs = cached_preferences()
    with closing(get_db()) as db:
        avatar = db.execute("SELECT 1 FROM account_security WHERE user_id=? AND avatar IS NOT NULL", (uid,)).fetchone()
    language = prefs["language"]
    keys = ("Dashboard", "Expenses", "Cash flow", "Transactions", "Categories", "Budgets", "Goals", "Settings", "Help & Support")
    translated = dict(zip(keys, NAV_LABELS.get(language, keys)))
    return {
        "user_prefs": prefs, "accent_color_name": prefs["accent_color"],
        "currency_symbol": CURRENCY_SYMBOLS.get(prefs["currency"], "₹"),
        "ui_language": language, "nav_labels": translated, "has_profile_photo": bool(avatar),
    }



DATE_PATTERNS = {"DD-MM-YYYY": "%d-%m-%Y", "MM-DD-YYYY": "%m-%d-%Y", "YYYY-MM-DD": "%Y-%m-%d"}
NAV_LABELS = {
    "hi": ("डैशबोर्ड", "खर्च", "नकदी प्रवाह", "लेन-देन", "श्रेणियाँ", "बजट", "लक्ष्य", "सेटिंग्स", "सहायता"),
    "bn": ("ড্যাশবোর্ড", "খরচ", "নগদ প্রবাহ", "লেনদেন", "বিভাগ", "বাজেট", "লক্ষ্য", "সেটিংস", "সহায়তা"),
    "ta": ("முகப்பு", "செலவுகள்", "பணப்புழக்கம்", "பரிவர்த்தனைகள்", "பிரிவுகள்", "வரவு செலவுத் திட்டங்கள்", "இலக்குகள்", "அமைப்புகள்", "உதவி"),
    "te": ("డాష్‌బోర్డ్", "ఖర్చులు", "నగదు ప్రవాహం", "లావాదేవీలు", "వర్గాలు", "బడ్జెట్‌లు", "లక్ష్యాలు", "సెట్టింగ్‌లు", "సహాయం"),
}


def display_date(value):
    from datetime import date

    if not value or not session.get("user_id"):
        return value
    try:
        calendar_date = date.fromisoformat(str(value)[:10])
    except ValueError:
        return value
    options = cached_preferences()
    return calendar_date.strftime(DATE_PATTERNS.get(options["date_format"], "%Y-%m-%d"))


def cached_preferences():
    from flask import g
    if "spendly_preferences" not in g:
        g.spendly_preferences = db_get_user_settings(session["user_id"])
    return g.spendly_preferences


def track_opted_in_usage(response):
    from contextlib import closing
    from database.db import get_db

    if (request.method == "GET" and response.status_code == 200 and session.get("user_id")
            and request.endpoint in {"overview.dashboard", "ledger.transactions", "goals.goals",
                                     "overview.reports", "categories.categories", "budgets.budgets"}
            and cached_preferences()["anonymous_usage_enabled"]):
        with closing(get_db()) as db, db:
            db.execute("""
                INSERT INTO usage_totals (day,page,visits) VALUES (date('now'),?,1)
                ON CONFLICT(day,page) DO UPDATE SET visits=visits+1
            """, (request.endpoint,))
    return response
