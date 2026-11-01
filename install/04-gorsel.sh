#!/usr/bin/env bash
# Aşama 0 için metinden görsel ortamı: SDXL + fp16-fix VAE, ROCm 6.4 + PyTorch 2.7.1.
# Kullanım: bash install/04-gorsel.sh
set -euo pipefail
REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
source "$REPO_DIR/config.env"
VENV="$T2I_VENV"

[[ -d "$VENV" ]] || python3 -m venv "$VENV"
"$VENV/bin/pip" install -q --upgrade pip wheel "setuptools<80"
"$VENV/bin/python" -c "import torch; assert torch.version.hip" 2>/dev/null || \
    "$VENV/bin/pip" install torch==2.7.1 torchvision==0.22.1 --index-url https://download.pytorch.org/whl/rocm6.3
"$VENV/bin/pip" install -q diffusers transformers accelerate safetensors "huggingface_hub<1"

HF_HUB_DISABLE_IMPLICIT_TOKEN=1 "$VENV/bin/python" - <<'PY'
from huggingface_hub import snapshot_download
# Sadece fp16 ağırlıklar (~7 GB); SDXL'in kendi VAE'si fp16'da taştığı için fp16-fix VAE ayrıca iner.
snapshot_download("stabilityai/stable-diffusion-xl-base-1.0", allow_patterns=[
    "*.json", "*.txt", "tokenizer*/*",
    "unet/diffusion_pytorch_model.fp16.safetensors",
    "text_encoder/model.fp16.safetensors", "text_encoder_2/model.fp16.safetensors"])
snapshot_download("madebyollin/sdxl-vae-fp16-fix", allow_patterns=["*.json", "*.safetensors"])
PY
mkdir -p "$(dirname "$MODEL_LISTESI")"
[[ -f "$MODEL_LISTESI" ]] || cp "$REPO_DIR/ornek/modeller.csv" "$MODEL_LISTESI"
echo "Bitti. Aday üretimi: bash pipeline/gorsel.sh  (ya da arayüzde Görsel seç sekmesi)"
