import os
import smtplib
import ssl
from contextlib import closing
from datetime import date, timedelta
from email.message import EmailMessage

import click
from flask import current_app

from database.db import get_db, get_budget_data, get_user_goals


def mail_configured():
    return bool(os.getenv("SPENDLY_SMTP_HOST") and os.getenv("SPENDLY_SMTP_FROM"))


def send_email(recipient, subject, body):
    if not mail_configured():
        raise RuntimeError("Email delivery is unavailable.")
    message = EmailMessage()
    message["From"] = os.environ["SPENDLY_SMTP_FROM"]
    message["To"] = recipient
    message["Subject"] = subject
    message.set_content(body)
    host = os.environ["SPENDLY_SMTP_HOST"]
    port = int(os.getenv("SPENDLY_SMTP_PORT", "587"))
    context = ssl.create_default_context()
    if port == 465:
        server = smtplib.SMTP_SSL(host, port, timeout=8, context=context)
    else:
        server = smtplib.SMTP(host, port, timeout=8)
    with server:
        if port != 465:
            server.starttls(context=context)
        username = os.getenv("SPENDLY_SMTP_USERNAME")
        if username:
            server.login(username, os.getenv("SPENDLY_SMTP_PASSWORD", ""))
        server.send_message(message)


def deliver_once(user_id, recipient, event, subject, body):
    # Claim the delivery while holding the write transaction so scheduled jobs
    # cannot send the same event concurrently. Failed sends roll back the claim.
    with closing(get_db()) as db, db:
        claim = db.execute(
            "INSERT OR IGNORE INTO account_mail_log (user_id, event) VALUES (?, ?)",
            (user_id, event),
        )
        if claim.rowcount:
            send_email(recipient, subject, body)
        return bool(claim.rowcount)


def login_alert(user_id, email, options):
    if options and options["login_alerts_enabled"] and mail_configured():
        try:
            send_email(email, "New Spendly sign-in", "A new device signed in. Review Active Sessions in Settings if this was unexpected.")
        except (OSError, ValueError, smtplib.SMTPException, RuntimeError):
            current_app.logger.warning("Spendly sign-in alert delivery failed for user %s", user_id)


@click.command("send-notifications")
@click.option("--announcement", help="Optional promotional message sent only to opted-in users.")
@click.option("--campaign", help="Unique identifier for this announcement.")
def send_notifications(announcement, campaign):
    if not mail_configured():
        raise click.ClickException("Configure the SMTP host and sender before sending notifications.")
    if bool(announcement) != bool(campaign):
        raise click.UsageError("Use --announcement and --campaign together.")
    today = date.today()
    with closing(get_db()) as db:
        users = db.execute("""
            SELECT u.email, s.* FROM users u JOIN user_settings s ON s.user_id = u.id
            JOIN account_security a ON a.user_id = u.id AND a.verified_email = u.email
        """).fetchall()
    failed = sent = 0
    for user in users:
        for event, subject, message in scheduled_messages(user, today, announcement, campaign):
            try:
                sent += deliver_once(user["user_id"], user["email"], event, subject, message)
            except (OSError, smtplib.SMTPException, ValueError, RuntimeError):
                failed += 1
    click.echo(f"Delivered {sent} messages. {failed} failed.")
    if failed:
        raise click.ClickException("Failed messages remain eligible for retry.")


def scheduled_messages(user, today, announcement, campaign):
    user_id = user["user_id"]
    if user["expense_reminders_enabled"]:
        with closing(get_db()) as db:
            posted = db.execute("SELECT 1 FROM expenses WHERE user_id = ? AND date = ?", (user_id, today.isoformat())).fetchone()
        if not posted:
            yield f"reminder:{today}", "Spendly expense reminder", "Have expenses to record today? Open Spendly to add them."
    if user["budget_alerts_enabled"]:
        for budget in get_budget_data(user_id)["budgets"]:
            if budget["pct"] >= user["budget_alert_threshold"]:
                yield f"budget:{today:%Y-%m}:{budget['name']}", "Spendly budget alert", f"{budget['name']} has reached {budget['pct']:.0f}% of its monthly budget."
    if user["goal_milestones_enabled"]:
        for goal in get_user_goals(user_id):
            for milestone in (25, 50, 75, 100):
                if goal["progress"] >= milestone:
                    yield f"goal:{goal['id']}:{milestone}", "Spendly savings milestone", f"{goal['name']} has reached {milestone}% of its savings target."
    week_day = {"monday": 0, "saturday": 5, "sunday": 6}.get(user["week_start"], 0)
    if user["weekly_summary_enabled"]:
        week_start = today - timedelta(days=(today.weekday() - week_day) % 7)
        with closing(get_db()) as db:
            count, total = db.execute(
                "SELECT count(*), coalesce(sum(amount), 0) FROM expenses WHERE user_id = ? AND date >= ? AND date < ?",
                (user_id, (week_start - timedelta(days=7)).isoformat(), week_start.isoformat()),
            ).fetchone()
        yield f"weekly:{week_start}", "Your Spendly weekly summary", f"You logged {count} expenses totaling {user['currency']} {total:,.2f} in the past week."
    if announcement and user["product_updates_enabled"]:
        yield f"campaign:{campaign}", "Spendly product news", announcement
