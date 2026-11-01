#!/usr/bin/env bash
# Aşama 0: model listesindeki (config.env: MODEL_LISTESI) her satır için SDXL ile aday görsel üretir.
# Kullanım: bash pipeline/gorsel.sh [--adet 4] [--sadece P1-01,K-01] [--tohum N]
# Adaylar ADAY_DIR/<kod>/ altına düşer; seçim web arayüzünün "Görsel seç" sekmesinden yapılır.
set -euo pipefail
PIPE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "$PIPE/../config.env"
[[ -f "$MODEL_LISTESI" ]] || { echo "Model listesi yok: $MODEL_LISTESI"; exit 1; }
if curl -s -o /dev/null http://127.0.0.1:8080/; then
    echo "Hunyuan3D-2.0 arayüzü açık (8080); VRAM'e sığmaz, önce kapat."
    exit 1
fi
mkdir -p "$ADAY_DIR"
export HIP_VISIBLE_DEVICES="$HIP_DEVICE" PYTORCH_ALLOC_CONF=expandable_segments:True HF_HUB_DISABLE_IMPLICIT_TOKEN=1
exec systemd-inhibit --what=idle:sleep --who=hunyuan3d --why="gorsel uretimi" \
    "$T2I_VENV/bin/python" "$PIPE/gorsel.py" "$MODEL_LISTESI" "$ADAY_DIR" --stil "${STIL:-psx}" "$@"
