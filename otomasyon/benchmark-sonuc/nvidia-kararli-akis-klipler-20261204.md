# NVIDIA model benchmark özeti

Başlangıç: `2026-12-04T14:33:48.642569+00:00` · bitiş: `2026-12-04T14:38:11.924744+00:00`
Tekrar: **3** · eşzamanlı: **2**

Referanslar `otomasyon/model-benchmark.json` içinde model çağrılarından önce sabitlendi. Geçiş, rolün bütün sert ölçütlerinin sağlanmasıdır; keyfî toplam puan yoktur.

| Model | Haber | Doğrulama | Klip | Sosyal | Medyan süre (sn) |
|---|---|---|---|---|---:|
| `nvidia/nvidia/nemotron-3.5-super-vl-120b-a12b` | 0/0 | 0/0 | 0/3 | 0/0 | 62.59 |
| `nvidia/nvidia/nemotron-3-ultra-550b-a55b` | 0/0 | 0/0 | 2/3 | 0/0 | 79.12 |

## Klip hata sayıları

| Model | Tekrar | Mundane yanlış pozitif | Komik yanlış negatif | Puanlar |
|---|---:|---:|---:|---|
| `nvidia/nvidia/nemotron-3-ultra-550b-a55b` | 1 | 0 | 0 | `{"komik": 8, "teknik": 3, "oynanis": 3, "sinirda": 7}` |
| `nvidia/nvidia/nemotron-3-ultra-550b-a55b` | 2 | 0 | 1 | `{"komik": 7, "teknik": null, "oynanis": null, "sinirda": 7}` |
| `nvidia/nvidia/nemotron-3-ultra-550b-a55b` | 3 | 0 | 0 | `{"komik": 8, "teknik": 3, "oynanis": 4, "sinirda": 7}` |
| `nvidia/nvidia/nemotron-3.5-super-vl-120b-a12b` | 1 | 0 | 1 | `{"komik": 7, "teknik": 3, "oynanis": 4, "sinirda": 6}` |
| `nvidia/nvidia/nemotron-3.5-super-vl-120b-a12b` | 2 | 0 | 1 | `{"komik": 7, "teknik": 3, "oynanis": 4, "sinirda": 4}` |
| `nvidia/nvidia/nemotron-3.5-super-vl-120b-a12b` | 3 | 0 | 1 | `{"komik": 7, "teknik": 3, "oynanis": 4, "sinirda": 7}` |

## Hatalar ve sınırlar

Taşıyıcı hatası veya şema dışı sonuç yok.

Ham yanıtlar ve bütün denemeler aynı addaki JSON dosyasındadır.
