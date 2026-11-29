import sqlite3
from flask import (
    render_template,
    request,
    session,
    flash,
    redirect,
    url_for,
    abort,
)
from database.db import (
    get_budget_data as db_get_budget_data,
    get_budget_months as db_get_budget_months,
    get_budget_by_id as db_get_budget_by_id,
    create_budget as db_create_budget,
    update_budget_limit as db_update_budget_limit,
    delete_budget as db_delete_budget,
    reset_budget_defaults as db_reset_budget_defaults,
    BUDGET_STATUSES,
    BUDGET_LIMITS,
    BUDGET_CATEGORY_ICONS,
    BUDGET_CATEGORY_COLORS,
)
import csv
import io
from datetime import datetime as dt_datetime
from .access import login_required
from flask import Blueprint


bp = Blueprint("budgets", __name__)


def _parse_budget_filters():
    """Parse and validate the GET filter parameters for the Budgets page.

    Returns a dict with:
      - month: str (validated "YYYY-MM", else "")
      - category: str (must be a known budget category, else "")
      - status: str (must be in BUDGET_STATUSES, else "")
    """
    month = request.args.get("month", "").strip()
    # Validate the month format (YYYY-MM) — invalid values are ignored.
    if month:
        try:
            dt_datetime.strptime(month, "%Y-%m")
        except ValueError:
            month = ""

    category = request.args.get("category", "").strip()
    if category and category not in BUDGET_LIMITS:
        category = ""

    status = request.args.get("status", "").strip()
    if status not in BUDGET_STATUSES:
        status = ""

    return {"month": month, "category": category, "status": status}


def _budget_query_args(filters):
    """Build a dict of query params to preserve budget filter state."""
    args = {}
    if filters["month"]:
        args["month"] = filters["month"]
    if filters["category"]:
        args["category"] = filters["category"]
    if filters["status"]:
        args["status"] = filters["status"]
    return args


@bp.route("/budgets")
def budgets():
    """Render the Budgets dashboard with database-backed analytics.

    Budget limits come from the user's per-category budgets table (falling
    back to the static BUDGET_LIMITS defaults). Actual spending is computed
    from the user's real expense rows. Supports optional month, category,
    and status filters via GET query parameters. Returns budget progress
    cards, Budget vs Actual trend, Budget Distribution donut, an overview
    table, alerts/insights, quick actions, and recent activity.
    """
    redirect_resp = login_required()
    if redirect_resp:
        return redirect_resp

    user_id = session["user_id"]
    filters = _parse_budget_filters()

    month = filters["month"] or None
    category = filters["category"] or None
    status = filters["status"] or None

    budget_data = db_get_budget_data(
        user_id,
        month=month,
        category=category,
        status=status,
    )

    # The months available for the filter dropdown (distinct expense months).
    all_months = db_get_budget_months(user_id)

    return render_template(
        "budgets.html",
        budget=budget_data,
        months=all_months,
        budget_categories=list(BUDGET_LIMITS.keys()),
        budget_statuses=list(BUDGET_STATUSES),
        budget_icons=BUDGET_CATEGORY_ICONS,
        budget_colors=BUDGET_CATEGORY_COLORS,
        filters=filters,
        query_args=_budget_query_args(filters),
    )


@bp.route("/budgets/add", methods=["POST"])
def add_budget():
    """Create (or upsert) a per-user budget for a category.

    Validates the category against BUDGET_LIMITS and the limit as a
    positive number. Uses an upsert so creating a budget for a category
    that already exists simply updates the limit. Redirects back to
    /budgets preserving the active filter state."""
    redirect_resp = login_required()
    if redirect_resp:
        return redirect_resp

    user_id = session["user_id"]
    category = request.form.get("category", "").strip()
    limit_raw = request.form.get("limit_amount", "").strip()

    # Validate category.
    if category not in BUDGET_LIMITS:
        flash("Please select a valid category.", "error")
        return redirect(url_for("budgets.budgets", **_budget_query_args(_parse_budget_filters())))

    # Validate limit.
    try:
        limit = float(limit_raw)
        if limit <= 0:
            raise ValueError
    except (ValueError, TypeError):
        flash("Budget limit must be a positive number.", "error")
        return redirect(url_for("budgets.budgets", **_budget_query_args(_parse_budget_filters())))

    try:
        db_create_budget(user_id, category, limit)
    except sqlite3.IntegrityError:
        flash("Could not save the budget — please try again.", "error")
        return redirect(url_for("budgets.budgets", **_budget_query_args(_parse_budget_filters())))

    flash(f"{category} budget set to ₹{limit:,.2f}/month.", "success")
    return redirect(url_for("budgets.budgets", **_budget_query_args(_parse_budget_filters())))


