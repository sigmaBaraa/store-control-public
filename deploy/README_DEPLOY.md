# Deploy AI ZONE Bot

## Server assumptions
- Ubuntu or Debian based server
- Python 3.11+ available
- Bot code copied to `/opt/ai-zone-bot`
- Runtime user is `root` by default in the included systemd unit

## One-time setup
```bash
apt update
apt install -y python3 python3-venv python3-pip
mkdir -p /opt/ai-zone-bot
```

## Copy project
Copy the whole project directory contents into:
```bash
/opt/ai-zone-bot
```

## Create virtualenv
```bash
cd /opt/ai-zone-bot
python3 -m venv .venv
. .venv/bin/activate
pip install --upgrade pip
pip install -r requirements.txt
```

## Environment
Create:
```bash
/opt/ai-zone-bot/.env
```

Use `.env.example` as the template and set the real values.

## Systemd service
Copy:
```bash
deploy/ai-zone-bot.service
```
to:
```bash
/etc/systemd/system/ai-zone-bot.service
```

Then run:
```bash
systemctl daemon-reload
systemctl enable ai-zone-bot
systemctl start ai-zone-bot
systemctl status ai-zone-bot
```

## Logs
```bash
journalctl -u ai-zone-bot -f
```
