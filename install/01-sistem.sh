#!/usr/bin/env bash
# sudo ile çalıştır: sudo bash install/01-sistem.sh
# Sistem güncellemesi, temel araçlar, 32 GB swap, ROCm 6.4.4 (no-dkms), Blender.
# Bittikten sonra bilgisayarı yeniden başlat (render/video grupları için).
set -euo pipefail
[[ $EUID -eq 0 ]] || { echo "sudo ile çalıştır: sudo bash $0"; exit 1; }
USER_NAME="${SUDO_USER:?sudo ile çalıştır}"
export DEBIAN_FRONTEND=noninteractive
log() { echo "== $* =="; }

log "Güncelleme ve temel araçlar"
apt-get update
apt-get full-upgrade -y
apt-get install -y git wget curl build-essential ninja-build cmake patch \
    python3-venv python3-pip python3-setuptools python3-wheel python3-dev

log "32 GB swap (yoksa)"
if [[ "$(swapon --show=SIZE --bytes --noheadings | awk '{s+=$1} END {print s+0}')" -lt 30000000000 ]]; then
    swapoff -a
    rm -f /swap.img /swapfile
    sed -i '/swap/d' /etc/fstab
    fallocate -l 32G /swapfile
    chmod 600 /swapfile
    mkswap /swapfile
    swapon /swapfile
    echo '/swapfile none swap sw 0 0' >> /etc/fstab
fi

log "ROCm 6.4.4"
apt-get install -y "linux-headers-$(uname -r)" "linux-modules-extra-$(uname -r)" || true
DEB=/var/cache/amdgpu-install_6.4.60404-1_all.deb
wget -q -O "$DEB" https://repo.radeon.com/amdgpu-install/6.4.4/ubuntu/noble/amdgpu-install_6.4.60404-1_all.deb
apt-get install -y "$DEB"
apt-get update
# --no-dkms: Ubuntu 24.04 HWE çekirdeği (7.x) için amdgpu-dkms 6.4 derlenmiyor;
# çekirdeğin kendi amdgpu sürücüsü kullanılır (Secure Boot açık kalabilir).
amdgpu-install -y --usecase=rocm --no-dkms
usermod -a -G render,video "$USER_NAME"

log "Blender"
snap install blender --classic

log "Bitti. Şimdi yeniden başlat, sonra: bash install/02-hunyuan20.sh"
