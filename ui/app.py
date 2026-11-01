# Pipeline için yerel web arayüzü (Gradio). Modelleri kendisi yüklemez; pipeline/gorsel.sh ve
# pipeline/uret.sh'i arka planda çalıştırır ve klasörleri okur. Sayfa kapansa da üretim sürer.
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
ARSIV = GIRDI.parent / "girdi-arsiv"  # "Geçmişi temizle" biten/hatalı görselleri buraya taşır
GORSEL_LOG = ADAY / "gorsel.log"
UZANTILAR = {".png", ".jpg", ".jpeg", ".webp"}

is_sureci: subprocess.Popen | None = None
gorsel_sureci: subprocess.Popen | None = None
log_baslangic = 0  # bu çalıştırmanın log dosyasındaki başlangıç konumu
son_galeri = None
son_aday_durumu = None


# ---------- ortak yardımcılar ----------

def guvenli_ad(ad: str) -> str:
    """Dosya adını boşluksuz/ASCII yap (ROCm ve Blender yollarında sorun çıkmasın)."""
    tr = str.maketrans("çğıöşüÇĞİÖŞÜ", "cgiosuCGIOSU")
    ad = re.sub(r"[^A-Za-z0-9_-]+", "_", ad.translate(tr)).strip("_")
    return ad or "gorsel"


def girdiler():
    return sorted(p for p in GIRDI.iterdir() if p.suffix.lower() in UZANTILAR)


def durum(ad: str) -> str:
    """Bir görselin 3D üretimdeki yeri, düz Türkçeyle."""
    if (CIKTI / ad / f"{ad}.glb").exists():
        return "✅ Hazır"
    if (IS / ad / "HATA.txt").exists():
        return "❌ Hata (log'a bak)"
    if (IS / ad / "doku" / "textured.obj").exists():
        return "3/3 dışa aktarılacak"
    if (IS / ad / "sekil.glb").exists():
        return "2/3 doku bekliyor"
    return "Sırada"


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
        return "aday görsel üretimi"
    return ""


def mesgul_uyarisi(is_adi):
    gr.Warning(f"Şu an {is_adi} sürüyor. Ekran kartı iki işi aynı anda kaldıramıyor; bitince tekrar dene.")


def hazir_modeller():
    return sorted(d.name for d in CIKTI.iterdir() if d.is_dir() and (d / f"{d.name}.glb").exists())


def son_satir(dosya, onek):
    if not dosya.exists():
        return ""
    return next((s for s in reversed(dosya.read_text("utf-8", "replace").replace("\r", "\n").splitlines())
                 if s.startswith(onek)), "")


def durum_cubugu():
    """Her sekmenin üstünde: ekran kartı ne yapıyor, iş nerede."""
    satirlar = liste_satirlari()
    secili = sum(1 for s in satirlar if secilen(s["kod"]))
    aday_var = sum(1 for s in satirlar if adaylar(s["kod"]))
    sirada = sum(1 for p in girdiler() if not durum(p.stem).startswith("✅"))
    hazir = len(hazir_modeller())
    if gorsel_calisiyor():
        # İlerleme klasörlerden sayılır: üretim arayüzden de terminalden de başlatılmış olabilir
        son = max((p for p in ADAY.glob("*/*_*.png")), key=lambda p: p.stat().st_mtime, default=None)
        is_ = (f"🔵 **Aday görseller üretiliyor** — {aday_var}/{len(satirlar)} modelin adayı var"
               + (f" (en son: {son.parent.name})" if son else ""))
    elif calisiyor():
        asama = son_satir(LOG, "[").split("] ", 1)[-1]
        m = re.search(r"Aşama (\d)/3: (.*)", next(
            (s for s in reversed(LOG.read_text("utf-8", "replace").splitlines()) if "Aşama" in s), "")) \
            if LOG.exists() else None
        is_ = f"🟣 **3D üretim sürüyor** — aşama {m.group(1)}/3: {m.group(2)}" if m else "🟣 **3D üretim sürüyor**"
        if asama and re.match(r"\d+/\d+", asama):
            is_ += f" · {asama}"
    else:
        is_ = "🟢 **Ekran kartı boşta** — yeni bir iş başlatabilirsin"
    return (f"{is_}  \n"
            f"Liste: **{len(satirlar)}** model · Adayı olan: **{aday_var}** · Görseli seçilen: **{secili}** · "
            f"3D sırasında: **{sirada}** · 3D hazır: **{hazir}**")


