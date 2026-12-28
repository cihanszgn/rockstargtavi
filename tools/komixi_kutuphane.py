#!/usr/bin/env python3
"""Komixi klip kütüphanesi: bilgisayardaki bütün klip paketlerinin panel için özeti (model çağırmaz, ağ kullanmaz).

Her klip paketinin (cikti/<klasör>/klip-NN.json + .mp4) durumu tek yerden hesaplanır:
  elendi     otomatik jüri ya da hat reddetti (neden sade Türkçe), aynı anın başka sürümü var, Shorts'a uymuyor
  bekliyor   panelde Cio'nun kararını bekliyor (paylaşılmadı)
  hazir      onaylı ve medya sunucusunda; "Paylaş" ile hemen sıraya girer
  yayinda    YouTube bağlantısı var
  kaldirildi Cio panelden kaldırdı (silinmez; geri alınabilir)

Çıktı `~/.icerik-paneli/kutuphane.json` (KOMIXI_PANEL_DIZIN ile değişir); panel_ajan.py bunu panele gönderir.
`py tools/komixi_kutuphane.py` -> özet sayılar; `--json` tam belge.
"""
from __future__ import annotations

import argparse
import contextlib
import datetime as dt
import hashlib
import json
import os
import pathlib
import sys
import time
import threading

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

import klip_duzenle as kd  # noqa: E402
import klip_kilit as kl  # noqa: E402
import klip_sosyal as ks  # noqa: E402
import klip_yayin as ky  # noqa: E402
import klip_yeniden as kyn  # noqa: E402
import yayin_klip as yk  # noqa: E402

SURUM = 1
_VIDEO_OZETLERI = {}
_VIDEO_KILIDI = threading.Lock()


def video_sha256(yol, *, taze=False):
    """Gösterimde dosya bilgisiyle önbellek; gerçek onay/yüklemede mutlaka taze okuma."""
    yol = pathlib.Path(yol).resolve()
    with _VIDEO_KILIDI:
        st = yol.stat()
        anahtar = (str(yol), st.st_size, st.st_mtime_ns)
        if not taze and anahtar in _VIDEO_OZETLERI:
            return _VIDEO_OZETLERI[anahtar]
        h = hashlib.sha256()
        with open(yol, 'rb') as f:
            for parca in iter(lambda: f.read(1024 * 1024), b''):
                h.update(parca)
        son = yol.stat()
        if (st.st_size, st.st_mtime_ns, st.st_ctime_ns) != (son.st_size, son.st_mtime_ns, son.st_ctime_ns):
            raise ValueError('Video okunurken değişti; yeniden dene.')
        if len(_VIDEO_OZETLERI) > 4096:
            _VIDEO_OZETLERI.clear()
        _VIDEO_OZETLERI[anahtar] = h.hexdigest()
        return h.hexdigest()
SHORTS_AZAMI_SN = 180          # sosyal_yayinla.SHORTS_AZAMI_SN ile aynı (YouTube Shorts üst sınırı)
BEKLEME_SAKLAMA_GUN = 14       # bekleyen klip: bu kadar gün sonra panel silmeyi ÖNERİR (Cio onaylar)
YAYIN_SAKLAMA_GUN = 30         # paylaşılmış klibin dosyaları
DURUMLAR = ("bekliyor", "hazir", "yayinda", "elendi", "kaldirildi")
DURUM_AD = {"bekliyor": "Panelde bekliyor", "hazir": "Paylaşıma hazır", "yayinda": "YouTube'da yayında",
            "elendi": "Elendi", "kaldirildi": "Kaldırıldı"}
RED_NEDENI = {
    "kamera_yok": "Yayıncının kamerası klipte yeterince görünmüyor.",
    "komedi_puani_dusuk": "Jüri klibi yeterince komik bulmadı (puan eşiğin altında).",
    "juri_yetersiz": "Jüri değerlendirmesi tamamlanamadı (model cevap vermedi ya da kanıt eksik).",
    "degraded_no_audio": "Klipte ses sorunu var (ses yok ya da bozuk).",
}


def panel_dizini() -> pathlib.Path:
    return pathlib.Path(os.environ.get("KOMIXI_PANEL_DIZIN") or (pathlib.Path.home() / ".icerik-paneli"))


def kutuphane_yolu() -> pathlib.Path:
    return panel_dizini() / "kutuphane.json"


def red_metni(neden) -> str:
    n = str(neden or "").strip()
    return RED_NEDENI.get(n, f"Otomatik denetim reddetti ({n})." if n else "Otomatik denetim reddetti.")


