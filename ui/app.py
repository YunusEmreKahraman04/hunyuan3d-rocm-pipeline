# Pipeline için yerel web arayüzü (Gradio). Modelleri kendisi yüklemez; pipeline/uret.sh'i
# arka planda çalıştırır ve klasörleri okur. Sayfa kapansa da üretim sürer.
# Çalıştırma: bash ui/baslat.sh   (2.0 venv'indeki gradio ile)
import os
import re
import shutil
import signal
import subprocess
import time
from pathlib import Path

import gradio as gr

REPO = Path(__file__).resolve().parent.parent


def config():
    """config.env'i bash ile okuyup değişkenleri döndürür."""
    out = subprocess.run(
        ["bash", "-c", f"set -a && source '{REPO}/config.env' && env"], capture_output=True, text=True, check=True
    ).stdout
    env = dict(line.split("=", 1) for line in out.splitlines() if "=" in line)
    return env


CFG = config()
GIRDI, CIKTI, IS = (Path(CFG[k]) for k in ("GIRDI_DIR", "CIKTI_DIR", "IS_DIR"))
for d in (GIRDI, CIKTI, IS):
    d.mkdir(parents=True, exist_ok=True)
LOG = CIKTI / "uretim.log"
UZANTILAR = {".png", ".jpg", ".jpeg", ".webp"}

is_sureci: subprocess.Popen | None = None
log_baslangic = 0  # bu çalıştırmanın log dosyasındaki başlangıç konumu
son_galeri = None


# ---------- yardımcılar ----------

def guvenli_ad(ad: str) -> str:
    """Dosya adını boşluksuz/ASCII yap (ROCm ve Blender yollarında sorun çıkmasın)."""
    tr = str.maketrans("çğıöşüÇĞİÖŞÜ", "cgiosuCGIOSU")
    ad = re.sub(r"[^A-Za-z0-9_-]+", "_", ad.translate(tr)).strip("_")
    return ad or "gorsel"


def girdiler():
    return sorted(p for p in GIRDI.iterdir() if p.suffix.lower() in UZANTILAR)


def durum(ad: str) -> str:
    if (CIKTI / ad / f"{ad}.fbx").exists():
        return "✅ hazır"
    if (IS / ad / "HATA.txt").exists():
        return "❌ hata"
    if (IS / ad / "doku" / "textured.obj").exists():
        return "⏳ dışa aktarılacak"
    if (IS / ad / "sekil.glb").exists():
        return "⏳ doku bekliyor"
    return "⏳ bekliyor"


def calisiyor() -> bool:
    if is_sureci is not None and is_sureci.poll() is None:
        return True
    # Arayüz yeniden başlatıldıysa da terminalden başlatılan bir üretimi gör
    return subprocess.run(["pgrep", "-f", "pipeline/uret.sh"], capture_output=True).returncode == 0


def hazir_modeller():
    return sorted(d.name for d in CIKTI.iterdir() if d.is_dir() and (d / f"{d.name}.glb").exists())


# ---------- Üret sekmesi ----------

def girdi_tablosu():
    return [[p.name, durum(p.stem)] for p in girdiler()]


def girdi_galerisi():
    return [(str(p), f"{p.stem} · {durum(p.stem)}") for p in girdiler()]


def yukle(dosyalar):
    for f in dosyalar or []:
        kaynak = Path(f)
        if kaynak.suffix.lower() not in UZANTILAR:
            continue
        hedef = GIRDI / f"{guvenli_ad(kaynak.stem)}{kaynak.suffix.lower()}"
        shutil.copy(kaynak, hedef)
    return None, girdi_galerisi(), girdi_tablosu()


def girdileri_temizle():
    """Henüz üretilmemiş (hazır olmayan) girdileri siler; hazır modellere dokunmaz."""
    if calisiyor():
        gr.Warning("Üretim sürerken girdiler silinemez.")
    else:
        for p in girdiler():
            if not (CIKTI / p.stem / f"{p.stem}.fbx").exists():
                p.unlink()
    return girdi_galerisi(), girdi_tablosu()


def baslat(ucgen, yukseklik):
    global is_sureci, log_baslangic
    if calisiyor():
        gr.Warning("Zaten bir üretim çalışıyor.")
        return
    if not girdiler():
        gr.Warning("Önce görsel yükle.")
        return
    log_baslangic = LOG.stat().st_size if LOG.exists() else 0
    is_sureci = subprocess.Popen(
        ["bash", str(REPO / "pipeline" / "uret.sh"), "--ucgen", str(int(ucgen)), "--yukseklik", str(yukseklik)],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True,
    )
    gr.Info("Üretim başladı.")


