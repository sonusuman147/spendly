from time import time
import sqlite3
from flask import (
    current_app,
    render_template,
    request,
    session,
    flash,
    redirect,
    url_for,
)
from werkzeug.security import check_password_hash, generate_password_hash
from database.db import (
    get_user_by_email,
    create_user,
    get_user_by_id,
    get_user_by_google_id,
    link_google_account,
    SECURITY_QUESTIONS,
    update_user_profile,
    update_password,
    get_user_by_email_with_security,
    get_security_answer_hash as db_get_security_answer_hash,
    create_user_session as db_create_user_session,
    revoke_user_session_by_token as db_revoke_user_session_by_token,
)
import secrets as secrets_module
from flask import Blueprint
from .extensions import oauth


bp = Blueprint("accounts", __name__)


def _record_login_session(user_id):
    """Create a server-side session row and store its token in the cookie.

    The random token is what lets the app list the user's active sessions
    and revoke individual devices. The token is only ever stored inside the
    signed Flask session cookie — never sent from, or trusted from, the
    client.
    """
    session.permanent = True
    token = secrets_module.token_urlsafe(32)
    session["session_id"] = token
    user_agent = (request.user_agent.string or "")[:255]
    ip_address = request.remote_addr or ""
    db_create_user_session(user_id, token, ip_address=ip_address, user_agent=user_agent)
    return token


def _friendly_device_label(user_agent):
    """Return a readable device/browser label from a raw User-Agent string."""
    ua = user_agent or ""
    if "Safari" in ua and "Chrome" not in ua:
        browser = "Safari"
    elif "Chrome" in ua:
        browser = "Chrome"
    elif "Firefox" in ua:
        browser = "Firefox"
    elif "Edg" in ua:
        browser = "Edge"
    elif "MSIE" in ua or "Trident" in ua:
        browser = "Internet Explorer"
    else:
        browser = "Browser"
    if "iPhone" in ua:
        device = "iPhone"
    elif "iPad" in ua:
        device = "iPad"
    elif "Android" in ua:
        device = "Android"
    elif "Mac" in ua:
        device = "Mac"
    elif "Windows" in ua:
        device = "Windows"
    elif "Linux" in ua:
        device = "Linux"
    else:
        device = "Device"
    return f"{browser} on {device}"


@bp.route("/")
def landing():
    return render_template("landing.html")


@bp.route("/register", methods=["GET", "POST"])
def register():
    """Handle GET (show form) and POST (create user)."""
    # Redirect already logged-in users to landing
    if session.get("user_id"):
        return redirect(url_for("accounts.landing"))

    if request.method == "POST":
        name = request.form.get("name", "").strip()
        email = request.form.get("email", "").strip()
        password = request.form.get("password", "").strip()
        confirm_password = request.form.get("confirm_password", "").strip()
        security_question = request.form.get("security_question", "").strip()
        security_answer = request.form.get("security_answer", "").strip()

        # Server-side validation
        if not name or not email or "@" not in email or not password or not confirm_password:
            flash("All fields are required.", "error")
            return render_template("register.html", security_questions=SECURITY_QUESTIONS)

        if password != confirm_password:
            flash("Passwords do not match.", "error")
            return render_template("register.html", security_questions=SECURITY_QUESTIONS)

        if len(password) < 8:
            flash("Password must be at least 8 characters.", "error")
            return render_template("register.html", security_questions=SECURITY_QUESTIONS)

        if not security_question or not security_answer:
            flash("Security question and answer are required.", "error")
            return render_template("register.html", security_questions=SECURITY_QUESTIONS)

        try:
            create_user(
                name, email,
                password_hash=generate_password_hash(password),
                security_question=security_question,
                security_answer_hash=generate_password_hash(security_answer.strip().lower()),
            )
        except sqlite3.IntegrityError:
            flash("Email already registered.", "error")
            return render_template("register.html", security_questions=SECURITY_QUESTIONS)

        # Success — do NOT set session, redirect to login
        flash("Account created successfully! Please sign in.", "success")
        return redirect(url_for("accounts.login"))

    return render_template("register.html", security_questions=SECURITY_QUESTIONS)


