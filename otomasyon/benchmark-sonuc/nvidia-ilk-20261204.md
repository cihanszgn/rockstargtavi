# NVIDIA model benchmark özeti

Başlangıç: `2026-12-04T10:54:27.188840+00:00` · bitiş: `2026-12-04T11:22:26.815180+00:00`
Tekrar: **1** · eşzamanlı: **3**

Referanslar `otomasyon/model-benchmark.json` içinde model çağrılarından önce sabitlendi. Geçiş, rolün bütün sert ölçütlerinin sağlanmasıdır; keyfî toplam puan yoktur.

| Model | Haber | Doğrulama | Klip | Sosyal | Medyan süre (sn) |
|---|---|---|---|---|---:|
| `nvidia/thinkingmachines/inkling-2-small` | 1/1 | 1/1 | 0/1 | 1/1 | 139.25 |
| `nvidia/nvidia/nemotron-3.5-bolt-e4b` | 0/1 | 1/1 | 0/1 | 1/1 | 1.69 |
| `nvidia/moonshotai/kimi-k3.1-pro` | 1/1 | 0/1 | 0/1 | 0/1 | 15.69 |
| `nvidia/minimaxai/minimax-m3.1-flash` | 0/1 | 1/1 | 0/1 | 1/1 | 153.31 |
| `nvidia/nvidia/nemotron-3.5-super-vl-120b-a12b` | 1/1 | 1/1 | 0/1 | 0/1 | 73.88 |
| `nvidia/mistralai/mistral-large-4-1t-a52b` | 0/1 | 1/1 | 0/1 | 0/1 | 360.28 |
| `nvidia/stepfun-ai/step-5-preview` | 0/1 | 1/1 | 0/1 | 1/1 | 208.73 |
| `nvidia/z-ai/glm-5.3-flash` | 0/1 | 1/1 | 0/1 | 0/1 | 356.30 |
| `nvidia/nvidia/nemotron-3.5-lightning-30b-a3b` | 0/1 | 0/1 | 0/1 | 1/1 | 54.81 |
| `nvidia/poolside/laguna-xs-2.1` | 0/1 | 1/1 | 0/1 | 0/1 | 2.64 |
| `nvidia/nvidia/nemotron-3-ultra-550b-a55b` | 0/1 | 1/1 | 1/1 | 0/1 | 85.16 |
| `nvidia/nvidia/nemotron-3-nano-omni-30b-a3b-reasoning` | 0/1 | 1/1 | 0/1 | 1/1 | 74.34 |

## Klip hata sayıları

| Model | Tekrar | Mundane yanlış pozitif | Komik yanlış negatif | Puanlar |
|---|---:|---:|---:|---|
| `nvidia/minimaxai/minimax-m3.1-flash` | 1 | 0 | 1 | `{"komik": null, "teknik": null, "oynanis": null, "sinirda": null}` |
| `nvidia/mistralai/mistral-large-4-1t-a52b` | 1 | 0 | 1 | `{"komik": null, "teknik": null, "oynanis": null, "sinirda": null}` |
| `nvidia/moonshotai/kimi-k3.1-pro` | 1 | 0 | 1 | `{"komik": null, "teknik": null, "oynanis": null, "sinirda": null}` |
| `nvidia/nvidia/nemotron-3-nano-omni-30b-a3b-reasoning` | 1 | 0 | 1 | `{"komik": null, "teknik": null, "oynanis": null, "sinirda": null}` |
| `nvidia/nvidia/nemotron-3-ultra-550b-a55b` | 1 | 0 | 0 | `{"komik": 8, "teknik": 3, "oynanis": 3, "sinirda": 7}` |
| `nvidia/nvidia/nemotron-3.5-bolt-e4b` | 1 | 0 | 1 | `{"komik": null, "teknik": null, "oynanis": null, "sinirda": null}` |
| `nvidia/nvidia/nemotron-3.5-lightning-30b-a3b` | 1 | 0 | 1 | `{"komik": null, "teknik": null, "oynanis": null, "sinirda": null}` |
| `nvidia/nvidia/nemotron-3.5-super-vl-120b-a12b` | 1 | 0 | 1 | `{"komik": null, "teknik": null, "oynanis": null, "sinirda": null}` |
| `nvidia/poolside/laguna-xs-2.1` | 1 | 0 | 1 | `{"komik": null, "teknik": null, "oynanis": null, "sinirda": null}` |
| `nvidia/stepfun-ai/step-5-preview` | 1 | 0 | 1 | `{"komik": null, "teknik": null, "oynanis": null, "sinirda": null}` |
| `nvidia/thinkingmachines/inkling-2-small` | 1 | 0 | 0 | `{"komik": 8, "teknik": 3, "oynanis": 3, "sinirda": 8}` |
| `nvidia/z-ai/glm-5.3-flash` | 1 | 0 | 1 | `{"komik": null, "teknik": null, "oynanis": null, "sinirda": null}` |

## Hatalar ve sınırlar

