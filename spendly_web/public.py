from datetime import datetime
from io import BytesIO
from email.utils import parseaddr
import os
from PIL import Image, UnidentifiedImageError
from flask import (
    render_template,
    request,
    session,
    flash,
    redirect,
    url_for,
    jsonify,
    abort,
    Response,
)
from database.db import (create_support_ticket as db_create_support_ticket,
    get_user_tickets as db_get_user_tickets, get_user_by_id, get_help_articles,
    get_help_faqs, get_ticket_by_id, get_ticket_messages, get_db)
from .access import login_required
from flask import Blueprint


bp = Blueprint("public", __name__)


@bp.route("/terms")
def terms():
    return render_template("terms.html")


@bp.route("/privacy")
def privacy():
    return render_template("privacy.html")


# Display metadata for support ticket topics (value -> label, lucide icon).
HELP_TOPIC_META = {
    "account": ("Account & Profile", "user-round"),
    "income-expenses": ("Income & Expense Tracking", "wallet"),
    "technical": ("Technical Issues", "wrench"),
    "bug": ("Report a Bug", "bug"),
    "feature": ("Request a Feature", "lightbulb"),
    "feedback": ("Submit Feedback", "message-square"),
    "getting-started": ("Getting Started", "rocket"),
    "expenses": ("Expenses", "wallet"),
    "budgets": ("Budgets", "piggy-bank"),
    "goals": ("Goals", "target"),
    "reports": ("Reports", "bar-chart-3"),
    "settings": ("Settings", "settings"),
    "security": ("Security", "shield"),
    "privacy": ("Data & Privacy", "eye-off"),
    "other": ("Something else", "circle-help"),
}

# Mapping of topic titles or aliases to canonical slug keys
HELP_TOPIC_ALIASES = {
    "account & profile": "account",
    "income & expense tracking": "income-expenses",
    "budget management": "budgets",
    "reports & analytics": "reports",
    "login & security": "security",
    "data privacy": "privacy",
    "technical issues": "technical",
    "getting started": "getting-started",
    "getting-started": "getting-started",
    "expenses": "expenses",
    "expense": "expenses",
    "budgets": "budgets",
    "budget": "budgets",
    "goals": "goals",
    "goal": "goals",
    "reports": "reports",
    "report": "reports",
    "settings": "settings",
    "setting": "settings",
    "security": "security",
    "privacy": "privacy",
    "data & privacy": "privacy",
    "data-privacy": "privacy",
    "other": "other",
    "something else": "other",
}


def _normalize_help_topic(raw_topic):
    """Normalize a topic name or slug to a canonical key in HELP_TOPIC_META."""
    if not raw_topic:
        return None
    key = str(raw_topic).strip().lower()
    if key in HELP_TOPIC_META:
        return key
    if key in HELP_TOPIC_ALIASES:
        return HELP_TOPIC_ALIASES[key]
    slug = key.replace("_", "-").replace(" & ", "-").replace(" ", "-")
    if slug in HELP_TOPIC_META:
        return slug
    if slug in HELP_TOPIC_ALIASES:
        return HELP_TOPIC_ALIASES[slug]
    return None


# Display metadata for support ticket statuses.
HELP_STATUS_META = {
    "open": ("Open", "clock", "help-ticket-status-open"),
    "in_progress": ("In Progress", "clock", "help-ticket-status-progress"),
    "resolved": ("Resolved", "check-circle", "help-ticket-status-resolved"),
    "closed": ("Closed", "x-circle", "help-ticket-status-closed"),
}


@bp.route("/help")
def help():
    """Render the Help & Support page (requires authentication)."""
    redirect_resp = login_required()
    if redirect_resp:
        return redirect_resp
    user_id = session["user_id"]
    tickets = []
    for t in db_get_user_tickets(user_id):
        norm_cat = _normalize_help_topic(t["category"]) or t["category"]
        topic_label, topic_icon = HELP_TOPIC_META.get(norm_cat, (t["category"].title(), "ticket"))
        status_label, status_icon, status_class = HELP_STATUS_META.get(
            t["status"], (t["status"].title(), "clock", "help-ticket-status-open")
        )
        try:
            created_display = datetime.strptime(t["created_at"][:10], "%Y-%m-%d").strftime("%d %b %Y")
        except (ValueError, TypeError):
            created_display = (t["created_at"] or "")[:10]
        tickets.append({
            "id": t["id"],
            "ticket_no": t["ticket_no"],
            "subject": t["subject"],
            "category": t["category"],
            "priority": t.get("priority", "normal"),
            "message": t.get("message", ""),
            "status": t["status"],
            "topic_label": topic_label,
            "topic_icon": topic_icon,
            "status_label": status_label,
            "status_icon": status_icon,
            "status_class": status_class,
            "message_count": t.get("message_count", 1),
            "created_display": created_display,
        })
    return render_template("help.html", tickets=tickets, account=get_user_by_id(user_id),
                           articles=get_help_articles(), faqs=get_help_faqs(),
                           support_email=os.getenv("SPENDLY_SUPPORT_EMAIL", ""))


