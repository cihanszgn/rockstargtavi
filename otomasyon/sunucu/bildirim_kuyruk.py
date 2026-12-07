#!/usr/bin/env python3
"""Site otomasyonu bildirim kuyruğu (cio-sunucu, kullanıcı haberci).

Bildirim önce diske yazılır, sonra n8n webhook'una gönderilir; Telegram gerçekten
kabul edince (n8n cevabı Telegram'dan sonra verir) silinir. Gitmeyen mesaj kuyrukta
kalır ve `bildirim-kuyruk.timer` 5 dakikada bir yeniden dener.

  bildirim_kuyruk.py ekle     metin stdin'den; kuyruğa yazar ve hemen göndermeyi dener
                              çıkış 0 = gitti, 3 = kuyrukta bekliyor
  bildirim_kuyruk.py bosalt   bekleyenleri gönderir (zamanlayıcı bunu çağırır)
  bildirim_kuyruk.py durum    bekleyen ve bırakılan sayısı

Sınırlar: Telegram'ın reddettiği mesaj (HTTP 422) 3 denemeden sonra, geçici arızada
bekleyen mesaj 24 saat sonra `gonderilemeyen/` klasörüne taşınır ve günlüğe
KALICI HATA yazılır; kuyruk tıkanmaz. Her mesajın sabit kimliği vardır, n8n aynı
kimliği ikinci kez göndermez (çift mesaj olmaz). Adres günlüğe yazılmaz.
"""
from __future__ import annotations

import fcntl
import json
import os
import sys
import time
import urllib.error
import urllib.request
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

H = Path(os.environ.get("BILDIRIM_EV", "/home/haberci"))
ADRES = H / ".bildirim-adresi"
KUYRUK = H / "calisma" / "bildirim-kuyruk"
BIRAKILAN = KUYRUK / "gonderilemeyen"
GUNLUK = H / "gunluk" / "bildirim-kuyruk.log"
KALICI_SINIR = 3
GECICI_SAAT = 24
TZ_TR = timezone(timedelta(hours=3))


def yaz(msg: str) -> None:
    satir = f"{datetime.now(TZ_TR).strftime('%Y-%m-%d %H:%M:%S')} [bildirim-kuyruk] {msg}"
    GUNLUK.parent.mkdir(parents=True, exist_ok=True)
    with GUNLUK.open("a", encoding="utf-8") as fh:
        fh.write(satir + "\n")
    print(satir, flush=True)


def kaydet(yol: Path, veri: dict) -> None:
    gecici = yol.with_suffix(".tmp")
    gecici.write_text(json.dumps(veri, ensure_ascii=False), encoding="utf-8")
    os.replace(gecici, yol)


