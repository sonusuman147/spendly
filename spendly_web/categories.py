import sqlite3
import re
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
    CATEGORY_ICONS,
    CATEGORY_COLORS,
    CATEGORY_SORT_OPTIONS,
    get_user_categories as db_get_user_categories,
    create_category as db_create_category,
    get_category_by_id as db_get_category_by_id,
    update_category as db_update_category,
    delete_category as db_delete_category,
    get_categories as db_get_categories,
    get_category_stats as db_get_category_stats,
    get_categories_export as db_get_categories_export,
    merge_categories as db_merge_categories,
)
import csv
import io
from .access import login_required
from flask import Blueprint


bp = Blueprint("categories", __name__)


def _parse_category_filters():
    """Parse and validate the GET filter parameters for the Categories page.

    Returns a dict with:
      - search: str (trimmed)
      - sort: str (must be in CATEGORY_SORT_OPTIONS, else "name-asc")
      - page: int (>= 1)
      - per_page: int
    """
    search = request.args.get("search", "").strip()
    kind = request.args.get("kind", "expense")
    if kind not in ("expense", "income"):
        kind = "expense"
    sort = request.args.get("sort", "name-asc")
    if sort not in CATEGORY_SORT_OPTIONS:
        sort = "name-asc"
    try:
        page = max(1, int(request.args.get("page", 1)))
    except (TypeError, ValueError):
        page = 1
    try:
        per_page = int(request.args.get("per_page", 8))
        if per_page < 1:
            per_page = 8
        per_page = min(per_page, 100)
    except (TypeError, ValueError):
        per_page = 8
    return {"search": search, "sort": sort, "page": page, "per_page": per_page, "kind": kind}


def _category_query_args(filters):
    """Build a dict of query params to preserve filter state across pagination."""
    args = {}
    if filters["kind"] == "income":
        args["kind"] = "income"
    if filters["search"]:
        args["search"] = filters["search"]
    if filters["sort"] != "name-asc":
        args["sort"] = filters["sort"]
    if filters["per_page"] != 8:
        args["per_page"] = filters["per_page"]
    return args


@bp.route("/categories")
def categories():
    """Render the Categories dashboard.

    Shows summary cards, a search/filter table with usage stats, a donut
    chart for spending distribution, a Top Categories ranking, and quick
    action cards. Supports search, sort, and pagination via query params.
    """
    redirect_resp = login_required()
    if redirect_resp:
        return redirect_resp

    user_id = session["user_id"]
    filters = _parse_category_filters()

    result = db_get_categories(
        user_id,
        search=filters["search"],
        sort=filters["sort"],
        page=filters["page"],
        per_page=filters["per_page"],
        kind=filters["kind"],
    )
    stats = db_get_category_stats(user_id, filters["kind"])
    all_categories = db_get_user_categories(user_id, filters["kind"])

    return render_template(
        "categories/list.html",
        categories=result["items"],
        all_categories=all_categories,
        stats=stats,
        pagination={
            "page": result["page"],
            "pages": result["pages"],
            "total": result["total"],
            "has_prev": result["has_prev"],
            "has_next": result["has_next"],
        },
        filters=filters,
        query_args=_category_query_args(filters),
        sort_options=CATEGORY_SORT_OPTIONS,
        category_colors=CATEGORY_COLORS,
        per_page=result["per_page"],
        has_search=filters["search"] != "",
    )