# ---------- 1 · Görsel seç ----------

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
    if not dosya.exists():
        return None
    return dosya.read_text().strip() if (GIRDI / f"{kod}.png").exists() or (ARSIV / f"{kod}.png").exists() else None


def kod_etiketi(s):
    kod = s["kod"]
    if secilen(kod):
        isaret = "✅"
    elif adaylar(kod):
        isaret = "🟡"
    else:
        isaret = "⬜"
    return f"{isaret} {kod} — {s['tarif'][:50]}"


def kod_listesi():
    return [(kod_etiketi(s), s["kod"]) for s in liste_satirlari()]


def ilk_bekleyen():
    """Açılışta gösterilecek model: adayı olup henüz seçilmemiş ilk model."""
    satirlar = liste_satirlari()
    return next((s["kod"] for s in satirlar if adaylar(s["kod"]) and not secilen(s["kod"])),
                satirlar[0]["kod"] if satirlar else None)


def aday_goster(kod):
    if not kod:
        return [], "Listede model yok.", ""
    satir = next((s for s in liste_satirlari() if s["kod"] == kod), {})
    sec = secilen(kod)
    galeri = []
    for p in adaylar(kod):
        no = p.stem.rsplit("_", 1)[1]
        galeri.append((str(p), f"✅ {no}. aday — SEÇİLİ" if no == sec else f"{no}. aday"))
    tur = {"obje": "obje", "karakter": "karakter", "hayvan": "hayvan"}.get(satir.get("tur", ""), "")
    bilgi = f"### {kod} · {tur}\n{satir.get('tarif', '')}\n\n"
    if not galeri:
        bilgi += "⬜ **Bu modelin henüz adayı yok.** Yukarıdaki \"Eksik adayları üret\" düğmesine bas."
    elif sec:
        bilgi += (f"✅ **{sec}. aday seçildi.** 3D üretim sırasında. "
                  "Fikrini değiştirirsen başka bir adaya tıkla.")
    else:
        bilgi += "🟡 **Seçim bekliyor.** Aşağıdaki 4 adaydan beğendiğine tıkla."
    return galeri, bilgi, satir.get("tarif", "")


def komsu(kod, adim):
    kodlar = [s["kod"] for s in liste_satirlari()]
    if not kodlar:
        return gr.skip(), [], "", ""
    i = kodlar.index(kod) if kod in kodlar else 0
    yeni = kodlar[(i + adim) % len(kodlar)]
    return (gr.update(value=yeni), *aday_goster(yeni))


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
    gr.Info(f"{kod}: {no}. aday seçildi ve 3D sırasına eklendi."
            + (f" Sıradaki model: {sonraki}" if sonraki != kod else " Seçilecek başka model kalmadı."))
    return (gr.update(choices=kod_listesi(), value=sonraki), *aday_goster(sonraki))


def gorsel_baslat(sadece="", tohum=0):
    global gorsel_sureci
    if (is_adi := gpu_mesgul()):
        mesgul_uyarisi(is_adi)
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
    eksik = sum(1 for s in liste_satirlari() if not adaylar(s["kod"]))
    if not eksik:
        gr.Info("Listedeki bütün modellerin adayları zaten var.")
        return
    if gorsel_baslat():
        gr.Info(f"{eksik} model için aday üretimi başladı (model başına ~40 sn). "
                "Hazır olanlardan seçmeye hemen başlayabilirsin.")