@bp.route("/budgets/<int:budget_id>/edit", methods=["POST"])
def edit_budget(budget_id):
    """Update an existing per-user budget limit (ownership enforced).

    Validates the limit as a positive number. Returns 404 if the row does
    not exist, 403 if it belongs to another user.
    """
    redirect_resp = login_required()
    if redirect_resp:
        return redirect_resp

    budget = db_get_budget_by_id(budget_id, session["user_id"])
    if budget is None:
        abort(404)

    limit_raw = request.form.get("limit_amount", "").strip()
    try:
        limit = float(limit_raw)
        if limit <= 0:
            raise ValueError
    except (ValueError, TypeError):
        flash("Budget limit must be a positive number.", "error")
        return redirect(url_for("budgets.budgets", **_budget_query_args(_parse_budget_filters())))

    updated = db_update_budget_limit(session["user_id"], budget["category"], limit)
    if not updated:
        abort(403)

    flash(f"{budget['category']} budget updated to ₹{limit:,.2f}/month.", "success")
    return redirect(url_for("budgets.budgets", **_budget_query_args(_parse_budget_filters())))


@bp.route("/budgets/<int:budget_id>/delete", methods=["POST"])
def delete_budget_view(budget_id):
    """Delete a per-user budget row (ownership enforced).

    After deletion the category falls back to its static default limit.
    Returns 404 if the row does not exist, 403 if it belongs to another user.
    """
    redirect_resp = login_required()
    if redirect_resp:
        return redirect_resp

    budget = db_get_budget_by_id(budget_id, session["user_id"])
    if budget is None:
        abort(404)

    deleted = db_delete_budget(session["user_id"], budget["category"])
    if not deleted:
        abort(403)

    flash(f"{budget['category']} budget deleted — using default limit.", "success")
    return redirect(url_for("budgets.budgets", **_budget_query_args(_parse_budget_filters())))


@bp.route("/budgets/reset", methods=["POST"])
def reset_budgets():
    """Reset all per-user budget rows so defaults are used again.

    Removes every user-defined budget row; the page then shows the static
    BUDGET_LIMITS defaults. Returns the number of rows removed.
    """
    redirect_resp = login_required()
    if redirect_resp:
        return redirect_resp

    removed = db_reset_budget_defaults(session["user_id"])
    if removed == 0:
        flash("Budgets were already using defaults.", "success")
    else:
        flash(f"Reset {removed} budget(s) to defaults.", "success")
    return redirect(url_for("budgets.budgets", **_budget_query_args(_parse_budget_filters())))


@bp.route("/budgets/export")
def budgets_export():
    """Export the user's budgets (effective limits) as a CSV file.

    For each configured budget category, exports the category, monthly
    limit, spent, remaining, usage percentage, and status. Returns a
    text/csv attachment.
    """
    redirect_resp = login_required()
    if redirect_resp:
        return redirect_resp

    user_id = session["user_id"]
    budget_data = db_get_budget_data(user_id)
    budgets_list = budget_data["budgets"]

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow([
        "Category", "Monthly Limit", "Spent", "Remaining", "Usage %", "Status",
    ])
    for b in budgets_list:
        writer.writerow([
            b["name"],
            f"{b['limit']:.2f}",
            f"{b['spent']:.2f}",
            f"{b['remaining']:.2f}",
            f"{b['pct']:.1f}",
            b["status_label"],
        ])

    from flask import Response
    return Response(
        output.getvalue(),
        mimetype="text/csv",
        headers={"Content-Disposition": "attachment; filename=spendly-budgets.csv"},
    )
