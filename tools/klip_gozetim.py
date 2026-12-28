"""Büyük mod için salt okunur tur özeti ve günde bir sessiz durma alarmı."""
from __future__ import annotations

import contextlib
import datetime as dt
import json
import pathlib
import re
import time
from collections import Counter
from zoneinfo import ZoneInfo

import bm_depo
import klip_kilit

ARIZA_SINIFLARI = ("BEKLIYOR_KOTA", "BEKLIYOR_TEKRAR", "TIKANDI", "engelli", "engelli_bekliyor", "KanitOkunamadi",
                   "KilitKaydiOkunamadi", "HATA")
OKUNAMAYAN = ("KanitOkunamadi", "KilitKaydiOkunamadi")
TEKRAR_ALARMI = 2                                   # one failed attempt is only news once the next one fails too
SINIF_ADI = {                                       # what the owner reads; the names above stay in the code and the log
    "BEKLIYOR_KOTA": "hakem hakkı dolduğu için bekleyen klip",
    "BEKLIYOR_TEKRAR": "incelemesi üst üste hata veren klip (yeniden denenecek)",
    "TIKANDI": "4 denemede incelenemeyen klip (kendiliğinden düzelmez)",
    "SURESI_DOLDU": "yüklenemeden süresi dolan klip",
    "engelli": "yapay zekâ hakkı dolduğu için ertelenen iş",
    "engelli_bekliyor": "yapay zekâ hakkının dönmesini bekleyen yayın",
    "KanitOkunamadi": "okunamayan kayıt dosyası",
    "KilitKaydiOkunamadi": "okunamayan kilit kaydı (yeni tur başlayamıyor)",
    "HATA": "hata veren adım",
    "DEGERLENDIR": "değerlendirme sırasındaki klip",
    "ONAY_GEREK": "onay bekleyen klip",
    "HAZIR": "yüklenmeye hazır klip",
    "YAYINDA": "sunucuya konmuş klip",
    "BEKLIYOR_DEPO": "geçici depo dolu olduğu için bekleyen klip",
    "MEDYA_YOK": "video dosyası bulunamayan klip",
    "PAKET_BOZUK": "bilgi dosyası bozuk klip",
    "SESSIZ": "sesi olmayan klip",
    "REDDEDILDI": "elenen klip",
    "SAHIP_GERI_CEKTI": "senin geri çektiğin klip",
}
SINIFI_BELIRSIZ = "durumu belirlenemeyen klip"
ILERLEYEN_SINIFLAR = ("DEGERLENDIR", "BEKLIYOR_KOTA", "BEKLIYOR_TEKRAR", "TIKANDI")
_KILIT_BOZUK = re.compile(r"^(?:Canlı tur atlandı: başka iş|Başka iş|ATLANDI: başka klip işi) çalışıyor \("
                          + re.escape(klip_kilit.KAYIT_OKUNAMIYOR))
RED_ADI = {"kamera_yok": "yayıncının kamerası yeterince görünmüyor",
           "komedi_puani_dusuk": "yeterince komik bulunmadı",
           "kopru_ikinci_gecis_onaylamadi": "ikinci hakem onaylamadı",
           "kurulum_ilk_uc_saniyede_degil": "şaka ilk üç saniyede kurulmuyor",
           "juri_yetersiz": "hakemin gösterdiği söz klipte doğrulanamadı"}
ASTRA_ARIZA_ADI = {                                 # Astra's own faults (`buyuk_model.astra_arizasi`), as the owner reads them
    "giris": "Astra cevap veremiyor: Codex'in oturumu kapanmış. Codex'i açıp yeniden giriş yapman gerekiyor; "
             "sonra kendiliğinden devam eder.",
    "model": "Astra cevap veremiyor: Codex bu modeli tanımıyor. Codex'i güncellemen gerekiyor; sonra kendiliğinden devam eder.",
    "kurulum": "Astra cevap veremiyor: Codex programı bu bilgisayarda açılmıyor.",
    "hata": "Astra cevap veremiyor: üst üste hata verdi (hakkı dolmadı). Kendiliğinden yeniden denenecek.",
}
PUAN_NEDENLERI = ("komedi_puani_dusuk", "kopru_ikinci_gecis_onaylamadi")     # refusals a seat's score can explain


