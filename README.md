# Store Control — Subscription & Operations Management System

A Python-based operations platform combining a **Telegram Bot** (`python-telegram-bot`) and a **FastAPI Web Admin Panel** (`Jinja2`, `Starlette Sessions`) backed by **PostgreSQL** or **SQLite** for managing store subscriptions, team accounts, renewals, activity audit logs, financial withdrawals, and automated notifications/exports.

> **Sanitized Public Release Candidate:** Prepared without runtime logs, local databases, browser profiles, or deployment secrets. All credentials and database DSNs must be supplied via environment variables.

## Key Features & Architecture

- **Dual Interface:** Concurrent Telegram bot workflows (`bot/`) and server-rendered web administration dashboard (`web_panel.py`, `web_runtime.py`, `webpanel/`).
- **Database Abstraction:** Supports both SQLite and PostgreSQL (`bot/db_backend.py`, `provisioning/store_schema.sql`).
- **Security Controls (`bot/security.py`, `web_panel.py`):**
  - Password hashing using `PBKDF2-HMAC-SHA256` (`390,000` iterations, `16`-byte random salt) and constant-time verification (`hmac.compare_digest`).
  - Signed cookie sessions (`SessionMiddleware`, `SameSite=Lax`, configurable `WEB_SESSION_SECURE`) and login lockout controls (`WEB_LOGIN_MAX_ATTEMPTS`, `WEB_LOGIN_LOCK_MINUTES`).
  - Strict store-logo path traversal normalization (`bot/branding.py`) and SMTP header sanitization (`clean_mail_header_value`).
- **Exports & Notifications:** Automated Excel/CSV reporting (`pandas`, `openpyxl`) and TLS SMTP email notifications.

## Setup

1. **Create and activate a virtual environment:**

   ```bash
   python -m venv .venv
   source .venv/bin/activate   # Windows: .venv\Scripts\activate
   pip install -r requirements.txt
   ```

2. **Configure environment variables:**

   ```bash
   cp .env.example .env
   ```

   Set `BOT_TOKEN`, `WEB_SECRET_KEY`, `WEB_BOOTSTRAP_USERNAME`, `WEB_BOOTSTRAP_PASSWORD`, and database settings (`DB_PATH` or `STORE_POSTGRES_DSN`).

3. **Run the Web Admin Panel or Telegram Bot:**

   ```bash
   python web_panel.py
   # or
   python -c "from bot.app import main; main()"
   ```

See [deploy/README_DEPLOY.md](deploy/README_DEPLOY.md), [deploy/README_WEB_DEPLOY.md](deploy/README_WEB_DEPLOY.md), and [LOCAL_POSTGRES_SETUP.md](LOCAL_POSTGRES_SETUP.md) for service deployment details.
