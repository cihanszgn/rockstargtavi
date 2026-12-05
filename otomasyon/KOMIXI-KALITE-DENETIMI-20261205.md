# Komixi kalite kapıları — kuru denetim, 2026-12-05

Kaynak: Cio'nun yerel dosyaları (`komixi-teshis/REPORT.md`, `frames/*/analysis.json`, son MP4/paketler, `sosyal/gonderilenler.json`). Hiçbir video yüklenmedi veya yayımlanmadı. Aşağıdaki canlı çağrılar yalnız metin değerlendirmesidir.

## Uygulanan kapılar

- Son MP4: her 0,5 sn YuNet; kamera düzeninde kamera paneli, tek düzende bütün kare. Yüzlü örnek oranı en az %80; yüzlü örneklerde ortanca yüz kutusu alanı bütün son tuvalin en az %1'i. Alan panel alanına değil bütün 9:16 tuvale bölünür. 1080×1920 tuvalde %1 yaklaşık 20.736 piksel, kare yüz için 144×144 pikseldir.
- %1 eşiği: teşhiste iyi kamera düzenleri Hype/Tolunay/Wtcn'de %1,35–1,49; Eraycan'da bütün karelerde yüz bulunmasına rağmen yalnız %0,36–0,56 (yaklaşık 87×87 ve 108×108 kare eşdeğeri). Bu iki Eraycan red kararı yüz yokluğu değil küçük yüz nedeniyledir. Eşik ilk kalibrasyondur; yayıncı kimliği tanımaz, YuNet yüz varlığını ölçer. Oyun karakteri gibi bir yüzün yayıncı olduğunu tek başına kanıtlamaz.
- İki farklı aileden en az 7/10; espri/kurulum alıntıları bildirilen zamanın dökümünde normalleştirilmiş ≥0,85 benzerlikle bulunmalı. Espri son kesitte, kurulum ilk 3 sn içinde olmalı. Geç kurulum yeniden kesilmeden geçmez. Eksik döküm, uydurma alıntı veya tek güçlü oy yeterli değildir.
- 180 sn çağrı üst sınırı; 429/kota 60 dk, 5xx/zaman aşımı/diğer çağrı hataları 15 dk sağlık beklemesi. Sıra son başarılı çağrıya göre değişir. İki model yanıt veremezse o tur onay yok; geçici red sonraki tur yeniden denenebilir.
- İstanbul günü açık/gizli Komixi YouTube Shorts toplamı ≤2. Önce 0,65 × jüri ortalaması × 10 + 0,35 × sohbet puanı. Mevcut açık 2 sınırı ve saat/aralık kuralları kullanılır; gizli eski 8 sınırı 2'ye iner, ortak sayaç karışık yüklemeleri de sınırlar.

## Canlı model çağrıları

Komut: `py "$env:TEMP\komixi-juri-probes.py"`. Mevcut NVIDIA sağlayıcısı/kimliği; aynı kısa döküm, JSON yanıt, her çağrı 180 sn ve tek ağ denemesi. Çıktı:

```text
nvidia/nemotron-3-ultra-550b-a55b: OK, 4.16 sn
{"puan": 7, "alinti": "Sonuç Kongo çıktı", "espri_sn": 2, "kurulum_alintisi": "Türkiye doğsun diye dua ettim", "kurulum_sn": 0, "gerekce": "beklenmeyen ülke"}
moonshotai/kimi-k3.1-pro: HATA, 15.66 sn
python.exe (1): NVIDIA HTTP 503: {"message":"router policy class \"default\" queue max_wait_ms limit reached (current=15000, limit=15000)","type":"Overloaded","code":503,"details":{"policy_class":"default","limit_kind":"max_wait_ms","current":15000,"limit":15000}}
stepfun-ai/step-5-preview: OK, 88.16 sn
{"puan":7,"alinti":"Sonuç Kongo çıktı","espri_sn":2,"kurulum_alintisi":"Türkiye doğsun diye dua ettim","kurulum_sn":0,"gerekce":"beklenmeyen ve absürt sonuç"}
minimaxai/minimax-m3.1-flash: OK, 16.69 sn
{"puan":6,"alinti":"Sonuç Kongo çıktı","espri_sn":2,"kurulum_alintisi":"Türkiye doğsun diye dua ettim","kurulum_sn":0,"gerekce":"Beklenmeyen ülke seçimi sürpriz yaratıyor; espri kısa ve anlaşılır."}
z-ai/glm-5.3-flash: OK, 114.62 sn
{"puan":6,"alinti":"Sonuç Kongo çıktı","espri_sn":2,"kurulum_alintisi":"Türkiye doğsun diye dua ettim","kurulum_sn":0,"gerekce":"dua kurulumuyla vatansever beklenti kuruluyor, beklenmedik ülke sonuçla kırılıyor; ters köşe yapısı sağlam ama tek katmanlı ve sade bir espri"}
```

