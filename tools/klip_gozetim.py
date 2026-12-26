"""Büyük mod için salt okunur tur özeti ve günde bir sessiz durma alarmı."""
from __future__ import annotations

import datetime as dt
import pathlib
import re
from collections import Counter
from zoneinfo import ZoneInfo

import bm_depo

ARIZA_SINIFLARI = ("BEKLIYOR_KOTA", "engelli", "engelli_bekliyor", "KanitOkunamadi", "HATA")


def gizli_tamam(kayit):
    return {k: v for k, v in kayit.items() if isinstance(v, dict) and v.get("gizli") is True
            and v.get("sosyal_tur") == "klip" and v.get("platform") == "youtube"
            and v.get("durum") == "tamam" and v.get("kimlik")}


def _epoch(zaman):
    try:
        return dt.datetime.fromisoformat(str(zaman).replace("Z", "+00:00")).timestamp()
    except (ValueError, TypeError, OSError, OverflowError):
        return 0


def _antigravity_tavani(bm) -> int:
    cap = bm.buyuk_model_ayari().get("antigravity_gunluk_tavan", 20)
    return cap if type(cap) is int and cap >= 0 else 0


def butce_gunlugu(cikti, *, veri_dizin=None, simdi=None):
    try:
        import buyuk_model as bm
        vd = veri_dizin if veri_dizin is not None else bm.veri_dizini()
        if not any((vd / ad).is_file() for ad in ("butce.json", "defter.json")):
            cikti("Komixi bütçesi: defter yok")
            return
        ozet = bm.butce_ozeti(veri_dizin=vd, simdi=simdi)
        if ozet.get("bozuk"):
            cikti("Komixi bütçesi: okunamadı (bozuk defter)")
            return
        # Komixi spends from TWO tiers: new clips on `komixi`, re-reviews and published-file reviews on `backfill`
        # (klip_buyuk_hat `_oncelik`). Reading only `komixi` printed "harcanan 0" after a backfill review.
        # Antigravity Neon shares the same Neon ledger under a smaller daily cap; its remaining comes from the same
        # summary computed with that cap (as `cagir` reserves it), so the line never overstates the subscription seat.
        katmanlar = (("komixi", "komixi"), ("backfill", "geri dolgu"))
        harcanan = {k: ozet.get("oncelikler", {}).get(k, {}) for k, _ in katmanlar}
        kalan = {k: ozet.get("oncelik_kalan", {}).get(k, {}) for k, _ in katmanlar}
        ag = bm.butce_ozeti(veri_dizin=vd, simdi=simdi, ayar={"_neon_transport_tavan": _antigravity_tavani(bm)})
        ag_kalan = {k: ag.get("oncelik_kalan", {}).get(k, {}).get("neon", 0) for k, _ in katmanlar}

        def satir(m):
            toplam = sum(int(harcanan[k].get(m, 0)) for k, _ in katmanlar)
            dokum = ", ".join(f"{ad} {harcanan[k].get(m, 0)}" for k, ad in katmanlar)
            kal = " / ".join(f"{ad} {kalan[k].get(m, 0)}" for k, ad in katmanlar)
            ek = (", Antigravity kalan " + " / ".join(f"{ad} {ag_kalan[k]}" for k, ad in katmanlar)
                  if m == "neon" and not ag.get("bozuk") else "")
            return f"{m}: harcanan {toplam} ({dokum}), kalan {kal}{ek}"

        cikti("Komixi bütçesi: " + "; ".join(satir(m) for m in ("neon", "astra")))
        if not any(bm.saglayici_musait(s, bm.NEON_MODEL, veri_dizin=vd, simdi=simdi) for s in ("gemini", "antigravity")):
            import bm_claude
            cikti("Komixi: Neon hakkı dolu, " + (
                f"yerine Claude bakıyor (bugün {bm_claude.bugun(vd, simdi)}/{bm_claude.gunluk_tavan(bm.buyuk_model_ayari())})"
                if bm.claude_devralabilir(veri_dizin=vd, simdi=simdi) else "Claude da kullanılamıyor; değerlendirme bekliyor"))
    except Exception as e:
        cikti(f"Komixi bütçesi: okunamadı ({type(e).__name__})")


