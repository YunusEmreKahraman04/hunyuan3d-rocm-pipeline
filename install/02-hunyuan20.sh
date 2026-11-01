#!/usr/bin/env bash
# Hunyuan3D-2.0 (şekil üretimi): Hunyuan3D-2-ROCm scriptleriyle, ROCm 6.4 + PyTorch 2.7.1.
# Kullanım: bash install/02-hunyuan20.sh
set -euo pipefail
REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
source "$REPO_DIR/config.env"
export PATH=/opt/rocm/bin:$PATH

id -nG | grep -qw render || { echo "Kullanıcı render grubunda değil: 01-sistem.sh sonrası yeniden başlattın mı?"; exit 1; }
mkdir -p "$AI_DIR"
[[ -d "$HY20_DIR" ]] || git clone "$HY20_REPO" "$HY20_DIR"
cd "$HY20_DIR"

# Scriptin varsayılan Hunyuan3D-2 fork'u erişilemez hale geldi; Tencent'in resmi reposunu kullan.
sed -i 's|^HUNYUAN3D_REPO=.*|HUNYUAN3D_REPO=https://github.com/Tencent-Hunyuan/Hunyuan3D-2.git|' config/defaults.env

GPU_ARCHS="$GPU_ARCH" HIP_VISIBLE_DEVICES="$HIP_DEVICE" ./scripts/install.sh --skip-flash-attention --no-multiview

echo "Bitti. Arayüz (isteğe bağlı): cd $HY20_DIR && ./scripts/run.sh --no-flashvdm --host 127.0.0.1"
echo "Sonraki adım: bash install/03-hunyuan21.sh"