def _zaman(epoch: float) -> str:
    return dt.datetime.fromtimestamp(epoch, dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def imza(o: dict) -> str:
    """Paket + video değişince değişen ucuz imza (boyut + değişim zamanı; içerik özeti yalnız onay için)."""
    h = hashlib.sha256()
    for y in (o["json"], o["mp4"]):
        st = os.stat(y)
        h.update(f"{pathlib.Path(y).name}:{st.st_size}:{st.st_mtime_ns};".encode())
    duz = kd.duzenleme_yolu(o["json"])
    if duz.exists():
        st = duz.stat()
        h.update(f"d:{st.st_size}:{st.st_mtime_ns}".encode())
    return h.hexdigest()[:16]


def duz_imza(json_yol) -> str:
    """Yalnız elle düzenleme dosyasının (başlık/açıklama/işaretler) içerik imzası. Yeniden basma videoyu değiştirir
    ama bu dosyaya dokunmaz; metin kaydı bu imzayla denetlenince arka arkaya gelen iki iş birbirini boşuna düşürmez."""
    try:
        veri = kd.duzenleme_yolu(json_yol).read_bytes()
    except OSError:
        return "yok"
    return hashlib.sha256(veri).hexdigest()[:16]


def _juri_puani(paket: dict, kayit: dict) -> float | None:
    for kaynak in (((kayit.get("kalite") or {}).get("juri") or {}), (paket.get("juri") or {})):
        p = kaynak.get("puan")
        if isinstance(p, (int, float)) and not isinstance(p, bool):
            return round(float(p), 1)
    return None


def hakem_bekleyenler() -> dict[str, str]:
    """{klip: yazı}: büyük modelde hakemin cevabını bekleyen klipler (hattın yerel bekleme listesinden); okunamazsa boş."""
    import bm_depo
    import buyuk_model as bm
    try:
        satirlar = bm_depo.oku_sikica(bm.veri_dizini() / "bekleyenler.json")[0]["kayitlar"] if bm.komixi_etkin_mi() else {}
        return {c: "İkinci hakemi bekliyor" if "(juri_astra," in str(r.get("neden")) else "Hakem bekliyor"
                for c, r in satirlar.items() if isinstance(r, dict) and r.get("sinif") in ("BEKLIYOR_KOTA", "BEKLIYOR_TEKRAR")}
    except Exception:                                # bilgi amaçlı yazı; kütüphaneyi durdurmaz
        return {}


def oge_ozeti(o: dict, manifest: dict, simdi: float | None = None, hakem: str = "") -> dict:
    simdi = simdi if simdi is not None else dt.datetime.now(dt.timezone.utc).timestamp()
    kayit = (manifest.get("ogeler") or {}).get(o["id"]) or {}
    paket = o["paket"]
    duz = kd.oku(o["json"])
    v = paket.get("video") or {}
    gen, yuk = int(v.get("genislik") or 0), int(v.get("yukseklik") or 0)
    sure = float(o.get("sure") or v.get("sure_sn") or 0)
    dikey = gen > 0 and yuk > gen
    uretim = os.stat(o["mp4"]).st_mtime
    yan = kyn.yan_kayit_oku(o["mp4"])
    engel = None if yan else kyn.temiz_uret_uygun(paket)
    temiz_neden = "" if yan else (engel or "Yazısız kesim henüz yok; bilgisayar kaynaktan üretebilir.")
    etiket, sinif = ky.durum_metni(o, manifest)
    yt = kayit.get("youtube") if isinstance(kayit.get("youtube"), str) and kayit["youtube"].startswith("https://") else ""
    red = kayit.get("otomatik_red")
    kurtar = duz.get("panel_kurtar") is True
    neden = ""
    if yt:
        durum = "yayinda"
    elif duz.get("panel_kaldir") is True:
        durum, neden = "kaldirildi", "Cio panelden kaldırdı; dosyalar duruyor."
    elif sure > SHORTS_AZAMI_SN:
        durum, neden = "elendi", f"Klip {sure:.0f} sn; YouTube Shorts en çok {SHORTS_AZAMI_SN} sn olabilir."
    elif gen and yuk and not dikey:
        durum, neden = "elendi", f"Video dikey değil ({gen}x{yuk}); Shorts dikey olmalı."
    elif o.get("yok_notu"):
        durum, neden = "elendi", "Aynı anın daha iyi bir sürümü kütüphanede var."
    elif isinstance(red, dict) and not kurtar:
        durum, neden = "elendi", red_metni(red.get("neden"))
    elif red is True and not kurtar:
        durum, neden = "elendi", "Cio daha önce paylaşımdan geri çekti."
    elif sinif in ("yayinda",) and ks.kalite_gecerli(kayit):
        durum = "hazir"
    else:
        durum = "bekliyor"
        if sinif == "dustu":
            neden = "Önceki onay geçersiz: klip sonradan değişti; Paylaş'ta yeniden denetlenir."
        elif kurtar:
            neden = "Cio elendi kararını geri aldı; Paylaş'ta jüri kararı Cio adına geçersiz sayılır."
        elif hakem and sinif == "yok":
            etiket = hakem
    yas_gun = (simdi - uretim) / 86400
    saklama = YAYIN_SAKLAMA_GUN if durum == "yayinda" else BEKLEME_SAKLAMA_GUN
    yayinda = kayit.get("yayinda") if isinstance(kayit.get("yayinda"), dict) else {}
    taban = str(manifest.get("taban") or "")
    taban = taban if not taban or taban.endswith("/") else taban + "/"
    onizleme_url = (taban + yayinda["mp4_540"]) if taban and yayinda.get("mp4_540") and ks.yayinda_gecerli(kayit) else ""
    aciklama = (yan or {}).get("aciklama") or {}
    son = (yan or {}).get("duzenleme")
    if isinstance(son, dict) and "metin" in son:   # panelden yeniden basıldı: form şimdiki yazıyı/stili göstersin
        aciklama = son
    son = son if isinstance(son, dict) and "metin" in son else {}
    alt = (yan or {}).get("altyazi") if isinstance((yan or {}).get("altyazi"), dict) else {}
    altyazi = [{"i": i, "metin": " ".join(str(x) for x in (ol.get("satirlar") or [])),
                "bas": ol.get("bas"), "bit": ol.get("bit")}
               for i, ol in enumerate(alt.get("olaylar") or []) if isinstance(ol, dict)]
    kes_bas, kes_son = float(son.get("kes_bas") or 0), float(son.get("kes_son") or 0)
    sure_ozgun = float((yan or {}).get("sure_sn") or sure)
    sure_kalan = sure_ozgun - kes_bas - kes_son if (kes_bas or kes_son) else sure
    return {
        "kimlik": o["id"], "goreli": o["goreli"], "imza": imza(o), "duz_imza": duz_imza(o["json"]),
        "video_sha256": video_sha256(o["mp4"]),
        "yayinci": o.get("yayinci") or "", "kisa_ad": o.get("kisa_ad") or "", "oyun": o.get("oyun") or "",
        "kanal_url": o.get("kanal_url") or "", "vod_url": str(paket.get("vod_url") or ""),
        "yayin_tarihi": o.get("yayin_tarihi") or "", "uretim": _zaman(uretim),
        "baslik": o["metin"]["baslik"], "aciklama": o["metin"]["aciklama"], "etiketler": list(o["metin"]["etiketler"]),
        "elle_metin": "metin" in (o.get("elle") or {}),
        "sure_sn": round(sure_kalan, 1), "sure_ozgun": round(sure_ozgun, 1), "boyut": [gen, yuk], "dikey": dikey,
        "juri_puani": _juri_puani(paket, kayit),
        "durum": durum, "durum_ad": etiket if hakem and etiket == hakem else DURUM_AD[durum], "neden": neden, "onay_durumu": etiket,
        "kurtarildi": kurtar,
        "temiz": bool(yan), "temiz_neden": temiz_neden, "temiz_uretilebilir": not yan and not engel,
        "yazi": {"metin": aciklama.get("metin") or "", "stil": aciklama.get("stil") or "",
                 "bas_sn": aciklama.get("bas_sn"), "bit_sn": aciklama.get("bit_sn"),
                 "boyut_carpan": son.get("boyut_carpan"), "dikey_kayma": son.get("dikey_kayma"),
                 "kes_bas": kes_bas, "kes_son": kes_son,
                 "altyazi": list(son.get("altyazi") or []), "altyazi_pay": son.get("altyazi_pay"),
                 "alt_pay_ozgun": alt.get("alt_pay") or (955 if altyazi else None)} if yan else None,
        "altyazi": altyazi,
        "youtube_url": yt, "onizleme_url": onizleme_url,
        "uyarilar": list(dict.fromkeys(o.get("uyarilar") or []))[:6],
        "surumler": kyn.surumler(o["json"])[:10],
        "yas_gun": round(yas_gun, 1), "silme_onerisi": yas_gun > saklama and durum in ("bekliyor", "elendi", "kaldirildi", "yayinda"),
    }


def kur(d: pathlib.Path | None = None, manifest_yolu: pathlib.Path | None = None) -> dict:
    d = d or yk.calisma_dizini()
    manifest = ks.yukle(manifest_yolu or ky.manifest_yolu())
    ogeler = [o for o in ky.tara(d) if o["tur"] == "klip"]
    simdi = dt.datetime.now(dt.timezone.utc).timestamp()
    ozet = []
    hatalar = []
    hakemler = hakem_bekleyenler()
    for o in ogeler:
        try:
            ozet.append(oge_ozeti(o, manifest, simdi, hakemler.get(o["id"], "")))
        except (OSError, ValueError, KeyError, TypeError) as e:
            hatalar.append(f"{o['id']}: {type(e).__name__}")
    import komixi_yukleme_temizlik as kt
    ozet.extend(kt.cleaned_library_rows(d / "cikti", manifest, {x["kimlik"] for x in ozet}))
    sayim = {k: sum(1 for x in ozet if x["durum"] == k) for k in DURUMLAR}
    return {"surum": SURUM, "olusturma": _zaman(simdi), "paket_sayisi": len(ozet), "sayim": sayim,
            "ogeler": ozet, "hatalar": hatalar[:20]}


def _yaz_kilitsiz(belge: dict, yol: pathlib.Path) -> None:
    import json_guvenli
    # Benzersiz geçici ad: günlük tur ve panel ajanı aynı anda yazsa da birbirinin geçici dosyasını ezmez. Windows'ta
    # dosyayı o an açık tutan okuyucu (eski kodlu süreç dahil) os.replace'i kısa süre reddedebilir: birkaç kez denenir.
    gecici = yol.with_name(f"{yol.name}.{os.getpid()}.{id(belge):x}.{os.urandom(3).hex()}.tmp")
    try:
        gecici.write_text(json.dumps(belge, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        for deneme in range(40):
            try:
                json_guvenli.degistir(gecici, yol)
                return
            except PermissionError:
                if deneme == 39:
                    raise
                time.sleep(0.05)
    finally:
        gecici.unlink(missing_ok=True)


def yaz(belge: dict, yol: pathlib.Path | None = None) -> pathlib.Path:
    import json_guvenli
    """Kütüphaneyi atomik yazar; aynı anda yazanlar kısa kilitle sıraya girer (günlük tur + panel ajanı)."""
    yol = pathlib.Path(yol or kutuphane_yolu())
    yol.parent.mkdir(parents=True, exist_ok=True)
    with json_guvenli.kilit(yol):
        _yaz_kilitsiz(belge, yol)
    return yol


@contextlib.contextmanager
def guncelle(yol: pathlib.Path | None = None):
    import json_guvenli
    """Oku-değiştir-yaz tek kilit altında: `with guncelle() as belge: belge[...] = ...` (araya başka yazar giremez)."""
    yol = pathlib.Path(yol or kutuphane_yolu())
    yol.parent.mkdir(parents=True, exist_ok=True)
    with json_guvenli.kilit(yol):
        belge = None
        for _ in range(40):
            try:
                import json_guvenli
                belge = json.loads(json_guvenli.oku(yol))
                break
            except FileNotFoundError:
                belge = {}
                break
            except PermissionError:
                # Windows: eski kodlu bir yazar o an dosyayı değiştiriyor; okunamayan kütüphane boş sayılıp ezilmez.
                time.sleep(0.05)
        if belge is None:
            raise OSError(f"kütüphane okunamadı: {yol}")
        if not isinstance(belge, dict):
            raise ValueError(f"kütüphane bozuk: {yol}")
        yield belge
        _yaz_kilitsiz(belge, yol)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--json", action="store_true", help="tam belgeyi yazdır")
    ap.add_argument("--yazma", action="store_true", help="kutuphane.json yazılmaz")
    a = ap.parse_args(argv)
    belge = kur()
    if not a.yazma:
        yaz(belge)
    if a.json:
        print(json.dumps(belge, ensure_ascii=False, indent=1))
    else:
        print(f"paket {belge['paket_sayisi']}, kütüphane {len(belge['ogeler'])}: "
              + ", ".join(f"{DURUM_AD[k]} {v}" for k, v in belge["sayim"].items()))
        for h in belge["hatalar"]:
            print("UYARI", h)
    return 0


if __name__ == "__main__":
    sys.exit(main())
