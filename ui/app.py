# Pipeline için yerel web arayüzü (Gradio). Modelleri kendisi yüklemez; pipeline/uret.sh'i
# arka planda çalıştırır ve klasörleri okur. Sayfa kapansa da üretim sürer.
# Çalıştırma: bash ui/baslat.sh   (2.0 venv'indeki gradio ile)
import csv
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
GIRDI, CIKTI, IS, ADAY = (Path(CFG[k]) for k in ("GIRDI_DIR", "CIKTI_DIR", "IS_DIR", "ADAY_DIR"))
LISTE = Path(CFG["MODEL_LISTESI"])
for d in (GIRDI, CIKTI, IS, ADAY):
    d.mkdir(parents=True, exist_ok=True)
LOG = CIKTI / "uretim.log"
GORSEL_LOG = ADAY / "gorsel.log"
UZANTILAR = {".png", ".jpg", ".jpeg", ".webp"}

is_sureci: subprocess.Popen | None = None
gorsel_sureci: subprocess.Popen | None = None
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


def gorsel_calisiyor() -> bool:
    if gorsel_sureci is not None and gorsel_sureci.poll() is None:
        return True
    return subprocess.run(["pgrep", "-f", "pipeline/gorsel.py"], capture_output=True).returncode == 0


def gpu_mesgul() -> str:
    """GPU'yu kullanan iş varsa adını döndürür (ikisi aynı anda VRAM'e sığmaz)."""
    if calisiyor():
        return "3D üretim"
    if gorsel_calisiyor():
        return "görsel üretimi"
    return ""


def hazir_modeller():
    return sorted(d.name for d in CIKTI.iterdir() if d.is_dir() and (d / f"{d.name}.glb").exists())


# ---------- Görsel seç sekmesi ----------

