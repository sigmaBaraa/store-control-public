#!/usr/bin/env bash
set -euo pipefail

REPO_DIR="${REPO_DIR:-/opt/ai-zone-bot-git}"
LIVE_DIR="${LIVE_DIR:-/opt/ai-zone-bot}"
BRANCH="${BRANCH:-master}"
VENV_PYTHON="${VENV_PYTHON:-$LIVE_DIR/.venv/bin/python}"
VENV_PIP="${VENV_PIP:-$LIVE_DIR/.venv/bin/pip}"
LOCK_DIR="${LOCK_DIR:-/tmp/ai-zone-auto-deploy.lock}"
HEALTH_HOST="${HEALTH_HOST:-127.0.0.1}"
WEB_PORT_FROM_ENV="$(awk -F= '/^WEB_PORT=/{print $2; exit}' "$LIVE_DIR/.env" 2>/dev/null || true)"
HEALTH_PORT="${HEALTH_PORT:-${WEB_PORT_FROM_ENV:-8000}}"
HEALTH_URL="${HEALTH_URL:-http://$HEALTH_HOST:$HEALTH_PORT/health}"

if ! mkdir "$LOCK_DIR" 2>/dev/null; then
  echo "[auto-deploy] Another run is already in progress. Skipping."
  exit 0
fi

cleanup() {
  rmdir "$LOCK_DIR" 2>/dev/null || true
}

trap cleanup EXIT

if ! git -C "$REPO_DIR" rev-parse --is-inside-work-tree >/dev/null 2>&1; then
  echo "Repository mirror is not a git repository: $REPO_DIR" >&2
  exit 1
fi

CURRENT_HEAD="$(git -C "$REPO_DIR" rev-parse HEAD)"
echo "[auto-deploy] current head: $CURRENT_HEAD"
git -C "$REPO_DIR" fetch origin "$BRANCH"
REMOTE_HEAD="$(git -C "$REPO_DIR" rev-parse "origin/$BRANCH")"
echo "[auto-deploy] remote head: $REMOTE_HEAD"

if [[ "$CURRENT_HEAD" == "$REMOTE_HEAD" ]]; then
  echo "[auto-deploy] deploy happened: no"
  echo "[auto-deploy] No new commits."
  exit 0
fi

git -C "$REPO_DIR" pull --ff-only origin "$BRANCH"

rsync -a \
  --exclude '.git' \
  --exclude '.env' \
  --exclude '.venv' \
  --exclude '.jinja-cache' \
  --exclude 'aizoneTest.db' \
  --exclude 'backups' \
  --exclude 'exports' \
  "$REPO_DIR"/ "$LIVE_DIR"/

chown ai-zone:ai-zone "$LIVE_DIR"
mkdir -p "$LIVE_DIR/webpanel/static/uploads/store-logos"
chown -R ai-zone:ai-zone "$LIVE_DIR/webpanel/static/uploads"

if [[ -x "$VENV_PYTHON" ]]; then
  "$VENV_PYTHON" -m py_compile "$LIVE_DIR/web_panel.py" "$LIVE_DIR/web_runtime.py"
  (
    cd "$LIVE_DIR"
    "$VENV_PYTHON" -c "import web_panel"
  )
fi

if [[ -x "$VENV_PIP" ]] && git -C "$REPO_DIR" diff --name-only "$CURRENT_HEAD" "$REMOTE_HEAD" -- | grep -qx 'requirements.txt'; then
  echo "[auto-deploy] requirements.txt changed: yes"
  "$VENV_PIP" install -r "$LIVE_DIR/requirements.txt" >/dev/null
else
  echo "[auto-deploy] requirements.txt changed: no"
fi

systemctl restart ai-zone-web.service
systemctl restart ai-zone-bot.service || true

if [[ -x "$VENV_PYTHON" ]]; then
  "$VENV_PYTHON" - <<PY
import sys, time, urllib.request
url = ${HEALTH_URL@Q}
last_error = None
for _ in range(15):
    try:
        with urllib.request.urlopen(url, timeout=3) as response:
            body = response.read().decode("utf-8", "replace")
        if response.status == 200 and '"status":"ok"' in body.replace(" ", ""):
            print("[auto-deploy] health check passed:", url)
            raise SystemExit(0)
        last_error = f"unexpected response: {body}"
    except Exception as exc:
        last_error = str(exc)
        time.sleep(1)
print("[auto-deploy] health check failed:", last_error, file=sys.stderr)
raise SystemExit(1)
PY
fi

echo "[auto-deploy] deploy happened: yes"
echo "[auto-deploy] Updated from $CURRENT_HEAD to $REMOTE_HEAD"
