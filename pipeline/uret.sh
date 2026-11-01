#!/usr/bin/env bash
# Toplu 3D model üretimi: görsel -> şekil (2.0) -> doku (2.1 Paint) -> Blender temizlik -> Unity (FBX/GLB)
#
# Kullanım:
#   bash pipeline/uret.sh [--ucgen 3000] [--yukseklik 0] [--girdi KLASOR] [--cikti KLASOR]
#
#   --ucgen N        hedef üçgen sayısı (varsayılan config.env: UCGEN)
#   --yukseklik M    modeli M metre yüksekliğe ölçekle (0 = ölçeğe dokunma)
#
# Görselleri girdi klasörüne koy (png/jpg/webp; düz arka plan, obje tek başına).
# Yarıda kalırsa tekrar çalıştır: biten adımlar atlanır. Bir modeli baştan üretmek için
# is/<ad> ve cikti/<ad> klasörlerini sil (--ucgen değişirse de gerekli: üçgen şekil aşamasında ayarlanır).
set -euo pipefail

PIPE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "$PIPE/../config.env"
GIRDI="$GIRDI_DIR"
CIKTI="$CIKTI_DIR"
IS="$IS_DIR"
YUKSEKLIK=0
while [[ $# -gt 0 ]]; do
    case "$1" in
        --ucgen) UCGEN="$2"; shift 2 ;;
        --yukseklik) YUKSEKLIK="$2"; shift 2 ;;
        --girdi) GIRDI="$(realpath "$2")"; shift 2 ;;
        --cikti) CIKTI="$(realpath -m "$2")"; shift 2 ;;
        -h|--help) sed -n 2,12p "$0"; exit 0 ;;
        *) echo "Bilinmeyen seçenek: $1"; exit 1 ;;
    esac
done

mkdir -p "$GIRDI" "$CIKTI" "$IS"
LOG="$CIKTI/uretim.log"
exec > >(tee -a "$LOG") 2>&1

log() { echo "[$(date +%H:%M:%S)] $*"; }

if curl -s -o /dev/null http://127.0.0.1:8080/; then
    echo "Hunyuan3D-2.0 arayüzü açık (8080). VRAM'e ikisi birden sığmıyor; önce arayüzü kapat."
    exit 1
fi
[[ -n "$(ls -A "$GIRDI" 2>/dev/null)" ]] || { echo "Girdi klasörü boş: $GIRDI"; exit 1; }
[[ -f "$HY21_DIR/model-local/hunyuan3d-paintpbr-v2-1/unet/attn_processor.py" ]] \
    || { echo "2.1 kurulumu eksik: bash install/03-hunyuan21.sh"; exit 1; }

export PATH=/opt/rocm/bin:$PATH HIP_VISIBLE_DEVICES="$HIP_DEVICE"
export PYTORCH_ALLOC_CONF=expandable_segments:True HF_HUB_DISABLE_IMPLICIT_TOKEN=1
export HY21_MODEL_LOCAL="$HY21_DIR/model-local"
export MODEL_LISTESI  # sekil.py ve temizle.py model başına "ucgen" sütununu buradan okur
INHIBIT=(systemd-inhibit --what=idle:sleep --who=hunyuan3d --why="toplu model uretimi")

log "=== Üretim başladı: hedef $UCGEN üçgen, yükseklik ${YUKSEKLIK} m ==="

log "Aşama 1/3: şekil (Hunyuan3D-2.0)"
"${INHIBIT[@]}" "$HY20_DIR/.venv/bin/python" "$PIPE/sekil.py" "$GIRDI" "$IS" "$UCGEN"

log "Aşama 2/3: doku (Hunyuan3D-2.1 Paint)"
(cd "$HY21_DIR/native" && HF_MODULES_CACHE="$HY21_DIR/hf-modules" \
    "${INHIBIT[@]}" "$HY21_DIR/venv/bin/python" "$PIPE/doku.py" "$IS")

log "Aşama 3/3: Blender temizlik ve dışa aktarma"
blender -b --python "$PIPE/temizle.py" -- "$IS" "$CIKTI" "$UCGEN" "$YUKSEKLIK" "${DOKU_PX:-0}" 2>&1 \
    | grep -E "^\[temizle\]|Error|Traceback" || true

log "=== Bitti ==="
TAMAM=$(find "$CIKTI" -mindepth 2 -name '*.fbx' | wc -l)
log "Hazır model: $TAMAM  ->  $CIKTI"
HATALAR=$(find "$IS" -name HATA.txt)
if [[ -n "$HATALAR" ]]; then
    log "Hatalı görseller:"
    for h in $HATALAR; do log "  $(basename "$(dirname "$h")"): $(cat "$h")"; done
fi
