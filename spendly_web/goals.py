import csv
import io
import sqlite3
from datetime import date
from decimal import Decimal, InvalidOperation

from flask import Blueprint, Response, abort, flash, redirect, render_template, request, session, url_for

from database.db import (
    GOAL_CATEGORY_NAMES, GOAL_SORT_OPTIONS, GOAL_STATUSES,
    add_goal_funds, adjust_goal_target, create_goal, delete_goal, get_goal_by_id,
    get_goal_data, get_user_goals, set_goal_paused, update_goal,
)
from database.goal_history import goal_history

from .access import login_required

bp = Blueprint("goals", __name__)
SORT_LABELS = {
    "progress-desc": "Most progress", "progress-asc": "Least progress",
    "deadline-asc": "Earliest deadline", "deadline-desc": "Latest deadline",
    "target-desc": "Highest target", "target-asc": "Lowest target", "name-asc": "Name A–Z",
}
ACTION_LABELS = {
    "create": "Create Goal", "edit": "Edit goal", "funds": "Add Funds",
    "target": "Adjust Target", "delete": "Delete goal", "pause": "Pause goal",
    "resume": "Resume goal",
}


def filters():
    status = request.args.get("status", "").strip()
    category = request.args.get("category", "").strip()
    sort = request.args.get("sort", "").strip()
    return {
        "status": status if status in GOAL_STATUSES else "",
        "category": category if category in GOAL_CATEGORY_NAMES else "",
        "sort": sort if sort in GOAL_SORT_OPTIONS else "progress-desc",
    }


def filter_query():
    return {key: value for key, value in filters().items() if value and value != "progress-desc"}


def goals_url():
    return url_for("goals.goals", **filter_query())


def get_owned_goal(goal_id):
    goal = get_goal_by_id(goal_id, session["user_id"])
    if goal is None:
        abort(404)
    return goal


def money_value(field, *, allow_zero=False):
    raw = request.form.get(field, "").strip()
    try:
        if len(raw) > 32:
            raise ValueError
        value = Decimal(raw)
        if not value.is_finite() or not 0 <= value <= 1_000_000_000:
            raise ValueError
        if value != value.quantize(Decimal(".01")) or (not allow_zero and value == 0):
            raise ValueError
        return float(value)
    except (ValueError, InvalidOperation):
        subject = {"target_amount": "Target amount", "saved_amount": "Saved amount"}.get(field, "Amount")
        kind = "non-negative" if allow_zero else "positive"
        raise ValueError(f"{subject} must be a {kind} number up to ₹1 billion with up to two decimal places.") from None


def goal_fields(editing=False):
    name = request.form.get("name", "").strip()
    category = request.form.get("category", "").strip()
    if not name:
        raise ValueError("Goal name is required.")
    if len(name) > 100:
        raise ValueError("Goal name must be 100 characters or less.")
    if category not in GOAL_CATEGORY_NAMES:
        raise ValueError("Please select a valid category.")
    target = money_value("target_amount")
    raw_saved = request.form.get("saved_amount", "").strip()
    saved = money_value("saved_amount", allow_zero=True) if raw_saved else None if editing else 0.0
    if saved is not None and saved > target:
        raise ValueError("Saved amount cannot exceed the target amount.")
    try:
        deadline = date.fromisoformat(request.form.get("deadline", "")).isoformat()
    except ValueError:
        raise ValueError("Deadline must be a valid date (YYYY-MM-DD).") from None
    status = request.form.get("status")
    if status not in GOAL_STATUSES:
        status = None if editing else "on-track"
    if status == "completed" and (saved is None or saved < target):
        status = "on-track"
    return name, category, target, saved, deadline, status


@bp.get("/goals")
def goals():
    if response := login_required():
        return response
    current = filters()
    return render_template(
        "goals.html",
        goal=get_goal_data(session["user_id"], **current),
        goal_categories=GOAL_CATEGORY_NAMES,
        goal_statuses=GOAL_STATUSES,
        sort_labels=SORT_LABELS,
        filters=current,
        query_args=filter_query(),
    )


@bp.get("/goals/<int:goal_id>")
def goal_details(goal_id):
    if response := login_required():
        return response
    return render_template(
        "goal_details.html", item=get_owned_goal(goal_id),
        activity=goal_history(session["user_id"], goal_id, limit=30), query_args=filter_query(),
    )


def management_page(operation, item=None, error=None):
    return render_template(
        "goal_manage.html", operation=operation, title=ACTION_LABELS[operation], item=item,
        categories=GOAL_CATEGORY_NAMES, query_args=filter_query(), error=error,
        values=request.form if error else {},
    )