def gizli_tamam(kayit):
    return {k: v for k, v in kayit.items() if isinstance(v, dict) and v.get("gizli") is True
            and v.get("sosyal_tur") == "klip" and v.get("platform") == "youtube"
            and v.get("durum") == "tamam" and v.get("kimlik")}


def _epoch(zaman):
    try:
        return dt.datetime.fromisoformat(str(zaman).replace("Z", "+00:00")).timestamp()
    except (ValueError, TypeError, OSError, OverflowError):
        return 0


def _saat(epoch) -> str:
    return dt.datetime.fromtimestamp(epoch, ZoneInfo("Europe/Istanbul")).strftime("%d.%m %H:%M")


def _telegram(metin: str) -> bool:
    """The channel sends old Markdown: one bare `_` (BEKLIYOR_KOTA) would make Telegram drop the whole message."""
    import klip_sosyal as ks
    import klip_yayin
    return klip_yayin.telegram_gonder(ks._telegram_kacis(metin))


def _manifest_oku() -> dict:
    import klip_sosyal as ks
    import klip_yayin
    return ks.yukle(klip_yayin.manifest_yolu(None))


def _red_adi(neden) -> str:
    n = str(neden or "belirsiz")
    if n.endswith("_kurguda_kesildi") or n in ("gecersiz_puan", "zaman_kesit_disinda", "alinti_dokumde_yok"):
        n = "juri_yetersiz"
    return RED_ADI.get(n, f"başka neden: {n}")


def red_ozeti(manifest: dict, simdi: float) -> dict | None:
    """The last 24 hours' decided clips when every one was rejected, at whatever stage; else None. A temporary refusal
    is a clip still waiting, and `otomatik_red: true` is the owner's own withdrawal: neither counts.
    `puanli` counts the clips that fell for a seat's score; `en_yuksek` is the best of the scores that failed (not the
    median: 8 and 6 would read "best 7, mark 7"). `sinir` is the general mark and `claude_sinir` the Claude seats' own,
    each None when no failed seat was held to it."""
    nedenler, puanlar, sinir, claude = Counter(), [], (0.0, None), (0.0, None)
    for e in (manifest.get("ogeler") or {}).values():
        k, red, onay = ((e.get(a) if isinstance(e, dict) and isinstance(e.get(a), dict) else {})
                        for a in ("kalite", "otomatik_red", "onay"))
        juri = k.get("juri") if isinstance(k.get("juri"), dict) else {}
        zaman = max(_epoch(x.get("zaman")) for x in (k, red, onay))
        if simdi - zaman >= 86400 or any(x.get("gecici") is True for x in (k, red, juri)):
            continue
        if not red and (onay or k.get("onay") is True):
            return None
        if not red and k.get("onay") is not False:
            continue
        neden = red.get("neden") or k.get("neden")
        nedenler[_red_adi(neden)] += 1
        if neden not in PUAN_NEDENLERI:
            continue
        genel, kalan = (k.get("esikler") or {}).get("juri_min_puan"), []
        for y in (juri.get("koltuklar") or {}).values():
            ozel = "min_puan" in y                            # sealed Claude mark; a later refusal's mark is higher
            m = max(y["min_puan"], red.get("claude_min_puan") or 0) if ozel else genel
            if m is not None and y.get("puan") is not None and y["puan"] < m:
                kalan.append(float(y["puan"]))
                if ozel:
                    claude = max(claude, (zaman, m), key=lambda x: x[0])
                else:
                    sinir = max(sinir, (zaman, m), key=lambda x: x[0])
        if kalan:
            puanlar.append(max(kalan))
    if not nedenler:
        return None
    sira = list(RED_ADI.values())
    return {"adet": sum(nedenler.values()),
            "nedenler": sorted(nedenler.items(), key=lambda x: (-x[1], sira.index(x[0]) if x[0] in sira else len(sira))),
            "puanli": len(puanlar), "en_yuksek": max(puanlar, default=None), "sinir": sinir[1], "claude_sinir": claude[1]}


