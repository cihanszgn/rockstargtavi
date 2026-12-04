# NVIDIA model benchmark özeti

Başlangıç: `2026-12-04T11:28:14.697572+00:00` · bitiş: `2026-12-04T11:32:17.181178+00:00`
Tekrar: **2** · eşzamanlı: **3**

Referanslar `otomasyon/model-benchmark.json` içinde model çağrılarından önce sabitlendi. Geçiş, rolün bütün sert ölçütlerinin sağlanmasıdır; keyfî toplam puan yoktur.

| Model | Haber | Doğrulama | Klip | Sosyal | Medyan süre (sn) |
|---|---|---|---|---|---:|
| `nvidia/thinkingmachines/inkling-2-small` | 2/2 | 0/0 | 0/0 | 0/0 | 167.05 |
| `nvidia/nvidia/nemotron-3.5-super-vl-120b-a12b` | 0/2 | 0/0 | 0/0 | 0/0 | 88.45 |
| `nvidia/moonshotai/kimi-k3.1-pro` | 2/2 | 0/0 | 0/0 | 0/0 | 132.19 |

## Klip hata sayıları

| Model | Tekrar | Mundane yanlış pozitif | Komik yanlış negatif | Puanlar |
|---|---:|---:|---:|---|

## Hatalar ve sınırlar

- `nvidia/moonshotai/kimi-k3.1-pro` / haber / tekrar 1: NVIDIA HTTP 503: {"message":"router policy class \"default\" queue max_wait_ms limit reached (current=15005, limit=15000)","type":"Overloaded","code":503,"details":{"policy_class":"default","limit_kind":"max_wait_ms","current":15005,"limit":15000}}
- `nvidia/nvidia/nemotron-3.5-super-vl-120b-a12b` / haber / tekrar 2: NVIDIA boş metin yanıtı döndürdü | NVIDIA boş metin yanıtı döndürdü

Ham yanıtlar ve bütün denemeler aynı addaki JSON dosyasındadır.