@bp.route("/help/tickets", methods=["POST"])
def help_create_ticket():
    """Create a support ticket from the Contact Support form (JSON or form-encoded).

    The frontend sends `topic`, `subject`, and `message`; `topic` is stored
    as the ticket's category. Scoped to the logged-in user.
    """
    is_json = (
        request.is_json
        or request.headers.get("X-Requested-With") == "XMLHttpRequest"
        or "application/json" in (request.headers.get("Accept") or "")
        or "application/json" in (request.headers.get("Content-Type") or "")
    )

    if not session.get("user_id"):
        if is_json:
            return jsonify({"ok": False, "error": "Please sign in to submit a request."}), 401
        flash("Please sign in to submit a request.", "error")
        return redirect(url_for("accounts.login"))

    data = request.get_json(silent=True) if request.is_json else None
    if not data:
        data = request.form
    if not hasattr(data, "get"):
        return jsonify({"ok": False, "error": "Invalid support request."}), 400

    raw_topic = (data.get("topic") or "").strip()
    topic = _normalize_help_topic(raw_topic)
    subject = (data.get("subject") or "").strip()
    message = (data.get("message") or "").strip()
    account = get_user_by_id(session["user_id"])
    if not account:
        abort(401)
    contact_name = str(data.get("full_name", account["name"])).strip()
    contact_email = str(data.get("email", account["email"])).strip()
    upload = request.files.get("screenshot")
    attachment = None

    err_msg = None
    if not contact_name or len(contact_name) > 120:
        err_msg = "Enter a full name of 120 characters or fewer."
    elif (not contact_email or len(contact_email) > 254
          or parseaddr(contact_email)[1] != contact_email
          or contact_email.count("@") != 1 or "." not in contact_email.rsplit("@", 1)[1]):
        err_msg = "Enter a valid email address."
    elif not raw_topic or not topic:
        err_msg = "Please select a topic."
    elif not subject:
        err_msg = "Please enter a subject."
    elif len(subject) > 120:
        err_msg = "Subject must be 120 characters or fewer."
    elif not message or len(message) < 10:
        err_msg = "Message must be at least 10 characters."
    elif len(message) > 2000:
        err_msg = "Message must be 2000 characters or fewer."

    if not err_msg and upload and upload.filename:
        image_data = upload.stream.read(2 * 1024 * 1024 + 1)
        if len(image_data) > 2 * 1024 * 1024:
            err_msg = "Screenshot must be 2 MB or smaller."
        else:
            try:
                with Image.open(BytesIO(image_data)) as picture:
                    picture.verify()
                with Image.open(BytesIO(image_data)) as picture:
                    image_format = picture.format
                    if picture.width * picture.height > 16_000_000:
                        err_msg = "Screenshot dimensions are too large."
                mime = {"PNG": "image/png", "JPEG": "image/jpeg", "WEBP": "image/webp"}.get(image_format)
                if not mime:
                    err_msg = "Use a PNG, JPEG, or WebP screenshot."
                else:
                    attachment = ("screenshot." + image_format.lower(), mime, image_data)
            except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError):
                err_msg = "Screenshot is not a valid image."

    if err_msg:
        if is_json:
            return jsonify({"ok": False, "error": err_msg}), 400
        flash(err_msg, "error")
        return redirect(url_for("public.help"))

    ticket_id = db_create_support_ticket(session["user_id"], subject, topic, message,
        contact_name=contact_name, contact_email=contact_email, attachment=attachment)
    if not ticket_id:
        if is_json:
            return jsonify({"ok": False, "error": "Could not create support ticket. Please try again."}), 500
        flash("Could not create support ticket. Please try again.", "error")
        return redirect(url_for("public.help"))

    if is_json:
        ticket = get_ticket_by_id(ticket_id, session["user_id"])
        return jsonify({"ok": True, "ticket_id": ticket_id, "ticket_no": ticket["ticket_no"]})
    ticket = get_ticket_by_id(ticket_id, session["user_id"])
    flash(f"Support request submitted successfully. Ticket {ticket['ticket_no']} was created.", "success")
    return redirect(url_for("public.help"))


@bp.route("/help/tickets/<int:ticket_id>")
def help_ticket_details(ticket_id):
    if not session.get("user_id"):
        abort(401)
    ticket = get_ticket_by_id(ticket_id, session["user_id"])
    if not ticket:
        abort(404)
    return jsonify({"ticket": ticket, "messages": get_ticket_messages(ticket_id, session["user_id"]),
                    "has_attachment": bool(get_ticket_attachment(ticket_id, session["user_id"]))})


def get_ticket_attachment(ticket_id, user_id):
    connection = get_db()
    row = connection.execute("SELECT attachment_type, attachment_data FROM support_tickets "
        "WHERE id = ? AND user_id = ?", (ticket_id, user_id)).fetchone()
    connection.close()
    return row if row and row["attachment_data"] else None


@bp.route("/help/tickets/<int:ticket_id>/screenshot")
def help_ticket_screenshot(ticket_id):
    if not session.get("user_id"):
        abort(401)
    attachment = get_ticket_attachment(ticket_id, session["user_id"])
    if not attachment:
        abort(404)
    return Response(attachment["attachment_data"], mimetype=attachment["attachment_type"],
                    headers={"Content-Disposition": "inline", "Cache-Control": "private, no-store",
                             "X-Content-Type-Options": "nosniff"})
