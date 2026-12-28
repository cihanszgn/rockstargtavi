"""Günlük kanal paylaşım özeti ve sessiz durma alarmı (DA 1).

4 kanalı tek Telegram mesajında özetler (İstanbul günü):
  1. Komixi YouTube Shorts (gizli + açık)
  2. CTRL+A GAME Instagram Kartlar
  3. CTRL+A GAME Instagram Reels
  4. CTRL+A GAME YouTube Video/Shorts

Her kanal için: paylaşılan / bekleyen / neden (kuyruk boş, sessiz saat, büyük model engelli, degraded_no_audio, vb.)
ve belirlenen saatten sonra 0 paylaşım varsa ALARM satırı üretir.
`--kuru`: yalnız ekrana yazdırır (Telegram göndermez).
`--gonder`: mevcut `klip_yayin.telegram_gonder` + `klip_sosyal._telegram_kacis` ile yollar.
"""
from __future__ import annotations

import argparse
import datetime
import json
import os
import pathlib
import re
import sys
from typing import Any

KOK = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(KOK / "tools"))

import buyuk_model as bm  # noqa: E402
import klip_sosyal as ks  # noqa: E402
import sosyal_kuyruk as sk  # noqa: E402
import video_uret as vu  # noqa: E402

IST_TZ = datetime.timezone(datetime.timedelta(hours=3))
VARSAYILAN_ALARM_SAAT = 18


