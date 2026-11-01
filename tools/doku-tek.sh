#!/usr/bin/env bash
# Tek bir mevcut modele Hunyuan3D-2.1 Paint ile doku giydirir.
# Kullanım: bash tools/doku-tek.sh <model.glb|obj> <referans-gorsel.png> [cikti.glb]
set -euo pipefail
REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
source "$REPO_DIR/config.env"

[[ $# -ge 2 ]] || { echo "Kullanım: $0 <model> <gorsel> [cikti.glb]"; exit 1; }
MESH="$(realpath "$1")"
IMAGE="$(realpath "$2")"
OUT_GLB="$(realpath -m "${3:-$CIKTI_DIR/$(basename "${MESH%.*}")_doku21.glb}")"
OUT_DIR="$(dirname "$OUT_GLB")/$(basename "${OUT_GLB%.*}")_obj"
mkdir -p "$OUT_DIR"
# 2.1 ara dosyaları girdinin yanına yazar; girdiyi ve görseli çıktı klasörüne kopyala
cp "$MESH" "$OUT_DIR/sekil.${MESH##*.}"
cp "$IMAGE" "$OUT_DIR/girdi.png"

export PATH=/opt/rocm/bin:$PATH HIP_VISIBLE_DEVICES="$HIP_DEVICE"
export PYTORCH_ALLOC_CONF=expandable_segments:True HY21_MODEL_LOCAL="$HY21_DIR/model-local"
cd "$HY21_DIR/native"
HF_MODULES_CACHE="$HY21_DIR/hf-modules" systemd-inhibit --what=idle:sleep --who=hunyuan3d --why="doku uretimi" \
    "$HY21_DIR/venv/bin/python" - "$OUT_DIR" <<'PY'
# doku.py'nin tek model sürümü
import os, sys, huggingface_hub
local = os.environ["HY21_MODEL_LOCAL"]
orig = huggingface_hub.snapshot_download
huggingface_hub.snapshot_download = lambda repo_id=None, *a, **k: (
    local if repo_id == "tencent/Hunyuan3D-2.1" and "hunyuan3d-paintpbr-v2-1/*" in (k.get("allow_patterns") or [])
    else orig(repo_id, *a, **k))
sys.path.insert(0, "./hy3dpaint")
from textureGenPipeline import Hunyuan3DPaintConfig, Hunyuan3DPaintPipeline
d = sys.argv[1]
conf = Hunyuan3DPaintConfig(4, 512)
conf.realesrgan_ckpt_path = "hy3dpaint/ckpt/RealESRGAN_x4plus.pth"
conf.multiview_cfg_path = "hy3dpaint/cfgs/hunyuan-paint-pbr.yaml"
conf.custom_pipeline = "hy3dpaint/hunyuanpaintpbr"
mesh = next(os.path.join(d, f) for f in os.listdir(d) if f.startswith("sekil."))
Hunyuan3DPaintPipeline(conf)(mesh_path=mesh, image_path=os.path.join(d, "girdi.png"),
                             output_mesh_path=os.path.join(d, "textured.obj"), save_glb=False)
PY

blender -b --python-expr "
import bpy
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.wm.obj_import(filepath='$OUT_DIR/textured.obj')
bpy.ops.export_scene.gltf(filepath='$OUT_GLB')
" >/dev/null
echo "Çıktı: $OUT_GLB"