def yeni_adaylar(kod, tarif):
    """Bu modelin adaylarını siler; tarif değiştiyse listeye yazar ve farklı tohumlarla yeniden üretir."""
    if not kod:
        return
    if (is_adi := gpu_mesgul()):
        mesgul_uyarisi(is_adi)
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
        gr.Info(f"{kod} için 4 yeni aday üretiliyor (~40 sn). Gelince burada görünecek.")


def aday_tazele(kod):
    """Zamanlayıcı: yalnızca adaylar ya da seçimler değiştiyse listeyi ve galeriyi yeniden çiz."""
    global son_aday_durumu
    durum_ = (tuple(kod_listesi()), kod, tuple(map(str, adaylar(kod))) if kod else ())
    if durum_ == son_aday_durumu:
        return gr.skip(), gr.skip(), gr.skip(), gr.skip()
    son_aday_durumu = durum_
    return (gr.update(choices=kod_listesi()), *aday_goster(kod))


# ---------- 2 · 3D üret ----------

def aktif_girdiler():
    """3D sırasında gösterilecekler: bitmemiş olanlar (bitenler ③ Modeller'de)."""
    return [p for p in girdiler() if not durum(p.stem).startswith("✅")]


def girdi_tablosu():
    satirlar = [[p.stem, durum(p.stem)] for p in aktif_girdiler()]
    return satirlar or [["—", "Sırada görsel yok"]]


def girdi_galerisi():
    return [(str(p), f"{p.stem} · {durum(p.stem)}") for p in aktif_girdiler()]


def gecmisi_temizle():
    """Biten ve hatalı görselleri arşive taşır, logu sıfırlar. Modeller ③ Modeller'de kalır."""
    global log_baslangic
    if (is_adi := gpu_mesgul()) == "3D üretim":
        mesgul_uyarisi(is_adi)
        return gr.skip(), gr.skip(), gr.skip()
    ARSIV.mkdir(exist_ok=True)
    biten = hatali = 0
    for p in girdiler():
        d = durum(p.stem)
        if d.startswith("✅"):
            biten += 1
        elif d.startswith("❌"):
            hatali += 1
            shutil.rmtree(IS / p.stem, ignore_errors=True)
        else:
            continue
        shutil.move(str(p), ARSIV / p.name)
    log_baslangic = LOG.stat().st_size if LOG.exists() else 0
    gr.Info(f"Temizlendi: {biten} biten, {hatali} hatalı kayıt kaldırıldı. Görseller girdi-arsiv klasöründe, "
            "modeller ③ Modeller'de duruyor.")
    return girdi_galerisi(), girdi_tablosu(), ""


def yukle(dosyalar):
    eklenen = 0
    for f in dosyalar or []:
        kaynak = Path(f)
        if kaynak.suffix.lower() not in UZANTILAR:
            continue
        shutil.copy(kaynak, GIRDI / f"{guvenli_ad(kaynak.stem)}{kaynak.suffix.lower()}")
        eklenen += 1
    if eklenen:
        gr.Info(f"{eklenen} görsel 3D sırasına eklendi.")
    return None, girdi_galerisi(), girdi_tablosu()


def girdileri_temizle():
    """Henüz 3D'si üretilmemiş görselleri sıradan çıkarır; hazır modellere dokunmaz."""
    if (is_adi := gpu_mesgul()) == "3D üretim":
        mesgul_uyarisi(is_adi)
    else:
        n = 0
        for p in girdiler():
            if not durum(p.stem).startswith("✅"):
                p.unlink()
                (ADAY / p.stem / "secilen.txt").unlink(missing_ok=True)
                n += 1
        gr.Info(f"{n} görsel sıradan çıkarıldı." if n else "Sırada bekleyen görsel yoktu.")
    return girdi_galerisi(), girdi_tablosu()