@bp.route("/categories/add", methods=["GET", "POST"])
def add_category():
    """Handle GET (show create form) and POST (create category)."""
    redirect_resp = login_required()
    if redirect_resp:
        return redirect_resp

    if request.method == "POST":
        kind = request.form.get("kind", "expense")
        if kind not in ("expense", "income"):
            abort(400)
        name = request.form.get("name", "").strip()
        description = request.form.get("description", "").strip()
        icon = request.form.get("icon", "tag").strip()
        color = request.form.get("color", "").strip()

        # Validate
        errors = []
        if not name:
            errors.append("Category name is required.")
        elif len(name) > 30:
            errors.append("Category name must be 30 characters or less.")

        if icon not in CATEGORY_ICONS:
            errors.append("Please select a valid icon.")

        if not re.fullmatch(r"#[0-9a-fA-F]{6}", color):
            errors.append("Please select a valid color.")

        if errors:
            for error in errors:
                flash(error, "error")
            return render_template(
                "categories/form.html",
                mode="add",
                category={"name": name, "description": description, "icon": icon if icon in CATEGORY_ICONS else "tag", "color": color if re.fullmatch(r"#[0-9a-fA-F]{6}", color) else CATEGORY_COLORS[0], "kind": kind},
                icons=CATEGORY_ICONS,
                colors=CATEGORY_COLORS,
            )

        try:
            db_create_category(session["user_id"], name, description, icon, color, kind)
        except sqlite3.IntegrityError:
            flash("A category with this name already exists.", "error")
            return render_template(
                "categories/form.html",
                mode="add",
                category={"name": name, "description": description, "icon": icon, "color": color, "kind": kind},
                icons=CATEGORY_ICONS,
                colors=CATEGORY_COLORS,
            )

        flash("Category created successfully!", "success")
        return redirect(url_for("categories.categories", kind=kind))

    return render_template(
        "categories/form.html",
        mode="add",
        category={"kind": "income" if request.args.get("kind") == "income" else "expense", "icon": "tag", "color": CATEGORY_COLORS[0]},
        icons=CATEGORY_ICONS,
        colors=CATEGORY_COLORS,
    )


@bp.route("/categories/<int:category_id>")
def view_category(category_id):
    """Show a single category with full usage stats."""
    redirect_resp = login_required()
    if redirect_resp:
        return redirect_resp

    category = db_get_category_by_id(category_id, session["user_id"])
    if category is None:
        abort(404)

    return render_template("categories/view.html", category=category)


@bp.route("/categories/<int:category_id>/edit", methods=["GET", "POST"])
def edit_category(category_id):
    """Handle GET (show edit form) and POST (update category)."""
    redirect_resp = login_required()
    if redirect_resp:
        return redirect_resp

    category = db_get_category_by_id(category_id, session["user_id"])
    if category is None:
        abort(404)

    if request.method == "POST":
        name = request.form.get("name", "").strip()
        description = request.form.get("description", "").strip()
        icon = request.form.get("icon", "tag").strip()
        color = request.form.get("color", "").strip()

        errors = []
        if not name:
            errors.append("Category name is required.")
        elif len(name) > 30:
            errors.append("Category name must be 30 characters or less.")

        if icon not in CATEGORY_ICONS:
            errors.append("Please select a valid icon.")

        if not re.fullmatch(r"#[0-9a-fA-F]{6}", color):
            errors.append("Please select a valid color.")

        if errors:
            for error in errors:
                flash(error, "error")
            return render_template(
                "categories/form.html",
                mode="edit",
                category={"id": category_id, "name": name, "description": description, "icon": icon if icon in CATEGORY_ICONS else category["icon"], "color": color if re.fullmatch(r"#[0-9a-fA-F]{6}", color) else category["color"], "kind": category["kind"]},
                icons=CATEGORY_ICONS,
                colors=CATEGORY_COLORS,
            )

        try:
            if not db_update_category(category_id, session["user_id"], name, description, icon, color):
                flash("Other Income must remain available as the fallback category.", "error")
                return redirect(url_for("categories.edit_category", category_id=category_id))
        except sqlite3.IntegrityError:
            flash("A category with this name already exists.", "error")
            return render_template(
                "categories/form.html",
                mode="edit",
                category={"id": category_id, "name": name, "description": description, "icon": icon, "color": color, "kind": category["kind"]},
                icons=CATEGORY_ICONS,
                colors=CATEGORY_COLORS,
            )

        flash("Category updated successfully!", "success")
        return redirect(url_for("categories.categories", kind=category["kind"]))

    return render_template(
        "categories/form.html",
        mode="edit",
        category=category,
        icons=CATEGORY_ICONS,
        colors=CATEGORY_COLORS,
    )