Nemotron, MiniMax, Step ve GLM `juri` rolüne alındı. Kimi 503 nedeniyle alınmadı. MiniMax/GLM'nin bu örneğe 6 vermesi çağrı sağlığını bozmaz, o oy onay sayılmaz. Bu küçük örnek erişim/yanıt biçimi kontrolüdür; kapsamlı komedi kalite kıyaslaması değildir.
OpenCode `opencode/deepseek-v4.1-flash-free` ve `opencode/big-pickle` canlı çağrısı yapılmadı: görev öncesi ortak kota panosu `opencode/opencode/* DOLU` ve `Free usage limit reached` bildiriyordu (2026-12-05 15:16'ya kadar). Kota hatası içerik oyu sayılmadı. Yasaklı Anthropic/Claude/cliproxy veya Codex 6.2 modeli kullanılmadı.

## Teşhisteki 10 son MP4

Komut: `py "$env:TEMP\komixi-real-gate.py"`; optimize edilmiş toplu YuNet ile tekrar çalıştırıldı. Çıkış: `Gercek kapi cikis kodu: 0`. Tek paket için tekrarlanabilir salt okunur komut: `py tools/klip_gorunurluk.py C:\Cihan.Ai\.scratch\yayin-klip\cikti\<yayın>\klip-01.json`.

| Son paket | Yüzlü / örnek | Yüz oranı | Ortanca yüz alanı / tuval | Görünürlük | Başarısız eşik |
|---|---:|---:|---:|---|---|
| eraycan-20261128-7d56d312_klip-01 | 63/63 | 100.0000% | 0.3632% | RED | alan < %1 |
| eraycan-20261128-7d56d312_klip-02 | 57/57 | 100.0000% | 0.5624% | RED | alan < %1 |
| eraycan-20261128-7d56d312_klip-03 | 59/88 | 67.0455% | 1.8932% | RED | oran < %80 |
| hype-20261128-a6812caa_klip-01 | 60/60 | 100.0000% | 1.4928% | KABUL | — |
| jahrein-20261202-01a23787_klip-01 | 1/110 | 0.9091% | 0.0920% | RED | oran < %80, alan < %1 |
| jahrein-20261202-01a23787_klip-02 | 49/110 | 44.5455% | 1.6809% | RED | oran < %80 |
| kemalcan-parlak-20261128-3L7RegR3_klip-01 | 56/96 | 58.3333% | 5.7913% | RED | oran < %80 |
| rraenee-20261123-d15af8e8_klip-01 | 33/53 | 62.2642% | 0.0572% | RED | oran < %80, alan < %1 |
| tolunay-oren-20261127-52kRfZp8_klip-01 | 74/74 | 100.0000% | 1.4158% | KABUL | — |
| wtcn-20261130-01a22e0c_klip-01 | 104/104 | 100.0000% | 1.3478% | KABUL | — |

Komut sonucu: 3 görünürlük kabulü, 7 görünürlük reddi. Önceki teşhisin daha seyrek örneklemesiyle oranlar birebir aynı değildir; burada doğrudan son render her 0,5 saniyede örneklenir. Bu 10 eski pakette zamanlı `dokum_cumleleri` bulunmadığından jüri kapısı `zamanli_dokum_yok` ile kapanır; görünürlük kabulü tek başına paylaşım izni değildir.

## Son 15 yükleme ve eski 9 açık yükleme

Komut: `py "$env:TEMP\komixi-retro.py"`. Son 15: `hesap=klip`, `durum=tamam` kayıtları zamana göre; buna REPORT 1.4'teki 9 eski açık video eklendi. Toplam 24. Salt okunur kuru denetim; yeni model çağrısı veya yayın yok. 23 yerel son MP4 ölçüldü. En yeni Jahrein paketi hem çıktı envanterinde hem manifestin işaret ettiği konumda bulunamadı; görünürlüğü ölçülmedi.
Jüri sütunu geçmişte kaydedilmiş bağımsız oyların yeniden doğrulanmasıdır. Eski paketlerde zamanlı cümleler ve iki bağımsız kanıtlı oy yok; kayıtlar yeni kapıdan geçmez. Bu, videoların hepsine "komik değil" hükmü verildiği anlamına gelmez. Düz metin mevcut olsa bile zamanı ve iki aile oyunu sonradan uydurmadık. Yeniden değerlendirme için zamanlı döküm çıkarılıp canlı jüri kuru çalıştırılmalıdır.

| Grup | Paket / YouTube kimliği | Yüzlü / örnek | Yüz oranı | Ortanca alan | Yeni kapı sonucu / neden |
|---|---|---:|---:|---:|---|
| son 15 | jahrein-20261129-01a22873-klip-01 / tRcD7W5cUM4 | ölçülmedi | — | — | RED: yerel paket yok; görünürlük belirsiz; iki zamanlı/kanıtlı aile oyu yok |
| son 15 | wtcn-20261128-d56a002b-klip-03 / MTE5pWI5EHs | 8/57 | 14.04% | 0.1522% | RED: görünürlük: yüz oranı <%80, yüz alanı <%1; iki zamanlı/kanıtlı aile oyu yok |
| son 15 | jahrein-20261129-16ba9316-klip-02 / X03UUtOlSFQ | 100/104 | 96.15% | 0.8721% | RED: görünürlük: yüz alanı <%1; iki zamanlı/kanıtlı aile oyu yok |
| son 15 | kemalcan-parlak-20261129-d59c7c93-klip-02 / dgzeNK9Fsks | 56/68 | 82.35% | 3.9750% | RED: iki zamanlı/kanıtlı aile oyu yok |
| son 15 | tolunay-oren-20261129-ab99631b-klip-02 / lJdMH14Bf9g | 99/99 | 100.00% | 1.8400% | RED: iki zamanlı/kanıtlı aile oyu yok |
| son 15 | tolunay-oren-20261129-ab99631b-klip-03 / G2gzW--nFQA | 46/68 | 67.65% | 0.5916% | RED: görünürlük: yüz oranı <%80, yüz alanı <%1; iki zamanlı/kanıtlı aile oyu yok |
| son 15 | eraycan-20261128-7d56d312-klip-01 / U8CdHe6Chus | 63/63 | 100.00% | 0.3632% | RED: görünürlük: yüz alanı <%1; iki zamanlı/kanıtlı aile oyu yok |
| son 15 | eraycan-20261128-7d56d312-klip-02 / 258S3vEiXSo | 57/57 | 100.00% | 0.5624% | RED: görünürlük: yüz alanı <%1; iki zamanlı/kanıtlı aile oyu yok |
| son 15 | kemalcan-parlak-20261128-3L7RegR3-klip-01 / OoZwkszra10 | 56/96 | 58.33% | 5.7913% | RED: görünürlük: yüz oranı <%80; iki zamanlı/kanıtlı aile oyu yok |
| son 15 | tolunay-oren-20261123-sK6cOjVt-klip-02 / mtQ0GS25BIE | 90/90 | 100.00% | 1.3486% | RED: iki zamanlı/kanıtlı aile oyu yok |
| son 15 | eraycan-20261122-RfeN-mLv-klip-03 / -F8Q0_huyCU | 42/42 | 100.00% | 1.6444% | RED: iki zamanlı/kanıtlı aile oyu yok |
| son 15 | tolunay-oren-20261127-52kRfZp8-klip-03 / oNRfhMDu3XE | 68/69 | 98.55% | 1.5985% | RED: iki zamanlı/kanıtlı aile oyu yok |
| son 15 | tolunay-oren-20261127-a4ca3092-klip-02 / iWRPORY5MZw | 93/93 | 100.00% | 1.5049% | RED: iki zamanlı/kanıtlı aile oyu yok |
| son 15 | tolunay-oren-20261126-bf631e29-klip-02 / Vo1mhrfdTRA | 39/39 | 100.00% | 0.2524% | RED: görünürlük: yüz alanı <%1; iki zamanlı/kanıtlı aile oyu yok |
| son 15 | tolunay-oren-20261126-tkm0Pz-j-klip-02 / CCx8vC6URQM | 118/118 | 100.00% | 1.5558% | RED: iki zamanlı/kanıtlı aile oyu yok |
| eski açık | hype-20261118-bb86dc1f-klip-01 / NulBTJrD-_U | 110/110 | 100.00% | 1.5504% | RED: iki zamanlı/kanıtlı aile oyu yok |
| eski açık | hype-20261118-bb86dc1f-klip-03 / 13uj-K8oJA0 | 110/110 | 100.00% | 1.3449% | RED: iki zamanlı/kanıtlı aile oyu yok |
| eski açık | wtcn-20261119-e0ca1c15-canli-03 / s2z3QsNWrJc | 110/110 | 100.00% | 1.0350% | RED: iki zamanlı/kanıtlı aile oyu yok |
| eski açık | wtcn-20261119-e0ca1c15-canli-01 / nzv-gykjUbM | 104/104 | 100.00% | 1.5524% | RED: iki zamanlı/kanıtlı aile oyu yok |
| eski açık | eraycan-20261119-aea421a4-canli-01 / rAG5wryiHnk | 109/110 | 99.09% | 0.3849% | RED: görünürlük: yüz alanı <%1; iki zamanlı/kanıtlı aile oyu yok |
| eski açık | kemalcan-parlak-20261115-9ae47b40-klip-02 / HT4STVMhhr8 | 110/110 | 100.00% | 0.8644% | RED: görünürlük: yüz alanı <%1; iki zamanlı/kanıtlı aile oyu yok |
| eski açık | kemalcan-parlak-20261115-9ae47b40-klip-01 / SeL2HCi9284 | 106/110 | 96.36% | 1.5538% | RED: iki zamanlı/kanıtlı aile oyu yok |
| eski açık | eraycan-20261112-d38999bc-klip-01 / yoLbUER4dTk | 84/84 | 100.00% | 1.3953% | RED: iki zamanlı/kanıtlı aile oyu yok |
| eski açık | wtcn-20261117-6bbe5c53-klip-03 / AvTUSOXFbqc | 100/110 | 90.91% | 2.6610% | RED: iki zamanlı/kanıtlı aile oyu yok |

Çıktı özeti: 24 kayıt, 23 ölçülmüş video, 9 görünürlük reddi, 24/24 yeni jüri kanıtı eksik.

## Test çıktıları

```text
py -m pytest tests/test_klip_kalite.py -q --tb=short
22 passed in 0.61s

py -m pytest tests -q -k "klip" --tb=short
863 passed, 550 deselected, 59 subtests passed in 88.55s (0:01:28)
```

Son geçici-jüri yeniden deneme düzeltmesinden sonra aynı tam komut tekrar çalıştırıldı:

```text
py -m pytest tests -q -k "klip" --tb=short
864 passed, 550 deselected, 59 subtests passed in 80.07s (0:01:20)
Klip testleri cikis kodu: 0
```

Yeni testler sentetik karelerde %80/%1 sınırlarını, yalnız kamera panelinin taranmasını, bozuk MP4'ü, uydurma/yanlış zamanlı alıntıları, geç kurulumu, bağımsız aile koşulunu, kota/zaman aşımında beklemeyi, İstanbul gece yarısını, eski onayın engellenmesini ve onay/yükleme yollarının dosya aktarımından önce kapanmasını kapsar. Geçici jüri kesintisi yeniden denenir; Cio'nun elle geri çektiği klip yeniden onaylanmaz.

## Ham kanıt dosyaları

Yerel geçici klasör: `C:\Users\cihan\AppData\Local\Temp`. `komixi-juri-probes.json`, `komixi-gate-results.json` (MP4 SHA-256 dahil), `komixi-retro-results.json`, `komixi-tests-final.txt`. Üretim manifesti ve gönderilenler bu denetimde değiştirilmedi.