@bp.route("/login", methods=["GET", "POST"])
def login():
    """Handle GET (show form) and POST (authenticate user)."""
    # Redirect already logged-in users to landing
    if session.get("user_id"):
        return redirect(url_for("accounts.landing"))

    if request.method == "POST":
        email = request.form.get("email", "").strip()
        password = request.form.get("password", "").strip()

        # Server-side validation — generic message for all failures
        if not email or "@" not in email or not password:
            flash("Invalid email or password.", "error")
            return render_template("login.html")

        user = get_user_by_email(email)
        default_demo_password = (
            not current_app.config["SEED_DEMO"] and email.lower() == "demo@spendly.com"
            and password == "demo123"
        )
        if user is None or default_demo_password or not check_password_hash(user["password_hash"], password):
            flash("Invalid email or password.", "error")
            return render_template("login.html")

        # Success — start session and redirect
        session.clear()
        session["user_id"] = user["id"]
        session["user_name"] = user["name"]
        _record_login_session(user["id"])
        flash("Welcome back!", "success")
        return redirect(url_for("overview.dashboard"))

    return render_template("login.html")


@bp.route("/login/google")
def google_login():
    """Redirect to Google's OAuth consent screen."""
    redirect_uri = url_for("accounts.google_callback", _external=True)
    return oauth.google.authorize_redirect(redirect_uri)


@bp.route("/login/google/callback")
def google_callback():
    """Handle the OAuth callback from Google.

    Creates a new user or links google_id to an existing account,
    then starts a session identical to email/password login.
    """
    try:
        token = oauth.google.authorize_access_token()
    except Exception:
        flash("Google sign-in failed. Please try again.", "error")
        return redirect(url_for("accounts.login"))

    # Fetch user info from Google's userinfo endpoint
    userinfo = oauth.google.userinfo()

    # Verify email is verified — security requirement
    if not userinfo.get("email_verified"):
        flash("Please use a Google account with a verified email address.", "error")
        return redirect(url_for("accounts.login"))

    google_id = userinfo["sub"]
    email = userinfo["email"]
    name = userinfo.get("name", email.split("@")[0])

    # Check if google_id already exists
    user = get_user_by_google_id(google_id)
    if user:
        # Existing Google user — login
        session.clear()
        session["user_id"] = user["id"]
        session["user_name"] = user["name"]
        _record_login_session(user["id"])
        flash("Welcome back!", "success")
        return redirect(url_for("accounts.landing"))

    # No existing google_id — check by email
    user = get_user_by_email(email)
    if user:
        # Existing email/password user — link google_id
        try:
            link_google_account(user["id"], google_id)
        except ValueError:
            flash("This Google account is already linked to another user.", "error")
            return redirect(url_for("accounts.login"))
        session.clear()
        session["user_id"] = user["id"]
        session["user_name"] = user["name"]
        _record_login_session(user["id"])
        flash("Google account linked! Welcome back.", "success")
        return redirect(url_for("accounts.landing"))

    # New user — create account via existing helper
    try:
        user_id = create_user(name, email, google_id=google_id)
    except sqlite3.IntegrityError:
        flash("An account with this email already exists. Please sign in.", "error")
        return redirect(url_for("accounts.login"))

    session.clear()
    session["user_id"] = user_id
    session["user_name"] = name
    _record_login_session(user_id)
    flash("Account created! Welcome to Spendly.", "success")
    return redirect(url_for("accounts.landing"))


# ------------------------------------------------------------------ #
# General routes                                                      #
# ------------------------------------------------------------------ #


@bp.route("/logout", methods=["GET", "POST"])
def logout():
    if request.method == "GET":
        return render_template("logout.html")
    token = session.get("session_id")
    if token:
        db_revoke_user_session_by_token(token)
    session.clear()
    flash("You have been logged out.", "success")
    return redirect(url_for("accounts.landing"))


# ------------------------------------------------------------------ #
# Profile routes                                                      #
# ------------------------------------------------------------------ #


