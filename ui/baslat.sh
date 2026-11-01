#!/usr/bin/env bash
# Web arayüzünü başlatır: http://127.0.0.1:7870
# Zaten çalışıyorsa sadece tarayıcıda açar.
set -euo pipefail
REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
source "$REPO_DIR/config.env"
PORT="${UI_PORT:-7870}"
URL="http://127.0.0.1:$PORT"

if curl -s -o /dev/null "$URL"; then
    xdg-open "$URL" >/dev/null 2>&1 || echo "Arayüz zaten açık: $URL"
    exit 0
fi

echo "Arayüz başlıyor: $URL  (kapatmak için bu pencerede Ctrl+C)"
UI_TARAYICI=1 UI_PORT="$PORT" exec "$HY20_DIR/.venv/bin/python" "$REPO_DIR/ui/app.py"
