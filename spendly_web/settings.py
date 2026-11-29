import re
from contextlib import closing

from database.db import get_db, DEFAULT_USER_SETTINGS
from .account_security import account_state, consume_code, email_available, password_verified
from .notifications import mail_configured
from .settings_exports import attachment, personal_backup, portable_export, spreadsheet_safe
from database.finance import income_entries, recurring_rules
from flask import (
    render_template,
    request,
    session,
    flash,
    redirect,
    url_for,
    jsonify,
)
from werkzeug.security import generate_password_hash
from database.db import (
    get_user_by_id,
    get_expenses_by_user as db_get_expenses_by_user,
    get_categories_export as db_get_categories_export,
    get_budget_data as db_get_budget_data,
    get_user_goals as db_get_user_goals,
    get_user_settings as db_get_user_settings,
    update_user_settings as db_update_user_settings,
    clear_user_data as db_clear_user_data,
    delete_user_account as db_delete_user_account,
    SETTINGS_CURRENCIES,
    SETTINGS_DATE_FORMATS,
    SETTINGS_LANGUAGES,
    SETTINGS_WEEK_STARTS,
    SETTINGS_PAYMENT_METHODS,
    SETTINGS_THEMES,
    SETTINGS_ACCENT_COLORS,
    SETTINGS_DENSITIES,
    get_user_sessions as db_get_user_sessions,
    get_user_session_by_token as db_get_user_session_by_token,
    revoke_user_session as db_revoke_user_session,
)
import csv
import io
from .accounts import _friendly_device_label
from .access import login_required
from flask import Blueprint


bp = Blueprint("settings", __name__)


@bp.route("/settings")
def settings():
    """Render the Settings page with the user's real data.

    Requires authentication — redirects to /login if session is missing.
    Loads the user's profile, persisted settings, and active sessions from
    the database. Sessions are strictly scoped to the authenticated user.
    """
    redirect_resp = login_required()
    if redirect_resp:
        return redirect_resp

    user = get_user_by_id(session["user_id"])
    if user is None:
        session.clear()
        flash("Session expired. Please sign in again.", "error")
        return redirect(url_for("accounts.login"))

    user_settings = db_get_user_settings(session["user_id"])

    # Real Active Sessions for the signed-in user only.
    current_token = session.get("session_id")
    session_rows = db_get_user_sessions(session["user_id"])
    active_sessions = []
    for s in session_rows:
        active_sessions.append({
            "id": s["id"],
            "device": _friendly_device_label(s["user_agent"]),
            "created_at": s["created_at"],
            "last_seen": s["last_seen"],
            "ip_address": s["ip_address"],
            "is_current": bool(current_token) and s["token"] == current_token,
            "revoked": s["revoked"],
        })

    return render_template(
        "settings.html",
        user=user,
        security_state=account_state(session["user_id"]),
        mail_ready=mail_configured(),
        email_ready=email_available(),
        settings=user_settings,
        active_sessions=active_sessions,
        currencies=SETTINGS_CURRENCIES,
        date_formats=SETTINGS_DATE_FORMATS,
        languages=SETTINGS_LANGUAGES,
        week_starts=SETTINGS_WEEK_STARTS,
        payment_methods=SETTINGS_PAYMENT_METHODS,
        themes=SETTINGS_THEMES,
        accent_colors=SETTINGS_ACCENT_COLORS,
        densities=SETTINGS_DENSITIES,
    )