def baslat(ucgen, yukseklik):
    global is_sureci, log_baslangic
    if (is_adi := gpu_mesgul()):
        mesgul_uyarisi(is_adi)
        return
    bekleyen = [p for p in girdiler() if not durum(p.stem).startswith("✅")]
    if not bekleyen:
        gr.Warning("Sırada görsel yok. Önce 1. sekmede aday seç ya da aşağıdan kendi görselini ekle.")
        return
    log_baslangic = LOG.stat().st_size if LOG.exists() else 0
    is_sureci = subprocess.Popen(
        ["bash", str(REPO / "pipeline" / "uret.sh"), "--ucgen", str(int(ucgen)), "--yukseklik", str(yukseklik)],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True,
    )
    gr.Info(f"3D üretim başladı: {len(bekleyen)} model, tahmini {max(1, round(len(bekleyen) * 1.5))} dk.")


def durdur():
    if calisiyor() and is_sureci is not None:
        os.killpg(is_sureci.pid, signal.SIGTERM)
        gr.Info("Durduruluyor. Yarım kalan model, bir dahaki başlatmada kaldığı yerden devam eder.")
    elif calisiyor():
        gr.Warning("Bu üretim terminalden başlatılmış; oradan Ctrl+C ile durdur.")
    else:
        gr.Info("Çalışan bir 3D üretim yok.")


def ilerleme():
    """Zamanlayıcı: 3D üretim durumu, log, sıra tablosu ve galeri."""
    metin = ""
    if LOG.exists():
        with open(LOG, "rb") as f:
            f.seek(log_baslangic)
            metin = f.read().decode("utf-8", "replace")
    # tqdm satırlarını at, sadece anlamlı satırlar kalsın
    satirlar = [s for s in metin.replace("\r", "\n").splitlines()
                if re.match(r"^\[(\d\d:\d\d:\d\d|sekil|doku|temizle)\]|Traceback|Error|HATA|açık|boş|eksik", s)]
    if calisiyor():
        asama = "⏳ **Çalışıyor**"
        for s in reversed(satirlar):
            m = re.search(r"Aşama (\d)/3: (.*)", s)
            if m:
                asama = f"⏳ **Çalışıyor — aşama {m.group(1)}/3:** {m.group(2)}"
                break
    elif is_sureci is not None and is_sureci.returncode not in (0, None):
        asama = "⚠️ **Yarıda kaldı.** Sebebini aşağıdaki \"Ayrıntılı log\"da görebilirsin."
    elif is_sureci is not None:
        asama = "✅ **Bitti.** Sonuçlar 3. sekmede (Modeller)."
    else:
        asama = "Başlatılmayı bekliyor."
    global son_galeri
    galeri = girdi_galerisi()
    galeri_guncelle = gr.skip() if galeri == son_galeri else galeri
    son_galeri = galeri
    return asama, "\n".join(satirlar[-40:]), girdi_tablosu(), galeri_guncelle


# ---------- 3 · Modeller ----------

def gorunum_html(glb_url=None):
    if not glb_url:
        return ("<div style='height:480px;display:grid;place-items:center;opacity:.6;"
                "border:1px dashed #bbb;border-radius:8px'>Yukarıdan bir model seç</div>")
    return (f"<model-viewer src='{glb_url}' camera-controls auto-rotate touch-action='pan-y' "
            "shadow-intensity='0.6' exposure='1.1' "
            "style='width:100%;height:480px;background:#ececec;border-radius:8px'></model-viewer>")


def model_sec(ad):
    if not ad:
        return gorunum_html(), None, None, "Henüz hazır model yok. 2. sekmeden 3D üretimi başlat."
    d = CIKTI / ad
    dosyalar = [str(d / f"{ad}.glb"), str(d / f"{ad}.fbx")]
    bilgi = ""
    satir = son_satir(LOG, f"[temizle] {ad}:")
    m = re.search(r"-> (\d+) üçgen, boyut \(([\d.]+), ([\d.]+), ([\d.]+)\)", satir)
    if m:
        bilgi = (f"**{m.group(1)} üçgen** · boyut (en × derinlik × boy): "
                 f"{float(m.group(2)):.2f} × {float(m.group(3)):.2f} × {float(m.group(4)):.2f} m")
    glb_url = f"/gradio_api/file={d / f'{ad}.glb'}?t={int((d / f'{ad}.glb').stat().st_mtime)}"
    return gorunum_html(glb_url), str(d / "onizleme.png"), [f for f in dosyalar if Path(f).exists()], bilgi


