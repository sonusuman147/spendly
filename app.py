import os
import secrets
from datetime import timedelta

from dotenv import load_dotenv
from flask import Flask, current_app, jsonify, request
from werkzeug.middleware.proxy_fix import ProxyFix

from database.db import backfill_categories, init_db, seed_db, seed_help_content
from spendly_web import account_security, accounts, budgets, categories, goals, finance, ledger, overview, public, receipts, settings
from spendly_web.bootstrap import display_date, guard_revoked_session, inject_user_preferences, track_opted_in_usage
from spendly_web.extensions import oauth
from spendly_web.notifications import send_notifications
from spendly_web.security import csrf_token, protect_csrf, rate_limit_requests


def create_app(config=None):
    application = Flask(__name__)
    production = os.getenv("SPENDLY_ENV") == "production"
    application.config.from_mapping(
        SECRET_KEY=os.getenv("SECRET_KEY"),
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SECURE=production,
        SESSION_COOKIE_SAMESITE="Lax",
        PERMANENT_SESSION_LIFETIME=timedelta(hours=12),
        MAX_CONTENT_LENGTH=8 * 1024 * 1024,
        CSRF_ENABLED=True,
        RATE_LIMIT_ENABLED=True,
        ALLOW_LEGACY_SESSIONS=not production,
        SEED_DEMO=not production,
        GOOGLE_CLIENT_ID=os.getenv("GOOGLE_CLIENT_ID", ""),
        GOOGLE_CLIENT_SECRET=os.getenv("GOOGLE_CLIENT_SECRET", ""),
        TRUST_PROXY_HOPS=int(os.getenv("SPENDLY_PROXY_HOPS", "0")),
    )
    application.config.update(config or {})
    if production and len(application.config["SECRET_KEY"] or "") < 32:
        raise RuntimeError("Set a shared SECRET_KEY of at least 32 characters before starting production workers.")
    if not application.config["SECRET_KEY"]:
        application.config["SECRET_KEY"] = secrets.token_hex(32)

    hops = application.config["TRUST_PROXY_HOPS"]
    if hops > 0:
        application.wsgi_app = ProxyFix(application.wsgi_app, x_for=hops, x_proto=hops)

    oauth.init_app(application)
    oauth.register(
        name="google",
        server_metadata_url="https://accounts.google.com/.well-known/openid-configuration",
        client_kwargs={"scope": "openid email profile"},
    )
    for module in (accounts, public, overview, ledger, categories, budgets, goals, settings, finance, receipts, account_security):
        application.register_blueprint(module.bp)
    application.before_request(guard_revoked_session)
    application.before_request(protect_csrf)
    application.before_request(rate_limit_requests)
    application.context_processor(inject_user_preferences)
    application.after_request(track_opted_in_usage)
    application.jinja_env.filters["display_date"] = display_date
    application.jinja_env.globals["csrf_token"] = csrf_token

    application.cli.add_command(send_notifications)

    @application.cli.command("init-db")
    def init_db_command():
        initialize_database(application)

    for status in (400, 404, 413, 429, 500):
        application.register_error_handler(status, render_error)

    @application.after_request
    def add_response_headers(response):
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        if request.endpoint != "static":
            response.headers["Cache-Control"] = "no-store"
        return response

    return application


def render_error(error):
    title = error.name
    message = error.description
    if request.is_json or request.accept_mimetypes.best == "application/json":
        response = jsonify(ok=False, error=message)
    else:
        # Bypass context processors that may depend on the failing database.
        template = current_app.jinja_env.get_template("error.html")
        response = current_app.make_response(template.render(title=title, message=message))
    response.status_code = error.code
    retry_after = getattr(error, "retry_after", None)
    if retry_after is not None:
        response.headers["Retry-After"] = str(retry_after)
    return response


def initialize_database(application):
    with application.app_context():
        init_db()
        if application.config["SEED_DEMO"]:
            seed_db()
        backfill_categories()
        seed_help_content()


load_dotenv()
app = create_app()
if os.getenv("SPENDLY_ENV") != "production":
    initialize_database(app)


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.getenv("PORT", 5001)))