def durdur():
    if calisiyor():
        os.killpg(is_sureci.pid, signal.SIGTERM)
        gr.Info("Durduruluyor… Yarım kalan model bir sonraki başlatmada kaldığı yerden devam eder.")


def ilerleme():
    """Zamanlayıcı her tetiklendiğinde: durum satırı, log kuyruğu, girdi tablosu."""
    metin = ""
    if LOG.exists():
        with open(LOG, "rb") as f:
            f.seek(log_baslangic)
            metin = f.read().decode("utf-8", "replace")
    # tqdm satırlarını at, sadece anlamlı satırlar kalsın
    satirlar = [s for s in metin.replace("\r", "\n").splitlines()
                if re.match(r"^\[(\d\d:\d\d:\d\d|sekil|doku|temizle)\]|Traceback|Error|HATA|açık|boş|eksik", s)]
    asama = "Hazır"
    if calisiyor():
        asama = "Çalışıyor"
        for s in reversed(satirlar):
            m = re.search(r"Aşama (\d)/3: (.*)", s)
            if m:
                asama = f"Çalışıyor — aşama {m.group(1)}/3: {m.group(2)}"
                break
        son = next((s for s in reversed(satirlar) if re.match(r"^\[(sekil|doku)\] \d+/\d+", s)), None)
        if son:
            asama += f" · son biten: {son.split('] ', 1)[1]}"
    elif is_sureci is not None and is_sureci.returncode not in (0, None):
        asama = f"Durdu (çıkış kodu {is_sureci.returncode}) — logu kontrol et"
    # Galeriyi yalnızca girdi listesi ya da durumlar değişince yenile (her tikte yenilemek önizlemeyi kapatır)
    global son_galeri
    galeri = girdi_galerisi()
    galeri_guncelle = gr.skip() if galeri == son_galeri else galeri
    son_galeri = galeri
    return f"**Durum:** {asama}", "\n".join(satirlar[-40:]), girdi_tablosu(), galeri_guncelle


# ---------- Modeller sekmesi ----------

def gorunum_html(glb_url=None):
    if not glb_url:
        return "<div style='height:480px;display:grid;place-items:center;opacity:.6'>Model seç</div>"
    return (f"<model-viewer src='{glb_url}' camera-controls touch-action='pan-y' shadow-intensity='0.6' "
            "exposure='1.1' style='width:100%;height:480px;background:#ececec;border-radius:8px'></model-viewer>")


def model_sec(ad):
    if not ad:
        return gorunum_html(), None, None, ""
    d = CIKTI / ad
    dosyalar = [str(d / f"{ad}.fbx"), str(d / f"{ad}.glb")]
    bilgi = ""
    if LOG.exists():
        satir = [s for s in LOG.read_text("utf-8", "replace").splitlines() if s.startswith(f"[temizle] {ad}:")]
        if satir:
            bilgi = satir[-1].split(": ", 1)[1]
    glb_url = f"/gradio_api/file={d / f'{ad}.glb'}?t={int((d / f'{ad}.glb').stat().st_mtime)}"
    return gorunum_html(glb_url), str(d / "onizleme.png"), [f for f in dosyalar if Path(f).exists()], bilgi


def yenile_liste(secili=None):
    liste = hazir_modeller()
    return gr.update(choices=liste, value=secili if secili in liste else (liste[-1] if liste else None))


def modeli_sil(ad, girdiyi_de_sil):
    if calisiyor():
        gr.Warning("Üretim sürerken silinemez.")
        return yenile_liste(ad)
    if ad:
        shutil.rmtree(CIKTI / ad, ignore_errors=True)
        shutil.rmtree(IS / ad, ignore_errors=True)
        if girdiyi_de_sil:
            for p in girdiler():
                if p.stem == ad:
                    p.unlink()
        gr.Info(f"{ad} silindi.")
    return yenile_liste()


def yeniden_uretime_al(ad):
    """Modeli siler ama girdiyi bırakır; bir sonraki başlatmada sıfırdan üretilir."""
    if calisiyor():
        gr.Warning("Üretim sürerken yapılamaz.")
        return yenile_liste(ad)
    if ad:
        shutil.rmtree(CIKTI / ad, ignore_errors=True)
        shutil.rmtree(IS / ad, ignore_errors=True)
        gr.Info(f"{ad} yeniden üretim için sıraya alındı. Üret sekmesinden başlat.")
    return yenile_liste()


# ---------- Sayfa ----------

