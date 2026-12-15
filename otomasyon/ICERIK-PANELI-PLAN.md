# İçerik Paneli — Technical Architecture & Build Plan

**Date:** 2026-12-15  
**Target Host:** `cio-sunucu` (Oracle Always Free ARM64, Ubuntu 24.04, 2 OCPU, 12 GB RAM, 96 GB disk / 17 GB free)  
**Project Repo:** `C:\Cihan.Ai\03-Web\rockstargtavi` (`cihanszgn/rockstargtavi`, site `ctrl-agame.com`)  
**Status:** Amended after DA Round a (Phase A ready for build; `klip.otomatik_gizli` disabled immediately)

---

## 1. Current System Inventory (Measured 2026-12-15)

### 1.1 Repository & Git State (PC vs. Server vs. Origin)

| Location | Command & Measured Result |
|---|---|
| Remote `origin/main` | `git ls-remote --heads origin main` → `169009c6b0283d26d2d3ebfbacfceff7908bb5cf` |
| Windows PC (`C:\Cihan.Ai\03-Web\rockstargtavi`) | `git status -sb` → `## main...origin/main`; `git rev-list --left-right --count origin/main...HEAD` → `0 0` (head `169009c6b0`). Dirty: 1 modified file (`otomasyon/benchmark-sonuc/nvidia-jahrein-uretim-katmani-20261204.json`) + 14 untracked items (`.claude/`, `otomasyon/FILM-OZET.md`, `otomasyon/film-ozet.json`, `sosyal/profil/*`, `tests/test_film_ozet.py`, `tools/film_*.py`, `tools/yt_cerez_al.py`). Multiple secondary worktrees exist (e.g. `rockstargtavi-video`). |
| Server (`haberci`: `/home/haberci/rockstargtavi`) | `sudo -u haberci git -C /home/haberci/rockstargtavi status -sb` → `## main...origin/main` (clean, head `169009c6b0`). Fetch URL: `https://github.com/cihanszgn/rockstargtavi.git`; push URL: `git@github.com:cihanszgn/rockstargtavi.git` (SSH Deploy Key `cio-sunucu haberci`). |
| Test Suite | `py -m pytest tests -q --collect-only` → **1,798 tests collected in 2.57s**. |

### 1.2 Server Resources, Services & Binaries (`cio-sunucu`)

Measured via `ssh oracle` on 2026-12-15:
- **Hardware / OS:** `Linux cio-sunucu 7.0.0-1020-oracle aarch64`, **2 OCPU**, **11,925 MiB RAM** (4,593 MiB used, **7,331 MiB available**), **4,095 MiB swap** (1,244 MiB used).
- **Disk (`df -h /`):** 96G total, 79G used (83%), **17G available** (fact-corrected from 18G).
  - Top consumers (`du -sh`): `/var/lib/containerd` **29G**, `/home/haberci` **24G** (includes `model-olc-2026-12-10` ~14G — Cio explicitly forbade deleting on 2026-12-11), `/home/ubuntu` **9.8G**, `/var/www/medya` **5.7G** (2,265 files; 280 `klip-*` files = 1.3G), `/var/lib/docker` **4.8G**, `/swapfile` **4.1G**, `/var/log` **635M**.
- **Running Docker containers:** `golge-studyo` (`127.0.0.1:8765`), `p1-panel` (`network_mode: host`, `127.0.0.1:8796`), `p1-kamera` (`127.0.0.1:1935,8888`), `cepdroid-android` (`127.0.0.1:5555`), `pc-power` (`127.0.0.1:8790`), `n8n-n8n-1` (`127.0.0.1:5678`).
- **Tailscale Serve (`tailscale serve status`):** HTTPS `8443` (n8n), `8444` (cepdroid `4173`), `8445` (p1-kamera `8888`), `8446` (p1-panel `8796`), `8447` (ziyaret-istatistik static), `8765` (golge-studyo), TCP `1935`. **Free HTTPS port:** `8448` (local bind `127.0.0.1:8798`). Note: ports 80/443 cannot be used on Tailscale Serve because GoodbyeDPI on Cio's PC breaks them.
- **Active Systemd Timers / Heavy Services:**
  - `haber-oto.timer` (hourly `:10`, runs `/home/haberci/haber-hatti.sh`)
  - `haber-gunluk.timer` (daily `07:30 UTC` / `10:30 TRT`, runs `/home/haberci/calistir.sh gunluk`)
  - `sosyal-tetik.timer` (hourly `:40`, runs `/home/haberci/bin/sosyal-tetik.sh` from `/home/haberci/sosyal-tetik`)
  - `bildirim-kuyruk.timer` (every 5 min), `github-nobetci.timer` (every 2 min), `certbot.timer` (twice daily)
  - `klon-ses.service` (`active`, `MemoryHigh=8500M`, `MemoryMax=9500M`): idle most of the time, but when a Turkish news video requests cloned voice via `/srv/klon-kuyruk`, it uses **~7–8.5 GB RAM and both CPU cores for ~20 min** (unloads 5 min after idle).
- **Installed Binaries:**
  - `ffmpeg 6.1.1` & `ffprobe` (`/usr/bin/ffmpeg`): verified compiled filters include `ass`, `subtitles` (libass), `drawtext` (libfreetype), `gblur`, `zoompan`, `loudnorm`, `silencedetect`.
  - **ARM64 ffmpeg benchmark (zero-disk-write):** 5 s of 1080×1920 @ 30 fps (`testsrc2` + `drawtext` + `libx264 -preset veryfast -crf 20` + AAC 160k → `-f null -`) finished in **2,866 ms (`rc=0`, ~1.74× realtime)**.
  - `python3` 3.12.3, `node` (`/usr/bin/node`), `claude` (`/usr/bin/claude`).
  - Under `haberci` only: `codex` (`/home/haberci/.local/bin/codex`, stale `auth.json` from 2026-11-16 — documented `401 Unauthorized` on 2026-12-04), `opencode` (`/home/haberci/.local/bin/opencode`).
  - **NOT installed on server:** `gh` CLI (absent for both `ubuntu` and `haberci`), `gemini` CLI (absent; `/home/ubuntu/.gemini` and `/home/haberci/.gemini` do not exist), `yt-dlp`.

### 1.3 Media Server (`/var/www/medya/v` → `https://medya.ctrl-agame.com/v/`)

