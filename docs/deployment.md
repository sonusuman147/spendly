# Deploying Spendly

Spendly supports a single application host with SQLite on a persistent local disk. Use Python 3.12 and install the Python packages from `requirements.txt`. Install Tesseract 5 and its English language data for receipt scanning. On Debian or Ubuntu, the package is `tesseract-ocr-eng`.

## Prepare production

Configure the following in the service environment.

| Setting | Purpose |
| --- | --- |
| `SPENDLY_ENV=production` | Enables secure session cookies, requires a signing key, and disables demo seeding. |
| `SECRET_KEY` | Shared random signing key of at least 32 characters, provided through your secret manager. Keep it stable across workers and restarts. |
| `SPENDLY_DATABASE` | Absolute path on the persistent local disk. Point this at the existing SQLite file when upgrading. Restrict access to the application and backup operators. |
| `SPENDLY_PROXY_HOPS` | Number of trusted forwarding hops, defaulting to zero. Set this only when the proxy controls `X-Forwarded-For` and `X-Forwarded-Proto` and clients cannot reach Gunicorn directly. |
| `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` | Optional. Register the deployment's HTTPS `/login/google/callback` URL with Google. |

Back up the existing database with SQLite's backup API or `.backup` command. Restore the backup to a rehearsal path, run the schema upgrade twice, and check `PRAGMA integrity_check` and `PRAGMA foreign_key_check`. Verify representative existing accounts, expenses, budgets, goals, categories, settings, and support tickets. Keep the previous application release and the backup together for rollback. Restoring an older backup discards subsequent writes, so pause traffic during the migration and coordinate rollback before reopening writes.

Start from the repository root with the production variables set.

```bash
venv/bin/python -m pip check
venv/bin/python -m flask --app app init-db
venv/bin/gunicorn --bind 127.0.0.1:5001 --workers 2 --threads 2 --timeout 30 \
  --access-logfile - app:app
```

Terminate TLS at the reverse proxy. Serve `/static/` from the proxy and use short cache lifetimes for unversioned assets. Give the application worker access to the database file and its parent directory. Set the proxy upload limit to 8 MiB to match the application. Start with the worker count above and adjust using measured latency, memory, OCR CPU usage, and SQLite lock wait rates. Test the HTTPS landing page, sign-in, a persisted expense, and a CSV export after deployment. Production mode preserves existing demo rows while closing the documented default demo login and its security-question recovery path.

Schedule the following daily in the same environment and working directory. It posts due items to the expense or income ledger. The SQLite transaction commits posted entries, applicable activity records, and updated schedules together. A retry continues from the latest committed schedule.

```bash
venv/bin/python -m flask --app app finance post-due
```

A CSRF failure prompts the user to reload the form. Auth-related request limits are shared by workers on the same database and return a `Retry-After` header. Receipt scanning processes supported images in the request and returns editable suggestions. The application does not retain receipt images. Forecasts use up to 12 completed months of the user's ledger and compare linear regression to a rolling average by historical prediction error. They need at least six completed months of history.

## PostgreSQL assessment

Keep SQLite for the current single-host deployment. The expense and activity indexes improve the common user-scoped date and category queries. SQLite serializes writes, so sustained contention, independently scaled workers on multiple hosts, or a database high-availability requirement would justify a move to PostgreSQL.

The migration requires adapting the storage layer. It uses SQLite placeholders and row factories, text dates and SQLite date functions, SQLite schema introspection, `lastrowid`, and the recurring job's `BEGIN IMMEDIATE`. In PostgreSQL, use typed dates, identity columns with `RETURNING`, and transactional row locking for recurring jobs. Preserve IDs, password and recovery hashes, foreign keys, and timestamps. Decide how to convert existing floating-point expenses before introducing fixed-precision storage across the original ledger.

Rehearse a copy with the full route and database suite and validate row counts, sums per user, foreign keys, sequence values, time-zone behavior, and concurrent recurring jobs. Measure read and write latency against the indexed SQLite baseline. Plan a write freeze for the final export and import and retain the old database until the new deployment passes reconciliation and sign-in checks. This release does not change the database engine.

## Account email and notifications

Configure these values in the service environment and in the scheduled job environment. Store the SMTP password in your secret manager.

| Setting | Purpose |
| --- | --- |
| `SPENDLY_PUBLIC_URL` | Public HTTPS origin used in verification links, such as `https://spendly.example`. |
| `SPENDLY_SMTP_HOST` | SMTP service hostname. |
| `SPENDLY_SMTP_PORT` | Defaults to 587 for STARTTLS. Port 465 uses implicit TLS. |
| `SPENDLY_SMTP_FROM` | Sender address authorized by the SMTP provider. |
| `SPENDLY_SMTP_USERNAME`, `SPENDLY_SMTP_PASSWORD` | Credentials for providers that require SMTP authentication. |

Sign-in alerts are sent after full authentication. Users verify their address before receiving email. The scheduled command sends enabled reminders, budget threshold alerts, achieved goal milestones, and weekly summaries. Run it daily using the same database and service configuration.

```bash
venv/bin/python -m flask --app app send-notifications
```

Send an optional announcement only to users who opted into product updates. Reuse the campaign identifier when retrying delivery.

```bash
venv/bin/python -m flask --app app send-notifications --campaign release-2026-11 --announcement "Spendly now supports scheduled reminders."
```

Authenticator enrollment uses the app's signing key to encrypt stored setup keys. Keep the production key stable across workers and restarts. Before rotating it, plan for users to sign in with a recovery code and re-enroll. Existing accounts with the former two-factor preference need to complete authenticator enrollment. Settings records anonymous usage as daily route counts with no account, IP address, or device identifier in the usage table. Currency preferences change display labels and do not convert historical amounts.