MODEL_VIEWER = ('<script type="module" '
                'src="https://cdn.jsdelivr.net/npm/@google/model-viewer@3.5.0/dist/model-viewer.min.js"></script>')

with gr.Blocks(title="Hunyuan3D Üretim", head=MODEL_VIEWER) as demo:
    gr.Markdown("## Hunyuan3D Üretim\nGörselden Unity'ye hazır low-poly 3D model.")

    with gr.Tab("Üret"):
        with gr.Row():
            with gr.Column(scale=3):
                yukleyici = gr.File(label="Görselleri buraya sürükle (png / jpg / webp)",
                                    file_count="multiple", file_types=["image"], type="filepath")
                galeri = gr.Gallery(label="Girdiler", value=girdi_galerisi, columns=5, height=320,
                                    allow_preview=True)
                temizle_btn = gr.Button("Bekleyen girdileri temizle", size="sm", variant="secondary")
            with gr.Column(scale=2):
                ucgen = gr.Slider(500, 20000, value=int(CFG.get("UCGEN", 3000)), step=500,
                                  label="Hedef üçgen sayısı")
                yukseklik = gr.Number(value=0, label="Yükseklik (metre, 0 = ölçeğe dokunma)", minimum=0)
                gr.Markdown("İpucu: düz arka plan, obje tek başına ve tam görünür. "
                            "Hunyuan3D-2.0 arayüzü açıksa kapat.")
                with gr.Row():
                    baslat_btn = gr.Button("Üretimi başlat", variant="primary")
                    durdur_btn = gr.Button("Durdur", variant="stop")
                durum_md = gr.Markdown("**Durum:** Hazır")
                tablo = gr.Dataframe(headers=["Görsel", "Durum"], value=girdi_tablosu, interactive=False,
                                     wrap=True)
        log_kutu = gr.Textbox(label="Log", lines=12, max_lines=12, autoscroll=True, interactive=False)

    with gr.Tab("Modeller") as modeller_tab:
        with gr.Row():
            secim = gr.Dropdown(label="Model", choices=hazir_modeller(), scale=3)
            yenile_btn = gr.Button("Listeyi yenile", scale=1)
        with gr.Row():
            # Gradio'nun Model3D bileşeni bazı tarayıcılarda GLB'yi hiç yüklemiyor; model-viewer kullan
            gorunum = gr.HTML(gorunum_html(), label="3D (sürükle: döndür, kaydır: yakınlaş)")
            with gr.Column():
                onizleme = gr.Image(label="Önizleme (ön / arka)", height=260, interactive=False)
                bilgi = gr.Textbox(label="Bilgi", interactive=False)
                indir = gr.File(label="İndir (FBX: Unity'ye sürükle, doku gömülü)", interactive=False)
        with gr.Row():
            yeniden_btn = gr.Button("Yeniden üretime al")
            girdiyi_sil = gr.Checkbox(label="Girdi görselini de sil", value=False)
            sil_btn = gr.Button("Modeli sil", variant="stop")

    # olaylar
    yukleyici.upload(yukle, yukleyici, [yukleyici, galeri, tablo])
    temizle_btn.click(girdileri_temizle, None, [galeri, tablo])
    baslat_btn.click(baslat, [ucgen, yukseklik], None)
    durdur_btn.click(durdur, None, None)
    zamanlayici = gr.Timer(2.0)
    zamanlayici.tick(ilerleme, None, [durum_md, log_kutu, tablo, galeri])

    # Dropdown ilk seçeneği kendiliğinden seçtiği için .change her zaman tetiklenmiyor;
    # liste her güncellendiğinde modeli açıkça yükle.
    model_ciktilari = [gorunum, onizleme, indir, bilgi]
    secim.input(model_sec, secim, model_ciktilari)
    yenile_btn.click(lambda s: yenile_liste(s), secim, secim).then(model_sec, secim, model_ciktilari)
    modeller_tab.select(lambda s: yenile_liste(s), secim, secim).then(model_sec, secim, model_ciktilari)
    sil_btn.click(modeli_sil, [secim, girdiyi_sil], secim).then(model_sec, secim, model_ciktilari)
    yeniden_btn.click(yeniden_uretime_al, secim, secim).then(model_sec, secim, model_ciktilari)


if __name__ == "__main__":
    demo.queue().launch(
        server_name="127.0.0.1", server_port=int(os.environ.get("UI_PORT", 7870)),
        allowed_paths=[str(CIKTI), str(GIRDI)], inbrowser=os.environ.get("UI_TARAYICI") == "1",
    )