def sessiz_alarm(*, calisma, cikti, simdi, bekliyor, kayit, nedenler, sifirlama=None):
    """Durumu göndermeden önce rezerve eder: ağ hatasında bile aynı gün ikinci deneme yoktur."""
    try:
        son = max((_epoch(v.get("zaman") or v.get("niyet_zamani")) for v in gizli_tamam(kayit).values()), default=0)
        ariza = any(nedenler.get(n) for n in ARIZA_SINIFLARI)
        if simdi - son < 86400 and not ariza:
            return
        if not bekliyor and not ariza:
            return
        gun = dt.datetime.fromtimestamp(simdi, ZoneInfo("Europe/Istanbul")).date().isoformat()
        yol = pathlib.Path(calisma) / "klip-sessiz-alarm.json"
        with bm_depo.kilit(bm_depo.kilit_yolu(yol), bekle_sn=0):
            try:
                durum, _ = bm_depo.oku_sikica(yol)
            except bm_depo.DepoYok:
                durum = {}
            if durum.get("gun", "") >= gun:
                return
            bm_depo.yaz_atomik(yol, {"gun": gun})
        baslik = ("son 24 saatte gizli YouTube yüklemesi yok" if simdi - son >= 86400
                  else "otomatik gizli YouTube yükleme hatası")
        metin = (f"Komixi: {baslik}; bekleyen: {bekliyor}.\n"
                 + ("\n".join(f"{n}: {s}" for n, s in sorted(nedenler.items()) if s)
                    or f"SINIFI_BILINMIYOR: {bekliyor}"))
        if sifirlama:
            metin += f"\nKota sıfırlanması: {sifirlama}"
        import klip_yayin
        ok = klip_yayin.telegram_gonder(metin)
        cikti("Sessiz durma alarmı: " + ("Telegram gönderildi" if ok else "Telegram gönderilemedi; günlük deneme kaydedildi"))
    except Exception as e:  # gözlem hiçbir durumda üretim turunu düşürmez
        cikti(f"UYARI: sessiz durma alarmı tamamlanamadı: {type(e).__name__}")


def tur_sonu(*, calisma, cikti, satirlar, bekliyor, simdi, kayit=None, uygun=0, hata_sayisi=None, sonuc=None):
    """Kuyruk ve engel kanıtlarını yalnız okur; durum bozuksa sessiz kalmak yerine sınıfını bildirir."""
    try:
        import buyuk_model as bm
        import bm_engel
        import klip_yayin
        vd = bm.veri_dizini()
        nedenler = Counter()
        for s in satirlar:
            # Yalnız üreticinin sabit durum biçimleri. Başlıkları tarama.
            durum = re.fullmatch(r"\s*[^:\s]+: (BEKLIYOR_KOTA|KanitOkunamadi)", s)
            if durum:
                nedenler[durum[1]] += 1
            elif re.match(r"^(?:  [^:]+: )?(?:"
                          r"engelli_bekliyor \(en erken sıfırlanma: |klip \d+ ertelendi \(engelli_bekliyor, sıfırlanma: )", s):
                nedenler["engelli"] += 1
            elif hata_sayisi is None and s.startswith("HATA: "):
                nedenler["HATA"] += 1
        if hata_sayisi:
            nedenler["HATA"] = hata_sayisi
        elif sonuc is not None and "tur_sonucu" in sonuc:
            if sonuc["tur_sonucu"] not in (None, "success"):
                nedenler["HATA"] += 1
        elif any(re.fullmatch(r"GitHub turu sonucu: (?:failure|cancelled|timed_out|beklenirken zaman aşımı)", s)
                 for s in satirlar):
            nedenler["HATA"] += 1
        try:
            liste, _ = bm_depo.oku_sikica(vd / "bekleyenler.json")
            siniflar = Counter(v.get("sinif", "BILINMIYOR") for v in liste.get("kayitlar", {}).values()
                               if isinstance(v, dict) and simdi - 86400 <= v.get("son_epoch", 0) <= simdi)
            for n, s in siniflar.items():
                nedenler[n] = max(nedenler[n], s)
        except bm_depo.DepoYok:
            pass
        except Exception:
            nedenler["KanitOkunamadi"] += 1
        sifirlama = None
        durum = bm_engel.kanal_durumu("komixi", simdi, veri_dizin=vd)
        if durum.get("engelli"):
            nedenler["engelli"] = max(1, nedenler["engelli"])
            sifirlama = dt.datetime.fromtimestamp(durum["bitis_epoch"], ZoneInfo("Europe/Istanbul")).isoformat()
        else:
            try:
                eski, _ = bm_depo.oku_sikica(vd / "engelli.json")
                if _epoch(eski.get("en_erken_sifirlama")) > simdi:
                    sifirlama = eski["en_erken_sifirlama"]
            except bm_depo.DepoYok:
                pass
            except Exception:
                nedenler["KanitOkunamadi"] += 1
        sessiz_alarm(calisma=calisma, cikti=cikti, simdi=simdi, bekliyor=uygun,
                     kayit=klip_yayin.gonderilenler_oku() if kayit is None else kayit,
                     nedenler=nedenler, sifirlama=sifirlama)
    except Exception as e:
        cikti(f"UYARI: tur gözlemi tamamlanamadı: {type(e).__name__}")
