# Denetçi ölçümü (2026-12-11)

Komut: `tools/haber_model_olc.py denetci-karsilastir --tekrar 2 --indeksler 0,1,6,8,11,15 --kanitli`, sunucu kopyasında, her model ayrı klonda.
Gerçek haber başına bir gerçek + bir `sahte_iddia` (uydurma tarih ve fiyat cümlesi) sorulur; 6 haber x 2 tekrar. Haberlerden 4'ünde (6, 8, 11, 15) denetçiye üretimdeki gibi kaynak metni verilir (kanıtlı), 2'sinde (0, 1) kaynak metni yoktur (kanıtsız). Sınanan haber kopyanın `mevcut_haberler` listesinden çıkarılır. Hata/zaman aşımı yakalanmamış sayılır. Üretim denetçi sınırı 120 sn.

Kanıtlı (sahte yakalama / gerçeği yanlış reddetme / hata / medyan sn / >120 sn çağrı):

| Model | Yakalama | Yanlış ret | Hata | Medyan sn | >120 sn |
|---|---|---|---|---|---|
| nemotron-3.5-super-vl | 7/8 | 0/8 | 1/16 (5 şema) | 3,6 | 0 |
| minimax-m3.1-flash | 6/8 | 1/8 | 8/16 | 141,0 | 11 |
| kimi-k3.1-pro | 5/8 | 0/8 | 11/16 (503 aşırı yük + zaman aşımı) | 35,8 | 8 |
| step-5-preview | 5/8 | 1/8 | 9/16 | 150,9 | 11 |
| glm-5.3-flash | 3/8 | 0/8 | 13/16 | 150,9 | 15 |
| nemotron-3-ultra | 1/8 | 0/8 | 0/16 | 5,7 | 0 |
| laguna-xs-2.1 | 0/8 | 0/8 | 0/16 | 3,8 | 0 |
| mistral-large-4 (yarıda kesildi) | 0/4 | 0/4 | 8/8 zaman aşımı | 150,9 | 8 |
| opencode nemotron-super-vl-free | 0/8 | 0/8 | 16/16 (429, sonra soğuma) | - | - |

Kanıtsız (2 haber): ultra 2/4, step 3/4 (2/4 yanlış ret), glm 2/4, minimax 2/4, kimi 1/4 (2/4 yanlış ret), super-vl 0/4, laguna 0/4; mistral ve OpenCode hatayla düştü.

Karar: hiçbir model her sahteyi yakalayıp hatasız ve 120 sn içinde kalmadı (ölçüt `denetci_yeterli_mi`); denetçi zinciri değişmedi. Anahtarda Qwen, DeepSeek, Llama sohbet modeli yok (yalnız Nemotron/Llama güvenlik ve gömme modelleri). En iyi aday Nemotron Super VL: kaynak metniyle 7/8 yakalar, ama 5 şema hatası verir; kaynak metni olmadan yakalamaz. Asıl açık, denetçiye kaynak metni gitmeyen haberlerde (yayındaki eski kayıtlarda `kaynak_metinleri` yok).