@bp.route("/profile/update", methods=["POST"])
def profile_update():
    """Update the logged-in user's name and email.

    Requires authentication. Enforces email uniqueness.
    """
    if not session.get("user_id"):
        return redirect(url_for("accounts.login"))

    name = request.form.get("name", "").strip()
    email = request.form.get("email", "").strip()

    if not name or not email or "@" not in email:
        flash("Valid name and email are required.", "error")
        return redirect(url_for("overview.dashboard"))

    try:
        update_user_profile(session["user_id"], name, email)
    except sqlite3.IntegrityError:
        flash("Email is already registered by another user.", "error")
        return redirect(url_for("overview.dashboard"))

    session["user_name"] = name
    flash("Profile updated successfully!", "success")
    return redirect(url_for("overview.dashboard"))


@bp.route("/profile/change-password", methods=["POST"])
def profile_change_password():
    """Change the logged-in user's password.

    Requires current password verification before accepting a new one.
    """
    if not session.get("user_id"):
        return redirect(url_for("accounts.login"))

    current_password = request.form.get("current_password", "").strip()
    new_password = request.form.get("new_password", "").strip()
    confirm_new_password = request.form.get("confirm_new_password", "").strip()

    # Validate inputs
    if not current_password or not new_password or not confirm_new_password:
        flash("All password fields are required.", "error")
        return redirect(url_for("overview.dashboard"))

    if new_password != confirm_new_password:
        flash("New passwords do not match.", "error")
        return redirect(url_for("overview.dashboard"))

    if len(new_password) < 8:
        flash("New password must be at least 8 characters.", "error")
        return redirect(url_for("overview.dashboard"))

    # Verify current password
    user = get_user_by_id(session["user_id"])
    if user is None:
        session.clear()
        return redirect(url_for("accounts.login"))

    # We need the full user record with password_hash; fetch via get_user_by_email
    full_user = get_user_by_email(user["email"])
    if full_user is None or not check_password_hash(full_user["password_hash"], current_password):
        flash("Current password is incorrect.", "error")
        return redirect(url_for("overview.dashboard"))

    # Update password
    update_password(session["user_id"], generate_password_hash(new_password))
    flash("Password changed successfully!", "success")
    return redirect(url_for("overview.dashboard"))


@bp.route("/profile/edit", methods=["GET", "POST"])
def profile_edit():
    """Handle GET (show edit form) and POST (update profile/password).

    Requires authentication. Updates name/email always. If password fields
    are filled, also validates and updates the password.
    """
    if not session.get("user_id"):
        return redirect(url_for("accounts.login"))

    user = get_user_by_id(session["user_id"])
    if user is None:
        session.clear()
        flash("Session expired. Please sign in again.", "error")
        return redirect(url_for("accounts.login"))

    if request.method == "POST":
        name = request.form.get("name", "").strip()
        email = request.form.get("email", "").strip()
        current_password = request.form.get("current_password", "").strip()
        new_password = request.form.get("new_password", "").strip()
        confirm_new_password = request.form.get("confirm_new_password", "").strip()

        # Validate name/email
        if not name or not email or "@" not in email:
            flash("Valid name and email are required.", "error")
            return render_template("profile_edit.html", user=user)

        # Update name and email
        try:
            update_user_profile(session["user_id"], name, email)
        except sqlite3.IntegrityError:
            flash("Email is already registered by another user.", "error")
            return render_template("profile_edit.html", user=user)

        session["user_name"] = name

        # If password fields are provided, update password too
        if current_password or new_password or confirm_new_password:
            if not current_password or not new_password or not confirm_new_password:
                flash("All password fields are required to change password.", "error")
                return render_template("profile_edit.html", user=user)

            if new_password != confirm_new_password:
                flash("New passwords do not match.", "error")
                return render_template("profile_edit.html", user=user)

            if len(new_password) < 8:
                flash("New password must be at least 8 characters.", "error")
                return render_template("profile_edit.html", user=user)

            # Verify current password
            current_user = get_user_by_id(session["user_id"])
            full_user = get_user_by_email(current_user["email"])
            if full_user is None or not check_password_hash(full_user.get("password_hash", ""), current_password):
                flash("Current password is incorrect.", "error")
                return render_template("profile_edit.html", user=user)

            update_password(session["user_id"], generate_password_hash(new_password))
            flash("Profile and password updated successfully!", "success")
        else:
            flash("Profile updated successfully!", "success")

        return redirect(url_for("overview.dashboard"))

    return render_template("profile_edit.html", user=user)