def yenile_liste(secili=None):
    liste = hazir_modeller()
    return gr.update(choices=liste, value=secili if secili in liste else (liste[-1] if liste else None))


def modeli_sil(ad, girdiyi_de_sil):
    if (is_adi := gpu_mesgul()) == "3D üretim":
        mesgul_uyarisi(is_adi)
        return yenile_liste(ad)
    if ad:
        shutil.rmtree(CIKTI / ad, ignore_errors=True)
        shutil.rmtree(IS / ad, ignore_errors=True)
        if girdiyi_de_sil:
            for p in girdiler():
                if p.stem == ad:
                    p.unlink()
            (ADAY / ad / "secilen.txt").unlink(missing_ok=True)
        gr.Info(f"{ad} silindi." + (" Görseli de sıradan çıkarıldı." if girdiyi_de_sil else ""))
    return yenile_liste()


def yeniden_uretime_al(ad):
    """Modeli siler ama görseli bırakır; 2. sekmede başlatınca sıfırdan üretilir."""
    if (is_adi := gpu_mesgul()) == "3D üretim":
        mesgul_uyarisi(is_adi)
        return yenile_liste(ad)
    if ad:
        shutil.rmtree(CIKTI / ad, ignore_errors=True)
        shutil.rmtree(IS / ad, ignore_errors=True)
        gr.Info(f"{ad} silindi ve yeniden 3D sırasına alındı. 2. sekmeden başlat.")
    return yenile_liste()


# ---------- Sayfa ----------

MODEL_VIEWER = ('<script type="module" '
                'src="https://cdn.jsdelivr.net/npm/@google/model-viewer@3.5.0/dist/model-viewer.min.js"></script>')
CSS = """
footer {display: none !important}
.adimlar {font-size: 15px}
.durum-cubugu {padding: 10px 14px; border-radius: 8px; background: var(--block-background-fill);
               border: 1px solid var(--border-color-primary)}
.yardim {opacity: .85}
"""

