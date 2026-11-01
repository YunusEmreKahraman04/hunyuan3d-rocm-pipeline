# Aşama 2: şekillere Hunyuan3D-2.1 Paint ile doku. 2.1 yerel venv'iyle, $HY21_DIR/native içinde çalışır.
# Kullanım: python doku.py <is_klasoru>
# <is>/<ad>/sekil.glb + girdi.png -> <is>/<ad>/doku/textured.obj (+ jpg haritalar).
# doku/textured.obj zaten varsa atlar.
import os
import shutil
import sys
import time
from pathlib import Path

import huggingface_hub

# Bellek yamalı model klasörü (install/03-hunyuan21.sh kurar)
LOCAL_MODEL = os.environ.get("HY21_MODEL_LOCAL", os.path.expanduser("~/ai/hy21/model-local"))
_orig_snapshot = huggingface_hub.snapshot_download


def _snapshot(repo_id=None, *args, **kwargs):
    if repo_id == "tencent/Hunyuan3D-2.1" and "hunyuan3d-paintpbr-v2-1/*" in (kwargs.get("allow_patterns") or []):
        return LOCAL_MODEL
    return _orig_snapshot(repo_id, *args, **kwargs)


huggingface_hub.snapshot_download = _snapshot

IS = Path(sys.argv[1])
isler = sorted(
    d for d in IS.iterdir()
    if (d / "sekil.glb").exists() and not (d / "doku" / "textured.obj").exists()
)
print(f"[doku] {len(isler)} model yapılacak", flush=True)
if not isler:
    sys.exit(0)

sys.path.insert(0, "./hy3dpaint")
from textureGenPipeline import Hunyuan3DPaintConfig, Hunyuan3DPaintPipeline  # noqa: E402

conf = Hunyuan3DPaintConfig(4, 512)  # 6 görüş 20 GB'a sığmıyor
conf.realesrgan_ckpt_path = "hy3dpaint/ckpt/RealESRGAN_x4plus.pth"
conf.multiview_cfg_path = "hy3dpaint/cfgs/hunyuan-paint-pbr.yaml"
conf.custom_pipeline = "hy3dpaint/hunyuanpaintpbr"
paint = Hunyuan3DPaintPipeline(conf)

for i, d in enumerate(isler, 1):
    t0 = time.time()
    doku = d / "doku"
    doku.mkdir(exist_ok=True)
    # 2.1 ara dosyaları girdinin yanına yazar; girdiyi doku/ içine kopyala
    shutil.copy(d / "sekil.glb", doku / "sekil.glb")
    try:
        paint(mesh_path=str(doku / "sekil.glb"), image_path=str(d / "girdi.png"),
              output_mesh_path=str(doku / "textured.obj"), save_glb=False)
        (d / "HATA.txt").unlink(missing_ok=True)  # önceki denemeden kalan hata kaydı artık geçersiz
        print(f"[doku] {i}/{len(isler)} {d.name}: {time.time() - t0:.0f} sn", flush=True)
    except Exception as e:
        print(f"[doku] HATA {d.name}: {e}", flush=True)
        (d / "HATA.txt").write_text(f"doku: {e}\n")