@bp.route("/settings/save", methods=["POST"])
def settings_save():
    """Save the user's settings from the Settings page.

    Accepts all settings fields as form data. Validates each value against
    the whitelisted sets in the database layer. Updates the user's profile
    (name/email) and settings row. Redirects back to /settings.
    """
    redirect_resp = login_required()
    if redirect_resp:
        return redirect_resp

    user_id = session["user_id"]
    user = get_user_by_id(user_id)
    name = request.form.get("name", user["name"]).strip()
    phone = request.form.get("phone", user["phone"] or "").strip()
    bio = request.form.get("bio", user["bio"] or "").strip()
    email = request.form.get("email", user["email"])
    if email != user["email"]:
        flash("Use Verify email to change your sign-in address.", "error")
        return redirect(url_for("account_security.manage_email"))
    if (not 1 <= len(name) <= 100 or len(bio) > 500
            or (phone and (not re.fullmatch(r"\+?[0-9(). -]{5,29}", phone)
                           or not 5 <= sum(c.isdigit() for c in phone) <= 15))):
        flash("Enter a name of up to 100 characters, a valid phone number and a bio of up to 500 characters.", "error")
        return redirect(url_for(".settings"))

    choices = {
        "currency": SETTINGS_CURRENCIES, "date_format": SETTINGS_DATE_FORMATS,
        "language": SETTINGS_LANGUAGES, "week_start": SETTINGS_WEEK_STARTS,
        "default_payment_method": SETTINGS_PAYMENT_METHODS, "theme": SETTINGS_THEMES,
        "accent_color": SETTINGS_ACCENT_COLORS, "interface_density": SETTINGS_DENSITIES,
    }
    updates = {}
    for key, valid_values in choices.items():
        if key in request.form:
            if request.form[key] not in valid_values:
                flash("Choose valid settings before saving.", "error")
                return redirect(url_for(".settings"))
            updates[key] = request.form[key]
    if "budget_alert_threshold" in request.form:
        try:
            threshold = int(request.form["budget_alert_threshold"])
            if not 1 <= threshold <= 100:
                raise ValueError
        except ValueError:
            flash("Budget alert threshold must be between 1 and 100.", "error")
            return redirect(url_for(".settings"))
        updates["budget_alert_threshold"] = threshold

    toggles = (
        "login_alerts_enabled", "expense_reminders_enabled", "budget_alerts_enabled",
        "goal_milestones_enabled", "weekly_summary_enabled", "product_updates_enabled",
        "personalised_insights_enabled", "anonymous_usage_enabled",
    )
    for key in toggles:
        if key in request.form or request.form.get("complete_settings") == "1":
            updates[key] = request.form.get(key) == "on"
    with closing(get_db()) as db, db:
        db.execute("UPDATE users SET name=?, phone=?, bio=? WHERE id=?", (name, phone, bio, user_id))
        if updates:
            db_update_user_settings(user_id, connection=db, **updates)
    session["user_name"] = name
    flash("Settings saved.", "success")
    return redirect(url_for(".settings"))


@bp.route("/settings/theme", methods=["POST"])
def settings_theme():
    """Persist the theme from the global header theme switch.

    Accepts a `theme` value (JSON body or form field). Validates it against
    the whitelist, persists it per-user, and returns JSON so the frontend
    can apply it immediately. The settings page uses the same whitelist via
    the normal Save Changes flow.
    """
    redirect_resp = login_required()
    if redirect_resp:
        return redirect_resp

    if request.is_json:
        data = request.get_json(silent=True)
        raw = data.get("theme") if isinstance(data, dict) else None
        theme = raw.strip().lower() if isinstance(raw, str) else ""
    else:
        theme = request.form.get("theme", "").strip().lower()

    if theme not in SETTINGS_THEMES:
        if request.is_json:
            return jsonify({"ok": False, "error": "Invalid theme."}), 400
        flash("Invalid theme selected.", "error")
        return redirect(url_for("settings.settings"))

    db_update_user_settings(session["user_id"], theme=theme)
    if request.is_json:
        return jsonify({"ok": True})
    flash("Theme updated.", "success")
    return redirect(url_for("settings.settings"))


@bp.route("/settings/sessions/revoke", methods=["POST"])
def settings_sessions_revoke():
    """Revoke an individual session belonging to the signed-in user.

    The session id is never trusted on its own: the SQL update is scoped by
    both the session id AND the authenticated user's id, so a request can
    never revoke another user's session (IDOR protection). The current
    session cannot be revoked from here.
    """
    redirect_resp = login_required()
    if redirect_resp:
        return redirect_resp

    user_id = session["user_id"]
    raw = request.form.get("session_id", "").strip()
    try:
        target_id = int(raw)
    except (TypeError, ValueError):
        flash("Invalid session.", "error")
        return redirect(url_for("settings.settings"))

    # Never allow revoking the session you are currently using.
    current_token = session.get("session_id")
    if current_token:
        current_row = db_get_user_session_by_token(current_token)
        if current_row and current_row["id"] == target_id:
            flash("You cannot revoke your current session.", "error")
            return redirect(url_for("settings.settings"))

    if db_revoke_user_session(user_id, target_id):
        flash("Session revoked. That device will be signed out on its next request.", "success")
    else:
        flash("Session not found.", "error")
    return redirect(url_for("settings.settings"))