# ------------------------------------------------------------------ #
# Forgot Password routes                                              #
# ------------------------------------------------------------------ #

@bp.route("/forgot-password", methods=["GET", "POST"])
def forgot_password():
    """Handle GET (show email form) and POST (look up security question).

    On POST: looks up the email and either shows the security question
    or displays a generic message to prevent account enumeration.
    """
    if request.method == "POST":
        email = request.form.get("email", "").strip()

        if not email or "@" not in email:
            flash("Please enter a valid email address.", "error")
            return render_template("forgot_password.html")

        # Look up user — generic handling to prevent enumeration
        user_data = get_user_by_email_with_security(email)

        if (user_data is None or not user_data.get("security_question")
                or (not current_app.config["SEED_DEMO"] and email.lower() == "demo@spendly.com")):
            # Generic message — don't reveal if account exists
            flash("If that email is registered, a security question will be shown.", "success")
            return render_template("forgot_password.html")

        # Store user lookup in session for the reset step
        session["reset_user_id"] = user_data["id"]
        session["security_question"] = user_data["security_question"]
        session["reset_until"] = int(time()) + 900
        return redirect(url_for("accounts.reset_password"))

    return render_template("forgot_password.html")


@bp.route("/forgot-password/reset", methods=["GET", "POST"])
def reset_password():
    """Handle GET (show security question + answer form) and POST (verify & reset).

    On POST: normalizes answer (trim, lowercase), compares hash,
    and if correct allows setting a new password.
    """
    # Must have come from the forgot-password flow
    if not session.get("reset_user_id") or int(time()) > session.get("reset_until", 0):
        flash("Please start the forgot password process.", "error")
        return redirect(url_for("accounts.forgot_password"))

    if request.method == "POST":
        answer = request.form.get("answer", "").strip().lower()
        new_password = request.form.get("new_password", "").strip()
        confirm_new_password = request.form.get("confirm_new_password", "").strip()

        # Validate answer
        if not answer:
            flash("Please provide your security answer.", "error")
            return render_template(
                "reset_password.html",
                security_question=session["security_question"],
            )

        # Fetch the stored security answer hash via the DB helper
        stored_hash = db_get_security_answer_hash(session["reset_user_id"])

        if stored_hash is None:
            session.pop("reset_user_id", None)
            session.pop("security_question", None)
            flash("Session expired. Please start again.", "error")
            return redirect(url_for("accounts.forgot_password"))

        if not stored_hash or not check_password_hash(stored_hash, answer):
            flash("Incorrect answer. Please try again.", "error")
            return render_template(
                "reset_password.html",
                security_question=session["security_question"],
            )

        # Answer is correct — validate new password
        if not new_password or not confirm_new_password:
            flash("New password and confirmation are required.", "error")
            return render_template(
                "reset_password.html",
                security_question=session["security_question"],
            )

        if new_password != confirm_new_password:
            flash("New passwords do not match.", "error")
            return render_template(
                "reset_password.html",
                security_question=session["security_question"],
            )

        if len(new_password) < 8:
            flash("New password must be at least 8 characters.", "error")
            return render_template(
                "reset_password.html",
                security_question=session["security_question"],
            )

        # Update the password
        update_password(
            session["reset_user_id"], generate_password_hash(new_password), revoke_sessions=True,
        )
        session.clear()

        flash("Password reset successful! Please sign in.", "success")
        return redirect(url_for("accounts.login"))

    return render_template(
        "reset_password.html",
        security_question=session["security_question"],
    )
