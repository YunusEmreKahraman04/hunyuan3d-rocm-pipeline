# Teknik notlar: neyi neden böyle yaptık

## ROCm: `--no-dkms`
Ubuntu 24.04.5 HWE çekirdeği (7.0) ile geliyor; ROCm 6.4'ün `amdgpu-dkms` modülü bu çekirdekte derlenmiyor.
ROCm kullanıcı alanı, çekirdeğin kendi amdgpu sürücüsüyle sorunsuz çalışıyor. Yan etkisi: Secure Boot'u
kapatmaya gerek yok; `dkms status` boş çıkar (beklenen).

## Hunyuan3D-2-ROCm: resmi Tencent reposu
Script, Hunyuan3D-2 için bir fork'a işaret ediyordu; fork erişilemez olunca `git clone` GitHub kullanıcı adı
soruyor. `install/02` resmi `Tencent-Hunyuan/Hunyuan3D-2` reposuna çeviriyor; ROCm yamaları zaten scriptlerin içinde.
Ayrıca: `run.sh` `--no-multiview` kabul etmiyor (gradio_app hata verir).

## Hunyuan3D-2.1 Paint: Docker değil, yerel ROCm 6.4
Önerilen yol `rocm/pytorch:rocm7.1 ... pytorch_release_2.9.1` Docker imajıydı. Bu sistemde doku diffusion
adımı başlar başlamaz GPU kilitleniyor (`ring gfx_0.0.0 timeout`, GPU reset, ekran donuyor). Denenenler:
- Uyku engelleme: ilgisiz (uyku hiç olmamıştı, donmayı uyku sanmıştık).
- Monitörü iGPU'ya almak: değişmedi.
- `TORCH_ROCM_AOTRITON_ENABLE_EXPERIMENTAL=1`: değişmedi (kaldırıldı).

Aynı kod sistemdeki ROCm 6.4 + PyTorch 2.7.1 ile (2.0'ın çalıştığı yığın) kilitlenmeden çalışıyor.
Gerekli küçük uyumlar (`install/03`):
- `setuptools<80` — `lightning_fabric` hâlâ `pkg_resources` istiyor.
- `bpy` (Blender Python modülü) yalnızca Python 3.11'de; import isteğe bağlı yapıldı, OBJ→GLB'yi sistem Blender'ı yapıyor.
- `basicsr` → `degradations.py` değiştirildi (yeni torchvision'da `functional_tensor` yok).
- custom_rasterizer: hipify + `setup.py` kaynak adları.

## 20 GB VRAM: attention parçalama yaması
2.1 Paint'in çoklu görüş attention'ı tek seferde ~5.6 GB'lık skor matrisi istiyor; 4 görüşte bile
20 GB'ı aşıyor. RDNA3'te PyTorch SDPA bellek-verimli çekirdeğe düşmüyor (matematik yolu tüm matrisi oluşturuyor).
`patches/attn-chunked.patch`, `process_attention_base` içinde sorguyu parçalara bölüyor; parça boyu skor matrisi
~1 GB'ı geçmeyecek şekilde otomatik. Sonuç matematiksel olarak aynı.

Dikkat: diffusers bu dosyayı repodaki `hy3dpaint/hunyuanpaintpbr` klasöründen değil, **Hugging Face'ten inen model
klasöründen** (`hunyuan3d-paintpbr-v2-1/unet/attn_processor.py`) yüklüyor. Bu yüzden `install/03`, HF önbelleğine
sembolik bağlardan oluşan bir `model-local/` kopyası kurup yamayı orada uyguluyor; `pipeline/doku.py`
`snapshot_download`'ı bu klasöre yönlendiriyor. `HF_MODULES_CACHE` da ayrı tutuluyor.

## Pipeline sırası: önce sadeleştir, sonra doku
İlk sürüm 40k yüzlü modele doku verip sonra Blender'da 3000 üçgene indiriyordu; Decimate UV dikişlerini
birleştirdiği için arka yüzde beyaz yırtıklar oluşuyordu. Şimdi şekil aşamasında hedef üçgene inilip doku doğrudan
low-poly modele çiziliyor. 2.1'in kendi remesh adımı yalnızca 40k yüzü aşan modelleri sadeleştiriyor, low-poly'ye dokunmuyor.

## Süreler (RX 7900 XT)
| Aşama | Süre |
|---|---|
| Şekil (2.0 turbo, 5 adım, octree 256) | ~25 sn |
| Doku (2.1, 4 görüş, 512) | ~60 sn (3k üçgen), ~6 dk (380k üçgen) |
| Blender temizlik + dışa aktarma | birkaç sn |
