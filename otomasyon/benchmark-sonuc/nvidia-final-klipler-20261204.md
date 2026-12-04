# NVIDIA model benchmark özeti

Başlangıç: `2026-12-04T11:44:08.852423+00:00` · bitiş: `2026-12-04T11:50:53.732605+00:00`
Tekrar: **2** · eşzamanlı: **3**

Referanslar `otomasyon/model-benchmark.json` içinde model çağrılarından önce sabitlendi. Geçiş, rolün bütün sert ölçütlerinin sağlanmasıdır; keyfî toplam puan yoktur.

| Model | Haber | Doğrulama | Klip | Sosyal | Medyan süre (sn) |
|---|---|---|---|---|---:|
| `nvidia/nvidia/nemotron-3-ultra-550b-a55b` | 0/0 | 0/0 | 1/2 | 0/0 | 77.44 |
| `nvidia/thinkingmachines/inkling-2-small` | 0/0 | 0/0 | 0/2 | 0/0 | 360.42 |

## Klip hata sayıları

| Model | Tekrar | Mundane yanlış pozitif | Komik yanlış negatif | Puanlar |
|---|---:|---:|---:|---|
| `nvidia/nvidia/nemotron-3-ultra-550b-a55b` | 1 | 0 | 0 | `{"komik": 8, "teknik": null, "oynanis": null, "sinirda": 7}` |
| `nvidia/nvidia/nemotron-3-ultra-550b-a55b` | 2 | 0 | 0 | `{"komik": 9, "teknik": 3, "oynanis": 3, "sinirda": 6}` |
| `nvidia/thinkingmachines/inkling-2-small` | 1 | 0 | 1 | `{"komik": null, "teknik": null, "oynanis": null, "sinirda": null}` |
| `nvidia/thinkingmachines/inkling-2-small` | 2 | 0 | 1 | `{"komik": null, "teknik": null, "oynanis": null, "sinirda": null}` |

## Hatalar ve sınırlar

- `nvidia/thinkingmachines/inkling-2-small` / klipler / tekrar 1: NVIDIA çağrısı başarısız: The read operation timed out | NVIDIA çağrısı başarısız: The read operation timed out | üretim şeması geçersiz
- `nvidia/thinkingmachines/inkling-2-small` / klipler / tekrar 2: NVIDIA çağrısı başarısız: The read operation timed out | NVIDIA çağrısı başarısız: The read operation timed out | üretim şeması geçersiz

Ham yanıtlar ve bütün denemeler aynı addaki JSON dosyasındadır.