@bp.route("/categories/<int:category_id>/delete", methods=["GET", "POST"])
def delete_category_view(category_id):
    """Handle GET (show delete confirmation) and POST (execute delete).

    If the category is in use by expenses, deletion is blocked unless the
    user confirms via the form; on confirmed delete the expenses are
    reassigned to "Other".
    """
    redirect_resp = login_required()
    if redirect_resp:
        return redirect_resp

    category = db_get_category_by_id(category_id, session["user_id"])
    if category is None:
        abort(404)

    in_use = category["transaction_count"] > 0
    if category["kind"] == "income" and category["name"] == "Other Income":
        flash("Other Income is required as the fallback income category.", "error")
        return redirect(url_for("categories.categories", kind="income"))

    if request.method == "POST":
        confirmed = request.form.get("confirm", "") == "yes"
        if in_use and not confirmed:
            flash("Please confirm deletion of this in-use category.", "error")
            return render_template(
                "categories/delete.html",
                category=category,
                in_use=in_use,
            )

        deleted = db_delete_category(category_id, session["user_id"], reassign=True)
        if not deleted:
            abort(403)
        destination = "Other Income" if category["kind"] == "income" else "Other"
        flash(f"Category deleted. Its transactions were reassigned to {destination}.", "success")
        return redirect(url_for("categories.categories", kind=category["kind"]))

    return render_template(
        "categories/delete.html",
        category=category,
        in_use=in_use,
    )


@bp.route("/categories/merge", methods=["GET", "POST"])
def merge_categories_view():
    """Handle GET (show merge form) and POST (merge categories)."""
    redirect_resp = login_required()
    if redirect_resp:
        return redirect_resp

    if request.method == "POST":
        kind = "income" if request.form.get("kind") == "income" else "expense"
        source_id = request.form.get("source_id", "").strip()
        target_id = request.form.get("target_id", "").strip()

        try:
            source_id = int(source_id)
            target_id = int(target_id)
        except (TypeError, ValueError):
            source_id = None
            target_id = None

        if source_id is None or target_id is None:
            flash("Please select both categories to merge.", "error")
            return redirect(url_for("categories.categories", kind=kind))

        if source_id == target_id:
            flash("Source and target categories must be different.", "error")
            return redirect(url_for("categories.categories", kind=kind))

        merged = db_merge_categories(session["user_id"], source_id, target_id)
        if not merged:
            flash("Could not merge — please check the selected categories.", "error")
            return redirect(url_for("categories.categories", kind=kind))

        flash("Categories merged successfully!", "success")
        return redirect(url_for("categories.categories", kind=kind))

    kind = "income" if request.args.get("kind") == "income" else "expense"
    return render_template(
        "categories/merge.html",
        categories=db_get_user_categories(session["user_id"], kind),
        kind=kind,
    )


@bp.route("/categories/export")
def categories_export():
    """Export all categories with usage stats as a CSV file."""
    redirect_resp = login_required()
    if redirect_resp:
        return redirect_resp

    kind = "income" if request.args.get("kind") == "income" else "expense"
    rows = db_get_categories_export(session["user_id"], kind)

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow([
        "Name", "Description", "Icon", "Color", "Created Date",
        "Transaction Count", "Total Income" if kind == "income" else "Total Spent",
        "Average Income" if kind == "income" else "Average Expense",
    ])
    for row in rows:
        writer.writerow([
            row["name"],
            row["description"],
            row["icon"],
            row["color"],
            row["created_at"],
            row["transaction_count"],
            f"{row['total_spent']:.2f}",
            f"{row['avg_expense']:.2f}",
        ])

    from flask import Response
    return Response(
        output.getvalue(),
        mimetype="text/csv",
        headers={"Content-Disposition": f"attachment; filename={'spendly-income-categories.csv' if kind == 'income' else 'spendly-categories.csv'}"},
    )


@bp.route("/categories/analytics")
def categories_analytics():
    """Render a dedicated analytics page with category insights."""
    redirect_resp = login_required()
    if redirect_resp:
        return redirect_resp

    kind = "income" if request.args.get("kind") == "income" else "expense"
    stats = db_get_category_stats(session["user_id"], kind)
    categories = db_get_categories_export(session["user_id"], kind)
    return render_template(
        "categories/analytics.html",
        stats=stats,
        categories=categories,
        kind=kind,
    )
