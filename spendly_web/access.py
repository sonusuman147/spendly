from flask import session, flash, redirect, url_for


def login_required():
    """Check if user is logged in; redirect to /login if not."""
    if not session.get("user_id"):
        flash("Please sign in to access this page.", "error")
        return redirect(url_for("accounts.login"))
    return None
