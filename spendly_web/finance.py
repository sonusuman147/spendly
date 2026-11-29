from datetime import date, timedelta
from decimal import Decimal, InvalidOperation

import click
from flask import Blueprint, abort, flash, redirect, render_template, request, session, url_for

from database.db import get_user_categories
from database.finance import (
    delete_income, delete_recurring, income_entries, post_due_transactions,
    recurring_rules, save_income, save_recurring,
)
from .access import login_required

bp = Blueprint("finance", __name__)


def parse_entry():
    try:
        amount = Decimal(request.form.get("amount", ""))
        if not amount.is_finite() or not 0 < amount <= Decimal("1000000000"):
            raise ValueError
        cents = amount * 100
        if cents != cents.to_integral_value():
            raise ValueError
        posted = date.fromisoformat(request.form.get("date", ""))
        if posted.year < 1900 or posted.year > 9998:
            raise ValueError
    except (ValueError, InvalidOperation):
        raise ValueError("Enter a valid date and a positive amount with up to two decimals.") from None
    description = request.form.get("description", "").strip()
    if not description or len(description) > 200:
        raise ValueError("Enter a description of up to 200 characters.")
    return int(cents), posted, description


@bp.get("/cash-flow")
def cash_flow():
    if response := login_required():
        return response
    user_id = session["user_id"]
    try:
        page = max(1, int(request.args.get("page", 1)))
    except ValueError:
        page = 1
    page = min(page, 1_000_000)
    entries = income_entries(user_id, limit=51, offset=(page - 1) * 50)
    return render_template(
        "cash_flow.html",
        entries=entries[:50],
        next_page=page + 1 if len(entries) > 50 else None,
        page=page,
        rules=recurring_rules(user_id),
        categories=get_user_categories(user_id),
        income_categories=get_user_categories(user_id, "income"),
        today=date.today().isoformat(),
    )


@bp.post("/income")
@bp.post("/income/<int:entry_id>")
def income_save(entry_id=None):
    if response := login_required():
        return response
    try:
        cents, posted, description = parse_entry()
        category = request.form.get("category", "Other Income")
        if category not in {row["name"] for row in get_user_categories(session["user_id"], "income")}:
            raise ValueError("Choose one of your income categories.")
    except ValueError as error:
        flash(str(error), "error")
    else:
        if not save_income(session["user_id"], cents, posted.isoformat(), description, entry_id, category):
            abort(404)
        flash("Income saved.", "success")
    return redirect(url_for("finance.cash_flow"))


@bp.post("/income/<int:entry_id>/delete")
def income_delete(entry_id):
    if response := login_required():
        return response
    if not delete_income(session["user_id"], entry_id):
        abort(404)
    flash("Income deleted.", "success")
    return redirect(url_for("finance.cash_flow"))


@bp.post("/recurring")
@bp.post("/recurring/<int:rule_id>")
def recurring_save(rule_id=None):
    if response := login_required():
        return response
    user_id = session["user_id"]
    try:
        cents, first_date, description = parse_entry()
        kind = request.form.get("kind", "expense")
        if kind not in {"income", "expense"}:
            raise ValueError("Choose income or expense.")
        category = (request.form.get("category") if kind == "expense"
                    else request.form.get("income_category", "Other Income"))
        frequency = request.form.get("frequency")
        if kind == "expense" and category not in {row["name"] for row in get_user_categories(user_id)}:
            raise ValueError("Choose one of your expense categories.")
        if kind == "income" and category not in {row["name"] for row in get_user_categories(user_id, "income")}:
            raise ValueError("Choose one of your income categories.")
        if frequency not in {"weekly", "monthly"}:
            raise ValueError("Choose a weekly or monthly schedule.")
        if first_date < date.today() - timedelta(days=366):
            raise ValueError("Choose a date within the last year or a future date.")
    except ValueError as error:
        flash(str(error), "error")
    else:
        if not save_recurring(
            user_id, cents, first_date, description, category, frequency, rule_id, kind=kind,
        ):
            if any(rule["id"] == rule_id for rule in recurring_rules(user_id)):
                flash("Choose a date on or after the current next date.", "error")
                return redirect(url_for("finance.cash_flow"))
            abort(404)
        flash("Recurring transaction saved.", "success")
    return redirect(url_for("finance.cash_flow"))


@bp.post("/recurring/<int:rule_id>/delete")
def recurring_delete(rule_id):
    if response := login_required():
        return response
    if not delete_recurring(session["user_id"], rule_id):
        abort(404)
    flash("Schedule removed. Posted transactions are still in your ledgers.", "success")
    return redirect(url_for("finance.cash_flow"))


@bp.post("/recurring/post")
def recurring_post():
    if response := login_required():
        return response
    count = post_due_transactions(date.today(), session["user_id"])
    flash(f"Posted {count} due transactions.", "success")
    return redirect(url_for("finance.cash_flow"))


@bp.cli.command("post-due")
def post_all_due():
    """Post due recurring transactions for all accounts."""
    today = date.today()
    total = 0
    while count := post_due_transactions(today):
        total += count
    click.echo(f"Posted {total} recurring transactions.")