def gonder(adres: str, metin: str, kimlik: str) -> tuple[bool, bool, str]:
    """-> (gitti, kalici, hata). 422 = Telegram reddetti (kalıcı); diğer hatalar geçici."""
    istek = urllib.request.Request(
        adres,
        data=json.dumps({"metin": metin, "kimlik": kimlik}, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json; charset=utf-8", "User-Agent": "cio-bildirim-kuyruk/1.0"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(istek, timeout=30) as cevap:
            ham = cevap.read().decode("utf-8", errors="replace")
            kod = cevap.status
    except urllib.error.HTTPError as h:
        return False, h.code == 422, f"HTTP {h.code}: {h.read().decode('utf-8', errors='replace')[:200]}"
    except (urllib.error.URLError, TimeoutError, OSError) as h:
        return False, False, f"webhook'a ulaşılamadı ({type(h).__name__})"
    if not 200 <= kod < 300:
        return False, False, f"HTTP {kod}"
    try:
        govde = json.loads(ham) if ham.strip() else {}
    except json.JSONDecodeError:
        govde = {}
    if isinstance(govde, dict) and govde.get("ok") is False:
        return False, bool(govde.get("kalici")), f"ok=false: {str(govde.get('hata', ''))[:200]}"
    return True, False, ""


def birak(yol: Path, veri: dict, adres: str) -> None:
    BIRAKILAN.mkdir(parents=True, exist_ok=True)
    hedef = BIRAKILAN / yol.name
    kaydet(hedef, veri)
    yol.unlink(missing_ok=True)
    yaz(f"KALICI HATA: bildirim {veri['deneme']} denemede gönderilemedi ve bırakıldı. "
        f"Neden: {veri['son_hata']} · Tam metin: {hedef}")
    ok, _, hata = gonder(
        adres,
        f"⚠️ Site otomasyonu: bir bildirim {veri['deneme']} denemede Telegram'a gönderilemedi ve bırakıldı.\n"
        f"Neden: {veri['son_hata'][:200]}\nTam metin sunucuda: {hedef.parent.name}/{hedef.name}",
        "birakildi-" + veri["kimlik"],
    )
    if not ok:
        yaz(f"KALICI HATA: bırakılan bildirimin uyarısı da gönderilemedi: {hata}")


def bosalt(yalniz: str | None = None) -> bool:
    """Kuyruğu gönderir. -> `yalniz` kimlikli mesaj gitti mi (yalniz yoksa True)."""
    if not ADRES.is_file() or not ADRES.read_text().strip():
        yaz("HATA: bildirim adresi tanımlı değil; mesajlar kuyrukta bekliyor")
        return False
    adres = ADRES.read_text().strip()
    KUYRUK.mkdir(parents=True, exist_ok=True)
    hedef_gitti = yalniz is None
    with (KUYRUK / ".kilit").open("w") as kilit:
        fcntl.flock(kilit.fileno(), fcntl.LOCK_EX)  # sıra bekler: aynı mesaj iki süreçten gitmesin
        for yol in sorted(KUYRUK.glob("*.json")):
            try:
                veri = json.loads(yol.read_text(encoding="utf-8"))
                metin, kimlik = veri["metin"], veri["kimlik"]
            except Exception:
                BIRAKILAN.mkdir(parents=True, exist_ok=True)
                yol.replace(BIRAKILAN / ("bozuk-" + yol.name))
                yaz(f"KALICI HATA: kuyruk dosyası okunamadı, kenara alındı: bozuk-{yol.name}")
                continue
            ok, kalici, hata = gonder(adres, metin, kimlik)
            if ok:
                yol.unlink(missing_ok=True)
                if veri.get("deneme"):
                    yaz(f"bekleyen bildirim gönderildi ({veri['deneme']} başarısız denemeden sonra)")
                if kimlik == yalniz:
                    hedef_gitti = True
                continue
            veri["deneme"] = int(veri.get("deneme", 0)) + 1
            veri["son_hata"] = hata[:300]
            if kalici:
                veri["kalici_deneme"] = int(veri.get("kalici_deneme", 0)) + 1
            yas = (time.time() - float(veri.get("olusturma", time.time()))) / 3600
            if veri.get("kalici_deneme", 0) >= KALICI_SINIR or yas >= GECICI_SAAT:
                birak(yol, veri, adres)
                continue
            kaydet(yol, veri)
            yaz(f"bildirim GÖNDERİLEMEDİ (deneme {veri['deneme']}), kuyrukta: {hata}")
            if not kalici:
                break  # webhook/Telegram şu an yok; kalanları sonraki turda dene
    return hedef_gitti


def main() -> int:
    komut = sys.argv[1] if len(sys.argv) > 1 else ""
    if komut == "ekle":
        metin = sys.stdin.read()[:3500]
        if not metin.strip():
            yaz("boş bildirim atlandı")
            return 0
        KUYRUK.mkdir(parents=True, exist_ok=True)
        kimlik = "site-" + uuid.uuid4().hex[:24]
        ad = f"{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S')}-{kimlik}.json"
        kaydet(KUYRUK / ad, {"kimlik": kimlik, "metin": metin, "olusturma": time.time(),
                             "deneme": 0, "kalici_deneme": 0, "son_hata": ""})
        return 0 if bosalt(kimlik) else 3
    if komut == "bosalt":
        bosalt()
        return 0
    if komut == "durum":
        b = len(list(KUYRUK.glob("*.json"))) if KUYRUK.is_dir() else 0
        k = len(list(BIRAKILAN.glob("*.json"))) if BIRAKILAN.is_dir() else 0
        print(f"bekleyen={b} birakilan={k}")
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main())