def liste_satirlari():
    if not LISTE.exists():
        return []
    with open(LISTE, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def adaylar(kod):
    return sorted((ADAY / kod).glob(f"{kod}_*.png"), key=lambda p: int(p.stem.rsplit("_", 1)[1]))


def secilen(kod):
    """Seçilen adayın numarası (yoksa None)."""
    dosya = ADAY / kod / "secilen.txt"
    return dosya.read_text().strip() if dosya.exists() and (GIRDI / f"{kod}.png").exists() else None


def kod_etiketi(s):
    kod = s["kod"]
    if secilen(kod):
        isaret = "✅"
    elif adaylar(kod):
        isaret = "🟡"
    else:
        isaret = "⬜"
    return f"{isaret} {kod} · {s['tarif'][:48]}"


def kod_listesi():
    return [(kod_etiketi(s), s["kod"]) for s in liste_satirlari()]


def aday_goster(kod):
    if not kod:
        return [], "", ""
    satir = next((s for s in liste_satirlari() if s["kod"] == kod), {})
    sec = secilen(kod)
    galeri = [(str(p), f"aday {p.stem.rsplit('_', 1)[1]}" + (" · seçili" if p.stem.endswith(f"_{sec}") else ""))
              for p in adaylar(kod)]
    bilgi = f"**{kod}** · {satir.get('tur', '')} · {satir.get('oncelik', '')}  \n{satir.get('tarif', '')}"
    if not galeri:
        bilgi += "  \n_Henüz aday yok — \"Eksik adayları üret\"e bas._"
    elif sec:
        bilgi += f"  \nSeçilen: **aday {sec}** → 3D üretim kuyruğunda"
    return galeri, bilgi, satir.get("tarif", "")


def aday_sec(kod, evt: gr.SelectData):
    liste = adaylar(kod)
    if not kod or evt.index is None or evt.index >= len(liste):
        return gr.skip(), gr.skip(), gr.skip(), gr.skip()
    p = liste[evt.index]
    no = p.stem.rsplit("_", 1)[1]
    shutil.copy(p, GIRDI / f"{kod}.png")
    (ADAY / kod / "secilen.txt").write_text(no)
    # Görsel değiştiyse eski 3D üretimi geçersiz: sıfırdan üretilsin
    shutil.rmtree(IS / kod, ignore_errors=True)
    shutil.rmtree(CIKTI / kod, ignore_errors=True)
    # Seçilmemiş bir sonraki modele geç
    kodlar = [s["kod"] for s in liste_satirlari()]
    i = kodlar.index(kod) if kod in kodlar else -1
    sonraki = next((k for k in kodlar[i + 1:] + kodlar[:i + 1] if not secilen(k) and adaylar(k)), kod)
    gr.Info(f"{kod}: aday {no} seçildi.")
    return (gr.update(choices=kod_listesi(), value=sonraki), *aday_goster(sonraki))


def gorsel_baslat(sadece="", tohum=0):
    global gorsel_sureci
    if (is_adi := gpu_mesgul()):
        gr.Warning(f"GPU meşgul: {is_adi} sürüyor.")
        return False
    komut = ["bash", str(REPO / "pipeline" / "gorsel.sh")]
    if sadece:
        komut += ["--sadece", sadece]
    if tohum:
        komut += ["--tohum", str(tohum)]
    with open(GORSEL_LOG, "a") as log:
        gorsel_sureci = subprocess.Popen(komut, stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
    return True


def eksikleri_uret():
    if gorsel_baslat():
        gr.Info("Eksik adaylar üretiliyor (model başına ~40 sn).")


def yeni_adaylar(kod, tarif):
    """Bu modelin adaylarını siler; tarif değiştiyse listeye yazar ve farklı tohumlarla yeniden üretir."""
    if not kod:
        return
    if gpu_mesgul():
        gr.Warning("GPU meşgul, biraz sonra dene.")
        return
    satirlar = liste_satirlari()
    if tarif and any(s["kod"] == kod and s["tarif"] != tarif for s in satirlar):
        for s in satirlar:
            if s["kod"] == kod:
                s["tarif"] = tarif.replace("\n", " ").strip()
        with open(LISTE, "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=list(satirlar[0].keys()))
            w.writeheader()
            w.writerows(satirlar)
    for p in adaylar(kod):
        p.unlink()
    if gorsel_baslat(sadece=kod, tohum=int(time.time()) % 100000):
        gr.Info(f"{kod} için yeni adaylar üretiliyor.")


son_aday_durumu = None


def aday_tazele(kod):
    """Zamanlayıcı: yalnızca adaylar ya da seçimler değiştiyse listeyi ve galeriyi yeniden çiz."""
    global son_aday_durumu
    durum_ = (tuple(kod_listesi()), kod, tuple(map(str, adaylar(kod))) if kod else ())
    if durum_ == son_aday_durumu:
        return gr.skip(), gr.skip(), gr.skip(), gr.skip()
    son_aday_durumu = durum_
    return (gr.update(choices=kod_listesi()), *aday_goster(kod))


def gorsel_durumu():
    satirlar = liste_satirlari()
    toplam = len(satirlar)
    secili = sum(1 for s in satirlar if secilen(s["kod"]))
    aday_var = sum(1 for s in satirlar if adaylar(s["kod"]))
    durum_ = f"**Liste:** {toplam} model · aday var: {aday_var} · seçili: {secili}"
    if gorsel_calisiyor():
        son = ""
        if GORSEL_LOG.exists():
            son = next((s for s in reversed(GORSEL_LOG.read_text("utf-8", "replace").splitlines())
                        if s.startswith("[gorsel]")), "")
        durum_ += f"  \n⏳ Görsel üretimi sürüyor {son.removeprefix('[gorsel] ')}"
    return durum_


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
    if (is_adi := gpu_mesgul()):
        gr.Warning(f"GPU meşgul: {is_adi} sürüyor.")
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
    gr.Markdown("## Hunyuan3D Üretim\nMetinden görsele, görselden oyuna hazır low-poly 3D modele.")

    with gr.Tab("Görsel seç"):
        with gr.Row():
            gorsel_durum_md = gr.Markdown(gorsel_durumu)
            eksik_btn = gr.Button("Eksik adayları üret", variant="primary", scale=0)
        kod_secim = gr.Dropdown(label="Model (✅ seçildi · 🟡 aday var · ⬜ aday yok)", choices=kod_listesi())
        aday_bilgi = gr.Markdown()
        aday_galeri = gr.Gallery(label="Adaylar: beğendiğine tıkla, 3D üretim kuyruğuna girer", columns=4,
                                 height=360, allow_preview=False, object_fit="contain")
        with gr.Row():
            tarif_kutu = gr.Textbox(label="Tarif (İngilizce; değiştirip yeni aday isteyebilirsin)", scale=4)
            yeni_btn = gr.Button("Yeni adaylar üret", scale=1)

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
                indir = gr.File(label="İndir (GLB: Godot'ya sürükle · FBX: diğer motorlar)", interactive=False)
        with gr.Row():
            yeniden_btn = gr.Button("Yeniden üretime al")
            girdiyi_sil = gr.Checkbox(label="Girdi görselini de sil", value=False)
            sil_btn = gr.Button("Modeli sil", variant="stop")

    # olaylar
    aday_ciktilari = [aday_galeri, aday_bilgi, tarif_kutu]
    kod_secim.input(aday_goster, kod_secim, aday_ciktilari)
    aday_galeri.select(aday_sec, kod_secim, [kod_secim, *aday_ciktilari])
    eksik_btn.click(eksikleri_uret, None, None)
    yeni_btn.click(yeni_adaylar, [kod_secim, tarif_kutu], None).then(aday_goster, kod_secim, aday_ciktilari)
    gorsel_zamanlayici = gr.Timer(5.0)
    gorsel_zamanlayici.tick(gorsel_durumu, None, gorsel_durum_md, show_progress="hidden")
    # Liste ve galeri, üretim sürerken yeni adaylar düştükçe tazelensin
    gorsel_zamanlayici.tick(aday_tazele, kod_secim, [kod_secim, *aday_ciktilari], show_progress="hidden")
    yukleyici.upload(yukle, yukleyici, [yukleyici, galeri, tablo])
    temizle_btn.click(girdileri_temizle, None, [galeri, tablo])
    baslat_btn.click(baslat, [ucgen, yukseklik], None)
    durdur_btn.click(durdur, None, None)
    zamanlayici = gr.Timer(2.0)
    zamanlayici.tick(ilerleme, None, [durum_md, log_kutu, tablo, galeri], show_progress="hidden")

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
        allowed_paths=[str(CIKTI), str(GIRDI), str(ADAY)], inbrowser=os.environ.get("UI_TARAYICI") == "1",
    )