@bp.route("/settings/change-password", methods=["POST"])
def settings_change_password():
    """Change the user's password from the Settings page.

    Requires the current password to be verified before accepting a new one.
    """
    redirect_resp = login_required()
    if redirect_resp:
        return redirect_resp

    user_id = session["user_id"]
    current_password = request.form.get("current_password", "").strip()
    new_password = request.form.get("new_password", "").strip()
    confirm_password = request.form.get("confirm_password", request.form.get("confirm_new_password", "")).strip()

    if not current_password or not new_password or not confirm_password:
        flash("All password fields are required.", "error")
        return redirect(url_for("settings.settings"))

    if new_password != confirm_password:
        flash("New passwords do not match.", "error")
        return redirect(url_for("settings.settings"))

    if len(new_password) < 8:
        flash("New password must be at least 8 characters.", "error")
        return redirect(url_for("settings.settings"))

    if len(new_password) > 1024:
        flash("New password is too long.", "error")
        return redirect(url_for(".settings"))
    with closing(get_db()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        if not password_verified(user_id, current_password, db):
            flash("Current password is incorrect.", "error")
            return redirect(url_for(".settings"))
        db.execute("UPDATE users SET password_hash=? WHERE id=?", (generate_password_hash(new_password), user_id))
        db.execute("UPDATE user_sessions SET revoked=1 WHERE user_id=? AND token<>?", (user_id, session.get("session_id", "")))
    flash("Password changed successfully!", "success")
    return redirect(url_for("settings.settings"))


@bp.route("/settings/reset", methods=["POST"])
def settings_reset():
    """Reset all user settings to their default values."""
    redirect_resp = login_required()
    if redirect_resp:
        return redirect_resp

    keys = ("currency", "date_format", "language", "week_start", "default_payment_method", "budget_alert_threshold")
    db_update_user_settings(session["user_id"], **{key: DEFAULT_USER_SETTINGS[key] for key in keys})
    flash("Settings reset to defaults.", "success")
    return redirect(url_for("settings.settings"))


@bp.route("/settings/export")
def settings_export():
    """Export the user's financial data as a CSV file.

    Exports all transactions, budgets, goals, and categories for the user.
    Returns a text/csv attachment.
    """
    redirect_resp = login_required()
    if redirect_resp:
        return redirect_resp

    user_id = session["user_id"]

    kind = request.args.get("format", "csv")
    if kind in {"personal", "backup"}:
        return personal_backup(user_id, archive=kind == "backup")
    if kind not in {"csv", "xlsx", "pdf"}:
        from flask import abort
        abort(404)
    rows = []

    class ReportRows:
        def writerow(self, row):
            rows.append([spreadsheet_safe(value) for value in row])

    writer = ReportRows()

    # --- Transactions ---
    writer.writerow(["=== TRANSACTIONS ==="])
    writer.writerow(["Date", "Description", "Category", "Payment Method", "Amount"])
    expenses = db_get_expenses_by_user(user_id)
    payment_label = {
        "card": "Card", "upi": "UPI", "cash": "Cash",
        "bank": "Bank", "wallet": "Wallet",
    }
    for exp in expenses:
        writer.writerow([
            exp["date"],
            exp["description"] or "",
            exp["category"],
            payment_label.get(exp.get("payment_method"), "Cash"),
            f"{exp['amount']:.2f}",
        ])

    # --- Budgets ---
    writer.writerow([])
    writer.writerow(["=== BUDGETS ==="])
    writer.writerow(["Category", "Monthly Limit", "Spent", "Remaining", "Usage %", "Status"])
    budget_data = db_get_budget_data(user_id)
    for b in budget_data["budgets"]:
        writer.writerow([
            b["name"],
            f"{b['limit']:.2f}",
            f"{b['spent']:.2f}",
            f"{b['remaining']:.2f}",
            f"{b['pct']:.1f}",
            b["status_label"],
        ])

    # --- Goals ---
    writer.writerow([])
    writer.writerow(["=== GOALS ==="])
    writer.writerow(["Name", "Category", "Target", "Saved", "Progress %", "Deadline", "Status"])
    goals_list = db_get_user_goals(user_id)
    for g in goals_list:
        writer.writerow([
            g["name"],
            g["category"],
            f"{g['target_amount']:.2f}",
            f"{g['saved_amount']:.2f}",
            f"{g['progress']:.1f}",
            g["deadline"],
            g["effective_status"],
        ])

    # --- Categories ---
    writer.writerow([])
    writer.writerow(["=== CATEGORIES ==="])
    writer.writerow(["Name", "Description", "Icon", "Color", "Transaction Count", "Total Spent"])
    categories = db_get_categories_export(user_id)
    for c in categories:
        writer.writerow([
            c["name"],
            c["description"],
            c["icon"],
            c["color"],
            c["transaction_count"],
            f"{c['total_spent']:.2f}",
        ])

    writer.writerow([])
    writer.writerow(["=== INCOME ==="])
    writer.writerow(["Date", "Description", "Amount"])
    for entry in income_entries(user_id):
        writer.writerow([entry["date"], entry["description"], f"{entry['amount_cents'] / 100:.2f}"])

    writer.writerow([])
    writer.writerow(["=== RECURRING TRANSACTIONS ==="])
    writer.writerow(["Next Date", "Description", "Type", "Category", "Frequency", "Amount"])
    for rule in recurring_rules(user_id):
        writer.writerow([
            rule["next_date"], rule["description"], rule["kind"], rule["category"],
            rule["frequency"], f"{rule['amount_cents'] / 100:.2f}",
        ])

    if kind != "csv":
        return portable_export(rows, kind)
    output = io.StringIO()
    csv.writer(output).writerows(rows)
    return attachment(output.getvalue(), "text/csv", "spendly-data-export.csv")


def confirm_destructive(word):
    user_id = session["user_id"]
    if request.form.get("confirmation") != word:
        flash(f"Type {word} to confirm this action.", "error")
        return False
    with closing(get_db()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        if not password_verified(user_id, request.form.get("password", ""), db):
            flash("Current password is incorrect.", "error")
            return False
        row = db.execute("SELECT totp_secret FROM account_security WHERE user_id=?", (user_id,)).fetchone()
        if row and row[0] and not consume_code(db, user_id, request.form.get("code", "").strip()):
            flash("Enter a valid authenticator or recovery code.", "error")
            return False
    return True


@bp.route("/settings/clear-data", methods=["POST"])
def settings_clear_data():
    """Delete all financial data for the current user.

    Removes expenses, activities, budgets, goals, and categories.
    The user account itself is left untouched.
    """
    redirect_resp = login_required()
    if redirect_resp:
        return redirect_resp

    if not confirm_destructive("CLEAR"):
        return redirect(url_for(".settings"))
    counts = db_clear_user_data(session["user_id"])
    total = sum(counts.values())
    flash(f"Cleared {total} record(s) from your account.", "success")
    return redirect(url_for("settings.settings"))


@bp.route("/settings/delete-account", methods=["POST"])
def settings_delete_account():
    """Permanently delete the current user's account and all data.

    Deletes the user's settings, expenses, activities, budgets, goals,
    categories, and the user row itself. Clears the session and redirects
    to the landing page.
    """
    redirect_resp = login_required()
    if redirect_resp:
        return redirect_resp

    user_id = session["user_id"]
    if not confirm_destructive("DELETE"):
        return redirect(url_for(".settings"))
    deleted = db_delete_user_account(user_id)
    if not deleted:
        flash("Could not delete the account. Please try again.", "error")
        return redirect(url_for("settings.settings"))

    session.clear()
    flash("Your account has been deleted. We're sorry to see you go!", "success")
    return redirect(url_for("accounts.landing"))
