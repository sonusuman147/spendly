from database.finance import income_total
from .forecast import forecast_spending
from datetime import date as date_helper
from flask import (
    render_template,
    request,
    session,
    flash,
    redirect,
    url_for,
)
from database.db import (
    get_user_by_id,
    get_user_expenses_summary,
    get_report_data,
    CATEGORIES,
    PAYMENT_METHODS,
    get_user_categories as db_get_user_categories,
    get_report_data as db_get_report_data,
    REPORT_DEFAULT_MONTHS,
    get_user_settings as db_get_user_settings,
)
from datetime import datetime as dt_datetime
from .access import login_required
from flask import Blueprint


bp = Blueprint("overview", __name__)


@bp.route("/dashboard")
def dashboard():
    """Render the profile page with user info and expense summary.

    Supports optional date filtering via GET query parameters:
      - period: "1m" (this month), "3m" (last 3 months), "6m" (last 6 months), "all"
      - start_date: custom start date (YYYY-MM-DD)
      - end_date: custom end date (YYYY-MM-DD)

    Requires authentication — redirects to /login if session is missing.
    Clears orphaned sessions if the user no longer exists.
    """
    if not session.get("user_id"):
        return redirect(url_for("accounts.login"))

    user = get_user_by_id(session["user_id"])
    if user is None:
        session.clear()
        flash("Session expired. Please sign in again.", "error")
        return redirect(url_for("accounts.login"))

    # --- Date filter logic ---
    today = date_helper.today()
    start_date = request.args.get("start_date")
    end_date = request.args.get("end_date")
    period = request.args.get("period", "all")

    # If a quick filter period is set, compute date range
    if period == "1m":
        start_date = today.replace(day=1).isoformat()
        end_date = today.isoformat()
    elif period == "3m":
        # Go back 3 months from today, set to 1st of that month
        month = today.month - 3
        year = today.year
        while month < 1:
            month += 12
            year -= 1
        from datetime import date as dt_date
        start_date = dt_date(year, month, 1).isoformat()
        end_date = today.isoformat()
    elif period == "6m":
        month = today.month - 6
        year = today.year
        while month < 1:
            month += 12
            year -= 1
        from datetime import date as dt_date
        start_date = dt_date(year, month, 1).isoformat()
        end_date = today.isoformat()
    # Otherwise (period is "all" or unspecified), use custom start_date/end_date from query params as-is

    # Validate date formats if provided
    if start_date:
        try:
            from datetime import datetime as dt_validate
            dt_validate.strptime(start_date, "%Y-%m-%d")
        except ValueError:
            start_date = None
    if end_date:
        try:
            from datetime import datetime as dt_validate
            dt_validate.strptime(end_date, "%Y-%m-%d")
        except ValueError:
            end_date = None

    summary = get_user_expenses_summary(session["user_id"], start_date=start_date, end_date=end_date)
    return render_template(
        "dashboard.html",
        user=user,
        summary=summary,
        income=income_total(user["id"], start_date, end_date) / 100,
        forecast=forecast_spending(user["id"], today) if db_get_user_settings(user["id"])["personalised_insights_enabled"] else None,
        selected_period=period,
        filter_start_date=start_date or "",
        filter_end_date=end_date or "",
    )


def _parse_report_filters():
    """Parse and validate the GET filter parameters for the Reports page.

    Returns a dict with:
      - date_from / date_to: str (validated YYYY-MM-DD, else "")
      - category: str (trimmed)
      - payment: str (must be in PAYMENT_METHODS, else "")
    """
    date_from = request.args.get("date_from", "").strip()
    date_to = request.args.get("date_to", "").strip()

    # Validate date formats — invalid dates are treated as no filter.
    try:
        if date_from:
            dt_datetime.strptime(date_from, "%Y-%m-%d")
        else:
            date_from = ""
    except ValueError:
        date_from = ""

    try:
        if date_to:
            dt_datetime.strptime(date_to, "%Y-%m-%d")
        else:
            date_to = ""
    except ValueError:
        date_to = ""

    category = request.args.get("category", "").strip()
    payment = request.args.get("payment", "").strip()
    if payment not in PAYMENT_METHODS:
        payment = ""

    return {
        "date_from": date_from,
        "date_to": date_to,
        "category": category,
        "payment": payment,
    }


def _report_query_args(filters):
    """Build a dict of query params to preserve report filter state."""
    args = {}
    if filters["date_from"]:
        args["date_from"] = filters["date_from"]
    if filters["date_to"]:
        args["date_to"] = filters["date_to"]
    if filters["category"]:
        args["category"] = filters["category"]
    if filters["payment"]:
        args["payment"] = filters["payment"]
    return args


@bp.route("/reports")
def reports():
    """Render the Reports dashboard with database-backed analytics.

    Supports optional date range, category, and payment method filters via
    GET query parameters. Returns summary cards, monthly trend, category and
    payment breakdowns, top expenses, monthly summary, and data-driven
    insight cards. All data is computed from the user's real expenses.
    """
    redirect_resp = login_required()
    if redirect_resp:
        return redirect_resp

    user_id = session["user_id"]
    filters = _parse_report_filters()

    # Source category options from the user's categories table so custom
    # categories appear in the filter dropdown.
    user_cats = db_get_user_categories(user_id)
    valid_categories = [c["name"] for c in user_cats] or CATEGORIES

    date_from = filters["date_from"] or None
    date_to = filters["date_to"] or None
    category = filters["category"] or None
    payment = filters["payment"] or None

    report = db_get_report_data(
        user_id,
        date_from=date_from,
        date_to=date_to,
        category=category,
        payment=payment,
        months=REPORT_DEFAULT_MONTHS,
    )

    # Personalised Insights: when the user opts out in Settings, the
    # data-driven insight cards are not generated/displayed. This enforces
    # the preference wherever spending-pattern analysis is surfaced.
    user_settings = db_get_user_settings(user_id)
    insights_enabled = bool(user_settings.get("personalised_insights_enabled"))

    return render_template(
        "reports.html",
        report=report,
        categories=valid_categories,
        payment_methods=PAYMENT_METHODS,
        filters=filters,
        query_args=_report_query_args(filters),
        has_active_filters=any([
            filters["date_from"],
            filters["date_to"],
            filters["category"],
            filters["payment"],
        ]),
        insights_enabled=insights_enabled,
    )


# ------------------------------------------------------------------ #
# Insights routes                                                      #
# ------------------------------------------------------------------ #

@bp.route("/insights")
def insights():
    """Render the AI Insights dashboard.
    Requires authentication.
    """
    if "user_id" not in session:
        return redirect(url_for("accounts.login"))

    user_id = session["user_id"]
    user = get_user_by_id(user_id)
    if not user:
        session.clear()
        return redirect(url_for("accounts.login"))

    if not db_get_user_settings(user_id)["personalised_insights_enabled"]:
        flash("Personalised Insights are disabled in Settings.", "info")
        return redirect(url_for("settings.settings"))
    date_from = request.args.get("date_from") or None
    date_to = request.args.get("date_to") or None
    trend_period = request.args.get("trend_period") or "monthly"

    report_data = get_report_data(
        user_id,
        date_from=date_from,
        date_to=date_to,
        trend_period=trend_period
    )

    return render_template("insights.html", user=user, report=report_data, insights=report_data.get("insights", []))
