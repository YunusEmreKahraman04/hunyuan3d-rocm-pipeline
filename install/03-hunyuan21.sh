#!/usr/bin/env bash
# Hunyuan3D-2.1 Paint (doku üretimi): Docker'sız, sistemdeki ROCm 6.4 + PyTorch 2.7.1 ile.
# (ROCm 7.1 Docker imajı bu sistemde doku aşamasında GPU hang veriyor; bkz. docs/NOTLAR.md)
# Kullanım: bash install/03-hunyuan21.sh
set -euo pipefail
REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
source "$REPO_DIR/config.env"
export PATH=/opt/rocm/bin:$PATH
export PYTORCH_ROCM_ARCH="$GPU_ARCH" GPU_ARCHS="$GPU_ARCH" HIP_VISIBLE_DEVICES="$HIP_DEVICE"

SRC="$HY21_DIR/native"
VENV="$HY21_DIR/venv"
log() { echo "[hy21] $*"; }
mkdir -p "$HY21_DIR"

log "Kaynak kodlar"
[[ -d "$HY21_DIR/Hunyuan3D-2.1" ]] || git clone https://github.com/Tencent-Hunyuan/Hunyuan3D-2.1 "$HY21_DIR/Hunyuan3D-2.1"
[[ -d "$HY21_DIR/HY3D-2.1-ROCm" ]] || git clone https://github.com/manjunaths/HY3D-2.1-ROCm "$HY21_DIR/HY3D-2.1-ROCm"
[[ -d "$SRC" ]] || cp -r "$HY21_DIR/Hunyuan3D-2.1" "$SRC"

log "Sanal ortam ve PyTorch 2.7.1 (ROCm 6.3 tekerleği)"
[[ -d "$VENV" ]] || python3 -m venv "$VENV"
source "$VENV/bin/activate"
pip install -q --upgrade pip wheel "setuptools<80"   # lightning_fabric hâlâ pkg_resources istiyor
python -c "import torch; assert torch.version.hip" 2>/dev/null || \
    pip install torch==2.7.1 torchvision==0.22.1 --index-url https://download.pytorch.org/whl/rocm6.3

log "Python bağımlılıkları (bpy, gradio ve torch hariç)"
grep -vE '^\s*(#|--|$)|^(bpy|gradio|fastapi|uvicorn|torch|torchvision|torchaudio)\b' \
    "$HY21_DIR/HY3D-2.1-ROCm/requirements.txt" > "$HY21_DIR/req-native.txt"
pip install -r "$HY21_DIR/req-native.txt" pymeshlab

log "basicsr düzeltmesi (yeni torchvision uyumu)"
BASICSR_DATA="$(python -c 'import os,importlib.util as u; print(os.path.join(os.path.dirname(u.find_spec("basicsr").origin),"data"))')"
cp "$HY21_DIR/HY3D-2.1-ROCm/degradations.py" "$BASICSR_DATA/"

log "bpy'yi isteğe bağlı yap (bpy sadece Python 3.11'de var; GLB'yi sistem Blender'ı üretir)"
grep -q "^try:$" "$SRC/hy3dpaint/DifferentiableRenderer/mesh_utils.py" || \
    sed -i 's/^import bpy$/try:\n    import bpy\nexcept ImportError:\n    bpy = None/' "$SRC/hy3dpaint/DifferentiableRenderer/mesh_utils.py"

log "custom_rasterizer: hipify + derleme"
cd "$SRC/hy3dpaint/custom_rasterizer"
K=lib/custom_rasterizer_kernel
if [[ ! -f $K/rasterizer_gpu.hip ]]; then
python - <<'PY'
import os
from torch.utils.hipify import hipify_python
root = os.path.abspath(".")
k = "lib/custom_rasterizer_kernel"
hipify_python.hipify(project_directory=root, output_directory=root,
    extra_files=[os.path.join(root, k, f) for f in ("rasterizer.cpp", "grid_neighbor.cpp", "rasterizer_gpu.cu")],
    hipify_extra_files_only=True, is_pytorch_extension=True)
PY
sed -i "s|$K/rasterizer.cpp|$K/rasterizer_hip.cpp|; s|$K/grid_neighbor.cpp|$K/grid_neighbor_hip.cpp|; s|$K/rasterizer_gpu.cu|$K/rasterizer_gpu.hip|" setup.py
fi
grep -q rasterizer_hip.cpp setup.py || { echo "setup.py yamalanamadı"; exit 1; }
pip install . --no-build-isolation
python -c "
import torch, custom_rasterizer_kernel as k
pos=torch.tensor([[[0.,0.,0.,1.],[1.,0.,0.,1.],[0.,1.,0.,1.]]],device='cuda')
tri=torch.tensor([[0,1,2]],dtype=torch.int32,device='cuda')
k.rasterize_image(pos[0],tri,torch.zeros(0,device='cuda'),8,8,1e-6,0); print('custom_rasterizer OK')"

log "mesh_inpaint_processor"
cd "$SRC/hy3dpaint/DifferentiableRenderer"
bash compile_mesh_painter.sh

log "RealESRGAN ağırlığı"
mkdir -p "$SRC/hy3dpaint/ckpt"
[[ -f "$SRC/hy3dpaint/ckpt/RealESRGAN_x4plus.pth" ]] || \
    wget -q https://github.com/xinntao/Real-ESRGAN/releases/download/v0.1.0/RealESRGAN_x4plus.pth -P "$SRC/hy3dpaint/ckpt"

log "Doku modeli (tencent/Hunyuan3D-2.1, paintpbr) ve bellek yaması"
SNAP="$(python -c "
from huggingface_hub import snapshot_download
print(snapshot_download('tencent/Hunyuan3D-2.1', allow_patterns=['hunyuan3d-paintpbr-v2-1/*']))")"
# Yamalı kopya: HF önbelleğine sembolik bağ, sadece attn_processor.py gerçek dosya + attention parçalama yaması
rm -rf "$HY21_DIR/model-local" && mkdir -p "$HY21_DIR/model-local"
cp -rs "$SNAP/hunyuan3d-paintpbr-v2-1" "$HY21_DIR/model-local/"
UNET="$HY21_DIR/model-local/hunyuan3d-paintpbr-v2-1/unet"
cp --remove-destination "$(readlink -f "$UNET/attn_processor.py")" "$UNET/attn_processor.py"
patch -d "$HY21_DIR/model-local/hunyuan3d-paintpbr-v2-1" -p1 < "$REPO_DIR/patches/attn-chunked.patch"

log "Bitti. Üretim: bash pipeline/uret.sh"
