# Aşama 1: görsellerden şekil (Hunyuan3D-2.0 turbo). 2.0 venv'iyle çalışır.
# Kullanım: python sekil.py <girdi_klasoru> <is_klasoru> [hedef_ucgen]
# Her görsel için <is>/<ad>/girdi.png (arka planı silinmiş) ve <is>/<ad>/sekil.glb üretir.
# sekil.glb zaten varsa o görseli atlar.
import sys
import time
from pathlib import Path

import torch
from PIL import Image

from hy3dgen.rembg import BackgroundRemover
from hy3dgen.shapegen import DegenerateFaceRemover, FaceReducer, FloaterRemover, Hunyuan3DDiTFlowMatchingPipeline
from hy3dgen.shapegen.pipelines import export_to_trimesh

GIRDI, IS = Path(sys.argv[1]), Path(sys.argv[2])
HEDEF_UCGEN = int(sys.argv[3]) if len(sys.argv) > 3 else 40000
UZANTILAR = {".png", ".jpg", ".jpeg", ".webp"}


def model_ucgenleri():
    """config.env'deki model listesinde (MODEL_LISTESI) 'ucgen' sütunu doluysa kod -> üçgen sayısı."""
    import csv
    import os
    yol = os.environ.get("MODEL_LISTESI", "")
    if not yol or not os.path.exists(yol):
        return {}
    with open(yol, newline="", encoding="utf-8") as f:
        return {s["kod"]: int(s["ucgen"]) for s in csv.DictReader(f) if (s.get("ucgen") or "").strip().isdigit()}


OZEL_UCGEN = model_ucgenleri()

gorseller = sorted(p for p in GIRDI.iterdir() if p.suffix.lower() in UZANTILAR)
yapilacak = [p for p in gorseller if not (IS / p.stem / "sekil.glb").exists()]
print(f"[sekil] {len(gorseller)} görsel, {len(yapilacak)} tanesi yapılacak", flush=True)
if not yapilacak:
    sys.exit(0)

rembg = BackgroundRemover()
pipeline = Hunyuan3DDiTFlowMatchingPipeline.from_pretrained(
    "tencent/Hunyuan3D-2", subfolder="hunyuan3d-dit-v2-0-turbo", use_safetensors=True, device="cuda"
)
floater, degenerate, reducer = FloaterRemover(), DegenerateFaceRemover(), FaceReducer()

for i, yol in enumerate(yapilacak, 1):
    t0 = time.time()
    hedef = IS / yol.stem
    hedef.mkdir(parents=True, exist_ok=True)
    try:
        gorsel = rembg(Image.open(yol).convert("RGB"))
        gorsel.save(hedef / "girdi.png")
        cikti = pipeline(
            image=gorsel, num_inference_steps=5, guidance_scale=5.0,
            generator=torch.Generator().manual_seed(1234), octree_resolution=256,
            num_chunks=8000, output_type="mesh",
        )
        mesh = export_to_trimesh(cikti)[0]
        mesh = degenerate(floater(mesh))
        # Sadeleştirmeyi dokudan ÖNCE yap: 2.1 dokuyu doğrudan low-poly modele çizer (dikiş yırtığı olmaz).
        # 2.1'in remesh adımı yalnızca 40 bin yüzü aşan modelleri sadeleştirir.
        mesh = reducer(mesh, max_facenum=OZEL_UCGEN.get(yol.stem, HEDEF_UCGEN))
        mesh.export(hedef / "sekil.glb")
        (hedef / "HATA.txt").unlink(missing_ok=True)  # önceki denemeden kalan hata kaydı artık geçersiz
        print(f"[sekil] {i}/{len(yapilacak)} {yol.name}: {len(mesh.faces)} yüz, {time.time() - t0:.0f} sn", flush=True)
    except Exception as e:  # tek görsel hatası tüm partiyi durdurmasın
        print(f"[sekil] HATA {yol.name}: {e}", flush=True)
        (hedef / "HATA.txt").write_text(f"sekil: {e}\n")