def _json_oku(yol: pathlib.Path, varsayilan: Any) -> Any:
    try:
        return json.loads(pathlib.Path(yol).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return varsayilan


def _ist_gun_tarihi(zaman_str: str) -> str | None:
    s = str(zaman_str or "").strip()
    if not s:
        return None
    try:
        dt = datetime.datetime.fromisoformat(s.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=datetime.timezone.utc)
        return dt.astimezone(IST_TZ).strftime("%Y-%m-%d")
    except ValueError:
        return s[:10] if len(s) >= 10 else None


def _sessiz_saat_icinde_mi(utc_saat: int, aralik: dict[str, Any] | None) -> bool:
    if not isinstance(aralik, dict):
        return False
    bas, son = aralik.get("bas"), aralik.get("son")
    if not isinstance(bas, int) or not isinstance(son, int):
        return False
    if bas == son:
        return False
    if bas < son:
        return bas <= utc_saat < son
    return utc_saat >= bas or utc_saat < son


def _videosu_bekleyen(haberler: Any, videolar: Any, ayar: dict[str, Any], kok: pathlib.Path,
                      simdi: datetime.datetime) -> dict[str, Any] | None:
    """Üretim sırasının kuralına (video_uret.video_sirasinda) uyan ama hazır Türkçe videosu olmayan yeni haberler.
    Veri ya da başlangıç anı yoksa veya bekleyen yoksa None. Bozuk kayıt özeti düşürmez, satırda "okunamadı" yazar."""
    video = ayar.get("video") if isinstance(ayar.get("video"), dict) else {}
    gemini = video.get("gemini") if isinstance(video.get("gemini"), dict) else {}
    baslangic = sk.zaman(gemini.get("baslangic"))
    if baslangic is None or not isinstance(haberler, list) or not isinstance(videolar, dict):
        return None
    saatler: list[int] = []
    try:
        for h in haberler:
            if not vu.video_sirasinda(h, "tr", ayar, baslangic, simdi.date(), arsiv=True, senaryo_dizini=kok / "video" / "senaryo"):
                continue
            kayit = (videolar.get(h["id"]) or {}).get("tr")
            if not kayit or kayit.get("beklet"):  # bekletilen: hatalı çıktı, yeniden üretilecek
                saatler.append(max(0, int((simdi - sk.eklenme_ani(h)).total_seconds() // 3600)))
    except (AttributeError, KeyError, TypeError, ValueError) as e:
        return {"hata": f"{type(e).__name__}: {e}"}
    return {"adet": len(saatler), "en_eski_saat": max(saatler)} if saatler else None


def ozet_hesapla(
    *,
    kok: pathlib.Path = KOK,
    simdi: datetime.datetime | None = None,
    alarm_saat: int = VARSAYILAN_ALARM_SAAT,
    veri_dizin: pathlib.Path | None = None,
    yayin_dizin: pathlib.Path | None = None,
    gonderilenler: dict[str, Any] | None = None,
    klipler: dict[str, Any] | None = None,
    videolar: dict[str, Any] | None = None,
    icerik: dict[str, Any] | list[Any] | None = None,
    ayarlar: dict[str, Any] | None = None,
    yayin_durum: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build structured daily summary across all 4 channels + big-model budget/blocked status."""
    now_ist = (simdi.astimezone(IST_TZ) if simdi and simdi.tzinfo else
               simdi.replace(tzinfo=IST_TZ) if simdi else datetime.datetime.now(IST_TZ))
    now_utc = now_ist.astimezone(datetime.timezone.utc)
    gun = now_ist.strftime("%Y-%m-%d")
    saat_ist = now_ist.hour

    ayar = ayarlar if isinstance(ayarlar, dict) else _json_oku(kok / "sosyal" / "ayarlar.json", {})
    gond = gonderilenler if isinstance(gonderilenler, dict) else _json_oku(kok / "sosyal" / "gonderilenler.json", {})
    klip_m = klipler if isinstance(klipler, dict) else _json_oku(kok / "data" / "klipler.json", {})
    vid_m = videolar if isinstance(videolar, dict) else _json_oku(kok / "data" / "videolar.json", {})
    ic_ham = icerik if icerik is not None else _json_oku(kok / "data" / "icerik.json", {})

    # 1. Bugün paylaşılanlar (İstanbul günü)
    komixi_yt = 0
    komixi_gizli = 0
    ctrl_ig_kart = 0
    ctrl_ig_reel = 0
    ctrl_yt = 0

    for anahtar, kayit in gond.items():
        if not isinstance(kayit, dict) or kayit.get("durum") != "tamam":
            continue
        k_gun = _ist_gun_tarihi(kayit.get("zaman") or kayit.get("niyet_zamani") or "")
        if k_gun != gun:
            continue
        parcalar = str(anahtar).split("|")
        bicim = parcalar[3] if len(parcalar) == 4 else ""
        platform = kayit.get("platform") or (parcalar[2] if len(parcalar) == 4 else "")
        tur = kayit.get("sosyal_tur") or ""
        if tur in ("klip", "derleme") or (len(parcalar) == 4 and parcalar[1] in ("klip", "derleme")):
            if platform == "youtube":
                komixi_yt += 1
                if kayit.get("gizli"):
                    komixi_gizli += 1
        else:
            if platform == "instagram" and bicim == "gorsel":
                ctrl_ig_kart += 1
            elif platform == "instagram" and bicim == "reel":
                ctrl_ig_reel += 1
            elif platform == "youtube":
                ctrl_yt += 1

    # 2. Bekleyenler ve nedenler
    # a) Komixi YT Shorts
    klip_ogeler = klip_m.get("ogeler") if isinstance(klip_m.get("ogeler"), dict) else {}
    komixi_bekleyen_onayli = 0
    komixi_kuyrukta = 0
    komixi_gecici_nedenler: dict[str, int] = {}
    komixi_sayilan: set[str] = set()
    for cid, e in klip_ogeler.items():
        if not isinstance(e, dict) or e.get("youtube"):
            continue
        if ks.onay_gecerli(e):
            komixi_bekleyen_onayli += 1
            komixi_sayilan.add(str(cid))
        elif isinstance(e.get("kuyruk"), dict):
            komixi_kuyrukta += 1
            komixi_sayilan.add(str(cid))
        red = e.get("otomatik_red")
        if isinstance(red, dict) and red.get("gecici") is True:
            n = str(red.get("neden") or "gecici")
            komixi_gecici_nedenler[n] = komixi_gecici_nedenler.get(n, 0) + 1
    # Büyük mod (§3.11): bekleme listesindeki her klip bir kez sayılır (R10); düğme kapalıyken hiçbir şey eklenmez.
    buyuk_hat = None
    komixi_ek_bekleyen = 0
    if bm.komixi_etkin_mi(ayar):
        import klip_buyuk_hat as kbh
        b_ayar = bm.buyuk_model_ayari(ayar)
        buyuk_hat = kbh.ozet(kbh.ortam(simdi=now_ist.timestamp(), veri_dizin=veri_dizin or bm.veri_dizini(), b_ayar=b_ayar,
                                       anlik_kok=b_ayar.get("anlik_dizini") or None), klip_ogeler)
        komixi_ek_bekleyen = len(set(buyuk_hat["bekleyen_klipler"]) - komixi_sayilan)
        for sinif, b in buyuk_hat["bekleyen"].items():
            if sinif in kbh.BEKLEYEN_SINIF:
                komixi_gecici_nedenler[sinif] = komixi_gecici_nedenler.get(sinif, 0) + b["adet"]

    # b) CTRL+A GAME videolar (IG Reels & YT Shorts bekleyenler)
    vid_map = vid_m.get("videolar") if isinstance(vid_m.get("videolar"), dict) else {}
    en_eski_gun = int(ayar.get("en_eski_gun", 5) or 5)
    sinir_tarih = (now_ist - datetime.timedelta(days=en_eski_gun)).strftime("%Y-%m-%d")
    reel_bekleyen = 0
    yt_bekleyen = 0
    for _, diller in vid_map.items():
        if not isinstance(diller, dict):
            continue
        for _, v in diller.items():
            if not isinstance(v, dict):
                continue
            ug = _ist_gun_tarihi(v.get("uretildi") or "") or ""
            if ug and ug < sinir_tarih:
                continue
            if not v.get("instagram"):
                reel_bekleyen += 1
            if not v.get("youtube"):
                yt_bekleyen += 1

    # c) CTRL+A GAME IG Kartlar (son en_eski_gun haberlerinden henüz gorsel paylaşılmayanlar)
    haberler = ic_ham.get("haberler") if isinstance(ic_ham, dict) else (ic_ham if isinstance(ic_ham, list) else [])
    kart_bekleyen = 0
    for h in haberler or []:
        if not isinstance(h, dict):
            continue
        hid = str(h.get("id") or "")
        htarih = str(h.get("tarih") or "")[:10]
        if not hid or (htarih and htarih < sinir_tarih):
            continue
        g_anahtar = f"{hid}|tr|instagram|gorsel"
        if g_anahtar not in gond:
            kart_bekleyen += 1

    # 3. Büyük model bütçe, katman tavanları ve engelli durumu (+ engelli_bekliyor VOD'lar)
    vd = veri_dizin or bm.veri_dizini()
    butce = bm.butce_ozeti(veri_dizin=vd, ayar=bm.buyuk_model_ayari(ayar), simdi=now_ist.timestamp())
    engelli = bm.engelli_oku(vd)
    aktif_engelli = engelli if (isinstance(engelli, dict) and engelli.get("tarih_ist") == gun) else None
    komixi_engel = aktif_engelli if aktif_engelli and "komixi" in str(aktif_engelli.get("hat", "")) else None
    ctrl_engel = aktif_engelli
    if bm.bm_gecis_var(vd):  # v4: olay dosyaları; süre bitişe, cevap kanala göre (B1-B3)
        aktif_engelli, komixi_engel, ctrl_engel = bm._bm_engel().ozet_uclusu(now_ist.timestamp(), veri_dizin=vd)

    if yayin_durum is None:
        yd = yayin_dizin or pathlib.Path(os.environ.get("YAYIN_KLIP_DIZIN", r"C:\Cihan.Ai\.scratch\yayin-klip"))
        yayin_durum = _json_oku(yd / "durum.json", {})
    engelli_vodlar: list[dict[str, Any]] = []
    vod_harita = yayin_durum.get("vod") if isinstance(yayin_durum, dict) and isinstance(yayin_durum.get("vod"), dict) else {}
    for anahtar, rec in sorted(vod_harita.items()):
        if isinstance(rec, dict) and rec.get("durum") == "engelli_bekliyor":
            engelli_vodlar.append({
                "anahtar": anahtar,
                "yayinci": rec.get("yayinci") or anahtar,
                "en_erken_sifirlama": rec.get("en_erken_sifirlama"),
                "neden": rec.get("engelli_nedeni"),
            })

    video_sessiz = _sessiz_saat_icinde_mi(now_utc.hour, ayar.get("video_sessiz_saat_utc"))
    klip_ayar = ayar.get("klip") if isinstance(ayar.get("klip"), dict) else {}
    klip_sessiz = _sessiz_saat_icinde_mi(now_utc.hour, klip_ayar.get("sessiz_saat_utc"))

    def _komixi_neden() -> str:
        if komixi_yt > 0:
            return f"normal ({komixi_gizli} gizli)" if komixi_gizli else "normal"
        if engelli_vodlar:
            sifir = sorted(str(v["en_erken_sifirlama"]) for v in engelli_vodlar if v.get("en_erken_sifirlama"))
            ilk = sifir[0] if sifir else "?"
            return f"{len(engelli_vodlar)} VOD engelli bekliyor (sıfırlanma: {ilk})"
        if komixi_engel:
            return f"büyük model engelli (sıfırlanma: {komixi_engel.get('en_erken_sifirlama') or '?'})"
        if komixi_gecici_nedenler:
            oz = ", ".join(f"{k}={v}" for k, v in sorted(komixi_gecici_nedenler.items()))
            return f"geçici beklemede ({oz})"
        if komixi_bekleyen_onayli > 0:
            return "onaylı klip sosyal.yml turunu bekliyor"
        if klip_sessiz:
            return "sessiz saat (UTC)"
        return "bugün uygun klip çıkmadı"

    def _ctrl_neden(paylasilan: int, bekleyen: int, sessiz: bool, kapali: bool) -> str:
        if kapali:
            return "ayarlarda kapalı"
        if paylasilan > 0:
            return "normal"
        if ctrl_engel:
            return f"büyük model engelli (sıfırlanma: {ctrl_engel.get('en_erken_sifirlama') or '?'})"
        if sessiz:
            return "sessiz saat (UTC)"
        if bekleyen > 0:
            return "tercih saati veya sonraki sosyal.yml turu bekleniyor"
        return "kuyrukta yeni aday yok"

    gunluk_max = ayar.get("gunluk_en_fazla") if isinstance(ayar.get("gunluk_en_fazla"), dict) else {}
    tr_hesap = (ayar.get("hesaplar") or {}).get("tr") if isinstance(ayar.get("hesaplar"), dict) else {}
    tr_hesap = tr_hesap if isinstance(tr_hesap, dict) else {}

    kanallar = [
        {
            "ad": "Komixi YT Shorts",
            "etkin": bool(klip_ayar.get("youtube", True)),
            "paylasilan": komixi_yt,
            "bekleyen": komixi_bekleyen_onayli + komixi_kuyrukta + komixi_ek_bekleyen,
            "neden": _komixi_neden(),
        },
        {
            "ad": "CTRL IG Kartlar",
            "etkin": bool(tr_hesap.get("instagram", True)) and int(gunluk_max.get("instagram", 4) or 0) > 0,
            "paylasilan": ctrl_ig_kart,
            "bekleyen": kart_bekleyen,
            "neden": _ctrl_neden(ctrl_ig_kart, kart_bekleyen, False,
                                 not (tr_hesap.get("instagram", True) and int(gunluk_max.get("instagram", 4) or 0) > 0)),
        },
        {
            "ad": "CTRL IG Reels",
            "etkin": bool(tr_hesap.get("instagram_reel", True)) and int(gunluk_max.get("instagram_reel", 3) or 0) > 0,
            "paylasilan": ctrl_ig_reel,
            "bekleyen": reel_bekleyen,
            "neden": _ctrl_neden(ctrl_ig_reel, reel_bekleyen, video_sessiz,
                                 not (tr_hesap.get("instagram_reel", True) and int(gunluk_max.get("instagram_reel", 3) or 0) > 0)),
        },
        {
            "ad": "CTRL YT Video/Shorts",
            "etkin": bool(tr_hesap.get("youtube", True)) and int(gunluk_max.get("youtube", 4) or 0) > 0,
            "paylasilan": ctrl_yt,
            "bekleyen": yt_bekleyen,
            "neden": _ctrl_neden(ctrl_yt, yt_bekleyen, video_sessiz,
                                 not (tr_hesap.get("youtube", True) and int(gunluk_max.get("youtube", 4) or 0) > 0)),
        },
    ]

    alarmlar = [
        k["ad"] for k in kanallar
        if k["etkin"] and k["paylasilan"] == 0 and saat_ist >= alarm_saat
    ]

    onc_tavanlar = butce.get("oncelik_tavanlari") or {}
    onc_tabanlar = butce.get("oncelik_tabanlari_adet") or {}
    onc_kullanim = butce.get("oncelikler") or {}
    onc_kalan = butce.get("oncelik_kalan") or {}
    katman_sirasi = ("voice", "news", "komixi", "backfill")
    katman_ozet: dict[str, dict[str, int]] = {}
    for kt in katman_sirasi:
        k_kul = onc_kullanim.get(kt) if isinstance(onc_kullanim.get(kt), dict) else {}
        k_tav = onc_tavanlar.get(kt) if isinstance(onc_tavanlar.get(kt), dict) else {}
        k_tab = onc_tabanlar.get(kt) if isinstance(onc_tabanlar.get(kt), dict) else {}
        k_kal = onc_kalan.get(kt) if isinstance(onc_kalan.get(kt), dict) else {}
        katman_ozet[kt] = {
            "neon": int(k_kul.get("neon", 0)),
            "neon_tavan": int(k_tav.get("neon", 0)),
            "neon_taban": int(k_tab.get("neon", 0)),
            "astra": int(k_kul.get("astra", 0)),
            "astra_tavan": int(k_tav.get("astra", 0)),
            "astra_taban": int(k_tab.get("astra", 0)),
            "neon_kalan": int(k_kal.get("neon", max(0, int(k_tav.get("neon", 0)) - int(k_kul.get("neon", 0))))),
            "astra_kalan": int(k_kal.get("astra", max(0, int(k_tav.get("astra", 0)) - int(k_kul.get("astra", 0))))),
        }

    sonuc = {
        "tarih_ist": gun,
        "saat_ist": now_ist.strftime("%H:%M"),
        "alarm_saat": alarm_saat,
        "alarm_var": bool(alarmlar),
        "alarmlar": alarmlar,
        "kanallar": kanallar,
        "butce": {
            "neon": butce["toplam"].get("neon", 0),
            "neon_tavan": butce["tavan"].get("neon", 90),
            "astra": butce["toplam"].get("astra", 0),
            "astra_tavan": butce["tavan"].get("astra", 60),
            "bozuk": bool(butce.get("bozuk")),
            "oncelikler": katman_ozet,
        },
        "engelli": aktif_engelli,
        "engelli_vodlar": engelli_vodlar,
    }
    if buyuk_hat is not None:
        import klip_gozetim
        buyuk_hat["bekleme"] = klip_gozetim.bekleme(bm, vd, now_ist.timestamp())[:2]
        sonuc["buyuk_hat"] = buyuk_hat
        if b_ayar.get("claude_yedek") is True:
            import bm_claude
            import klip_juri
            an, genel = now_ist.timestamp(), klip_juri.esik_oku(ayar.get("klip"))
            kim, bitis = klip_gozetim.degerlendiren(bm, vd, an)
            ucretli = bm_claude.ucretli_kapali(vd)
            sonuc["claude"] = {"kim": kim, "bugun": bm_claude.bugun(vd, an), "tavan": bm_claude.gunluk_tavan(b_ayar),
                               "neon_bitis": klip_gozetim._saat(bitis) if bitis else None,
                               "sinir": klip_juri.sinir_metni(genel, klip_juri.claude_esigi(ayar, genel)),
                               "ucretli_kapali": (ucretli.get("neden") or True) if ucretli else None}
    import klip_kanit_oku
    tek_oy = sum(1 for o in klip_ogeler.values() if klip_kanit_oku.tek_oylu(o) and isinstance(o.get("onay"), dict)
                 and _ist_gun_tarihi(o["onay"].get("zaman") or "") == gun)
    if tek_oy:
        sonuc["tek_oy"] = tek_oy
    videosu_bekleyen = _videosu_bekleyen(haberler, vid_m.get("videolar"), ayar, kok, now_ist)
    if videosu_bekleyen:
        sonuc["videosu_bekleyen"] = videosu_bekleyen
    return sonuc


KATMAN_ETIKETI = {"voice": "ses", "news": "haber", "komixi": "komixi", "backfill": "geri dolgu"}


def _buyuk_hat_satirlari(h: Any) -> list[str]:
    """Büyük mod satırları (§3.11); yalnız söylenecek bir şey varsa."""
    if not isinstance(h, dict):
        return []
    s: list[str] = []
    if h.get("bekleyen"):
        import klip_gozetim
        cumleler, bitis = h.get("bekleme") or ([], None)
        s.append("Büyük hat bekleyenler:")
        for sinif, b in h["bekleyen"].items():
            neden = re.sub(r" \([a-z_0-9]+, [a-z_0-9]+\)$", "", b["neden"] or "")     # the stage and the reason code
            if sinif == "BEKLIYOR_KOTA":              # the hour of the Telegram alarm, not that of one clip's next attempt
                neden = f"kota sıfırlanması: {klip_gozetim._saat(bitis)}" if bitis else ""
            s.append(f"  {klip_gozetim.SINIF_ADI.get(sinif, sinif)}: {b['adet']} ({neden}{' → ' if neden else ''}{b['sonraki']})")
        s += [f"  {c}" for c in cumleler]
    if h.get("tikanan"):
        s.append(f"Tıkanan klip ({len(h['tikanan'])}): {', '.join(h['tikanan'])}")
    if h.get("sahipsiz_video"):
        s.append(f"Sahipsiz video ({len(h['sahipsiz_video'])}): "
                 + ", ".join(f"{v.get('url')} ({v.get('clip')})" for v in h["sahipsiz_video"]))
    d = h.get("depo") or {}
    if d.get("duraklatildi"):
        s.append(f"UYARI: anlık depo duraklatıldı ({d.get('neden')}): {d.get('boyut', 0) / 2 ** 30:.1f}/"
                 f"{d.get('sinir', 0) / 2 ** 30:.1f} GB, {d.get('referans', 0)} referanslı klip, en eski: {d.get('en_eski')}")
    t = h.get("temizlik") or {}
    if t.get("atlandi"):
        s.append(f"temizlik atlandı: {t.get('neden')}")
    if t.get("hata"):
        s.append(f"UYARI: temizlikte silinemeyen dosya ({len(t['hata'])}): {', '.join(map(str, t['hata']))}")
    if h.get("defter") not in (None, "acik"):
        s.append(f"UYARI: bütçe defteri kapalı: {h['defter']}")
    if h.get("engel_okunamayan"):
        s.append(f"UYARI: okunamayan engel olayı ({len(h['engel_okunamayan'])}): {', '.join(h['engel_okunamayan'])}")
    if h.get("mod_uyusmazligi"):
        s.append(f"UYARI: mod uyuşmazlığı reddi: {h['mod_uyusmazligi']}")
    return s


def _claude_satiri(c: dict[str, Any]) -> str:
    istek = f"bugün {'?' if c['bugun'] is None else c['bugun']}/{c['tavan']} istek"
    parantez = f"({istek}; Gemini'nin bekleme sonu: {c['neon_bitis']})" if c["neon_bitis"] else f"({istek})"
    s = {"neon": f"Komixi'yi Gemini değerlendiriyor (Claude {istek})",
         "astra": f"Komixi'yi şu an Astra değerlendiriyor, ikinci hakem Claude {parantez}",
         "claude": f"Komixi'yi şu an Claude değerlendiriyor {parantez}",
         "yok": f"Komixi değerlendirmesi bekliyor, Astra da Claude da kullanılamıyor {parantez}",
         "belirsiz": (f"Komixi'yi şu an değerlendiren yok: Gemini'nin hakkı dolu, yerine geçen hakemden henüz cevap yok {parantez}"
                      if c["neon_bitis"] else f"Komixi'de son 24 saatte cevap veren hakem yok (Claude {istek})")}[c["kim"]]
    s += f". Geçme puanı {c['sinir']}"
    if c["ucretli_kapali"]:
        import bm_claude
        neden = ("ücretli kullanım kaydı okunamadığı için" if c["ucretli_kapali"] == bm_claude.KAYIT_OKUNAMADI
                 else "ücretli ek kullanım yüzünden")
        s += f". Claude {neden} kapalı; açmak: py tools/bm_claude.py ucretli-ac"
    return s


def ozet_metni(ozet: dict[str, Any]) -> str:
    """Format daily summary into a concise Turkish Telegram message."""
    baslik = (
        f"ALARM · Günlük Paylaşım Özeti ({ozet['tarih_ist']} {ozet['saat_ist']} TR)"
        if ozet["alarm_var"]
        else f"Günlük Paylaşım Özeti ({ozet['tarih_ist']} {ozet['saat_ist']} TR)"
    )
    satirlar = [baslik, ""]
    for k in ozet["kanallar"]:
        durum_isaret = "!" if (k["ad"] in ozet["alarmlar"]) else "•"
        satirlar.append(
            f"{durum_isaret} {k['ad']}: {k['paylasilan']} paylaşıldı, {k['bekleyen']} bekliyor ({k['neden']})"
        )
    if v := ozet.get("videosu_bekleyen"):
        satirlar.append(f"Videosu bekleyen haber: okunamadı ({v['hata']})" if v.get("hata") else
                        f"Videosu bekleyen haber: {v['adet']}, en eskisi {v['en_eski_saat']} saat")
    b = ozet["butce"]
    satirlar.append("")
    satirlar.append(f"Büyük model bütçe: Gemini {b['neon']}/{b['neon_tavan']} · Astra {b['astra']}/{b['astra_tavan']}")
    onc = b.get("oncelikler") or {}
    if onc:
        # Kullanılan ve bugün gerçekten kalan çağrı (diğer katmanların ayrılmış tabanı düşülmüş hâli).
        for ad, m in (("Gemini", "neon"), ("Astra", "astra")):
            parcalar = " · ".join(
                f"{KATMAN_ETIKETI.get(kt, kt)} {v.get(m, 0)} kullanıldı, {v.get(m + '_kalan', 0)} kaldı"
                for kt, v in onc.items()
            )
            satirlar.append(f"  {ad} katmanları: {parcalar}")
    if ozet.get("claude"):
        satirlar.append(_claude_satiri(ozet["claude"]))
    if ozet.get("tek_oy"):
        satirlar.append(f"Bugün tek oyla (yalnız Claude) onaylanan klip: {ozet['tek_oy']}; Astra'nın da Gemini'nin de hakkı doluydu")
    if b.get("bozuk"):
        satirlar.append("UYARI: Bütçe defteri okunamadı/bozuk (kapalı-güvenli engelli)")
    if ozet.get("engelli"):
        e = ozet["engelli"]
        satirlar.append(f"Engelli: {e.get('neden', '?')} (sıfırlanma: {e.get('en_erken_sifirlama') or '?'})")
    if ozet.get("engelli_vodlar"):
        vod_ozet = ", ".join(
            f"{v.get('yayinci') or v.get('anahtar')} (sıfırlanma: {v.get('en_erken_sifirlama') or '?'})"
            for v in ozet["engelli_vodlar"][:6]
        )
        satirlar.append(f"Engelli bekleyen VOD ({len(ozet['engelli_vodlar'])}): {vod_ozet}")
    if ozet["alarm_var"]:
        satirlar.append(f"ALARM (saat ≥ {ozet['alarm_saat']:02d}:00, 0 paylaşım): {', '.join(ozet['alarmlar'])}")
    satirlar += _buyuk_hat_satirlari(ozet.get("buyuk_hat"))
    return "\n".join(satirlar)


def main(argv: list[str] | None = None) -> int:
    for akis in (sys.stdout, sys.stderr):
        try:
            akis.reconfigure(encoding="utf-8")
        except (AttributeError, OSError):
            pass
    ap = argparse.ArgumentParser(description="Günlük 4 kanal Telegram paylaşım özeti (DA 1).")
    ap.add_argument("--kuru", action="store_true", help="Telegram göndermez, yalnız özeti ekrana yazar")
    ap.add_argument("--gonder", action="store_true", help="Mevcut Telegram göndericisiyle (klip_yayin.telegram_gonder) yollar")
    ap.add_argument("--json", action="store_true", help="Yapısal JSON çıktısı ver")
    ap.add_argument("--alarm-saat", type=int, default=VARSAYILAN_ALARM_SAAT,
                    help=f"Bu İstanbul saatinden itibaren 0 paylaşımda ALARM verir (varsayılan {VARSAYILAN_ALARM_SAAT})")
    args = ap.parse_args(argv)

    ozet = ozet_hesapla(alarm_saat=args.alarm_saat)
    metin = ozet_metni(ozet)
    if args.json:
        print(json.dumps(ozet, ensure_ascii=False, indent=2))
    else:
        print(metin)
    if args.gonder and not args.kuru:
        import klip_yayin as ky
        ok = ky.telegram_gonder(ks._telegram_kacis(metin))
        if not ok:
            print("UYARI: Telegram gönderimi başarısız oldu", file=sys.stderr)
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
