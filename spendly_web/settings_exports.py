import io
import json
from contextlib import closing
from zipfile import ZIP_DEFLATED, ZipFile
from xml.sax.saxutils import escape

from flask import Response

from database.db import get_db


def attachment(body, mimetype, filename):
    return Response(body, mimetype=mimetype, headers={"Content-Disposition": f'attachment; filename="{filename}"'})


def spreadsheet_safe(value):
    if isinstance(value, str) and (value.lstrip().startswith(("=", "+", "-", "@")) or value.startswith(("\t", "\r", "\n"))):
        return "'" + value
    return value


def portable_export(rows, kind):
    stream = io.BytesIO()
    if kind == "xlsx":
        from openpyxl import Workbook
        workbook = Workbook(write_only=True)
        sheet = workbook.create_sheet("Spendly")
        for row in rows:
            sheet.append(row)
        workbook.save(stream)
        return attachment(stream.getvalue(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", "spendly.xlsx")
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer
    styles = getSampleStyleSheet()
    story = [Paragraph("Spendly financial report", styles["Title"])]
    for row in rows:
        if row:
            if len(row) == 1 and str(row[0]).startswith("'==="):
                story.append(Paragraph(escape(row[0].strip("'= ")), styles["Heading2"]))
            else:
                story.append(Paragraph(escape(" | ".join(map(str, row))), styles["BodyText"]))
        else:
            story.append(Spacer(1, 12))
    SimpleDocTemplate(stream).build(story)
    return attachment(stream.getvalue(), "application/pdf", "spendly.pdf")


def personal_backup(user_id, *, archive):
    tables = (
        "user_settings", "expenses", "income", "recurring_transactions", "activities",
        "categories", "budgets", "goals", "goal_activity", "support_tickets",
        "ticket_messages", "account_mail_log",
    )
    with closing(get_db()) as db, db:
        db.execute("BEGIN")
        data = {
            "version": 1,
            "profile": dict(db.execute(
                "SELECT name,email,phone,bio,created_at FROM users WHERE id=?", (user_id,)
            ).fetchone()),
            "sessions": [dict(row) for row in db.execute(
                "SELECT ip_address,user_agent,created_at,last_seen,revoked FROM user_sessions WHERE user_id=?", (user_id,)
            )],
        }
        for table in tables:
            data[table] = [dict(row) for row in db.execute(f"SELECT * FROM {table} WHERE user_id=?", (user_id,))]
        picture = db.execute("SELECT avatar,verified_email FROM account_security WHERE user_id=?", (user_id,)).fetchone()
        data["profile"]["email_verified"] = bool(picture and picture["verified_email"] == data["profile"]["email"])
    content = json.dumps(data, ensure_ascii=False, indent=2).encode()
    if not archive:
        return attachment(content, "application/json", "spendly-personal-data.json")
    stream = io.BytesIO()
    with ZipFile(stream, "w", compression=ZIP_DEFLATED) as bundle:
        bundle.writestr("spendly-data.json", content)
        if picture and picture["avatar"]:
            bundle.writestr("avatar.jpg", picture["avatar"])
    return attachment(stream.getvalue(), "application/zip", "spendly-backup.zip")