with gr.Blocks(title="Hunyuan3D Üretim", head=MODEL_VIEWER, css=CSS, theme=gr.themes.Soft()) as demo:
    gr.Markdown("# Hunyuan3D Üretim\nYazılı tariften oyuna hazır, dokulu low-poly 3D modele.")
    gr.Markdown("**① Görsel seç** — yapay zekâ her model için 4 görsel çizer, sen birini seçersin &nbsp;→&nbsp; "
                "**② 3D üret** — seçilen görseller 3D modele çevrilir &nbsp;→&nbsp; "
                "**③ Modeller** — bitenleri incele ve indir",
                elem_classes="adimlar")
    durum_md = gr.Markdown(durum_cubugu, elem_classes="durum-cubugu")

    with gr.Tab("① Görsel seç"):
        gr.Markdown("Listedeki her model için 4 aday görsel üretilir. **Beğendiğine tıkla**: görsel 3D sırasına "
                    "girer ve sıradaki modele geçersin. Hiçbiri olmadıysa en alttan tarifi değiştirip yeni aday iste.",
                    elem_classes="yardim")
        with gr.Row(equal_height=True):
            onceki_btn = gr.Button("◀ Önceki", scale=0, min_width=110)
            kod_secim = gr.Dropdown(label="Model  (✅ seçildi · 🟡 seçim bekliyor · ⬜ henüz adayı yok)",
                                    choices=kod_listesi(), value=ilk_bekleyen(), scale=5)
            sonraki_btn = gr.Button("Sonraki ▶", scale=0, min_width=110)
            eksik_btn = gr.Button("Eksik adayları üret", variant="primary", scale=0, min_width=200)
        aday_bilgi = gr.Markdown()
        aday_galeri = gr.Gallery(label="Adaylar — beğendiğine tıkla", show_label=True, columns=4, height=380,
                                 allow_preview=False, object_fit="contain")
        with gr.Accordion("Hiçbiri olmadı mı? Tarifi değiştir, yeni aday iste", open=False):
            tarif_kutu = gr.Textbox(label="Tarif", lines=2,
                                    info="İngilizce yaz; obje ne kadar net tarif edilirse o kadar iyi. "
                                         "Stil (PSX low-poly, beyaz arka plan) otomatik eklenir.")
            yeni_btn = gr.Button("Bu tarifle 4 yeni aday üret")

    with gr.Tab("② 3D üret"):
        gr.Markdown("Sıradaki her görsel 3D modele çevrilir: **şekil → sadeleştirme → doku → dışa aktarma**. "
                    "Model başına yaklaşık 1,5 dakika. Sekmeyi ya da tarayıcıyı kapatsan da üretim devam eder.",
                    elem_classes="yardim")
        with gr.Row():
            with gr.Column(scale=3):
                tablo = gr.Dataframe(headers=["Model", "Durum"], value=girdi_tablosu, interactive=False,
                                     wrap=True, label="3D sırası (bitenler ③ Modeller'e geçer)")
                galeri = gr.Gallery(label="Sıradaki görseller", value=girdi_galerisi, columns=6, height=240,
                                    allow_preview=True)
            with gr.Column(scale=2):
                ucgen = gr.Slider(500, 20000, value=int(CFG.get("UCGEN", 1000)), step=500,
                                  label="Üçgen sayısı",
                                  info="Az = daha köşeli ve hafif. PSX stili için 500–1500 önerilir.")
                yukseklik = gr.Number(value=0, minimum=0, label="Oyundaki boy (metre)",
                                      info="0 bırakırsan ölçeğe dokunulmaz (yaklaşık 2 m çıkar).")
                with gr.Row():
                    baslat_btn = gr.Button("▶ 3D üretimi başlat", variant="primary")
                    durdur_btn = gr.Button("■ Durdur", variant="stop")
                uret_durum_md = gr.Markdown("Başlatılmayı bekliyor.")
                gecmis_btn = gr.Button("🧹 Geçmişi temizle", size="sm", variant="secondary")
                gr.Markdown("Biten ve hatalı kayıtları listeden kaldırır, logu sıfırlar. "
                            "Hiçbir şey silinmez: görseller `girdi-arsiv` klasörüne taşınır, modeller "
                            "③ Modeller'de kalır.", elem_classes="yardim")
        with gr.Accordion("Kendi görselini ekle (isteğe bağlı)", open=False):
            gr.Markdown("1. sekmeyi kullanmadan elindeki görselleri doğrudan 3D sırasına ekleyebilirsin. "
                        "En iyi sonuç: düz arka plan, obje tek başına ve tamamen kadrajda.", elem_classes="yardim")
            yukleyici = gr.File(label="Görselleri buraya sürükle (png / jpg / webp)",
                                file_count="multiple", file_types=["image"], type="filepath")
            temizle_btn = gr.Button("Henüz üretilmemiş görselleri sıradan çıkar", size="sm", variant="secondary")
        with gr.Accordion("Ayrıntılı log", open=False):
            log_kutu = gr.Textbox(show_label=False, lines=12, max_lines=12, autoscroll=True, interactive=False)

    with gr.Tab("③ Modeller") as modeller_tab:
        gr.Markdown("Biten modelleri burada incele. **Fareyle sürükle: döndür · tekerlek: yakınlaştır.** "
                    "FBX'i Unity'ye doğrudan sürükleyebilirsin; dokusu içinde gömülü (Filter Mode: Point yap).", elem_classes="yardim")
        with gr.Row(equal_height=True):
            secim = gr.Dropdown(label="Model", choices=hazir_modeller(), scale=4)
            yenile_btn = gr.Button("Listeyi yenile", scale=0, min_width=140)
        with gr.Row():
            # Gradio'nun Model3D bileşeni bazı tarayıcılarda GLB'yi hiç yüklemiyor; model-viewer kullan
            with gr.Column(scale=3):
                gorunum = gr.HTML(gorunum_html())
            with gr.Column(scale=2):
                bilgi = gr.Markdown()
                onizleme = gr.Image(label="Önizleme (önden / arkadan)", height=240, interactive=False)
                indir = gr.File(label="İndir — FBX: Unity için · GLB: diğer motorlar / glTFast", interactive=False)
        with gr.Accordion("Beğenmedin mi? Modeli değiştir", open=False):
            gr.Markdown("**Sil ve yeniden üret:** görsel kalır, model 3D sırasına geri döner (farklı sonuç "
                        "istiyorsan önce 1. sekmede başka aday seç).  \n"
                        "**Modeli sil:** modeli siler; kutuyu işaretlersen görsel de sıradan çıkar.",
                        elem_classes="yardim")
            with gr.Row():
                yeniden_btn = gr.Button("Sil ve yeniden üret")
                girdiyi_sil = gr.Checkbox(label="Görseli de sil", value=False)
                sil_btn = gr.Button("Modeli sil", variant="stop")

    # ① Görsel seç
    aday_ciktilari = [aday_galeri, aday_bilgi, tarif_kutu]
    demo.load(aday_goster, kod_secim, aday_ciktilari)
    kod_secim.input(aday_goster, kod_secim, aday_ciktilari)
    onceki_btn.click(lambda k: komsu(k, -1), kod_secim, [kod_secim, *aday_ciktilari])
    sonraki_btn.click(lambda k: komsu(k, 1), kod_secim, [kod_secim, *aday_ciktilari])
    aday_galeri.select(aday_sec, kod_secim, [kod_secim, *aday_ciktilari])
    eksik_btn.click(eksikleri_uret, None, None)
    yeni_btn.click(yeni_adaylar, [kod_secim, tarif_kutu], None).then(aday_goster, kod_secim, aday_ciktilari)

    # ② 3D üret
    yukleyici.upload(yukle, yukleyici, [yukleyici, galeri, tablo])
    temizle_btn.click(girdileri_temizle, None, [galeri, tablo])
    baslat_btn.click(baslat, [ucgen, yukseklik], None)
    durdur_btn.click(durdur, None, None)
    gecmis_btn.click(gecmisi_temizle, None, [galeri, tablo, log_kutu])

    # ③ Modeller — Dropdown ilk seçeneği kendiliğinden seçtiği için .change her zaman tetiklenmiyor;
    # liste her güncellendiğinde modeli açıkça yükle.
    model_ciktilari = [gorunum, onizleme, indir, bilgi]
    secim.input(model_sec, secim, model_ciktilari)
    yenile_btn.click(lambda s: yenile_liste(s), secim, secim).then(model_sec, secim, model_ciktilari)
    modeller_tab.select(lambda s: yenile_liste(s), secim, secim).then(model_sec, secim, model_ciktilari)
    sil_btn.click(modeli_sil, [secim, girdiyi_sil], secim).then(model_sec, secim, model_ciktilari)
    yeniden_btn.click(yeniden_uretime_al, secim, secim).then(model_sec, secim, model_ciktilari)

    # Zamanlayıcılar (ilerleme göstergesi gizli: her tikte ekranda "queue" yazısı çıkmasın)
    hizli = gr.Timer(2.0)
    hizli.tick(ilerleme, None, [uret_durum_md, log_kutu, tablo, galeri], show_progress="hidden")
    hizli.tick(durum_cubugu, None, durum_md, show_progress="hidden")
    yavas = gr.Timer(5.0)
    # Liste ve galeri, üretim sürerken yeni adaylar düştükçe tazelensin
    yavas.tick(aday_tazele, kod_secim, [kod_secim, *aday_ciktilari], show_progress="hidden")


if __name__ == "__main__":
    demo.queue().launch(
        server_name="127.0.0.1", server_port=int(os.environ.get("UI_PORT", 7870)),
        allowed_paths=[str(CIKTI), str(GIRDI), str(ADAY)], inbrowser=os.environ.get("UI_TARAYICI") == "1",
    )