def _son_yargic(vd, sonra: float = 0) -> str | None:
    """Who judges Komixi's clips after `sonra`, from the call log: "neon", "astra", "claude", "yok" (a clip review found
    nobody) or None (no evidence). Cooldowns do not decide: a seat without one can still be skipped or refused.
    Second votes say nothing about the first seat. A scan only counts when Neon answered it: Neon is first everywhere,
    but the scans' stand-ins have their own shares, so theirs is no evidence about the clips."""
    try:
        with open(vd / "cagri-gunluk.jsonl", "rb") as f:
            f.seek(max(0, f.seek(0, 2) - 262144))
            satirlar = f.read().decode("utf-8", "replace").splitlines()
    except FileNotFoundError:
        return None
    for s in reversed(satirlar):
        try:
            k = json.loads(s)
        except ValueError:  # first line cut by the seek
            continue
        rol = str(k.get("rol")) if isinstance(k, dict) else ""
        if not rol.startswith("komixi_") or rol.startswith("komixi_juri_ikinci") or _epoch(k.get("zaman_utc")) <= sonra:
            continue
        if k.get("olay") == "engelli" and rol == "komixi_klip_incele":
            return "yok"
        kim = {"gemini": "neon", "antigravity": "neon", "codex": "astra", "claude": "claude"}.get(k.get("saglayici"))
        if kim and (kim == "neon" or rol == "komixi_klip_incele") and k.get("ok") is True and not k.get("onbellek"):
            return kim
    return None


def _donus(bm, vd, simdi, saglayici, model, hak, **tavan) -> float | None:
    """When a provider's pause or its own daily cap (`hak`, until midnight) ends; None when neither holds it."""
    ep = bm.saglayici_soguma_bitisi(saglayici, model, veri_dizin=vd, simdi=simdi)[0]
    kalan = bm.butce_ozeti(veri_dizin=vd, simdi=simdi, ayar=tavan).get("oncelik_kalan", {}).get("komixi", {}).get(hak, 1)
    return ep if kalan > 0 else max(ep or 0, bm._tarih_epoch(bm._ist_yarin_gece_yarisi_str(simdi)))


def _neon_donusu(bm, vd, simdi=None) -> float | None:
    """When a Neon seat can answer again; None when nothing stands in its way. The subscription seat is only tried
    while the API is refused for billing; used-up credit does not come back by itself, so its time is then the only one."""
    api = _donus(bm, vd, simdi, "gemini", bm.NEON_MODEL, "neon")
    if api is None or not bm.odeme_tukendi_aktif("gemini", bm.NEON_MODEL, veri_dizin=vd, simdi=simdi):
        return api
    return _donus(bm, vd, simdi, "antigravity", bm.NEON_MODEL, "neon", _neon_transport_tavan=_antigravity_tavani(bm))


def _astra_ariza_adi(bm, vd, simdi) -> str:
    """The sentence about Astra's own fault, or "". Every round asks Astra again, so a day-old fault is no evidence."""
    k = bm.astra_arizasi(vd)
    return ASTRA_ARIZA_ADI[k["tur"]] if k and simdi - k["zaman_epoch"] < 86400 else ""


def _ikinci_hakem(bm, vd, simdi, kim) -> str:
    """Said while a judge scores the clips but none of them can pass. Claude scores: both second judges are out, and one
    vote is not enough (setting off, one of the two is back soon, or Astra is not out of quota but faulty). Astra scores:
    Claude cannot answer. Else ""."""
    import bm_claude as bc
    import klip_juri as kj
    neon = _neon_donusu(bm, vd, simdi)
    if kim == "astra" and neon is not None:
        rol = bc.ASTRADAN_SONRA_ROLU
        if bm.claude_devralabilir(rol, veri_dizin=vd, simdi=simdi):
            return ""
        ep = None
        if not bc.ucretli_kapali(vd):                # that closing has no end
            ep = bm.saglayici_soguma_bitisi("claude", bc.rol_modeli(rol), veri_dizin=vd, simdi=simdi)[0]
            if not bc.hak_var(vd, bc.gunluk_tavan(bm.buyuk_model_ayari()), simdi, rol):
                ep = max(ep or 0, bm._tarih_epoch(bm._ist_yarin_gece_yarisi_str(simdi)))
        return ("Astra'nın geçirdiği klipler ikinci hakem Claude'u bekliyor: Claude şu an kullanılamıyor"
                + (f" (dönüş: {_saat(ep)})." if ep else f"; Gemini'nin dönüşü: {_saat(neon)}."))
    donus = (neon, _donus(bm, vd, simdi, "codex", bm.ASTRA_MODEL, "astra"))
    if kim == "claude" and neon is not None and donus[1] is None and _astra_ariza_adi(bm, vd, simdi):
        return f"Puanı yeten klipler ikinci hakemi bekliyor: Gemini'nin hakkı dolu (dönüş: {_saat(neon)}), Astra cevap veremiyor."
    if kim != "claude" or None in donus:
        return ""
    if kj.tek_oy_acik({"buyuk_model": bm.buyuk_model_ayari()}) and min(donus) - simdi > kj.TEK_OY_EN_AZ_SN:
        return ""
    return ("Puanı yeten klipler ikinci hakemi bekliyor: Astra'nın da Gemini'nin de hakkı dolu "
            f"(en erken dönüş: {_saat(min(donus))}).")


