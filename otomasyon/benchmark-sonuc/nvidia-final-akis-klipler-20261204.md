# NVIDIA model benchmark özeti

Başlangıç: `2026-12-04T14:28:14.278531+00:00` · bitiş: `2026-12-04T14:32:40.037439+00:00`
Tekrar: **2** · eşzamanlı: **2**

Referanslar `otomasyon/model-benchmark.json` içinde model çağrılarından önce sabitlendi. Geçiş, rolün bütün sert ölçütlerinin sağlanmasıdır; keyfî toplam puan yoktur.

| Model | Haber | Doğrulama | Klip | Sosyal | Medyan süre (sn) |
|---|---|---|---|---|---:|
| `nvidia/nvidia/nemotron-3.5-super-vl-120b-a12b` | 0/0 | 0/0 | 1/2 | 0/0 | 68.08 |
| `nvidia/minimaxai/minimax-m3.1-flash` | 0/0 | 0/0 | 0/2 | 0/0 | 197.45 |

## Klip hata sayıları

| Model | Tekrar | Mundane yanlış pozitif | Komik yanlış negatif | Puanlar |
|---|---:|---:|---:|---|
| `nvidia/minimaxai/minimax-m3.1-flash` | 1 | 0 | 1 | `{"komik": 7, "teknik": 3, "oynanis": 3, "sinirda": 8}` |
| `nvidia/minimaxai/minimax-m3.1-flash` | 2 | 0 | 0 | `{"komik": 8, "teknik": 3, "oynanis": 3, "sinirda": 8}` |
| `nvidia/nvidia/nemotron-3.5-super-vl-120b-a12b` | 1 | 0 | 1 | `{"komik": null, "teknik": null, "oynanis": null, "sinirda": null}` |
| `nvidia/nvidia/nemotron-3.5-super-vl-120b-a12b` | 2 | 0 | 0 | `{"komik": 8, "teknik": 3, "oynanis": 4, "sinirda": 7}` |

## Hatalar ve sınırlar

- `nvidia/nvidia/nemotron-3.5-super-vl-120b-a12b` / klipler / tekrar 1: NVIDIA HTTP 502: {"type":"about:blank","title":"Bad Gateway","status":502,"detail":"Upstream request failed."} | üretim şeması geçersiz

Ham yanıtlar ve bütün denemeler aynı addaki JSON dosyasındadır.
