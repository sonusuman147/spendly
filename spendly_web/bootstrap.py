from flask import current_app, request, session, flash, redirect, url_for
from database.db import get_user_settings as db_get_user_settings, get_user_session_by_token as db_get_user_session_by_token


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


def inject_user_preferences():
    """Expose the authenticated user's theme + accent to every page.

    base.html uses these to mark the correct theme radio as checked and to
    set the accent colour on <body>, so the saved preferences apply
    consistently across every page for the current user only.
    """
    uid = session.get("user_id")
    if not uid:
        return {"user_prefs": None, "accent_color_name": "green"}
    prefs = db_get_user_settings(uid)
    return {
        "user_prefs": prefs,
        "accent_color_name": prefs.get("accent_color") or "green",
    }
