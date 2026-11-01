# hunyuan3d-rocm-pipeline

Tek bir AMD Radeon kartta (RX 7900 XT, 20 GB, RDNA3/gfx1100) tariften ya da görselden **Unity'ye hazır, dokulu, low-poly 3D model** üreten toplu pipeline. Varsayılan stil PSX / PS1 dönemi (Lethal Company havası); `config.env` içinde `STIL=pastel` ile oyuncak stiline geçilebilir.

```
tarif ──▶ SDXL (aday görsel) ──▶ seçim ──▶ Hunyuan3D-2.0 (şekil) ──▶ sadeleştirme ──▶ Hunyuan3D-2.1 Paint (PBR doku) ──▶ Blender ──▶ FBX / GLB
```

- Şekil: Hunyuan3D-2.0 turbo (~25 sn/model)
- Doku: Hunyuan3D-2.1 Paint, PBR (renk + metalik + pürüzlülük) (~60 sn/model)
- Çıktı: hedef üçgen sayısına indirilmiş, orijini tabanda, dokusu gömülü FBX + GLB + önizleme

> English summary: batch image-to-3D pipeline for game assets on a single 20 GB AMD RDNA3 GPU under ROCm 6.4,
> running Hunyuan3D-2.1 Paint natively (no Docker) with a chunked-attention patch so it fits in 20 GB.
> See [docs/NOTLAR.md](docs/NOTLAR.md) for the issues this works around.

## Test edilen sistem

| | |
|---|---|
| GPU | AMD Radeon RX 7900 XT 20 GB (gfx1100) |
| İşlemci | Ryzen 9 9900X (iGPU açık; scriptler ayrık kartı seçer) |
| Bellek | 32 GB RAM + 32 GB swap |
| OS | Ubuntu 24.04.5, çekirdek 7.0 (HWE) |
| ROCm | 6.4.4, `--no-dkms` (çekirdeğin kendi amdgpu sürücüsü) |
| PyTorch | 2.7.1 + ROCm 6.3 tekerleği |

Başka RDNA3 kartlarda (7900 XTX, 7800 XT…) çalışması muhtemel ama denenmedi. `config.env` içindeki `GPU_ARCH` değerini `rocminfo` çıktısına göre ayarla.

## Kurulum

Yollarda boşluk olmasın. Varsayılan çalışma klasörü `~/ai` (`config.env`).

```bash
sudo bash install/01-sistem.sh     # ROCm 6.4, swap, Blender  ->  sonra yeniden başlat
bash install/02-hunyuan20.sh       # Hunyuan3D-2.0 (şekil)
bash install/03-hunyuan21.sh       # Hunyuan3D-2.1 Paint (doku) + bellek yaması
bash install/04-gorsel.sh          # SDXL: metinden aday görsel (isteğe bağlı)
```

Toplam ~40 GB indirme. Ayrıntılar ve neden böyle yapıldığı: [docs/NOTLAR.md](docs/NOTLAR.md).

## Web arayüzü

```bash
bash ui/kisayol-kur.sh    # bir kez: uygulama menüsüne "Hunyuan3D Üretim" ekler
bash ui/baslat.sh         # ya da doğrudan başlat  ->  http://127.0.0.1:7870
```

- **Görsel seç:** model listesindeki (`config.env: MODEL_LISTESI`, örnek: `ornek/modeller.csv`) her satır için SDXL 4 aday üretir; beğendiğine tıklarsın, 3D üretim kuyruğuna girer. Tarifi değiştirip yeni aday isteyebilirsin.
- **Üret:** görselleri sürükle-bırak, üçgen sayısı ve yükseklik seç, başlat/durdur, canlı ilerleme ve log.
- **Modeller:** üretilen modeli tarayıcıda döndürerek incele, ön/arka önizleme, FBX/GLB indir, sil veya yeniden üret.

Arayüz modelleri kendisi yüklemez; arka planda `pipeline/uret.sh`'i çalıştırır, yani sekmeyi kapatsan da üretim sürer.
Yalnızca bu bilgisayardan erişilir (127.0.0.1). 3D görüntüleyici için `model-viewer` CDN'den yüklenir (internet gerekir).

## Komut satırından kullanım

```bash
cp gorsellerim/*.png ~/ai/girdi/
bash pipeline/uret.sh --ucgen 1000
```

Her görsel için `~/ai/cikti/<ad>/` altında `<ad>.fbx` (doku gömülü, Unity'ye sürükle), `<ad>.glb` ve `onizleme.png`. Dokular `DOKU_PX` (varsayılan 512) boyutuna indirilir ve GLB'de nokta filtreli (NEAREST) işaretlenir; Unity'de dokunun Filter Mode'unu Point yap.

| Seçenek | Anlamı |
|---|---|
| `--ucgen N` | Hedef üçgen sayısı (varsayılan `config.env: UCGEN`, PSX için 1000). Model listesindeki `ucgen` sütunu model başına bunu geçersiz kılar: ince/detaylı objeler (ekran kartı gibi) 1000'de çöker, 3000 ister |
| `--yukseklik M` | Modeli M metre yüksekliğe ölçekle (0 = dokunma) |
| `--girdi`, `--cikti` | Klasörleri değiştir |

- Yarıda kalırsa tekrar çalıştır; biten adımlar atlanır.
- Hunyuan3D-2.0 Gradio arayüzü açıksa önce kapat (ikisi aynı anda 20 GB'a sığmaz).
- İyi girdi: düz arka plan, obje tek başına ve tam görünür, gölgesiz düz ışık.

Tek bir hazır modele doku giydirmek için: `bash tools/doku-tek.sh model.glb gorsel.png`

## Bilinen sınırlar

- Arka yüz dokusu tahmin; ön kadar iyi değil. Bazen küçük beyaz üçgenler (UV ada boşlukları) kalıyor.
- Doku 4 görüşle üretiliyor (orijinali 6); 20 GB'a sığması için.
- Karakterler rig'siz; ince parçalar (ip, zincir, parmak) kalınlaşabilir.

## Lisanslar

Bu repo yalnızca kurulum/pipeline scriptlerini ve küçük bir fark dosyası (`patches/attn-chunked.patch`) içerir.
Hunyuan3D-2 / 2.1 kodu ve model ağırlıkları **Tencent Hunyuan 3D lisansına** tabidir ve kurulum sırasında
Tencent'in kendi depolarından indirilir; kullanım koşulları (bölge kısıtları dahil) için onların lisansını oku.
Yararlanılan topluluk çalışmaları: [yuripourre/Hunyuan3D-2-ROCm](https://github.com/yuripourre/Hunyuan3D-2-ROCm),
[manjunaths/HY3D-2.1-ROCm](https://github.com/manjunaths/HY3D-2.1-ROCm).