def bekleme(bm, vd, simdi) -> tuple[list[str], float | None, bool | None]:
    """What the waiting clips wait for, for the daily alarm and the daily summary alike: (sentences, quota return, blocked;
    None when that record cannot be read).
    The sentence about the second judge names its own hour, so no other one is given beside it."""
    import bm_engel
    durum = bm_engel.kanal_durumu("komixi", simdi, veri_dizin=vd)
    engelli, bitis = bool(durum.get("engelli")), durum.get("bitis_epoch")
    if engelli and bm.astra_arizasi(vd):
        bitis = max(filter(None, (_kota_bitisi(bm, k) for k in bm_engel.aktif(simdi, veri_dizin=vd)
                                  if k.kanal in ("komixi", "hepsi"))), default=None)
    if not engelli:
        try:
            an = bm._tarih_epoch(bm_depo.oku_sikica(vd / "engelli.json")[0].get("en_erken_sifirlama")) or 0
            bitis = an if an > simdi else None
        except bm_depo.DepoYok:
            pass
        except Exception:
            engelli = None
    cumleler = []
    with contextlib.suppress(Exception):             # the report goes out without these sentences rather than not at all
        if bm.buyuk_model_ayari().get("claude_yedek") is True:
            if ikinci := _ikinci_hakem(bm, vd, simdi, degerlendiren(bm, vd, simdi)[0]):
                cumleler, bitis = [ikinci], None
            if ariza := _astra_ariza_adi(bm, vd, simdi):
                cumleler.append(ariza)
    return cumleler, bitis, engelli


def _kota_bitisi(bm, k) -> float | None:
    """When a blocked call's quota returns. The pause after Astra's own fault is no quota, though the call may be
    repeated at its end: the hour then comes from the other providers, if there is one."""
    satirlar = [s for s in (k.saglayicilar or {}).values() if isinstance(s, dict)]
    if not any(s.get("durum") == "ariza" for s in satirlar):
        return k.bitis_epoch
    return min(filter(None, (bm._tarih_epoch(str(s.get("sifirlama") or "")) for s in satirlar if s.get("durum") != "ariza")),
               default=None)


def degerlendiren(bm, vd, simdi=None) -> tuple[str, float | None]:
    """Who judges Komixi clips, read-only: ("neon" | "astra" | "claude" | "yok" | "belirsiz", moment Neon can answer again).
    "belirsiz": nobody has answered in the last day, or only Neon before its quota ran out. No judge is named then."""
    import bm_claude
    an = time.time() if simdi is None else simdi
    kim, bitis = _son_yargic(vd, an - 86400), _neon_donusu(bm, vd, simdi)
    if kim == "neon" and bitis is None:
        return kim, None
    kapali = bm_claude.ucretli_kapali(vd)
    sirada = "belirsiz" if _astra_var(bm, vd, simdi) else "yok"      # who is left once paid use has closed Claude
    if kim in (None, "neon"):
        return (sirada if kapali and bitis else "belirsiz"), bitis
    return (sirada if kapali and kim == "claude" else kim), bitis


def _astra_var(bm, vd, simdi) -> bool:
    return bm.astra_devralabilir("komixi_klip_incele", veri_dizin=vd, simdi=simdi)


