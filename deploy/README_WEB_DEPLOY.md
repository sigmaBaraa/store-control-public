# Deploy AI ZONE Web Admin Panel

## Goal
Run the web admin panel as a separate service beside the bot, with one controlled database source per environment.

## Environment
Use a dedicated `.env` file on the server, for example:

```bash
/opt/ai-zone-bot/.env
```

Recommended values:

```bash
BOT_TOKEN=replace_with_bot_token
DB_PATH=/opt/ai-zone-bot/aizoneTest.db
SMTP_HOST=smtp.gmail.com
SMTP_PORT=587
SMTP_USERNAME=your_email@example.com
SMTP_PASSWORD=replace_with_app_password
SMTP_FROM_EMAIL=your_email@example.com
SMTP_FROM_NAME=AI ZONE
SMTP_USE_TLS=1
WEB_BOOTSTRAP_USERNAME=admin
WEB_BOOTSTRAP_PASSWORD=change-me-now
WEB_BOOTSTRAP_USER_ID=123456789
WEB_SECRET_KEY=replace_with_long_random_secret
WEB_SESSION_SECURE=1
WEB_HOST=127.0.0.1
WEB_PORT=8000
```

## Important note
- `DB_PATH` is the active database source for both the bot and the web panel in this patched version.
- If you want strict isolation later, run each service with a different `.env` file and a different `DB_PATH`.
- Never point production and testing services to the same database unless that is intentional.

## Install dependencies

```bash
cd /opt/ai-zone-bot
python3 -m venv .venv
. .venv/bin/activate
pip install --upgrade pip
pip install -r requirements.txt
```

## Systemd service
Copy:

```bash
deploy/ai-zone-web.service
```

to:

```bash
/etc/systemd/system/ai-zone-web.service
```

Then run:

```bash
systemctl daemon-reload
systemctl enable ai-zone-web
systemctl start ai-zone-web
systemctl status ai-zone-web
```

## Nginx
Copy:

```bash
deploy/ai-zone-web.nginx.conf
```

to:

```bash
/etc/nginx/sites-available/ai-zone-web.conf
```

Enable and reload:

```bash
ln -s /etc/nginx/sites-available/ai-zone-web.conf /etc/nginx/sites-enabled/ai-zone-web.conf
nginx -t
systemctl reload nginx
```

## Logs

```bash
journalctl -u ai-zone-web -f
```

## Access
With Nginx:

```text
http://SERVER_IP/
```

Directly without Nginx:

```text
http://SERVER_IP:8000/
```
