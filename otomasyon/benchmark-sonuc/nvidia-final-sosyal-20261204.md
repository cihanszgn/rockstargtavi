# NVIDIA model benchmark özeti

Başlangıç: `2026-12-04T11:57:20.960958+00:00` · bitiş: `2026-12-04T12:05:43.631164+00:00`
Tekrar: **2** · eşzamanlı: **3**

Referanslar `otomasyon/model-benchmark.json` içinde model çağrılarından önce sabitlendi. Geçiş, rolün bütün sert ölçütlerinin sağlanmasıdır; keyfî toplam puan yoktur.

| Model | Haber | Doğrulama | Klip | Sosyal | Medyan süre (sn) |
|---|---|---|---|---|---:|
| `nvidia/nvidia/nemotron-3.5-bolt-e4b` | 0/0 | 0/0 | 0/0 | 0/2 | 1.73 |
| `nvidia/minimaxai/minimax-m3.1-flash` | 0/0 | 0/0 | 0/0 | 2/2 | 142.66 |
| `nvidia/stepfun-ai/step-5-preview` | 0/0 | 0/0 | 0/0 | 2/2 | 117.53 |
| `nvidia/thinkingmachines/inkling-2-small` | 0/0 | 0/0 | 0/0 | 0/2 | 329.94 |
| `nvidia/nvidia/nemotron-3.5-lightning-30b-a3b` | 0/0 | 0/0 | 0/0 | 0/2 | 83.20 |
| `nvidia/nvidia/nemotron-3-nano-omni-30b-a3b-reasoning` | 0/0 | 0/0 | 0/0 | 0/2 | 53.81 |

## Klip hata sayıları

| Model | Tekrar | Mundane yanlış pozitif | Komik yanlış negatif | Puanlar |
|---|---:|---:|---:|---|

## Hatalar ve sınırlar

- `nvidia/minimaxai/minimax-m3.1-flash` / sosyal / tekrar 1: NVIDIA boş metin yanıtı döndürdü
- `nvidia/nvidia/nemotron-3-nano-omni-30b-a3b-reasoning` / sosyal / tekrar 2: NVIDIA boş metin yanıtı döndürdü
- `nvidia/nvidia/nemotron-3.5-lightning-30b-a3b` / sosyal / tekrar 1: NVIDIA boş metin yanıtı döndürdü | NVIDIA boş metin yanıtı döndürdü
- `nvidia/nvidia/nemotron-3.5-lightning-30b-a3b` / sosyal / tekrar 2: NVIDIA boş metin yanıtı döndürdü | NVIDIA boş metin yanıtı döndürdü
- `nvidia/thinkingmachines/inkling-2-small` / sosyal / tekrar 2: NVIDIA çağrısı başarısız: The read operation timed out

Ham yanıtlar ve bütün denemeler aynı addaki JSON dosyasındadır.