def nobet_bildir(*, calisma, cikti, simdi=None):
    """One Telegram line per change of the judging seat (Neon, Astra, Claude, nobody), one when paid use closed Claude and
    one when Astra meets a fault that cannot clear by itself (a passing one is left to the daily alarm) or is over it.
    The state file holds what the owner was last TOLD, so an undelivered line is retried by the next round."""
    try:
        import bm_claude
        import buyuk_model as bm
        if bm.buyuk_model_ayari().get("claude_yedek") is not True:
            return
        vd = bm.veri_dizini()
        yol = pathlib.Path(calisma) / "klip-nobet.json"
        with bm_depo.kilit(bm_depo.kilit_yolu(yol), bekle_sn=0):
            try:
                eski, _ = bm_depo.oku_sikica(yol)
            except bm_depo.DepoYok:
                eski = {}
            an = time.time() if simdi is None else simdi
            onceki, ucretli = eski.get("kim", "neon"), bm_claude.ucretli_kapali(vd)
            kim = _son_yargic(vd, eski.get("zaman", 0)) or onceki  # only an answer after the last told change is news
            if kim == "claude" and ucretli and not _astra_var(bm, vd, simdi):
                kim = "yok"
            bitis = None if kim == "neon" else _neon_donusu(bm, vd, simdi)
            yeni = {"kim": kim, "ucretli": (ucretli.get("zaman") or "?") if ucretli else None,
                    "zaman": eski.get("zaman", 0) if kim == onceki else an}
            ariza, soylenen = (bm.astra_arizasi(vd) or {}).get("tur"), eski.get("ariza")
            if ariza == "hata":
                ariza = soylenen
            if ariza:
                yeni["ariza"] = ariza
            ne_zaman = f" (Gemini'nin bekleme sonu: {_saat(bitis)})" if bitis else ""
            satirlar = []
            if ucretli and yeni["ucretli"] != eski.get("ucretli"):
                satirlar.append(("Claude'un ücretli kullanım kaydı okunamadı; güvenli olsun diye Claude'u kapalı sayıyorum. "
                                 "Ücret çıktığı anlamına gelmez. " if ucretli.get("neden") == bm_claude.KAYIT_OKUNAMADI
                                 else "Claude ücretli ek kullanıma geçti, kapattım. ")
                                + "Sen açana kadar kapalı kalır (açmak: py tools/bm_claude.py ucretli-ac).")
            if kim != onceki:
                satirlar.append({"neon": "klipleri yeniden Gemini değerlendiriyor.",
                                 "astra": f"Gemini'nin hakkı dolu, klipleri Astra değerlendiriyor, ikinci hakem Claude{ne_zaman}.",
                                 "claude": "Gemini'nin hakkı dolu, Astra da kullanılamıyor, "
                                           f"klipleri Claude değerlendiriyor{ne_zaman}.",
                                 "yok": f"Gemini'den sonra Astra da Claude da kullanılamıyor, klipler bekliyor{ne_zaman}."}[kim])
            if ariza != soylenen:
                satirlar.append(ASTRA_ARIZA_ADI[ariza] if ariza else "Astra yeniden cevap veriyor.")
            if satirlar and (ikinci := _ikinci_hakem(bm, vd, an, kim)):
                satirlar.append(ikinci)
            if satirlar and not _telegram("Komixi: " + "\n".join(satirlar)):
                cikti("UYARI: değerlendiren değişikliği Telegram'a gönderilemedi; sonraki turda yeniden denenir")
                return
            if yeni != eski:
                bm_depo.yaz_atomik(yol, yeni)
            if satirlar:
                cikti("Değerlendiren değişti, Telegram gönderildi: " + " ".join(satirlar))
    except bm_depo.KilitAlinamadi:
        pass  # another round is telling it right now
    except Exception as e:  # gözlem üretim turunu düşürmez
        cikti(f"UYARI: değerlendiren bildirimi tamamlanamadı: {type(e).__name__}")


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
        kim, bitis = degerlendiren(bm, vd, simdi)
        if kim == "belirsiz":
            cikti("Komixi: " + ("Gemini hakkı dolu, yerine geçen hakemden henüz cevap yok" if bitis
                                else "son 24 saatte cevap veren hakem yok"))
        elif kim != "neon":
            import bm_claude
            istek = f"(bugün {bm_claude.bugun(vd, simdi)}/{bm_claude.gunluk_tavan(bm.buyuk_model_ayari())})"
            cikti("Komixi: Gemini hakkı dolu, " + {
                "astra": f"yerine Astra bakıyor, ikinci hakem Claude {istek}",
                "claude": f"Astra da kullanılamıyor, yerine Claude bakıyor {istek}",
                "yok": "Astra da Claude da kullanılamıyor; değerlendirme bekliyor"}[kim])
    except Exception as e:
        cikti(f"Komixi bütçesi: okunamadı ({type(e).__name__})")