@bp.get("/goals/manage/<operation>")
@bp.get("/goals/<int:goal_id>/manage/<operation>")
def manage_goal(operation, goal_id=None):
    if response := login_required():
        return response
    if operation not in ACTION_LABELS:
        abort(404)
    if operation == "create" and goal_id is None:
        return management_page(operation)
    if goal_id is not None and operation != "create":
        return management_page(operation, get_owned_goal(goal_id))
    if operation not in {"funds", "target"}:
        abort(404)

    selected = request.args.get("goal_id")
    if selected:
        if not selected.isascii() or not selected.isdigit() or len(selected) > 18:
            abort(404)
        return redirect(url_for("goals.manage_goal", goal_id=int(selected), operation=operation, **filter_query()))
    candidates = get_user_goals(session["user_id"], sort="name-asc")
    if operation == "funds":
        candidates = [goal for goal in candidates if goal["effective_status"] not in {"paused", "completed"}]
    return render_template(
        "goal_manage.html", operation=operation, title=ACTION_LABELS[operation],
        candidates=candidates, query_args=filter_query(),
    )


def invalid_change(operation, error, item=None):
    if request.form.get("manage") == "1":
        return management_page(operation, item, str(error)), 422
    flash(str(error), "error")
    return redirect(goals_url())


@bp.post("/goals/add")
def add_goal():
    if response := login_required():
        return response
    try:
        fields = goal_fields()
        create_goal(session["user_id"], *fields)
    except ValueError as error:
        return invalid_change("create", error)
    except sqlite3.IntegrityError:
        return invalid_change("create", "Could not save the goal. Please try again.")
    flash(f"Goal '{fields[0]}' created.", "success")
    return redirect(goals_url())


@bp.post("/goals/<int:goal_id>/edit")
def edit_goal(goal_id):
    if response := login_required():
        return response
    item = get_owned_goal(goal_id)
    try:
        if not update_goal(goal_id, session["user_id"], *goal_fields(editing=True)):
            abort(404)
    except ValueError as error:
        return invalid_change("edit", error, item)
    flash("Goal updated.", "success")
    return redirect(goals_url())


@bp.post("/goals/<int:goal_id>/delete")
def delete_goal_view(goal_id):
    if response := login_required():
        return response
    if not delete_goal(goal_id, session["user_id"]):
        abort(404)
    flash("Goal deleted.", "success")
    return redirect(goals_url())


@bp.post("/goals/<int:goal_id>/funds")
def add_goal_funds_view(goal_id):
    if response := login_required():
        return response
    try:
        updated = add_goal_funds(goal_id, session["user_id"], money_value("amount"))
    except ValueError as error:
        return invalid_change("funds", error, get_owned_goal(goal_id))
    if updated is None:
        abort(404)
    flash(f"Added ₹{updated['added']:,.2f} to '{updated['name']}'.", "success")
    return redirect(goals_url())


@bp.post("/goals/<int:goal_id>/target")
def change_target(goal_id):
    if response := login_required():
        return response
    item = get_owned_goal(goal_id)
    try:
        if not adjust_goal_target(goal_id, session["user_id"], money_value("target_amount")):
            abort(404)
    except ValueError as error:
        return invalid_change("target", error, item)
    flash("Target adjusted.", "success")
    return redirect(goals_url())


@bp.post("/goals/<int:goal_id>/pause", defaults={"paused": True})
@bp.post("/goals/<int:goal_id>/resume", defaults={"paused": False})
def change_pause(goal_id, paused):
    if response := login_required():
        return response
    get_owned_goal(goal_id)
    if set_goal_paused(goal_id, session["user_id"], paused):
        flash("Goal paused." if paused else "Goal resumed.", "success")
    else:
        flash("Completed goals cannot be paused or resumed.", "error")
    return redirect(goals_url())


@bp.get("/goals/export")
def goals_export():
    if response := login_required():
        return response
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["Name", "Category", "Target", "Saved", "Progress %", "Deadline", "Status"])
    for goal in get_user_goals(session["user_id"], **filters()):
        name = goal["name"]
        if name.lstrip().startswith(("=", "+", "-", "@")) or name.startswith(("\t", "\r", "\n")):
            name = "'" + name
        writer.writerow([
            name, goal["category"], f"{goal['target_amount']:.2f}", f"{goal['saved_amount']:.2f}",
            f"{goal['progress']:.1f}", goal["deadline"], goal["effective_status"],
        ])
    return Response(
        output.getvalue(), mimetype="text/csv",
        headers={"Content-Disposition": "attachment; filename=spendly-goals.csv"},
    )
