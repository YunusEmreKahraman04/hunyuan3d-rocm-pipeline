# Aşama 0: metinden görsel (SDXL). Model listesindeki her satır için birkaç aday görsel üretir.
# Kullanım: python gorsel.py <liste.csv> <aday_klasoru> [--adet 4] [--sadece P1-01,K-01] [--adim 30] [--tohum 0] [--stil psx]
# liste.csv sütunları: kod, tur (obje|karakter|hayvan|mekan), oncelik, tarif (İngilizce)
# Çıktı: <aday>/<kod>/<kod>_1.png … ve istem.txt. Yeterli aday varsa o satırı atlar.
import argparse
import csv
import time
import zlib
from pathlib import Path

import torch
from diffusers import AutoencoderKL, StableDiffusionXLPipeline

# Tüm modellerin aynı oyundan çıkmış gibi görünmesini sağlayan sabit stil profilleri (config.env: STIL).
# Hunyuan3D için hepsinde: tek obje, düz beyaz arka plan, 3/4 açı, gölgesiz düz ışık.
# SDXL'in metin kodlayıcısı ~77 parçadan (token) sonrasını keser; istemler bu sınırın altında tutulur.
PROFILLER = {
    # PS1 dönemi, Lethal Company havası: sade low-poly, yıpranmış endüstriyel, düşük çözünürlüklü doku
    "psx": {
        "obje": "a single {tarif}, PS1 era low poly 3D game asset, worn and slightly grimy, muted colors, "
                "low resolution texture, simple flat shading, three-quarter view, centered, whole object in frame, "
                "plain white background, even lighting",
        "karakter": "one {tarif}, full body, low poly PS1 era 3D game character, simple blocky shapes, "
                    "minimal facial details, muted colors, A-pose, centered, plain white background, even lighting",
        "mekan": "isometric cutaway of {tarif}, floor with only two back walls, no roof, open front, empty, "
                 "PS1 era low poly, worn industrial, muted colors, low resolution texture, plain white background",
        "hayvan": "one {tarif}, full body, low poly PS1 era 3D game asset, simple blocky shapes, muted colors, "
                  "three-quarter view, centered, plain white background, even lighting",
        "negatif": "cute, chibi, toy, pastel, glossy, plastic, cartoon, high detail, smooth, ",
    },
    # İlk deneme: oyuncak gibi pastel low-poly
    "pastel": {
        "obje": "a single {tarif}, isolated 3D game asset, chunky stylized low-poly toy, rounded edges, "
                "soft pastel colors, matte plastic, three-quarter view, centered, whole object in frame, "
                "plain white background, soft studio lighting",
        "karakter": "one cute chibi toy figure of a {tarif}, full body, A-pose, chunky stylized 3D game character, "
                    "soft pastel colors, matte plastic, centered, plain white background, soft studio lighting",
        "mekan": "isometric cutaway diorama of {tarif}, square floor with only two back walls, no roof, no ceiling, "
                 "open front, empty interior, chunky stylized low-poly toy, soft pastel colors, matte plastic, "
                 "centered, plain white background, soft studio lighting",
        "hayvan": "one cute chunky toy {tarif}, full body, stylized 3D game asset, rounded shapes, soft pastel colors, "
                  "matte plastic, three-quarter view, centered, plain white background, soft studio lighting",
        "negatif": "photo, realistic, ",
    },
}
NEGATIF = ("collage, grid, multiple views, multiple objects, duplicate, text, watermark, logo, scene, environment, "
           "ground, cast shadow, cropped, out of frame, dark background, blurry, deformed")
NEGATIF_TUR = {
    "karakter": ", two people, twins, character sheet, pedestal, base, stand",
    "mekan": ", car, vehicle, furniture, desk, people, roof, ceiling, front wall, closed building, exterior, trees",
}


ap = argparse.ArgumentParser()
ap.add_argument("liste")
ap.add_argument("aday")
ap.add_argument("--adet", type=int, default=4)
ap.add_argument("--sadece", default="")
ap.add_argument("--adim", type=int, default=30)
ap.add_argument("--rehber", type=float, default=6.0)
ap.add_argument("--tohum", type=int, default=0, help="farklı adaylar için tohum kaydırması")
ap.add_argument("--stil", default="psx", choices=sorted(PROFILLER))
a = ap.parse_args()

with open(a.liste, newline="", encoding="utf-8") as f:
    satirlar = list(csv.DictReader(f))
if a.sadece:
    secili = set(a.sadece.split(","))
    satirlar = [s for s in satirlar if s["kod"] in secili]

ADAY = Path(a.aday)
yapilacak = [s for s in satirlar if len(list((ADAY / s["kod"]).glob(f"{s['kod']}_*.png"))) < a.adet]
print(f"[gorsel] {len(satirlar)} satır, {len(yapilacak)} tanesi yapılacak", flush=True)
if not yapilacak:
    raise SystemExit(0)

# SDXL'in kendi VAE'si fp16'da taşar, diffusers onu fp32'ye çıkarır ve 1024 px çözüm ~9 GB ister.
# fp16-fix VAE fp16'da kalır; tiling de çözümü parçalara böler.
vae = AutoencoderKL.from_pretrained("madebyollin/sdxl-vae-fp16-fix", torch_dtype=torch.float16)
pipe = StableDiffusionXLPipeline.from_pretrained(
    "stabilityai/stable-diffusion-xl-base-1.0", vae=vae, torch_dtype=torch.float16, variant="fp16", use_safetensors=True
).to("cuda")
pipe.enable_vae_tiling()
pipe.set_progress_bar_config(disable=True)

for i, s in enumerate(yapilacak, 1):
    t0 = time.time()
    hedef = ADAY / s["kod"]
    hedef.mkdir(parents=True, exist_ok=True)
    profil = PROFILLER[a.stil]
    istem = profil.get(s["tur"], profil["obje"]).format(tarif=s["tarif"])
    negatif = profil["negatif"] + NEGATIF + NEGATIF_TUR.get(s["tur"], "")
    (hedef / "istem.txt").write_text(f"{istem}\n\nNEGATIF: {negatif}\n", encoding="utf-8")
    taban = zlib.crc32(s["kod"].encode()) + a.tohum  # aynı kod + tohum -> aynı görseller (tekrar üretilebilir)
    for n in range(1, a.adet + 1):
        yol = hedef / f"{s['kod']}_{n}.png"
        if yol.exists():
            continue
        g = torch.Generator("cuda").manual_seed(taban + n)
        img = pipe(prompt=istem, negative_prompt=negatif, num_inference_steps=a.adim,
                   guidance_scale=a.rehber, width=1024, height=1024, generator=g).images[0]
        img.save(yol)
    print(f"[gorsel] {i}/{len(yapilacak)} {s['kod']}: {a.adet} aday, {time.time() - t0:.0f} sn", flush=True)