def sessiz_alarm(*, calisma, cikti, simdi, bekliyor, kayit, nedenler, sifirlama=None, red=None, bekleme=()):
    """Durumu göndermeden önce rezerve eder: ağ hatasında bile aynı gün ikinci deneme yoktur. `sifirlama`: kotanın
    dönüş anı; `bekleme`: kliplerin neyi beklediğini söyleyen cümleler."""
    try:
        son = max((_epoch(v.get("zaman") or v.get("niyet_zamani")) for v in gizli_tamam(kayit).values()), default=0)
        ariza = any(nedenler.get(n) for n in ARIZA_SINIFLARI)
        if simdi - son < 86400 and not ariza:
            return
        if not bekliyor and not ariza and not red:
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
                  else "otomatik gizli YouTube yükleme hatası" if nedenler.get("HATA")
                  else "klip hattında okunamayan kayıt var" if any(nedenler.get(n) for n in OKUNAMAYAN)
                  else "klipler bekliyor, yükleme hatası yok")
        adlar = Counter()
        for n, s in sorted(nedenler.items()):
            adlar[SINIF_ADI.get(n, SINIFI_BELIRSIZ)] += s
        metin = (f"Komixi: {baslik}; bekleyen: {bekliyor}.\n"
                 + ("\n".join(f"{ad}: {s}" for ad, s in adlar.items() if s)
                    or ("" if red else f"{SINIFI_BELIRSIZ}: {bekliyor}"))).rstrip("\n")
        metin += "".join(f"\n{c}" for c in bekleme)
        if red:
            metin += (f"\nSon 24 saatte {red['adet']} klip elendi, geçen yok. Nedeni: "
                      + ", ".join(f"{ad} ({n})" for ad, n in red["nedenler"]) + ".")
            if red["puanli"]:
                import klip_juri
                metin += (f"\nPuanı yetmeyen {red['puanli']} klipte en yüksek puan {red['en_yuksek']:g}, "
                          f"sınır {klip_juri.sinir_metni(red['sinir'], red['claude_sinir'])}.")
        if sifirlama:
            metin += f"\nKota sıfırlanması: {_saat(sifirlama)}"
        ok = _telegram(metin)
        cikti("Sessiz durma alarmı: " + ("Telegram gönderildi" if ok else "Telegram gönderilemedi; günlük deneme kaydedildi"))
    except Exception as e:  # gözlem hiçbir durumda üretim turunu düşürmez
        cikti(f"UYARI: sessiz durma alarmı tamamlanamadı: {type(e).__name__}")


def sure_doldu_bildir(*, calisma, cikti, simdi, dolan):
    """Tells once about each clip that ran out of time, and keeps out of the daily alarm: that one is for a failure."""
    try:
        yol = pathlib.Path(calisma) / "klip-suresi-dolan.json"
        with bm_depo.kilit(bm_depo.kilit_yolu(yol), bekle_sn=0):
            try:
                eski, _ = bm_depo.oku_sikica(yol)
            except bm_depo.DepoYok:
                eski = {}
            yeni = set(dolan) - set(eski)
            if not yeni:
                return
            # saved first: a full disk must not repeat the message every round. A clip is news for one day, kept for two.
            bm_depo.yaz_atomik(yol, {**{c: t for c, t in eski.items() if simdi - t < 172800}, **dict.fromkeys(yeni, simdi)})
            ok = False
            try:
                ok = _telegram(f"Komixi: {SINIF_ADI['SURESI_DOLDU']}: {len(yeni)}.")
            finally:
                if not ok:
                    bm_depo.yaz_atomik(yol, eski)
        cikti("Süresi dolan klip bildirimi: " + ("Telegram gönderildi" if ok else "Telegram gönderilemedi, sonraki tur dener"))
    except Exception as e:
        cikti(f"UYARI: süresi dolan klip bildirimi tamamlanamadı: {type(e).__name__}")