- Hosted **on `cio-sunucu` itself** via nginx (`/etc/nginx/sites-available/medya-ctrl-agame`, HTTPS Let's Encrypt, `GET`/`HEAD` only under `/v/`, `autoindex off`, `Cache-Control: public, max-age=31536000, immutable`, CORS `https://ctrl-agame.com`).
- Directory permissions: `drwxrwsr-x 2 medyayukle ubuntu` (setgid `ubuntu`, **group-writable by `ubuntu`**!).
- Today, `video.yml` uploads news videos via `scp` as `medyayukle` (`MEDYA_SSH_KEY`), and PC `klip_yayin.py yukle` uploads clips via `scp` to `oracle:/var/www/medya/v/` (generating `klip-<id>-1080.mp4`, `-720.mp4`, `-540.mp4`, `-kapak.jpg`).
- **Key advantage:** Because `icerik-paneli` runs on `cio-sunucu`, it can mount `/var/www/medya/v` directly (preserving `0664` / `ubuntu` group) and write publishable MP4/JPG files locally with zero SSH/SCP overhead.

### 1.4 Data Files, Scripts, Workflows & Scheduled Tasks

| Path / Component | Purpose & Format Summary | Writers |
|---|---|---|
| `data/icerik.json` (2.47 MB, 252 items) | All published ctrl-agame news articles (`id, oyun, tarih, tur, platform, kaynaklar, diller{tr,en,es,fr,de,nl,zh}, otomasyon{konu, hype, teyit_turu...}`) | Server `haber-oto` (`tools/haber_hatti.py`) |
| `data/videolar.json` (154 KB) | Manifest of generated news videos (`taban`, `onay_gerekli: false`, `videolar[id][dil]{mp4_1080/720/540, kapak, vtt, sure, anahtar, uretildi, youtube, instagram, beklet}`) | `video.yml` (`tools/video_uret.py`), `sosyal.yml` (adds `youtube`/`instagram` URLs) |
| `data/klipler.json` (660 KB, 149 entries) | Komixi clip/compilation approval & publish manifest (`taban`, `ogeler[id]{tur, paket, yayinci, oyun, metin, onay, yayinda, kalite, kaynak, youtube, instagram, otomatik, otomatik_red, kuyruk, platformlar, beklet}`). Measured today: 60 auto-private published, 9 manual published, 78 auto-rejected, 1 rejected+uploaded, 1 unapproved. | PC `tools/klip_yayin.py`, `sosyal.yml` (writes YT/IG URLs) |
| `sosyal/gonderilenler.json` (181 KB, 324 entries) | Ledger of all social posts, keyed `konu\|dil\|platform\|bicim` (`durum: niyet\|tamam\|elle_bak`, `kimlik`, `kapsayici`, `url`, `zaman`, `hesap`, `sosyal_tur`, `gizli`, `engel`). Measured: IG image 126+1, IG Reel 71, ctrl-agame YT Short 56, Komixi YT Short 69+1 (61 private, 9 public). | `sosyal.yml` (`tools/sosyal_yayinla.py`) |
| `sosyal/olcum.json` (144 KB, 273 posts, 32 account snapshots) & `sosyal/olcum_ozet.md` | Daily views/reach/likes/comments/shares/saves/avg_watch_time per `platform\|kimlik` and follower/subscriber history (`guncelleme: 2026-12-14T19:59:26+00:00`). | `olcum.yml` (`tools/sosyal_olcum.py`) |
| `sosyal/ayarlar.json` (11.9 KB) | Master social & video config: `en_eski_gun`, `gunluk_en_fazla`, `haber_disi_gunluk_en_fazla`, `instagram_*`, `hesap_esleme`, `tercih_saat`, `video_sessiz_saat_utc`, `hesaplar` (7 languages × 5 formats), `youtube.gizlilik`, `video` (voices, `hype_esigi*`, `klon`), `turler`, `klip` (including **`otomatik_gizli: false`** — disabled 2026-12-15, commit 042c053209; no hidden Komixi uploads), `buyuk_model`. | Manual / Panel (Phase B) |
| `sosyal/engel.json` (3 B, `{}`) | Active Meta/platform cooldown pauses (6/12/24 h on IG error `2207051`/`5258005`/`2207042`). | `sosyal.yml` |
| `sosyal/tetik.txt` | Timestamp file pushed hourly by `sosyal-tetik.timer` to trigger `sosyal.yml`. | Server `sosyal-tetik.timer` |
| `otomasyon/kaynaklar.json` (5.1 KB) | News pipeline limits (`sinirlar`), 22 structured sources (`kaynaklar`: RSS/Atom/RDF/Steam/Epic/Nintendo), and `resmi_alanlar` allowlist. | Manual / Panel (Phase B) |
| `otomasyon/klip-yayincilar.json` (8.2 KB) | Komixi streamer list (7 active Kick/YouTube streamers), emote/chat/speech thresholds, `duzen`, `klip_aciklama_stil` (A/B/C), `marka_yazi` ("Komixsi"), `klip_ek_etiketler`. | PC `tools/klip_yayincilar.py` / Panel (Phase B) |
| `otomasyon/modeller-sunucu.json`, `otomasyon/klip-modeller.json`, `otomasyon/modeller.json`, `otomasyon/derleme.json` | Model chains (server news, Komixi clips/jury, local news) and 16:9 compilation settings. | Manual / Panel (Phase B) |
| `otomasyon/fontlar/` & `video-hf/assets/fonts/` | **Four+ disconnected font stacks today:** (1) `otomasyon/fontlar/Anton-Regular.ttf` for Komixi `drawtext` overlays (`yayin_klip.py`); (2) hardcoded `Arial` / `DejaVuSans-Bold.ttf` for Komixi ASS captions (`klip_kurgu.py`) and compilation overlays (`klip_derleme.py`); (3) Instagram image cards (`sosyal_derle.py:182-188`, `Archivo` + `Anton`); (4) 6 OFL `.woff2` families (`Anton`, `BarlowC`, `Playfair`, `Chakra`, `Lilita`, `NotoSC`) in `video-hf/assets/fonts/` for Hyperframes news videos (`video-hf/temalar.css`). | Repo assets |
| `C:\Cihan.Ai\.scratch\yayin-klip\` (PC only) | Raw Komixi scratch workspace: `cikti/` **5.41 GB** (893 files), `derleme/` **10.43 GB** (1,457 files), `onay/` 499 MB, `sohbet/` 338 MB, `analiz/` 179 MB, `gunluk/` 0.8 MB. | PC `Komixsi Klip Cikar` task |
| `.github/workflows/sosyal.yml` | Publishes ctrl-agame IG image/Reel, YT Short, and Komixi YT Short. Triggered by push (`data/icerik.json`, `sosyal/tetik.txt`), `video.yml` completion, cron `17 */2 * * *`, and `workflow_dispatch` (`deneme`, `yt_kapak_guncelle`, `yt_sil`, `yt_id`). **Gap found:** `yt_sil` hardcodes default `--yt-hesap tr` (cannot delete Komixi videos) and has no `videos.update` or IG delete action. | GitHub Actions |
| `.github/workflows/video.yml`, `olcum.yml`, `anahtar-kontrol.yml`, `indirim.yml`, `indexnow.yml`, `haber-test.yml`, `ses-ornek.yml` | News video rendering (Hyperframes + Azure/clon-ses), daily metrics, token inspection, deals, IndexNow, tests, voice tests. | GitHub Actions |
| Windows Scheduled Tasks (measured via `Get-ScheduledTask`) | `Komixsi Klip Cikar` (**Ready**, daily 10:00 TRT, repeats every 3 h → `tools/klip_otomatik.ps1` → `klip_otomatik.py`); `Site Takvim Esitleme` (**Ready**, hourly); `ctrl-agame saatlik haber` (**Disabled**, moved to server); `rockstargtavi Instagram anahtar yenileme` (**Disabled**, EAA Unified Login token does not expire in 60 days). | Windows Task Scheduler |

### 1.5 Secrets Inventory (Names Only — Never Values)

- **GitHub Actions Secrets (`gh secret list`):**
  - `IG_TR_TOKEN`, `IG_TR_USER_ID` (ctrl-agame Instagram, Unified/Facebook Login `EAA...` token)
  - `YT_TR_CLIENT_ID`, `YT_TR_CLIENT_SECRET`, `YT_TR_REFRESH_TOKEN` (ctrl-agame YouTube; OAuth scopes requested by `tools/sosyal_kurulum.py`: `youtube.force-ssl`, `youtube.upload`, `youtube.readonly`)
  - `YT_KLIP_CLIENT_ID`, `YT_KLIP_CLIENT_SECRET`, `YT_KLIP_REFRESH_TOKEN` (Komixi YouTube; same OAuth scopes)
  - `AZURE_SPEECH_KEY`, `AZURE_SPEECH_REGION`
  - `MEDYA_SSH_KEY`, `MEDYA_SSH_BILINEN`
  - **Absent:** `IG_KLIP_USER_ID`, `IG_KLIP_TOKEN` (Komixi Instagram not yet connected; `klip.instagram: false`), `KLIP_BILDIRIM_ADRESI` (intentionally absent; notifications go via server n8n webhook).
- **Server (`cio-sunucu`):**
  - `/home/haberci/.haber.env` (`chmod 600`): `NVIDIA_API_KEY`, Claude setup token (news pipeline only)
  - `/home/haberci/.bildirim-adresi` (`chmod 600`): local n8n Telegram webhook URL
  - `/home/haberci/.ssh/` (`chmod 700`): GitHub repo deploy key (`cio-sunucu haberci`)
- **Windows PC:**
  - `%LOCALAPPDATA%\rockstargtavi-sosyal\youtube-cerez.txt` (age-restricted yt-dlp cookies from isolated Edge profile), DPAPI-encrypted IG token backup if used.

### 1.6 Existing Local Approval Page Feature Inventory (`tools/klip_yayin.py sayfa`)

Every feature currently in `klip_yayin.py` + `klip_panel_ui.py` + `klip_yayinci_ui.py` + `klip_duzenle.py` + `klip_yayinla.py` + `klip_yayincilar.py` that MUST be preserved (zero regression):
1. **Clip & Compilation Cards:** persistent numbering, sticky summary bar (approved / waiting upload / profanity / manually edited / total), filters (All / Approved / Profanity / Streamer selector).
2. **Media Playback:** HTTP `206 Partial Content` byte-range streaming with `mtime` cache-busting after re-cut.
3. **Inspection Metadata:** streamer, game, stream date, duration, speech score, quality/profanity/edit/platform-only badges, warnings list, expandable full speech transcript (`dokum_metni`).
4. **Approval Workflow:** Approve / Unapprove (profanity confirm, published-item warning), non-destructive Hide/Remove from list (`gizli: true` sidecar; hides overlapping VOD variants together), compilation thumbnail selector (3 PNGs; changing drops approval).
5. **Post Metadata Editor (`<paket>.duzenleme.json`):** title, description, hashtags (auto-normalized `#tag`), platform toggles (IG Reel / YT Short; IG disabled when `IG_KLIP_*` absent), live character/byte counters matching `sosyal_yayinla.py` (emoji & `<>` stripping, `#Shorts` suffix), profanity guard, Reset to auto text, approval invalidation on edit.
6. **In-Video Overlay & Re-Cut Editor (`yayin_klip.py yeniden-uret` queued background worker):** top caption text (≤45 chars or disabled), game name (or disabled), streamer display name, start/end timestamp shift (`-2 / -0.5 / +0.5 / +2` s, ±60 s, min 3 s / max 180 s), layout mode (`kamera` / `kadraj` / `serit`), advanced 4-float manual camera box (`x, y, w, h` 0–1), live status polling.
7. **Streamers Tab (`klip_yayincilar.py`):** list active + soft-deleted streamers with clip counts, active toggle, edit display/short name and per-YouTube-channel toggle, validate & preview Kick/YouTube handle or URL, 1-click "Add & extract clips", "Extract clips from latest stream" with live stage/progress/cancel, restore removed streamer.
8. **Publish Bar (`klip_yayinla.py`):** pending-upload counter + manual "Onaylananları yayınla" trigger with live step log.

---

## 2. Platform API Capability Matrix (Primary Sources Verified 2026-12-15)

| Action | Instagram Image Post (Feed) | Instagram Reel | YouTube Short (`≤3 min`, vertical/square) | Primary Source URL (Read 2026-12-15) |
|---|---|---|---|---|
| **List & View Live Posts / Stats** | **Yes.** `GET /{ig-user-id}/media` + `GET /{ig-media-id}` (caption, media_url, permalink, timestamp, like_count, comments_count) + `/{ig-media-id}/insights` (reach, views, saved, shares, total_interactions). | **Yes.** Same endpoints + `thumbnail_url`, `is_shared_to_feed`, `ig_reels_avg_watch_time`. | **Yes.** `channels.list` (uploads playlist, 1 unit) → `playlistItems.list` (1 unit) → `videos.list?part=snippet,status,statistics,contentDetails,localizations` (1 unit). | [Meta IG Media](https://developers.facebook.com/documentation/instagram-platform/reference/instagram-media) · [YouTube videos.list](https://developers.google.com/youtube/data/reference/rest/v3/videos/list) |
| **Publish New Post** | **Yes.** 2-step container: `POST /{ig-id}/media` (`image_url` JPEG ≤8 MB, 4:5–1.91:1, public URL required — Meta cURLs it) → `POST /{ig-id}/media_publish`. | **Yes.** `POST /{ig-id}/media` (`media_type=REELS`, `video_url` public HTTPS MP4 H.264, 3 s–15 min, ≤300 MB, `cover_url` JPEG ≤8 MB, `share_to_feed=true`) → poll `FINISHED` → `media_publish`. (Resumable upload via `rupload.facebook.com` also exists.) | **Yes.** `POST /upload/youtube/v3/videos?uploadType=resumable&part=snippet,status[,localizations]`. Auto-classified as Short if vertical/square and ≤3 min (since Oct 2024; >60 s with copyright claim blocked globally). | [Meta Content Publishing](https://developers.facebook.com/documentation/instagram-platform/content-publishing) · [Meta IG User Media](https://developers.facebook.com/documentation/instagram-platform/instagram-graph-api/reference/ig-user/media) · [YouTube videos.insert](https://developers.google.com/youtube/data/reference/rest/v3/videos/insert) |
| **Edit Caption / Title / Description / Tags** | **NO.** `POST /{ig-media-id}` ONLY toggles `comment_enabled=true\|false`. Caption editing is **not supported** via API. | **NO.** Same: `POST /{ig-media-id}` only toggles comments; Reel caption cannot be edited via API. | **Yes.** `PUT /youtube/v3/videos?part=snippet,localizations` (50 units). **Caveat:** `snippet.title` AND `snippet.categoryId` are mandatory; must fetch existing `snippet` first and merge so omitted fields are not wiped. | [Meta IG Media (Updating)](https://developers.facebook.com/documentation/instagram-platform/reference/instagram-media) · [YouTube videos.update](https://developers.google.com/youtube/data/reference/rest/v3/videos/update) |
| **Change Visibility (`private`/`unlisted`/`public`)** | **NO.** No per-post visibility/archive endpoint in Instagram Graph API. | **NO.** Same. | **Yes.** `PUT /youtube/v3/videos?part=status` (`privacyStatus`, `publishAt`, `containsSyntheticMedia`, `selfDeclaredMadeForKids`; 50 units). | [Meta IG Media](https://developers.facebook.com/documentation/instagram-platform/reference/instagram-media) · [YouTube videos.update](https://developers.google.com/youtube/data/reference/rest/v3/videos/update) |
| **Replace Cover / Thumbnail** | **NO.** Immutable after publish. | **NO.** Immutable after publish. | **Yes.** `POST /upload/youtube/v3/thumbnails/set?videoId=<id>` (50 units, ≤50 MiB; repo uses ≤2 MB JPEG). For Shorts, must run **after** YouTube finishes Short processing so vertical `sardefault.jpg` updates; short-burst ~8 calls triggers HTTP 429. | [Meta IG Media](https://developers.facebook.com/documentation/instagram-platform/reference/instagram-media) · [YouTube thumbnails.set](https://developers.google.com/youtube/data/reference/rest/v3/thumbnails/set) |
| **Replace Media / Edit In-Video Text** | **NO.** Must regenerate image → re-publish as new post (old post deleted separately). | **NO.** Must re-render video → re-publish as new Reel (loses views, likes, comments, permalink). | **NO.** YouTube Data API v3 cannot swap a video's media file. Must re-render → upload new video (`videos.insert`) → optionally delete or unlist old video (loses views, comments, video ID). | [Meta Content Publishing](https://developers.facebook.com/documentation/instagram-platform/content-publishing) · [YouTube videos.update](https://developers.google.com/youtube/data/reference/rest/v3/videos/update) |
| **Delete Published Post** | **Conditional Yes.** `DELETE /{ig-media-id}` on `graph.facebook.com` (Facebook Login for Business only, non-ad posts/Reels/Stories/whole carousels). **Requires `instagram_basic` + `instagram_manage_contents` permission** (must verify if current `IG_TR_TOKEN` has `instagram_manage_contents`; if absent, Cio must grant permission or delete manually in IG app). | **Conditional Yes.** Same (`DELETE /{ig-media-id}`, requires `instagram_manage_contents`). | **Yes.** `DELETE /youtube/v3/videos?id=<id>` (50 units, HTTP 204, permanent). Existing `youtube.force-ssl` scope on `YT_TR_*` and `YT_KLIP_*` already authorizes this. | [Meta IG Media (Deleting)](https://developers.facebook.com/documentation/instagram-platform/reference/instagram-media) · [YouTube videos.delete](https://developers.google.com/youtube/data/reference/rest/v3/videos/delete) |
| **Rate Limits & Quotas** | **100 API-published posts / rolling 24h** (legacy carousel section still notes 50; always check live `GET /{ig-id}/content_publishing_limit?fields=quota_usage,config`). Max **400 containers / 24h**; containers expire after **24h**. | Same shared 24h account pool as IG image posts. Anti-spam action block (`2207051`) can trigger much earlier if posting rapidly. | **`videos.insert`: dedicated bucket of 100 calls/day** (1 quota/call). General pool: **10,000 units/day** (`list`=1, `update`=50, `delete`=50, `thumbnails.set`=50). Resets midnight PT. | [Meta Publishing Limit](https://developers.facebook.com/documentation/instagram-platform/instagram-graph-api/reference/ig-user/content_publishing_limit) · [YouTube Quota Calculator](https://developers.google.com/youtube/data/determine_quota_cost) |

### Practical Meaning of "Edit Texts Inside Video & Published Content"
- **Before publish (queue, Komixi waiting room, custom uploads):** Every overlay text, word-by-word caption, font, color, animation, visual effect, and post caption is fully editable and re-renderable with zero platform penalty.
- **After publish on YouTube:** Title, description, tags, category, language, localizations, visibility (`private`/`unlisted`/`public`), and thumbnail are edited **in-place** (URL, views, and comments preserved). Editing burned-in in-video text requires a **"Yeniden Üret ve Yeni Video Olarak Paylaş"** (re-render + re-upload + optional unlist/delete old) wizard with an explicit Turkish warning.
- **After publish on Instagram:** Because Meta does **not** allow editing captions or replacing media via API, editing a published IG post's text or video is implemented as a clear 2-step **"Sil ve Yeniden Paylaş"** flow: (a) if `instagram_manage_contents` is granted, the panel deletes the old IG media via API and publishes the edited version; (b) if not granted (or if Cio prefers manual deletion), the panel gives a direct link to the IG post ("Instagram'da sil"), clears/archives the record in `sosyal/gonderilenler.json`, and publishes the updated version on confirmation — always displaying a warning that likes, views, comments, and the old link will reset.

---

## 3. Final Architecture (and Changes From Draft)

### 3.1 What Changed From the Coordinator's Draft and Why

| Draft Assumption | What Code / Server Measurement Proved | Final Architecture Change |
|---|---|---|
| 1. Panel commits directly on `/home/haberci/rockstargtavi` coordinated with `tools/haber_sunucu.py` lock. | `haber_sunucu.py` does **not** hold the pipeline lock (only stale `.git/index.lock` cleanup). Real locks are `/home/haberci/calisma.kilit` (`flock`) and `.git/haber-oto/kilit.sqlite` (45-min lease). `/home/haberci` is `0750 haberci:haberci` (unreadable by `ubuntu`/Docker), and `haber-hatti.sh` / `calistir.sh` reset the repo to `origin/main`. Note: `sosyal-tetik` uses the same `site_deploy` key as the news pipeline, and the repo is PUBLIC with unprotected `main`. | **Phase A:** Panel uses its own read-only clone fetched over anonymous HTTPS (no SSH key, no `/home/haberci` access). **Phase B+:** Git write key stays **outside** the web container. A small host-side writer daemon/helper under a separate unprivileged user accepts structured JSON patches over a local Unix socket from the panel, validates schema + allowlisted paths only, and commits/pushes using the existing host deploy key (no second key inside the container). |
| 2. Panel triggers `workflow_dispatch` on `sosyal.yml` with zero tokens on server. | `gh` CLI is **not installed** on `cio-sunucu`, and an SSH Deploy Key can only `git push` — it cannot call `workflow_dispatch` on the GitHub REST API. Also: editing `data/klipler.json` alone does NOT trigger `sosyal.yml` (`paths: [data/icerik.json, sosyal/tetik.txt]`), quiet hours (`klip.sessiz_saat_utc` 19→10 UTC) + 5 h gap + 2 YT clips/day delay publishing, and real GitHub Actions runs take 5–15 min. | **No-token Mode A** triggers GitHub Actions via host-side writer pushing `sosyal/tetik.txt` (existing) and an **append-only** `sosyal/panel-komut-kuyruk.json` (UUID + expiry + executed-IDs ledger, shared `sosyal-paylasim` concurrency group, excluded from Undo, strict ID regex & own-channel ledger validation, values passed via env/JSON never interpolated into `run:` text). Share supports a **"Şimdi paylaş"** override (skips pacing with explicit confirm), and clip cards show expected publish time. Mode A latency restated accurately as **5–15 minutes**. |
| 3. Check if `tools/buyuk_model.py` already works on server. | Measured: `gemini` CLI is **not installed** on `cio-sunucu` (no `~/.gemini`), and `haberci`'s `codex` auth is stale (`401`). Small/free NVIDIA models on `haberci` are **forbidden** from writing publish text or making visual/creative decisions. Installing only Gemini CLI on server would violate the no-single-provider rule. | **Default:** AI jobs (`buyuk_model.py`) queue to the **PC Worker Bridge** (outbound WebSocket from PC → server, job-kind + URL allowlist, leases); **no provider login is installed on the server** unless Cio explicitly approves installing **both** Gemini and Codex (or two providers) to avoid single-provider dependency. When PC is off or quota is exhausted, AI assist fails closed with a clear Turkish banner while manual editing/rendering/publishing remains 100% usable. |
| 4. Sync Komixi clips to server (disk = 17 GB free). | PC `cikti/` is **5.41 GB** and `derleme/` is **10.43 GB**; server `/` has only **17 GB free**. Also PC packages currently have only burned-in output (no clean text-free source for server re-render; `yeniden-uret` re-downloads VOD via `yt-dlp`, which is absent on server). | In Phase C, `yayin_klip.py` preserves the **text-free cut** it already creates (`yayin_klip.py:2251`) alongside caption/overlay JSON and the 1080p master. Sync budget recomputed for text-free cut + 1080p + 540p proxy (capped to last 10–14 days, ≤2.0 GB Komixi + ≤1.5 GB uploads = 3.5 GB total, hard free-space floor **5 GB**). Sweeper NEVER permanently deletes uploaded raw cuts without copying to PC and owner approval. |
| 5. Upload-to-Shorts transcription + render on 2-core ARM box. | Measured: synthetic 5 s testsrc benchmark ran at 1.74× realtime, NOT a real 1080p source with full filter graph. **Hidden RAM trap:** `klon-ses.service` spikes to **7–8.5 GB RAM** during Turkish news voice cloning. | Heavy jobs (render, Whisper) run **strictly one at a time** in a dedicated worker process/systemd scope with its own `MemoryMax` (separate from the web UI). Before promising server rendering in Phase C/D, re-run the ARM64 benchmark on a **real 1080p clip with the full ASS + drawtext + crop/blur filter graph**. Transcription prefers PC Worker GPU Whisper; server fallback checks `MemAvailable >= 2500 MB`. |
| 6. Font management reads `otomasyon/fontlar` for all pipelines. | Four+ separate font mechanisms exist (`otomasyon/fontlar/Anton-Regular.ttf`, hardcoded `Arial`/`DejaVuSans-Bold` in `klip_kurgu.py` and `klip_derleme.py`, `Archivo`+`Anton` in Instagram image cards `sosyal_derle.py:182-188`, and `.woff2` CSS packs in `video-hf/`). Also public repo cannot commit commercial/non-OFL fonts. | Introduce a single unified style registry `otomasyon/stiller.json` + `.ttf/.otf` files consumed by **`klip_kurgu.py`, `yayin_klip.py`, `klip_derleme.py`, `sosyal_derle.py`, Upload Shorts renderer, and `video-hf/motor.js`**. Uploaded fonts stay in server-local `data/fonts/` and are **never committed to the public repo** unless verified OFL/Apache-2.0. |

### 3.2 Architecture Diagram & Service Layout

```
[Cio's Phone / PC Browser]  ──(Tailscale HTTPS :8448)──►  127.0.0.1:8798  [icerik-paneli (Docker arm64)]
                                                                │
          ┌─────────────────────────┬───────────────────────────┼───────────────────────────┐
          ▼                         ▼                           ▼                           ▼
   [SQLite panel.db]      [Clean Git Repo Copy]     [/var/www/medya/v (bind)]     [Worker / Job Engine]
   - sessions, users      ~/servisler/icerik-       (same host, group ubuntu;     - Local ARM ffmpeg
   - komixi library         paneli/repo/             serves medya.ctrl-agame.com) - Local Whisper small (RAM-gated)
   - upload jobs          - push via Deploy Key                                   - Optional server buyuk_model
   - audit & undo log     - triggers GitHub Actions                               - WS Bridge to PC Agent (GPU Whisper,
   - live platform cache    (sosyal.yml / panel-islem.yml)                          buyuk_model, VOD re-cut, clip sync)
```

- **Folder on `cio-sunucu`:** `~/servisler/icerik-paneli/`
  - `docker-compose.yml`: `python:3.12-slim` (`linux/arm64`) + `ffmpeg` + `fontconfig` + `fonts-dejavu-core` + `git` + `openssh-client`; `restart: unless-stopped`; `ports: ["127.0.0.1:8798:8798"]`; memory limits `mem_limit: 2g`, `memswap_limit: 2560m`; `cpus: "1.5"` (leaves headroom for `n8n`, `golge-studyo`, `haber-oto`, `klon-ses`).
  - `.env` (`chmod 600`): `PANEL_PASSWORD_HASH` (scrypt/Argon2id), `SESSION_SECRET`, `PC_AGENT_TOKEN`, `SYNC_TOKEN`, optional `GH_READ_TOKEN` (actions log read), optional Mode B platform tokens (ONLY if Cio explicitly approves Mode B).
  - `data/`: `panel.db` (SQLite WAL), `uploads/` (temp & active custom cuts, ≤1.5 GB cap), `komixi/` (synced waiting clip packages, ≤2.0 GB cap), `previews/` (540p web proxies & still frames), `logs/`.
  - `repo/`: **Phase A:** anonymous HTTPS read-only clone fetched on a timer (zero SSH key in container, zero `/home/haberci` mount). **Phase B+:** web container stays read-only on git; a separate host-side writer process under its own user receives structured JSON patches over a local Unix socket and commits/pushes only allowlisted paths.
  - Media mount (`/var/www/medya/v`): **NOT mounted in Phase A** (or read-only only when needed). In Phase C+, published clip files use **content-hash / random UUID filenames** (never guessable sequential IDs, preserving 1-year immutable nginx cache safely without leaking private clips).
  - Read-only host snapshot mount (Phase B+ optional): `/srv/panel-durum:/host-durum:ro` — Phase A reads nothing from `/home/haberci`.
- **Source Code Location in Repo:** `panel/` directory in `C:\Cihan.Ai\03-Web\rockstargtavi\panel\` (deployed to `~/servisler/icerik-paneli/` via build/deploy script; tested locally with `py -m pytest tests -q`).
- **Stack:**
  - **Backend:** Python 3.12 + **FastAPI** + `uvicorn` (matches `p1-panel` on the same server; reuses existing `tools/` modules directly via `sys.path`: `sosyal_kuyruk`, `sosyal_yayinla`, `sosyal_etiket`, `klip_sosyal`, `klip_duzenle`, `klip_kurgu`, `klip_yayincilar`, `video_uret`, `buyuk_model`).
  - **Database:** SQLite (`WAL` mode, foreign keys on) for auth sessions, job queue, Komixi synced clip index, custom uploads, published-item cache, and reversible change history.
  - **Frontend:** Mobile-first server-rendered HTML + progressive lightweight vanilla JS (or Alpine.js vendored locally — zero external CDN, CSP-locked, dark/light mode, large 44px touch targets, 100% plain Turkish UI with zero programmer jargon).

### 3.3 Authentication & Security
- **Layer 1 (Network):** Tailscale-only (`tailscale serve --bg --https=8448 http://127.0.0.1:8798`), never exposed on public nginx or `0.0.0.0`.
- **Layer 2 (Application):** Single-user password login (scrypt/argon2 hash in `.env`), `HttpOnly; Secure; SameSite=Strict` signed session cookie (30-day sliding expiry, explicit logout & "tüm oturumları kapat"), login rate limit (5 attempts / 15 min per IP), CSRF token header/field on all mutating `POST`/`PUT`/`DELETE` routes, strict CSP (`default-src 'self'`), no inline user HTML, no path traversal on thumbnail/cache routes, outbound fetches restricted to allowlisted hosts.
- **Layer 3 (PC Sync / Worker & Input Hardening):** Separate bearer tokens (`PC_AGENT_TOKEN`, `SYNC_TOKEN`) scoped strictly to `/api/internal/*` with `hmac.compare_digest`; PC worker enforces strict **job-kind allowlist** + **URL allowlist** (`kick.com`, `youtube.com`) + **job leases**. Media & ffmpeg hardening: `drawtext` always uses `textfile=` + `expansion=none` (never inline user text in filter string); ASS captions escape `{`, `}`, `\N`, `\n`, `\h`; uploads enforce size caps, UUID-only filenames, `ffprobe` under timeout + `rlimit`; font uploads enforce size cap before Pillow parsing; git commits always use `git commit -F <file>`.
- **No secrets in repo/logs/UI:** Config editors never display or accept raw tokens; error outputs scrubbed with existing `_SIR` regex.

### 3.4 Publishing Architecture Comparison: Mode A (GitHub Actions) vs. Mode B (Server `.env` Tokens)

| Dimension | Mode A: Tokens Stay in GitHub Secrets (Zero Account Tokens on Server) | Mode B: Tokens Also in Server `.env` (Requires Explicit Cio Approval) |
|---|---|---|
| **Security Posture** | Best: server compromise cannot directly delete/post on IG/YT without a visible git commit + GitHub Actions run. | Medium: server `.env` (`chmod 600`) holds IG/YT tokens; relies on Tailscale + panel password + host hardening. |
| **Publish / Edit Latency** | **5–15 minutes** (panel submits patch → host writer pushes → GitHub Actions runner checkout, publish/edit, commit result back → panel fetches; immediate publish requires "Şimdi paylaş" override to bypass quiet hours/pacing). | **3–15 seconds** (direct HTTPS call to YouTube Data API / Instagram Graph API from panel). |
| **Live Platform Listing** (posts uploaded manually outside pipeline, real-time YT privacy status of already-private Komixi videos) | **Complete via Phase A `olcum.yml` extension:** `tools/sosyal_olcum.py` exports full paginated channel listings (`sosyal/kanal-liste.json`: captions, titles, permalinks, media types, timestamps, privacy status, thumbnails, counts for ctrl-agame IG + YT and Komixi YT incl. private videos). Panel caches thumbnails locally (since IG CDN URLs expire). | **Instant & Complete:** panel queries `GET /{ig-id}/media` and `playlistItems.list` + `videos.list` live on demand. |
| **In-place YouTube Edit / Delete / IG Delete** | Works via `panel-islem.yml` sharing concurrency group `sosyal-paylasim` with `sosyal.yml`, consuming append-only `sosyal/panel-komut-kuyruk.json` (UUID, expiry, executed-IDs ledger, regex + own-channel validation, env/JSON input only — never interpolated into `run:`). ~5–15 min round-trip. | Instant (2–5 s) with immediate error feedback in UI. |
| **Token Refresh / Expiry** | Managed in one place (GitHub Secrets + `anahtar-kontrol.yml`). | Must keep GitHub Secrets and server `.env` in sync when a token rotates. |
| **Implementation Effort** | Slightly higher (command-queue workflow `panel-islem.yml` + result polling). | Slightly simpler API calls, plus secret-sync helper. |
| **Recommendation** | **Recommended default for Phases A–C** (safe, zero token sprawl, works out of the box with existing `sosyal.yml`). | **Recommended upgrade for Phase E** (or from Day 1 if Cio prefers instant editing and live Instagram/YouTube browsing and approves placing tokens in server `.env`). Panel abstracts publishing behind a `PlatformBackend` interface (`GitHubActionsBackend` vs `DirectApiBackend`) so switching takes only a config toggle! |

### 3.5 Git & Lock Coordination Protocol (Safe, Conflict-Free, Reversible)
1. **Out-of-container host writer (Phase B+):** The web container never holds a git SSH write key. A minimal host-side writer daemon running under a separate OS user accepts structured JSON patch requests over a root/group-locked Unix socket, checks the allowlisted target file path, validates the JSON schema, and executes `git commit -F <msgfile>` + `git push origin HEAD:main`.
2. **True disjoint ownership (no shared-file race):**
   - Panel NEVER writes directly to `data/klipler.json`, `data/icerik.json`, or `sosyal/gonderilenler.json` while `sosyal.yml` or `haber-oto` also writes them.
   - Panel-owned clip overrides, approvals, visibility, and "Şimdi paylaş" overrides go into a **panel-only file `data/klip-panel.json`** that `sosyal.yml` only **reads** (never writes).
   - News article & video-scenario overrides (Phase B2 / Phase E) go into a **panel-only overlay `data/icerik-panel.json`** (or dedicated `video/senaryo-ozel/`) merged at build/render time so `haber-oto` never loses articles and editing doesn't accidentally fire `sosyal.yml`.
   - Clips/uploads in `publishing` state are locked against edits and Undo until confirmation arrives.
3. **Per-key Undo ("Geri Al"), never whole-file rollback:** Every panel config/override commit records the exact per-key inverse JSON patch in `panel.db` (`audit_commits`). Clicking "Geri Al" applies only that per-key inverse patch onto fresh `origin/main` as a new forward commit. Command queue files (`sosyal/panel-komut-kuyruk.json`) and publish triggers (`sosyal/tetik.txt`) are **strictly excluded from Undo** so reverting can never replay a delete or double-publish.
4. **Clean-tree retry loop (max 3 attempts):** `git fetch --quiet origin main` → `git reset --hard origin/main` → apply structured per-key patch → validate → `git add <allowlisted path>` → `git commit -F <tempfile>` → `git push origin HEAD:main` (never `--force`).

### 3.6 SQLite Data Model (`panel.db`)
- `sessions (id, token_hash, created_at, expires_at, last_seen, user_agent)`
- `audit_commits (id, commit_sha, section, target_file, summary, before_json, after_json, created_at, reverted_by_sha)`
- `komixi_clips (id PRIMARY KEY, streamer, game, platform_src, stream_date, duration_s, status [waiting|approved|queued_publish|published|hidden|rejected], speech_score, jury_score, chat_score, profanity, mp4_path, proxy_path, thumb_path, meta_json, edit_json, transcript_json, synced_at, updated_at, manifest_yt_url, manifest_ig_url)`
- `custom_uploads (id PRIMARY KEY, orig_filename, safe_slug, source_path, duration_s, width, height, target_channel [ctrl_agame|komixi], target_platforms_json, visibility [public|unlisted|private], style_preset_id, transcript_json, edit_plan_json, ai_meta_json, rendered_1080_path, rendered_proxy_path, cover_path, status [uploaded|transcribing|ai_planning|ready_edit|rendering|ready_share|publishing|published|failed], error_text, published_urls_json, created_at, updated_at)`
- `jobs (id PRIMARY KEY, kind [transcribe|ai_plan|render_upload|recut_clip|publish|platform_edit|source_test|extract_stream], target_id, runner [server|pc_agent], status [queued|running|done|failed|cancelled], progress_pct, stage_text, log_tail, payload_json, result_json, created_at, started_at, finished_at)`
- `platform_cache (cache_key PRIMARY KEY, account, platform, media_id, payload_json, fetched_at)`

### 3.7 Core API Routes
- **Auth:** `POST /api/auth/login`, `POST /api/auth/logout`, `GET /api/auth/me`
- **Overview & Health:** `GET /api/overview`, `GET /api/health` (disk, RAM, `klon-ses` state, timers, PC agent online/offline, recent jobs, `audit_commits`)
- **ctrl-agame Content & Queue:**
  - `GET /api/ctrl/posts` (filter by platform, format, status, search, date; merges `gonderilenler.json` + `olcum.json` + `icerik.json` + `videolar.json` + live `platform_cache`)
  - `POST /api/ctrl/posts/refresh` (triggers live listing sync via Mode B or `olcum.yml`)
  - `GET /api/ctrl/queue` (live 24h simulation from `sosyal_kuyruk.adaylar` + `sosyal_yayinla.benzet`)
  - `POST /api/ctrl/queue/{id}/edit` (override upcoming post text/hashtags/schedule/skip via new `sosyal/kuyruk-ozel.json` respected by `sosyal_yayinla.py`)
  - `POST /api/ctrl/news/{id}/edit` (edit article title/summary/video scenario + trigger rebuild/re-render)
- **Komixi Clips:**
  - `GET /api/komixi/clips`, `GET /api/komixi/clips/{id}`, `GET /api/komixi/media/{id}/{kind}` (Range-enabled video/proxy/thumb)
  - `POST /api/komixi/clips/{id}/text` (save title/desc/tags/platforms/visibility)
  - `POST /api/komixi/clips/{id}/render` (re-render with new overlay text, font/style preset, captions, trim/shift, layout, camera box — server ffmpeg for overlay/caption/style/in-clip trim, or PC Agent for VOD start/end expansion outside downloaded segment!)
  - `POST /api/komixi/clips/{id}/share` (copy to `/var/www/medya/v`, update `data/klipler.json` with chosen visibility `public|unlisted|private` & platforms, commit+push, trigger publish)
  - `POST /api/komixi/clips/{id}/hide`, `POST /api/komixi/clips/{id}/restore`
  - `POST /api/internal/komixi/sync` (PC → server clip ingestion after `klip_otomatik.py`)
- **Custom Upload → Shorts/Reels:**
  - `POST /api/uploads/init`, `PUT /api/uploads/{id}/chunk`, `POST /api/uploads/{id}/complete` (**chunked 5 MB resumable upload** for mobile Tailscale reliability!)
  - `POST /api/uploads/{id}/auto-process` (transcribe → AI hook/title/desc/tags/effects via `buyuk_model.py` → 9:16 render)
  - `POST /api/uploads/{id}/render` (re-render after editing captions, hook text, font/style preset, effects: zoom/punch-in, emphasized words, progress bar, silence cut, crop/blur)
  - `POST /api/uploads/{id}/share` (publish to selected channel & platforms)
- **Text & Font Styles:**
  - `GET /api/styles`, `POST /api/styles`, `PUT /api/styles/{id}`, `DELETE /api/styles/{id}`
  - `GET /api/fonts`, `POST /api/fonts/upload` (`.ttf`/`.otf` validated with Pillow `ImageFont.truetype` + Turkish glyph test `ÇĞİÖŞÜçğıöşü`, saved to `otomasyon/fontlar/` + committed)
  - `POST /api/styles/preview` (renders a 1080×1920 PNG preview frame in <0.5 s via Pillow/ffmpeg showing exact caption + hook + box styling!)
- **News Sources:**
  - `GET /api/sources`, `POST /api/sources`, `PUT /api/sources/{id}`, `DELETE /api/sources/{id}`, `PUT /api/sources/limits`
  - `POST /api/sources/test-fetch` (runs `haber_oto` parser on a single source URL/RSS/API live and returns parsed items, date range, and errors without writing anything!)
- **Settings & Streamers:**
  - `GET /api/settings`, `PUT /api/settings` (`sosyal/ayarlar.json` with strict schema validation + commit)
  - `GET /api/streamers`, `POST /api/streamers/preview`, `POST /api/streamers`, `PUT /api/streamers/{key}`, `DELETE /api/streamers/{key}`, `POST /api/streamers/{key}/restore`, `POST /api/streamers/{key}/extract` (dispatches to PC Agent)
  - `GET /api/models`, `PUT /api/models/{file}` (enforces hard ban on `gpt-6.2-astra`/`gpt-6.2-sol` and OpenCode favorites-only rule via existing pytest validator!)
- **Published Content Editing:**
  - `POST /api/published/youtube/{video_id}/update` (title, description, tags, category, privacyStatus, thumbnail)
  - `POST /api/published/youtube/{video_id}/delete` (2-step confirm)
  - `POST /api/published/instagram/{media_id}/delete-and-reshare` (API delete if `instagram_manage_contents` present, else guided manual-delete confirmation + re-share from edited asset/caption)
  - `POST /api/published/re-render-and-reshare` (re-render video with edited in-video text/font + upload as new post)
- **Jobs, History & PC Agent:**
  - `GET /api/jobs`, `GET /api/jobs/{id}`, `POST /api/jobs/{id}/cancel`
  - `GET /api/history`, `POST /api/history/{sha}/revert`
  - `WS /api/internal/agent` (outbound persistent WebSocket from Windows PC `panel_ajan.py` — matches `p1-panel` design; PC needs no open ports).

### 3.8 Disk Budget, Retention & Backup
- **Server Disk Policy (17 GB free today):**
  - `icerik-paneli` storage cap: **3.5 GB total** (`komixi/` ≤ 2.0 GB including text-free cut + 1080p master + 540p proxy, `uploads/` ≤ 1.5 GB, thumbnail cache ≤ 150 MB).
  - Automatic daily sweeper: trims `komixi/` unapproved/hidden synced copies older than 14 days (PC holds originals), and prunes thumbnail cache LRU above 150 MB. **Data-loss guard:** the sweeper **NEVER permanently deletes uploaded raw cuts** (`uploads/`) until they have been copied/backed up to the PC AND approved by the owner (instead surfaces a clear Turkish cleanup prompt in the UI). Komixi clips already published to YouTube/IG can be pruned from `/var/www/medya/v/` after 30 days (with content-hash/UUID filenames for new publishes).
  - **Hard guard:** Any upload or PC sync checks `shutil.disk_usage('/').free`; if **< 5 GB**, rejects write with clear Turkish alert ("Sunucu diski doluyor, eski klipleri temizle") and triggers a Telegram alert via n8n.
  - **Note for Cio (separate cleanup opportunity, not part of auto-delete):** `/var/lib/containerd` currently holds **29 GB**; auditing unused images/snapshots (with Cio's approval) could immediately recover 10–20 GB.
- **Backup:** Git repo (`cihanszgn/rockstargtavi`) is the durable source of truth for all configs, styles, OFL/Apache fonts, manifests, and post ledgers. Unpublished upload drafts and non-OFL uploaded fonts stay in server-local `panel.db` / `data/` until Share (never pushed to public git). `panel.db` is backed up nightly via SQLite `.backup` to `~/servisler/icerik-paneli/data/backups/` (7-day rolling, ~1–5 MB). Originals of Komixi clips always remain on the PC.

### 3.9 Failure Modes & Recovery
- **PC is off:** Panel works 24/7 for browsing, editing settings/sources/styles, approving/editing/sharing already-synced Komixi clips, uploading custom videos (server ffmpeg + RAM-gated Whisper small), and editing published posts. Only VOD time-shift expansion outside synced clip bounds and live "extract from streamer" queue for when PC reconnects (clearly badged "PC çevrimdışı — açılınca işlenir").
- **Server reboot mid-job:** On startup, any job in `status='running'` is marked `interrupted` with a 1-click "Yeniden Dene" button; half-written files use `.tmp` + `os.replace` so no corrupt files enter the library.
- **Git push conflict:** Automatic 3× fetch/reset/re-apply/push loop; if all 3 fail, returns clear Turkish error without losing the user's form input.
- **`klon-ses` active (RAM spike):** Server transcription checks `MemAvailable >= 2500 MB` and `systemctl`/cgroup memory; if tight, queues job and auto-retries every 60 s until `klon-ses` unloads.

---

## 4. One-to-One Feature Mapping to Cio's Request & Acceptance Checks

| # | Cio's Requirement | Panel Feature | Runnable Acceptance Check |
|---|---|---|---|
| 1 | *"A panel, running on the server..."* | Docker Compose `icerik-paneli` on `cio-sunucu`, `127.0.0.1:8798`, Tailscale HTTPS `:8448`, password auth, mobile-friendly plain Turkish UI. | `ssh oracle "docker ps --filter name=icerik --format '{{.Names}} {{.Status}}' && curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:8798/giris"` → `Up ...` + `200`; unauthenticated `/api/overview` → `401`. |
| 2 | *"...see the content of the Instagram and YouTube channels..."* / *"see all ctrl-agame Instagram posts"* | Unified Content Library tabs (`ctrl-agame Instagram`, `ctrl-agame YouTube`, `Komixsi YouTube/IG`) with locally cached thumbnails, full captions/titles, visibility badge, stats, links from `sosyal/kanal-liste.json` (exported by `olcum.yml`, joined with `gonderilenler.json` + `olcum.json`), search & filters, plus upcoming queue. | `GET /api/ctrl/posts` and `GET /api/komixi/channel` item counts match `sosyal/kanal-liste.json` per account & platform (ctrl-agame IG, ctrl-agame YT, Komixi YT incl. private videos) with cached thumbnails, captions, timestamps, stats, and permalinks. |
| 3 | *"On Komixi there will be NO private (hidden) publishing any more: automatically created clips will sit in the panel."* | Set `sosyal/ayarlar.json → klip.otomatik_gizli = false`. Update `klip_otomatik.py` to call `klip_panel_esitle.py` (syncs new clips to server panel waiting room instead of private YT upload). Panel shows waiting clips with player, transcript, scores, edit, re-render, platform/visibility picker, and Share. | `py -c "import json; assert json.load(open('sosyal/ayarlar.json'))['klip']['otomatik_gizli'] is False"`; `py tools/klip_yayin.py otomatik-gizli --kuru` prints `otomatik gizli kapalı`; running sync pushes a test clip to `/api/komixi/clips?status=waiting` and creates zero private YT uploads. |
| 4 | *"manage the texts and fonts of the content"* / *"edit ... the texts inside the content"* | Unified `otomasyon/stiller.json` + `otomasyon/fontlar/` manager (upload `.ttf/.otf` with Turkish glyph check, configure font, size, colors, outline, background box, position, word highlight/animation, live PNG preview) wired to Komixi clips (`klip_kurgu.py` + `yayin_klip.py`), custom uploads, and `video-hf` news videos. Per-clip/per-video in-video text editor + re-render. | `POST /api/fonts/upload` with a valid TTF succeeds & persists in `otomasyon/fontlar/`; `POST /api/styles/preview` returns valid 1080×1920 PNG (`file` / Pillow check); `py -m pytest tests/test_stiller.py tests/test_klip_kurgu.py -q` passes; re-rendering a clip with a new font/caption updates MP4 hash and renders Turkish `ŞĞÜÖÇİ` cleanly. |
| 5 | *"create clips the way I want from cuts I upload... automatically create Shorts and Reels, with AI support add description, in-video visual effects and texts, and publish when I press Share"* | Chunked mobile-friendly Upload Studio: upload raw video cut → auto-transcribe (PC GPU Whisper or server RAM-gated Whisper small) → AI package via `buyuk_model.py` (Gemini 4 Neon / GPT-6.3 Astra: hook text, title, description, hashtags, emphasized words, punch-in zoom timestamps) → interactive preview & editor (trim, crop 9:16, captions, hook text, font/style, effects: zoom/punch-in, highlight words, progress bar, silence removal, loudnorm) → choose channel (`ctrl-agame` / `Komixsi`), platforms (Shorts / Reels), visibility → Share. | Upload 30 s test MP4 via chunked API → `auto-process` produces valid 1080×1920 H.264+AAC MP4 (`ffprobe` confirms `1080x1920`, `yuv420p`, audio stream, duration ≤60 s) + AI title/desc/tags JSON validated against schema; `POST /api/uploads/{id}/share?dry_run=1` validates full publish payload without posting. |
| 6 | *"manage everything: the news sources the content is pulled from"* | News Sources manager for `otomasyon/kaynaklar.json`: view/add/edit/disable/delete sources (RSS/Atom/RDF/Steam/Epic/Nintendo), manage `resmi_alanlar` & `sinirlar`, live "Kaynağı Test Et" fetch preview, git commit + Undo. | `POST /api/sources/test-fetch` on PlayStation Blog RSS returns ≥1 parsed candidate; adding + disabling a test source validates schema, commits to git, and `py -m pytest tests/test_haber_oto.py -q` passes; "Geri Al" reverts cleanly. |
| 7 | *"do all settings"* / *"everything about generated content"* | Form-based Turkish editors with plain explanations for `sosyal/ayarlar.json` (daily limits, preferred hours, quiet hours, hype thresholds, per-platform/language toggles, voice list, `buyuk_model` budgets), `otomasyon/klip-yayincilar.json` (streamers + clip thresholds), `otomasyon/modeller-sunucu.json` & `klip-modeller.json` (with banned-model guard), and `data/icerik.json` / `video/senaryo/*` overrides. | Saving a setting via `PUT /api/settings` passes schema validation, commits to git, and `py -m pytest tests/test_sosyal_yayinla.py tests/test_klip_modeller.py -q` passes; attempting to save `gpt-6.2-astra` or `gpt-6.2-sol` returns HTTP `422`. |
| 8 | *"edit and re-share the content of all platforms... edit automatically published content"* | Published Content Editor: in-place YouTube edit (`videos.update`: title, description, tags, privacy, thumbnail; `videos.delete` for both `tr` and `klip` channels); Instagram "Sil ve Yeniden Paylaş" (API `DELETE` if permitted else guided manual delete + re-share with warning); "Videoyu Düzenle ve Yeniden Paylaş" for burned-in text edits. | Dry-run & mocked API tests (`py -m pytest tests/test_yayin_duzenle.py -q`) verify YT `videos.update` preserves `categoryId` + untouched fields, YT `videos.delete` works for both `tr` and `klip`, IG delete checks permission & warns cleanly, and re-share updates `gonderilenler.json` without duplicate locks. |

---

## 5. Phased Implementation Plan

Every phase is independently deployable, usable by Cio, and verified by `py -m pytest tests -q` + live server checks (plus Devil's Advocate & Review Panel before each phase handoff).

### Phase A — Core Service, Login, Channel Listing Export & Read-Only Content Views (~1,200–1,600 LOC)
- **Goal:** `icerik-paneli` live on `https://cio-sunucu.tail1fc948.ts.net:8448/`, login working on phone & PC, full read-only visibility of **all** ctrl-agame IG/YT posts and Komixi YT videos (including private videos) via new `sosyal/kanal-liste.json` exported by `olcum.yml` + joined with `gonderilenler.json`/`olcum.json`, locally cached thumbnails, upcoming queue (read-only), Komixi clips from `data/klipler.json`, news sources, settings with plain Turkish explanations, and sync/pipeline health. Zero git write key, zero social tokens, zero `/var/www/medya/v` mount, zero `/home/haberci` read in Phase A; repo fetched over anonymous HTTPS every 2 minutes. Later-phase sections shown as disabled "Yakında" map items.
- **Immediate pre-A action:** Set `klip.otomatik_gizli = false` in `sosyal/ayarlar.json` immediately so no further private Komixi uploads occur (existing local approval page already displays waiting clips).
- **A1 Channel Listing Schema (`sosyal/kanal-liste.json`):**
  ```json
  {
    "surum": 1,
    "guncelleme": "2026-12-15T10:00:00+00:00",
    "hesaplar": {
      "ctrl_agame_instagram": {"platform": "instagram", "hesap": "ctrl_agame", "durum": "tamam|hata", "hata": "", "toplam": 0, "ogeler": [{"kimlik": "...", "tur": "IMAGE|VIDEO|CAROUSEL_ALBUM|REELS", "baslik": "", "aciklama": "...", "url": "https://...", "kucuk_resim": "https://...", "zaman": "2026-...", "gorunurluk": "public", "begeni": 0, "yorum": 0, "izlenme": 0}]},
      "ctrl_agame_youtube": {"platform": "youtube", "hesap": "ctrl_agame", "durum": "tamam|hata", "hata": "", "toplam": 0, "ogeler": [{"kimlik": "11-char", "tur": "SHORT|VIDEO", "baslik": "...", "aciklama": "...", "url": "https://...", "kucuk_resim": "https://...", "zaman": "2026-...", "gorunurluk": "public|unlisted|private", "sure_sn": 45, "izlenme": 0, "begeni": 0, "yorum": 0}]},
      "komixi_youtube": {"platform": "youtube", "hesap": "komixi", "durum": "tamam|hata", "hata": "", "toplam": 0, "ogeler": [...]}
    }
  }
  ```
  Paginated across all pages, fails soft per account, zero secrets in output.
- **Files:**
  - `tools/sosyal_olcum.py` & `.github/workflows/olcum.yml` (export `sosyal/kanal-liste.json`)
  - `panel/app.py`, `panel/auth.py`, `panel/repo.py` (anonymous HTTPS timer sync), `panel/data_loader.py` (parsers & joins + thumbnail cache with allowlist + traversal guard), `panel/settings_tr.py` (Turkish descriptions for all `ayarlar.json` keys)
  - `panel/templates/` + `panel/static/` (mobile-first Turkish UI, light/dark, 44px targets, CSP-safe)
  - `panel/Dockerfile`, `panel/requirements.txt`, `panel/docker-compose.yml`
  - `tests/test_panel_*.py`
- **Verification:** Phone-size (390×844) screenshot check of every page (`C:\Cihan.Ai\.scratch\icerik-paneli\ekran-A\`), API vs `kanal-liste.json` exact count match, auth/CSRF/rate-limit checks, `py -m pytest tests -q`.

### Phase B — Host Git Writer, Settings, News Sources, Streamers, Models, News/Scenario Edits & Per-Key Undo (~1,400–1,800 LOC)
- **Goal:** Full editing of `sosyal/ayarlar.json`, `otomasyon/kaynaklar.json` (with live test-fetch), `otomasyon/klip-yayincilar.json`, `otomasyon/modeller-sunucu.json` / `klip-modeller.json`, upcoming queue overrides (`sosyal/kuyruk-ozel.json`), and **news article + video-scenario editing** (`data/icerik-panel.json` / `video/senaryo-ozel/` — disjoint from `data/icerik.json` so `haber-oto` never conflicts and `sosyal.yml` is not triggered unintentionally). All writes go through the **out-of-container host-side writer** (separate user, allowlisted paths, `git commit -F`) with per-key Undo ("Geri Al"). Also adds phone-size screenshot check per phase.
- **Scope note (X / Reddit):** X and Reddit are explicitly **out of scope** for posting/editing (only IG + YT are active channels); Reddit RSS feeds remain readable as news sources in `otomasyon/kaynaklar.json`.
- **Files:**
  - `otomasyon/sunucu/panel-yazici.py` + systemd service (out-of-container git writer)
  - `panel/writer_client.py`, `panel/routers/settings.py`, `panel/routers/sources.py`, `panel/routers/streamers.py`, `panel/routers/models.py`, `panel/routers/history.py`, `panel/routers/news_edit.py`
  - `panel/validators.py` (strict schema + banned-model enforcement + Turkish error messages)
  - `tools/sosyal_yayinla.py` & `tools/sosyal_kuyruk.py` (honor `sosyal/kuyruk-ozel.json`)
  - `tests/test_panel_writer.py`, `tests/test_panel_sources_settings.py`
- **Risks:** Concurrent pushes with `haber-oto` / `sosyal.yml` (mitigated by disjoint panel-owned files + host writer retry loop); malformed `ayarlar.json` (mitigated by strict validator before commit).

### Phase C — Komixi Clip Waiting Room, Unified Font/Style Studio, Re-Render & Share (~2,000–2,400 LOC)
- **Goal:** `yayin_klip.py` preserves its text-free cut (`yayin_klip.py:2251`) + overlay/caption JSON + 1080p master so the server can genuinely re-render text/font/caption edits without `yt-dlp`. New PC clips sync automatically into the server panel waiting room. Cio previews, edits texts/hashtags/in-video captions/fonts/styles/layout/trim, re-renders (one heavy job at a time in a `MemoryMax`-capped worker scope, after re-running real-1080p full-filter-graph ARM64 benchmark), sees expected publish time on every card, and clicks Share (or **"Şimdi paylaş"** override with explicit confirm to bypass quiet hours/pacing). Panel-owned clip state lives in `data/klip-panel.json` (disjoint from `data/klipler.json`), clips lock while `publishing`, published files in `/var/www/medya/v/` use content-hash/UUID names, and the old local approval page becomes **read-only** once Phase C is live. Phone-size screenshot check required.
- **Files:**
  - `otomasyon/stiller.json` (default presets) + `otomasyon/fontlar/` (OFL/Apache `.ttf` only; non-OFL uploaded fonts stay local in `data/fonts/`, never committed to public repo)
  - `tools/klip_panel_esitle.py` (PC → server incremental sync of text-free cut + 1080p + proxy + JSON)
  - `tools/panel_ajan.py` (PC WebSocket worker with strict **job-kind allowlist**, **URL allowlist** `kick.com`/`youtube.com`, and **job leases**)
  - `tools/klip_kurgu.py`, `tools/yayin_klip.py`, `tools/klip_derleme.py`, `tools/sosyal_derle.py`, `video-hf/motor.js` (all 4+ font stacks wired to `otomasyon/stiller.json`; `drawtext` via `textfile=` + `expansion=none`; ASS `{}`/`\N` escaping)
  - `tools/sosyal_yayinla.py` (read `data/klip-panel.json` + support `simdi_paylas` pacing override)
  - `panel/routers/komixi.py`, `panel/routers/styles.py`, `panel/render_engine.py`, `panel/agent_hub.py`, `panel/disk_guard.py`
  - `tests/test_panel_komixi.py`, `tests/test_panel_styles.py`, `tests/test_klip_panel_esitle.py`
- **Risks:** Disk consumption from text-free + 1080p cuts (recomputed 2.0 GB Komixi cap + 5 GB free floor); real-1080p ARM64 render speed (verified by real benchmark before enabling server render); Turkish glyphs in libass/drawtext.

### Phase D — Custom Video Upload → AI Shorts & Reels Studio (~1,500–1,800 LOC)
- **Goal:** Cio uploads any video cut from phone or PC (upload size cap, UUID-only filename, `ffprobe` under timeout + `rlimit`; drafts stay in `panel.db` until Share, never pushed to public repo; sweeper never deletes uploaded raw cuts without PC backup + owner approval) → auto-transcribe → AI package queued to PC Worker by default (`buyuk_model.py`; no server provider login unless Cio approves dual-provider setup) → interactive editor (9:16 crop/blur, captions, hook, font/style, effects) → preview → Share (or "Şimdi paylaş") to `ctrl-agame` or `Komixsi` (ctrl-agame: Shorts and/or Reels; Komixi: YouTube Shorts only — Cio, 2026-12-15). One heavy render/transcribe job at a time in separate `MemoryMax` scope. Phone-size screenshot check required.
- **Files:**
  - `panel/routers/uploads.py` (chunked 5 MB resumable upload + job triggers)
  - `panel/upload_pipeline.py` (PC Worker AI/Whisper dispatcher; server fallback RAM-gated `faster-whisper small int8` in capped scope; ffmpeg 9:16 effects composer using `textfile=` + `expansion=none` + ASS escaping)
  - `data/yuklemeler-panel.json` (panel-owned publish manifest, read-only by `sosyal.yml`)
  - `tests/test_panel_uploads.py`, `tests/test_upload_pipeline.py`
- **Risks:** RAM contention with `klon-ses` (one heavy job in dedicated `MemoryMax` scope + `MemAvailable >= 2500 MB` gate); mobile upload interruption (5 MB chunks); PC offline during AI step (queued cleanly with manual edit always available).

### Phase E — Editing & Re-Sharing Already Published Content (~900–1,200 LOC)
- **Goal:** Full post-publish management across ctrl-agame and Komixi: in-place YouTube edits (title, description, tags, privacy, thumbnail) & delete; Instagram "Sil ve Yeniden Paylaş"; burned-in text re-render + re-share wizard; optional live Mode B platform sync. Phone-size screenshot check required.
- **Hardened Mode A Command Queue:** `sosyal/panel-komut-kuyruk.json` is **append-only** with `uuid`, `expires_at`, and `executed_ids` ledger (`sosyal/panel-komut-sonuc.json`), **excluded from Undo**, executed by `.github/workflows/panel-islem.yml` sharing the **`sosyal-paylasim` concurrency group** with `sosyal.yml` (prevents races on `gonderilenler.json` and pending-run drops). Every command validates IDs by strict regex (YouTube `^[A-Za-z0-9_-]{11}$`, Instagram `^[0-9]+$`) AND checks that the ID belongs to our own channels in `kanal-liste.json`/`gonderilenler.json`; all parameters pass via env/JSON file, never interpolated into `run:` shell text.
- **Files:**
  - `tools/yayin_duzenle.py` (YouTube `videos.update`, `videos.delete` for `tr`/`klip`, `thumbnails.set`; Instagram `DELETE /{ig-media-id}` + permission check)
  - `.github/workflows/panel-islem.yml` (shared concurrency group `sosyal-paylasim`, append-only queue executor) + fix `sosyal.yml` `--yt-hesap` support
  - `panel/routers/published.py` + `panel/platform_backend.py` (`GitHubActionsBackend` / `DirectApiBackend`)
  - `tests/test_yayin_duzenle.py`, `tests/test_panel_published.py`
- **Risks:** Missing `instagram_manage_contents` permission on `IG_TR_TOKEN` (detect proactively and fall back to guided manual-delete flow); YouTube `videos.update` field loss (always fetch-merge-put).

---

## 6. Edge Cases & Mitigations

1. **Concurrent pipeline runs (`haber-oto`, `haber-gunluk`, `sosyal.yml`, `video.yml`):** Panel uses an isolated git checkout + internal mutex + 3× clean fetch/reset/re-apply/push retry; never touches `/home/haberci/rockstargtavi`.
2. **Push conflicts:** Disjoint file ownership prevents merge conflicts; if two writers touch `data/klipler.json` simultaneously (e.g., `sosyal.yml` writing a YT URL while panel approves another clip), `git_writer.py` merges JSON by item key (same pattern as `video_site.py birlestir`) instead of blind overwrite.
3. **Half-uploaded files / Phone upload over Tailscale (large 200–500 MB cuts):** Chunked 5 MB `PUT /api/uploads/{id}/chunk` with SHA-256 verification and resumable offset; Nginx/Tailscale proxy timeouts bypassed because every chunk completes in <5 s. Stale incomplete uploads auto-cleaned after 24 h.
4. **Disk full (only 18 GB free today):** Hard guard blocks new uploads/syncs when `/` free < 5 GB; daily sweeper enforces 3.5 GB panel ceiling; optional 30-day pruning of published Komixi files in `/var/www/medya/v/klip-*`.
5. **RAM spike from `klon-ses` (~7–8.5 GB):** Container capped at `mem_limit: 2g`; local CPU Whisper checks `MemAvailable >= 2500 MB` before launching and defers cleanly if `klon-ses` is active.
6. **Token expiry / Missing IG delete permission:** Health dashboard surfaces `anahtar-kontrol` status (YT refresh health, IG token validity, `instagram_manage_contents` presence, `content_publishing_limit` live usage); warns Cio via Telegram before expiry.
7. **Big-model (`buyuk_model.py`) quota exhaustion:** Honors `BuyukModelEngelli` / `BuyukModelButceDoldu` fail-closed; never falls back to banned models (`gpt-6.2-astra`/`sol`) or small/free models for publish text. UI shows reset time and lets Cio edit/publish manually without AI.
8. **Instagram daily & anti-spam limits (`2207051`, `2207042`, `5258005`):** Panel reads `sosyal/engel.json` and `content_publishing_limit`, warns before manual Share if account is in cooldown or near daily cap, and lets Cio explicitly queue for next safe window or override.
9. **Long uploaded videos (>3 min for Shorts / >15 min or >300 MB for Reels):** Pre-check on upload completion via `ffprobe`; UI forces trim range selection (default ≤59 s for Shorts/Reels) before rendering.
10. **Turkish characters & unsafe filenames (`İ, ı, Ş, Ğ, Ü, Ö, Ç`, spaces, emojis):** All stored filenames slugified to ASCII (`klip_sosyal.guvenli` + UUID); original display title preserved in UTF-8 JSON; uploaded fonts validated for all 12 Turkish glyphs (`ÇĞİÖŞÜçğıöşü`) before acceptance.
11. **Server reboot mid-job:** `restart: unless-stopped` brings panel back automatically; startup sweep marks interrupted `running` jobs as `interrupted` (one-click retry), cleans orphaned `.tmp` files, and preserves SQLite state via WAL mode.

---

## 7. Open Decisions for Cio

1. **Social tokens on the server (Mode A vs. Mode B)?**
   - *Question:* Should Instagram/YouTube tokens stay **only in GitHub Secrets** (Mode A: safer, publishing/editing takes ~1–2 min via GitHub Actions), or may they also live in the server's locked `.env` file (Mode B: instant 3–5 s actions + real-time listing of every Instagram & YouTube post)?
   - *Recommended default:* **Start with Mode A** for Phases A–C (zero token duplication), and enable **Mode B** in Phase E if you want instant post edits and live browsing of manually uploaded IG/YT posts.
2. **Already-private Komixi YouTube videos — DECIDED (Cio, 2026-12-15):** leave them untouched on YouTube; the panel only lists them (labelled "Gizli") so they can be published/edited/deleted one by one in Phase E. `klip.otomatik_gizli` is already `false` (commit 042c053209): no new private uploads happen; automatic clips wait in the panel until Cio presses Share (Phase C).
3. **AI on server when your PC is off (`buyuk_model.py`)?**
   - *Question:* When your Windows PC is powered off and you upload a video cut from your phone, should AI jobs queue for your PC worker (default — zero provider login on server), or would you like to authorize installing **both** Gemini and Codex (two providers, avoiding single-provider dependency) on `cio-sunucu`?
   - *Recommended default:* **Queue AI jobs to the PC worker; no provider login installed on the server** unless Cio explicitly chooses dual-provider server AI later.
4. **Instagram delete permission (`instagram_manage_contents`)?**
   - *Question:* To let the panel automatically delete old Instagram posts during "Sil ve Yeniden Paylaş", Meta requires the `instagram_manage_contents` permission on `IG_TR_TOKEN` (if not already granted). Should we check/add that permission, or keep Instagram deletion manual in the IG app?
   - *Recommended default:* **Check current token scopes via `anahtar-kontrol.yml` first**; if missing, support manual-delete + 1-click re-share immediately and add the Meta permission whenever convenient.
5. **Retention period & media cleanup (17 GB free disk)?**
   - *Question:* How many days should waiting Komixi clips stay on the server before auto-cleanup, and may we prune already-published Komixi copies from `/var/www/medya/v/klip-*` after 30 days (saving ~1.3 GB; PC keeps originals)? Note: uploaded raw cuts are NEVER auto-deleted without PC backup + owner approval. Also, may we inspect the **29 GB** in `/var/lib/containerd` in a separate maintenance step?
   - *Recommended default:* **14 days** retention for synced waiting clips, **30 days** for `/var/www/medya/v/klip-*`, **5 GB** hard free-space floor, manual/PC-backed cleanup for custom uploads, and yes to inspecting `/var/lib/containerd`.
6. **Panel password:**
   - *Question:* What login password should be set for `https://cio-sunucu.tail1fc948.ts.net:8448/` (stored only as a salted hash in `.env`)?
   - *Recommended default:* Generate a strong random password on deploy into `~/servisler/icerik-paneli/ilk-sifre.txt` (`chmod 600`, never printed in logs/reports); owner changes it anytime via script or saves it in a password manager.
7. **Old local `Onay Sayfası.bat` (`klip_yayin.py sayfa`) fate?**
   - *Question:* Switch it to read-only once Phase C is live (preventing split-brain edits), then retire after 2 weeks?
   - *Recommended default:* **Read-only once Phase C is live**, then remove the `.bat` shortcut after 2 weeks.
8. ~~Komixi Instagram (Reels)~~ — **removed (Cio, 2026-12-15):** Komixi publishes ONLY as YouTube Shorts. No Komixi Instagram/Reels anywhere; the panel does not offer it (settings editor locks `klip.instagram = false`). Reels are for ctrl-agame only.

**Confirmed defaults (Cio's silence, 2026-12-15):** #1 Mode A — account tokens stay off the server, publishing/editing via GitHub with 5–15 min latency; #2 leave existing private Komixi videos untouched; #3 AI jobs queue until the PC is on; #5 retention 14 days for waiting clips/uploads, 30 days for published clip files, approval before any permanent deletion.

**Phase B write credential:** the host-side writer (`panelyazici` OS user, systemd) holds its own dedicated GitHub deploy key (write, this repo only), separate from the `haberci` key; the web container never holds a git key and only drops validated change requests into a group-locked local spool.

---

## 8. DA Round a — Answers

| # | Ruling | Answer & Changes Made in Plan |
|---|---|---|
| 1 | **Accepted (Blocker)** | Added "Şimdi paylaş" pacing override (skips quiet hours `klip.sessiz_saat_utc`, 5 h gap, 2/day limit with explicit confirmation), expected publish time on clip cards, and restated Mode A latency as **5–15 minutes** across §3.1, §3.4, and Phase C/D. |
| 2 | **Accepted (Blocker)** | Updated §3.1, §3.8, and Phase C so `yayin_klip.py` preserves its text-free cut (`yayin_klip.py:2251`) alongside overlay/caption JSON and the 1080p master; recomputed Komixi sync cap within the 3.5 GB budget and 5 GB free-disk floor. |
| 3 | **Accepted (Blocker)** | Replaced shared-file edits in §3.5 and Phases B/C/D with disjoint panel-owned files (`data/klip-panel.json`, `data/icerik-panel.json`, `data/yuklemeler-panel.json`) that `sosyal.yml` only reads; switched Undo to per-key inverse patches; added `publishing` lock. |
| 4 | **Accepted (Blocker)** | Replaced `panel-komut.json` in §3.1, §3.4, §3.5, and Phase E with append-only `sosyal/panel-komut-kuyruk.json` (UUID, expiry, executed-IDs ledger, excluded from Undo), shared `sosyal-paylasim` concurrency group in `panel-islem.yml`, regex + own-channel ledger ID validation, and env/JSON parameter passing (never interpolated into `run:` text). |
| 5 | **Accepted (Blocker)** | Removed git SSH write key from the web container (§3.1, §3.2, §3.5, Phase A/B). Phase A fetches public repo over anonymous HTTPS; Phase B+ uses an out-of-container host-side writer under a separate user accepting structured patches for allowlisted paths only (no second key). |
| 6 | **Accepted** | Added A1 in Phase A & §3.4: extend `tools/sosyal_olcum.py` + `.github/workflows/olcum.yml` to export full paginated channel listings (`sosyal/kanal-liste.json`: ctrl-agame IG + YT and Komixi YT including private videos) with local thumbnail caching on the panel; Phase A "all posts" acceptance uses `kanal-liste.json`. |
| 7 | **Accepted** | Updated §1.4, §3.1, and Phase C to include Instagram image cards (`sosyal_derle.py:182-188`, Archivo + Anton) and `klip_derleme.py` in the unified `otomasyon/stiller.json` consumers (covering all 4+ font stacks). |
| 8 | **Accepted** | Updated §3.1, §3.8, and Phase C/D: non-OFL/non-Apache uploaded fonts stay local in server `data/fonts/` and are never committed to the public repo; unpublished upload drafts remain in `panel.db` until Share. |
| 9 | **Accepted** | Assigned news article + video-scenario editing explicitly to Phase B (`data/icerik-panel.json` / `video/senaryo-ozel/`); Komixi Instagram later ruled out by Cio (2026-12-15: Komixi = YouTube Shorts only); stated X/Reddit posting is out of scope (Reddit remains RSS news source only). |
| 10 | **Accepted (with default)** | Updated §3.1, Phase D, and Open Decision #3: default is **AI jobs queue to the PC worker with no provider login on the server**; if Cio later opts into server-side AI, both Gemini and Codex (two providers) would be required to avoid single-provider dependency. |
| 11 | **Accepted** | Updated §3.1 and Phase C/D: heavy render/transcription jobs run strictly one at a time in a separate worker process/scope with its own `MemoryMax`; added requirement to re-run ARM64 render benchmark on a real 1080p clip with full filter graph before enabling server rendering. |
| 12 | **Accepted** | Added §3.3 and Phase B/C/D hardening rules: `drawtext` via `textfile=` + `expansion=none`, ASS `{}`/`\N` escaping, upload size cap + UUID-only filenames + `ffprobe` under timeout & `rlimit`, font size cap before parsing, `git commit -F <file>`. |
| 13 | **Accepted** | Updated §3.2 and Phase A/C: `/var/www/medya/v` is NOT mounted in Phase A; in Phase C+ published files use content-hash/UUID filenames (safe with 1-year immutable cache and non-guessable for private clips). |
| 14 | **Accepted** | Updated §3.8, Phase A, Phase C, and Open Decision #7: sweeper never permanently deletes uploaded raw cuts without PC backup + owner approval; local approval page becomes read-only once Phase C is live; `klip.otomatik_gizli = false` is applied immediately now. |
| 15 | **Accepted** | Updated §3.3 and Phase C: PC worker (`panel_ajan.py`) enforces strict job-kind allowlist, URL allowlist (`kick.com`, `youtube.com`), and job leases. |
| 16 | **Accepted** | Added phone-size (390×844) screenshot verification check to every phase (A–E). |
| Facts | **Fixed** | Corrected free disk to **17 GB**; documented `sosyal-tetik` shares `site_deploy` key; Phase A uses anonymous HTTPS fetch with no key (A2); Phase A acceptance uses `kanal-liste.json` (A3). |