- `nvidia/minimaxai/minimax-m3.1-flash` / klipler / tekrar 1: üretim şeması geçersiz
- `nvidia/mistralai/mistral-large-4-1t-a52b` / haber / tekrar 1: NVIDIA çağrısı başarısız: The read operation timed out | NVIDIA çağrısı başarısız: The read operation timed out
- `nvidia/mistralai/mistral-large-4-1t-a52b` / klipler / tekrar 1: NVIDIA çağrısı başarısız: The read operation timed out | NVIDIA çağrısı başarısız: The read operation timed out | üretim şeması geçersiz
- `nvidia/mistralai/mistral-large-4-1t-a52b` / sosyal / tekrar 1: NVIDIA çağrısı başarısız: The read operation timed out | NVIDIA çağrısı başarısız: The read operation timed out
- `nvidia/moonshotai/kimi-k3.1-pro` / dogrulama / tekrar 1: NVIDIA HTTP 503: {"message":"Service temporarily overloaded","type":"Overloaded","code":503} | NVIDIA HTTP 503: {"message":"router policy class \"default\" queue max_wait_ms limit reached (current=15001, limit=15000)","type":"Overloaded","code":503,"details":{"policy_class":"default","limit_kind":"max_wait_ms","current":15001,"limit":15000}}
- `nvidia/moonshotai/kimi-k3.1-pro` / haber / tekrar 1: NVIDIA HTTP 503: {"message":"router policy class \"default\" queue max_wait_ms limit reached (current=15001, limit=15000)","type":"Overloaded","code":503,"details":{"policy_class":"default","limit_kind":"max_wait_ms","current":15001,"limit":15000}}
- `nvidia/moonshotai/kimi-k3.1-pro` / klipler / tekrar 1: NVIDIA HTTP 503: {"message":"Service temporarily overloaded","type":"Overloaded","code":503} | NVIDIA HTTP 503: {"message":"router policy class \"default\" queue max_wait_ms limit reached (current=15000, limit=15000)","type":"Overloaded","code":503,"details":{"policy_class":"default","limit_kind":"max_wait_ms","current":15000,"limit":15000}} | üretim şeması geçersiz
- `nvidia/moonshotai/kimi-k3.1-pro` / sosyal / tekrar 1: NVIDIA HTTP 429: {"status":429,"title":"Too Many Requests"} | NVIDIA HTTP 429: {"status":429,"title":"Too Many Requests"}
- `nvidia/nvidia/nemotron-3-nano-omni-30b-a3b-reasoning` / haber / tekrar 1: NVIDIA boş metin yanıtı döndürdü
- `nvidia/nvidia/nemotron-3-nano-omni-30b-a3b-reasoning` / klipler / tekrar 1: NVIDIA boş metin yanıtı döndürdü | NVIDIA boş metin yanıtı döndürdü | üretim şeması geçersiz
- `nvidia/nvidia/nemotron-3-ultra-550b-a55b` / klipler / tekrar 1: NVIDIA HTTP 429: {"status":429,"title":"Too Many Requests"}
- `nvidia/nvidia/nemotron-3-ultra-550b-a55b` / sosyal / tekrar 1: NVIDIA boş metin yanıtı döndürdü
- `nvidia/nvidia/nemotron-3.5-bolt-e4b` / klipler / tekrar 1: üretim şeması geçersiz
- `nvidia/nvidia/nemotron-3.5-lightning-30b-a3b` / dogrulama / tekrar 1: NVIDIA boş metin yanıtı döndürdü
- `nvidia/nvidia/nemotron-3.5-lightning-30b-a3b` / haber / tekrar 1: NVIDIA boş metin yanıtı döndürdü | NVIDIA boş metin yanıtı döndürdü
- `nvidia/nvidia/nemotron-3.5-lightning-30b-a3b` / klipler / tekrar 1: NVIDIA boş metin yanıtı döndürdü | NVIDIA boş metin yanıtı döndürdü | üretim şeması geçersiz
- `nvidia/nvidia/nemotron-3.5-lightning-30b-a3b` / sosyal / tekrar 1: NVIDIA boş metin yanıtı döndürdü
- `nvidia/nvidia/nemotron-3.5-super-vl-120b-a12b` / klipler / tekrar 1: NVIDIA boş metin yanıtı döndürdü | NVIDIA boş metin yanıtı döndürdü | üretim şeması geçersiz
- `nvidia/nvidia/nemotron-3.5-super-vl-120b-a12b` / sosyal / tekrar 1: NVIDIA boş metin yanıtı döndürdü | NVIDIA boş metin yanıtı döndürdü
- `nvidia/poolside/laguna-xs-2.1` / klipler / tekrar 1: üretim şeması geçersiz
- `nvidia/stepfun-ai/step-5-preview` / haber / tekrar 1: NVIDIA boş metin yanıtı döndürdü
- `nvidia/stepfun-ai/step-5-preview` / klipler / tekrar 1: NVIDIA boş metin yanıtı döndürdü | NVIDIA boş metin yanıtı döndürdü | üretim şeması geçersiz
- `nvidia/z-ai/glm-5.3-flash` / dogrulama / tekrar 1: NVIDIA çağrısı başarısız: The read operation timed out
- `nvidia/z-ai/glm-5.3-flash` / haber / tekrar 1: NVIDIA boş metin yanıtı döndürdü
- `nvidia/z-ai/glm-5.3-flash` / klipler / tekrar 1: NVIDIA çağrısı başarısız: The read operation timed out | NVIDIA boş metin yanıtı döndürdü | üretim şeması geçersiz
- `nvidia/z-ai/glm-5.3-flash` / sosyal / tekrar 1: NVIDIA çağrısı başarısız: The read operation timed out | NVIDIA çağrısı başarısız: The read operation timed out

Ham yanıtlar ve bütün denemeler aynı addaki JSON dosyasındadır.

## Bağımsız semantik inceleme (sonradan eklendi)

İlk tablodaki sosyal `1/1` değerleri **yalnız mekanik geçiştir; manuel semantik geçiş değildir**. Bolt arkadaşı alma eylemi, Lightning başarılı engelleme sonucu, MiniMax ise Tolunay'ın arkadaşı içeri aldığı anlamını uydurduğu için manuel semantik kontrolden kalmıştır. Diğer mekanik geçişler de yeni aktör/eylem/olumsuzluk örnekleri ve çıktı incelemesi olmadan üretim adayı sayılmaz. Ayrıntı: `nvidia-ilk-20261204-semantik-inceleme.json`. İlk ham JSON değiştirilmemiştir.