def _klip_siniflari(vd, simdi, ogeler) -> dict:
    """The last day's class of each clip. The waiting list is written before a clip is judged and does not know a raw
    cut, so whether a clip is failing is read from its attempts: a success clears their count."""
    import bm_sonuc as bs
    import klip_buyuk_hat as kbh

    def bugun(epoch):
        return type(epoch) in (int, float) and simdi - 86400 <= epoch <= simdi

    def oge(clip):
        return ogeler[clip] if isinstance(ogeler.get(clip), dict) else {}
    try:
        satirlar = bm_depo.oku_sikica(vd / "bekleyenler.json")[0].get("kayitlar", {})
    except bm_depo.DepoYok:
        satirlar = {}
    sinif = {c: r.get("sinif", "BILINMIYOR") for c, r in satirlar.items() if isinstance(r, dict) and bugun(r.get("son_epoch", 0))}
    for c, s in list(sinif.items()):
        # every clip ends in SURESI_DOLDU, also a refused or uploaded one: only one lost today without a decision is news
        if s == "BEKLIYOR_TEKRAR" or s == "SURESI_DOLDU" and (
                not bugun(satirlar[c].get("bitis_epoch")) or oge(c).get("otomatik_red") or oge(c).get("youtube")):
            del sinif[c]
    try:
        denemeler = bs.oku(vd)["kayitlar"]
    except bs.DepoKapali as e:
        if e.neden != "kilit_mesgul":
            raise
        denemeler = {}
    for anahtar, k in denemeler.items():
        c = anahtar.split("|")[0]
        satir = satirlar[c].get("sinif") if isinstance(satirlar.get(c), dict) else None
        if (k["sayi"] < TEKRAR_ALARMI or not bugun(k["son_epoch"]) or k["son_neden"] in kbh.KOTA_NEDENLERI
                or (satir not in ILERLEYEN_SINIFLAR if satir else oge(c).get("onay") or oge(c).get("youtube"))):
            continue
        if sinif.get(c) != "TIKANDI":
            sinif[c] = "TIKANDI" if k["sayi"] >= bs.DENEME_TAVANI else "BEKLIYOR_TEKRAR"
    return sinif


def tur_sonu(*, calisma, cikti, satirlar, bekliyor, simdi, kayit=None, uygun=0, hata_sayisi=None, sonuc=None):
    """Kuyruk ve engel kanıtlarını yalnız okur; durum bozuksa sessiz kalmak yerine sınıfını bildirir."""
    try:
        import buyuk_model as bm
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
            elif _KILIT_BOZUK.match(s):
                nedenler["KilitKaydiOkunamadi"] = 1      # beklerken aynı satır defalarca yazılır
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
        ogeler, red, okundu = {}, None, False
        try:
            manifest = _manifest_oku()
            ogeler = manifest.get("ogeler") or {}
            okundu = True
            red = red_ozeti(manifest, simdi)
        except Exception:
            nedenler["KanitOkunamadi"] += 1
        try:
            siniflar = _klip_siniflari(vd, simdi, ogeler)
            dolan = [c for c, s in siniflar.items() if s == "SURESI_DOLDU"]
            if dolan and okundu:                     # without the manifest an uploaded clip looks expired too
                sure_doldu_bildir(calisma=calisma, cikti=cikti, simdi=simdi, dolan=dolan)
            for n, s in Counter(s for s in siniflar.values() if s != "SURESI_DOLDU").items():
                nedenler[n] = max(nedenler[n], s)
        except Exception:
            nedenler["KanitOkunamadi"] += 1
        cumleler, sifirlama, engelli = bekleme(bm, vd, simdi)
        if engelli:
            nedenler["engelli"] = max(1, nedenler["engelli"])
        elif engelli is None:
            nedenler["KanitOkunamadi"] += 1
        sessiz_alarm(calisma=calisma, cikti=cikti, simdi=simdi, bekliyor=uygun,
                     kayit=klip_yayin.gonderilenler_oku() if kayit is None else kayit,
                     nedenler=nedenler, sifirlama=sifirlama, red=red, bekleme=cumleler)
    except Exception as e:
        cikti(f"UYARI: tur gözlemi tamamlanamadı: {type(e).__name__}")
