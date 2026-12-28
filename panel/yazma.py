"""Faz B ekranları: ayar düzenleyici, kaynak yöneticisi, sıra işlemleri, değişiklik geçmişi ve yazma API'si.

Her yazma aynı yoldan geçer (`_yaz`): yazma açık mı → hız sınırı → yerel ön denetim (izin listesi + şema)
→ denetim kaydı → yazıcı kuyruğu → sonuç. Konteyner git çalıştırmaz; commit'i sunucudaki yazıcı yapar.
"""
from __future__ import annotations

import copy
import difflib
import hashlib
import http.client
import json
import re
import secrets
import socket
import ssl
import sqlite3
import threading
import time
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from urllib.parse import urlsplit, urlencode

from starlette.concurrency import run_in_threadpool
from starlette.requests import Request
from starlette.responses import JSONResponse, RedirectResponse

from . import app as A
from . import auth, denetim, dogrula, jsonmetin, kesit, komixi_c, settings_tr
from .yazici_istemci import KuyrugaBirakilmadi, yeni_istek

GITHUB_COMMIT = "https://github.com/cihanszgn/rockstargtavi/commit/"
ONIZLEME_SURE = 900
TR_FARK = 3                      # Türkiye = UTC+3 (yaz saati yok)
HEDEF_AD = {("instagram", "gorsel"): "instagram", ("instagram", "reel"): "instagram_reel", ("youtube", "short"): "youtube",
            ("x", "gorsel"): "x", ("reddit", "gorsel"): "reddit"}
YOK = dogrula._YOK


# ======================================================================= ortak
def _oturum_kisa(request: Request) -> str:
    return hashlib.sha256((request.cookies.get(A.CEREZ) or "").encode()).hexdigest()[:6]


def _kim(request: Request) -> str:
    return f"Cio (panel oturumu {_oturum_kisa(request)})"


def _dosya_metni(p, dosya: str) -> str | None:
    yol = p.kok / dosya
    try:
        return yol.read_bytes().decode("utf-8")
    except FileNotFoundError:
        return None


def _belge(p, dosya: str):
    m = _dosya_metni(p, dosya)
    if m is None:
        return copy.deepcopy(dogrula.BOS_BELGE.get(dosya)) if dosya in dogrula.BOS_BELGE else None
    try:
        return json.loads(m)
    except ValueError:
        return None


def yazma_durumu(p) -> tuple[bool, str]:
    return p.yazici.durum()


def _yazma_sonrasi(p):
    """Başarılı yazmadan sonra panelin kendi kopyasını hemen tazeler (120 sn beklemeden)."""
    if p.sabit_kok:
        p.yeniden_yukle()
        return
    if p.depo.guncelle():
        p.yeniden_yukle()
        p.sira_hesapla(zorla=True)


def _sonuc_durum_kodu(durum: str) -> int:
    return {"tamam": 200, "degisiklik_yok": 200, "bekliyor": 202, "cakisma": 409, "red": 400, "sinir": 429,
            "kapali": 503, "hata": 502}.get(durum, 500)


async def _yaz(request: Request, *, dosya: str, eylem: str, ozet: str, mesaj: str, yamalar: list | None = None,
               komut: dict | None = None, geri_alinan: str = "", geri_al_sha: str = "", istek_id: str = "") -> dict:
    p = request.app.state.panel
    try:
        acik, neden = yazma_durumu(p)
        if not acik:
            return {"durum": "kapali", "mesaj": neden}
        bekle = p.denetim.sinir_bekle(_oturum_kisa(request))
    except (OSError, sqlite3.Error):
        return {"durum": "kapali", "mesaj": "Yazma ön denetimi tamamlanamadı; istek gönderilmedi."}
    if bekle:
        return {"durum": "sinir", "mesaj": f"Çok sık yazma isteği. {bekle} saniye sonra yeniden deneyin.", "bekle": bekle}
    tur = "yama" if yamalar is not None else "komut_ekle"
    istek = yeni_istek(tur, dosya, mesaj, _kim(request), yamalar=yamalar, komut=komut, geri_al=geri_al_sha)
    if istek_id:
        istek["id"] = istek_id
    ip = A.istemci_ip(request)
    try:
        dogrula.istek_dogrula(istek)
        dogrula.uygula(dosya, _dosya_metni(p, dosya), istek, kok=p.kok)
    except dogrula.Cakisma as e:
        try:
            p.denetim.ekle(istek, ip=ip, eylem=eylem, ozet=ozet, durum="cakisma", mesaj=str(e), geri_alinan=geri_alinan)
        except (OSError, sqlite3.Error):
            pass
        return {"durum": "cakisma", "mesaj": str(e), "denetim": istek["id"]}
    except dogrula.Hata as e:
        try:
            p.denetim.ekle(istek, ip=ip, eylem=eylem, ozet=ozet, durum="red", mesaj=str(e), geri_alinan=geri_alinan)
        except (OSError, sqlite3.Error):
            pass
        return {"durum": "red", "mesaj": str(e), "denetim": istek["id"]}
    except (OSError, sqlite3.Error):
        return {"id": istek["id"], "durum": "kapali", "mesaj": "Ön denetim tamamlanamadı; istek gönderilmedi."}
    try:
        p.denetim.ekle(istek, ip=ip, eylem=eylem, ozet=ozet, geri_alinan=geri_alinan)
        # INSERT OR IGNORE preserves a previous attempt. Reset it before dispatch,
        # so a crash cannot leave an old pre-enqueue rejection as current evidence.
        p.denetim.sonuclandir(istek["id"], {"durum": "bekliyor"})
    except (OSError, sqlite3.Error):
        return {"id": istek["id"], "durum": "kapali", "mesaj": "Denetim kaydı yazılamadı; istek gönderilmedi."}
    try:
        sonuc = await run_in_threadpool(p.yazici.gonder, istek)
    except KuyrugaBirakilmadi:
        sonuc = {"id": istek["id"], "durum": "kapali", "mesaj": "İstek kuyruğa bırakılamadı; yeniden deneyebilirsiniz."}
    except OSError as e:
        sonuc = {"id": istek["id"], "durum": "hata", "mesaj": f"Gönderim sonucu doğrulanamadı ({type(e).__name__})."}
    if sonuc.get("durum") != "bekliyor":
        try:
            p.denetim.sonuclandir(istek["id"], sonuc)
        except (OSError, sqlite3.Error):
            # The queue outcome remains authoritative even if audit storage fails.
            pass
    if sonuc.get("durum") == "tamam":
        threading.Thread(target=_yazma_sonrasi, args=(p,), daemon=True).start()
    return {**sonuc, "denetim": istek["id"]}


def bekleyenleri_tazele(p):
    for k in p.denetim.bekleyenler():
        s = p.yazici.sonuc(k)
        if s:
            p.denetim.sonuclandir(k, s)
            if s.get("durum") == "tamam":
                threading.Thread(target=_yazma_sonrasi, args=(p,), daemon=True).start()


def _islem(request: Request) -> dict | None:
    k = request.query_params.get("islem", "")
    if not dogrula.HEX32.match(k):
        return None
    p = request.app.state.panel
    bekleyenleri_tazele(p)
    return p.denetim.bul(k)


def _yonlendir(adres: str, sonuc: dict) -> RedirectResponse:
    if sonuc.get("denetim"):
        ayrac = "&" if "?" in adres else "?"
        return RedirectResponse(f"{adres}{ayrac}islem={sonuc['denetim']}", status_code=303)
    ayrac = "&" if "?" in adres else "?"
    return RedirectResponse(f"{adres}{ayrac}{urlencode({'uyari': sonuc.get('mesaj', '')[:200]})}", status_code=303)


def _ortak_baglam(request: Request, dosya: str | None = None) -> dict:
    p = request.app.state.panel
    acik, neden = yazma_durumu(p)
    d = {"yazma_acik": acik, "yazma_neden": neden, "islem": _islem(request),
         "uyari": (request.query_params.get("uyari") or "")[:200], "commit_bag": GITHUB_COMMIT}
    if dosya:
        d["geri"] = p.denetim.geri_alinabilir(dosya)
    return d


# ======================================================================= önizleme (onay adımı)
def _onizleme_kaydet(request: Request, veri: dict) -> str:
    p = request.app.state.panel
    simdi = time.monotonic()
    for k in [k for k, v in p.onizlemeler.items() if simdi - v["an"] > ONIZLEME_SURE]:
        p.onizlemeler.pop(k, None)
    while len(p.onizlemeler) > 100:
        p.onizlemeler.pop(next(iter(p.onizlemeler)))
    jeton = secrets.token_urlsafe(18)
    p.onizlemeler[jeton] = {**veri, "an": simdi, "oturum": _oturum_kisa(request)}
    return jeton


def _birlesik_fark(p, dosya: str, yamalar: list) -> tuple[str, str]:
    """(birleşik fark metni, hata). Yerel kopyaya uygulanmış hâli gösterir."""
    eski = _dosya_metni(p, dosya)
    try:
        istek = {"tur": "yama", "yamalar": yamalar}
        yeni = dogrula.uygula(dosya, eski, istek, kok=p.kok)
    except dogrula.Hata as e:
        return "", str(e)
    def gorunen(m):
        if dosya != dogrula.STIL or not m:
            return m or ''
        b = json.loads(m)
        for t in b.get('yazi_tipleri', []):
            if 'veri' in t:
                t['veri'] = f"Yazı tipi dosyası ({len(t['veri']) * 3 // 4} bayt)"
        return json.dumps(b, ensure_ascii=False, indent=2)
    satirlar = difflib.unified_diff(gorunen(eski).splitlines(), gorunen(yeni).splitlines(), fromfile=f"{dosya} (şu an)",
                                    tofile=f"{dosya} (kaydedilince)", lineterm="", n=2)
    return "\n".join(satirlar), ""


def _onizleme_sayfasi(request: Request, *, baslik: str, aciklama: str, satirlar: list[dict], dosya: str,
                      yamalar: list | None, komut: dict | None, eylem: str, ozet: str, mesaj: str, geri: str,
                      dugme: str, tehlikeli: bool = False, ek: dict | None = None, hatalar: list | None = None,
                     yayin_kaniti: str | None = None):
    p = request.app.state.panel
    fark, hata = ("", "")
    if yamalar is not None:
        fark, hata = _birlesik_fark(p, dosya, yamalar)
    hatalar = list(hatalar or []) + ([hata] if hata else [])
    jeton = "" if hatalar else _onizleme_kaydet(request, {"dosya": dosya, "yamalar": yamalar, "komut": komut,
                                                          "yayin_kaniti": yayin_kaniti, "eylem": eylem, "ozet": ozet, "mesaj": mesaj, "geri": geri})
    return A.sayfa(request, "onizleme.html", {
        "aktif": {"ayar": "ayarlar", "kaynak": "kaynaklar", "yayin": "yayinda"}.get(eylem, "ctrl"), "baslik": baslik, "aciklama": aciklama,
        "satirlar": satirlar, "fark": fark, "hatalar": hatalar, "jeton": jeton, "geri": geri, "dugme": dugme,
        "tehlikeli": tehlikeli, "dosya": dosya, "ek": ek or {}, **_ortak_baglam(request)}, 400 if hatalar else 200)


@A.girisli()
async def onay(request: Request):
    form = await A.csrf_dogrula(request)
    if form is None:
        return A.ret_403(request)
    p = request.app.state.panel
    o = p.onizlemeler.pop(str(form.get("jeton") or ""), None)
    if not o or o["oturum"] != _oturum_kisa(request) or time.monotonic() - o["an"] > ONIZLEME_SURE:
        return A.sayfa(request, "hata.html", {"baslik": "Önizlemenin süresi doldu",
                                              "mesaj": "Değişikliği yeniden hazırlayıp önizleyin. Hiçbir şey kaydedilmedi."}, 410)
    if o["komut"] is not None and o["komut"].get("tur") == "komixi_paylas" \
            and not komixi_c.surum_tutuyor(p.komixi.oge(o["komut"]["oge"]), o["komut"]):
        return _yonlendir(o["geri"], {"durum": "cakisma", "mesaj": "Klip ya da yazısı önizlemeden sonra değişti; "
                                      "hiçbir şey paylaşılmadı. Yeni hâlini görüp yeniden Paylaş'a bas."})
    kesit_k = o["komut"] is not None and o["komut"].get("tur") == "kesit_paylas"
    if kesit_k:
        # Onaylanan sürüm ve yazı hâlâ etkin mi, bekleyen paylaşım yok mu? (İki onay sayfası / iki hızlı basış.)
        engel = await run_in_threadpool(kesit.onay_al, p, o["komut"])
        if engel:
            return _yonlendir(o["geri"], {"durum": "cakisma", "mesaj": engel})
    yayin_k = o["komut"] is not None and o["komut"].get("tur") in ("yayin_guncelle", "yayin_geri_al")
    if yayin_k or o["eylem"] == "yayin":
        from . import yayinda    # Aynı video için bekleyen düzenleme varken ikinci komut yazılmaz (iki sekme / çift basış).
        engel = await run_in_threadpool(yayinda.onay_al, p, o["komut"], o.get("yayin_kaniti"))
        if engel:
            return _yonlendir(o["geri"], {"durum": "cakisma", "mesaj": engel})
    komixi_k = o["komut"] is not None and o["komut"].get("tur") == "komixi_paylas"
    if komixi_k and not p.komixi.temizlik_paylas_onay_al(o["komut"]):
        return _yonlendir(o["geri"], {"durum":"cakisma","mesaj":"Klip yayinda veya yerel medya temizleme korumasinda; komut yazilmadi."})
    sonuc = None
    try:
        if o["komut"] is not None:
            o["komut"] = {**o["komut"]}
            an = datetime.now(timezone.utc)
            son = komixi_c.komut_son(o["komut"], an) if o["komut"].get("tur") in ("komixi_paylas", "kesit_paylas") \
                else an + dogrula.KOMUT_SURESI
            o["komut"].update(olusturma=dogrula.iso(an), son=dogrula.iso(son), kim=_kim(request))
        sonuc = await _yaz(request, dosya=o["dosya"], eylem=o["eylem"], ozet=o["ozet"], mesaj=o["mesaj"],
                           yamalar=o["yamalar"], komut=o["komut"], istek_id=(o["komut"] or {}).get("id", ""))
        if kesit_k:
            # Bilgisayar sürümü denetleyip medyayı genel medya dizinine koysun (kapalıysa açılınca).
            await run_in_threadpool(kesit.paylasim_onaylandi, p, o["komut"], _kim(request), sonuc)
        if komixi_k:
            await run_in_threadpool(komixi_c.paylasim_onaylandi,p,o["komut"],_kim(request),sonuc)
    finally:
        if komixi_k:p.komixi.temizlik_paylas_onay_birak(o["komut"])
        if kesit_k:
            kesit.onay_birak(o["komut"])
        if yayin_k:
            yayinda.onay_birak(p, o["komut"], sonuc)
    if sonuc.get("durum") == "red":
        return A.sayfa(request, "hata.html", {"baslik": "İstek reddedildi", "mesaj": sonuc["mesaj"]}, 400)
    if kesit_k:
        await p.komixi.uyar()
    if o["komut"] is not None and o["komut"].get("tur") == "komixi_paylas":
        # Bilgisayar klibi son kez denetleyip medyayı koysun ve manifesti göndersin (kapalıysa açılınca).
        await p.komixi.uyar()
    return _yonlendir(o["geri"], sonuc)


# ======================================================================= ayarlar
AYAR_BOLUMLERI = [
    ("sinir", "Günlük sınırlar", "ctrl-agame hesaplarına günde ve her çalışmada en çok kaç gönderi gider.",
     [("calisma_basina_en_fazla",), ("en_eski_gun",), ("gunluk_en_fazla", "instagram"), ("gunluk_en_fazla", "instagram_reel"),
      ("gunluk_en_fazla", "youtube"), ("gunluk_en_fazla", "x"), ("gunluk_en_fazla", "reddit"),
      ("haber_disi_gunluk_en_fazla", "instagram"), ("video", "gunluk_en_fazla")]),
    ("ara", "Bekleme süreleri", "İki paylaşım arasında en az kaç saat beklenir. 0 = beklemeden.",
     [("instagram_en_az_ara_saat",), ("video_en_az_ara_saat",), ("ayni_konu_ara_saat",), ("ayni_oyun_ara_saat",),
      ("ayni_oyun_ara_saat_ana_konu",)]),
    ("saat", "Sessiz saatler ve paylaşım saatleri", "Saatler Türkiye saatiyle gösterilir; kaydederken dosyadaki "
     "UTC karşılığına kendiliğinden çevrilir.",
     [("video_sessiz_saat_utc", "bas"), ("video_sessiz_saat_utc", "son"), ("tercih_saat", "instagram_reel"),
      ("tercih_saat", "youtube")]),
    ("tur", "İçerik türleri", "Kapalı türler sosyal medyada hiç paylaşılmaz.",
     [("turler", t) for t in dogrula.TURLER]),
    ("klip", "Komixi klipleri", "Komixi yalnız YouTube Shorts'a çıkar; Instagram ve gizli otomatik yükleme kapalı ve kilitli.",
     [("klip", "youtube"), ("klip", "gunluk_en_fazla", "youtube"), ("klip", "derleme_gunluk_en_fazla"),
      ("klip", "komixi_gunluk_toplam"), ("klip", "en_az_ara_saat"), ("klip", "sessiz_saat_utc", "bas"),
      ("klip", "sessiz_saat_utc", "son"), ("klip", "otomatik_taze_saat"), ("klip", "otomatik_yayinci_basina"),
      ("klip", "otomatik_kuyruk_gun"), ("klip", "juri_min_puan")]),
]
BIRIM = {"tam": "", "ondalik": "saat", "saat": "", "aralik": ""}
SAAT_BIRIM = {("en_eski_gun",): "gün", ("klip", "otomatik_taze_saat"): "saat", ("klip", "otomatik_kuyruk_gun"): "gün"}

# Consumer defaults: sosyal_kuyruk enables missing content types;
# sosyal_yayinla enables klip.youtube and disables missing account switches.
AYAR_BOOL_VARSAYILAN = {
    **{("hesaplar", d, p): False for d in dogrula.DILLER for p in dogrula.PLATFORMLAR},
    **{("turler", t): True for t in dogrula.TURLER},
    ("klip", "youtube"): True,
}


def _ayar_bool_degeri(belge, yol) -> bool:
    deger = dogrula.deger_al(belge, yol)
    return AYAR_BOOL_VARSAYILAN[tuple(yol)] if deger is YOK else bool(deger)


def _anahtar(yol) -> str:
    return ".".join(yol)


def _tr_saat(utc: int) -> int:
    return (utc + TR_FARK) % 24


def _utc_saat(tr: int) -> int:
    return (tr - TR_FARK) % 24


def _etiket(yol) -> tuple[str, str]:
    y = _anahtar(yol)
    if y.startswith("tercih_saat."):
        return (f"Paylaşım saatleri · {settings_tr.PLATFORM_AD.get(yol[1], yol[1])}",
                "Bu biçim yalnız bu Türkiye saatleri arasında paylaşılır (başlangıç ve bitiş dahil). İkisini de boş "
                "bırakırsan saat sınırı kalkar.")
    etiket = settings_tr._etiket(y)
    bilgi = settings_tr._eslesen(y)
    return etiket, (bilgi[1] if bilgi else "")


def ayar_alanlari(belge: dict) -> list[dict]:
    bolumler = []
    for anahtar, ad, aciklama, yollar in AYAR_BOLUMLERI:
        alanlar = []
        for yol in yollar:
            _, tur, en_az, en_cok = dogrula.AYAR_YOLLARI[yol]
            v = dogrula.deger_al(belge, yol)
            etiket, yardim = _etiket(yol)
            a = {"ad": _anahtar(yol), "etiket": etiket, "yardim": yardim, "tur": tur, "en_az": en_az, "en_cok": en_cok,
                 "birim": SAAT_BIRIM.get(yol, BIRIM.get(tur, "")), "yok": v is YOK}
            if tur == "bool":
                a["deger"] = _ayar_bool_degeri(belge, yol)
            elif tur == "saat":
                a["deger"] = _tr_saat(v) if isinstance(v, int) else ""
                a["utc"] = v if isinstance(v, int) else ""
            elif tur == "aralik":
                a["deger"] = v if isinstance(v, list) else ["", ""]
            else:
                a["deger"] = v if v is not YOK else ""
            if tur == "ondalik" and isinstance(a["deger"], float) and a["deger"].is_integer():
                a["deger"] = int(a["deger"])
            alanlar.append(a)
        bolumler.append({"anahtar": anahtar, "ad": ad, "aciklama": aciklama, "alanlar": alanlar})
    return bolumler


def hesap_matrisi(belge: dict) -> dict:
    return {"platformlar": [{"anahtar": p, "ad": settings_tr.PLATFORM_AD.get(p, p)} for p in dogrula.PLATFORMLAR],
            "diller": [{"anahtar": d, "ad": settings_tr.DIL_AD.get(d, d),
                        "degerler": [{"ad": f"hesaplar.{d}.{p}", "deger": _ayar_bool_degeri(belge, ("hesaplar", d, p)),
                                      "etiket": f"{settings_tr.DIL_AD.get(d, d)} · {settings_tr.PLATFORM_AD.get(p, p)}"}
                                     for p in dogrula.PLATFORMLAR]} for d in dogrula.DILLER]}


def _sayi_coz(metin: str, tur: str, eski):
    metin = (metin or "").strip().replace(",", ".")
    if metin == "":
        raise dogrula.Hata("boş bırakılamaz")
    try:
        if tur in ("tam", "saat"):
            if not re.fullmatch(r"-?\d+", metin):
                raise ValueError
            return int(metin)
        f = float(metin)
    except ValueError:
        raise dogrula.Hata("sayı olmalı") from None
    if f != f or f in (float("inf"), float("-inf")):
        raise dogrula.Hata("sayı olmalı")
    if f.is_integer() and (isinstance(eski, int) or eski is YOK):
        return int(f)
    return f


def ayar_formu_coz(form: dict, eski: dict) -> tuple[dict, list[str]]:
    """Form alanlarından yeni ayar belgesi üretir (yalnız düzenlenebilir alanlar). (yeni, hatalar)."""
    yeni = copy.deepcopy(eski)
    hatalar = []
    for yol, tur, en_az, en_cok in dogrula.AYAR_ALANLARI:
        ad = _anahtar(yol)
        onceki = dogrula.deger_al(eski, yol)
        etiket = _etiket(yol)[0]
        try:
            if tur == "bool":
                if f"var:{ad}" not in form:
                    continue
                deger = form.get(ad) == "1"
                if onceki is YOK and deger == _ayar_bool_degeri(eski, yol):
                    continue
            elif tur == "aralik":
                a, b = (str(form.get(f"{ad}.{i}", "")).strip() for i in (0, 1))
                if f"{ad}.0" not in form:
                    continue
                if a == "" and b == "":
                    deger = YOK
                elif a == "" or b == "":
                    raise dogrula.Hata("başlangıç ve bitişin ikisi de seçilmeli ya da ikisi de boş olmalı")
                else:
                    deger = [int(a), int(b)]
            else:
                if ad not in form or (onceki is YOK and not str(form.get(ad)).strip()):
                    continue
                deger = _sayi_coz(str(form.get(ad)), tur, onceki)
                if tur == "saat":
                    if not 0 <= deger <= 23:
                        raise dogrula.Hata("0–23 arasında bir saat olmalı")
                    deger = _utc_saat(deger)
        except dogrula.Hata as e:
            hatalar.append(f"{etiket}: {e}.")
            continue
        except ValueError:
            hatalar.append(f"{etiket}: geçersiz değer.")
            continue
        if deger is YOK:
            if onceki is not YOK:
                ust = dogrula.deger_al(yeni, yol[:-1])
                if isinstance(ust, dict):
                    ust.pop(yol[-1], None)
        else:
            dogrula._ata(yeni, list(yol), deger)
    return yeni, hatalar


def _deger_metni(yol, v) -> str:
    if v is YOK:
        return "Yok"
    tur = dogrula.AYAR_YOLLARI[tuple(yol)][1]
    if tur == "saat" and isinstance(v, int):
        return f"{_tr_saat(v):02d}:00 Türkiye ({v:02d}:00 UTC)"
    if tur == "aralik" and isinstance(v, list) and len(v) == 2:
        return f"Türkiye {v[0]:02d}:00 – {v[1]:02d}:00"
    return settings_tr.deger_metni(v)


def _ayar_satirlari(yamalar: list) -> list[dict]:
    return [{"ad": _etiket(y["yol"])[0], "eski": _deger_metni(y["yol"], y.get("eski", YOK)),
             "yeni": _deger_metni(y["yol"], y.get("yeni", YOK))} for y in yamalar]


def _ayar_ozeti(yamalar: list) -> str:
    parca = [f"{_etiket(y['yol'])[0]}: {_deger_metni(y['yol'], y.get('eski', YOK))} → {_deger_metni(y['yol'], y.get('yeni', YOK))}"
             for y in yamalar[:3]]
    if len(yamalar) > 3:
        parca.append(f"+{len(yamalar) - 3} ayar daha")
    return "; ".join(parca)


def _ayar_mesaji(yamalar: list) -> str:
    adlar = [_anahtar(y["yol"]) for y in yamalar]
    m = "ayarlar: " + ", ".join(adlar[:4]) + (f" (+{len(adlar) - 4})" if len(adlar) > 4 else "")
    return m[:200]


@A.girisli()
async def ayarlar(request: Request):
    p = request.app.state.panel
    belge = _belge(p, dogrula.AYAR)
    if not isinstance(belge, dict):
        return A.sayfa(request, "ayarlar.html", {"aktif": "ayarlar", "bolumler": [], "okunamadi": True,
                                                 **_ortak_baglam(request, dogrula.AYAR)})
    gruplar, notlar, _ = settings_tr.satirlar(belge)
    duzenlenen = {_anahtar(a[0]) for a in dogrula.AYAR_ALANLARI}
    diger = [{"ad": g["ad"], "satirlar": [s for s in g["satirlar"] if s["yol"] not in duzenlenen and not s["yol"].startswith("hesaplar")]}
             for g in gruplar]
    diger = [g for g in diger if g["satirlar"]]
    kilitli = [{"etiket": _etiket(y)[0], "deger": settings_tr.deger_metni(dogrula.deger_al(belge, y))
                if dogrula.deger_al(belge, y) is not YOK else "Kapalı"} for y in dogrula.KILITLI]
    return A.sayfa(request, "ayarlar.html", {
        "aktif": "ayarlar", "bolumler": ayar_alanlari(belge), "matris": hesap_matrisi(belge), "diger": diger,
        "notlar": notlar, "kilitli": kilitli, "okunamadi": False, **_ortak_baglam(request, dogrula.AYAR)})


@A.girisli()
async def ayarlar_onizle(request: Request):
    form = await A.csrf_dogrula(request)
    if form is None:
        return A.ret_403(request)
    p = request.app.state.panel
    eski = _belge(p, dogrula.AYAR)
    if not isinstance(eski, dict):
        return A.sayfa(request, "hata.html", {"baslik": "Ayar dosyası okunamadı", "mesaj": "Biraz sonra yeniden deneyin."}, 503)
    yeni, hatalar = ayar_formu_coz(form, eski)
    yamalar = dogrula.fark_yamalari(eski, yeni)
    if not hatalar:
        hatalar = dogrula.ayar_dogrula(yeni)
    if not yamalar and not hatalar:
        return RedirectResponse("/ayarlar?" + urlencode({"uyari": "Hiçbir ayar değişmedi; kaydedilecek bir şey yok."}),
                                status_code=303)
    return _onizleme_sayfasi(request, baslik="Ayar değişikliğini onayla",
                             aciklama="Aşağıdaki ayarlar değişecek. Kaydedince depoya tek bir commit olarak yazılır; "
                                      "paylaşım hattı bir sonraki çalışmasında (en geç 15 dakika) yeni değerleri kullanır.",
                             satirlar=_ayar_satirlari(yamalar), dosya=dogrula.AYAR, yamalar=yamalar, komut=None,
                             eylem="ayar", ozet=_ayar_ozeti(yamalar), mesaj=_ayar_mesaji(yamalar), geri="/ayarlar",
                             dugme="Kaydet", hatalar=hatalar)


# ======================================================================= geri alma ve geçmiş
async def _geri_al(request: Request, kimlik: str) -> dict:
    p = request.app.state.panel
    kayit = p.denetim.bul(kimlik)
    if not kayit:
        return {"durum": "red", "mesaj": "Kayıt bulunamadı."}
    hedef = p.denetim.geri_alinabilir(kayit["dosya"])
    if not hedef or hedef["id"] != kimlik or not isinstance(kayit.get("yamalar"), list):
        return {"durum": "red", "mesaj": "Yalnız bu dosyanın panelden yapılmış son değişikliği geri alınabilir."}
    yamalar = dogrula.ters_yamalar(kayit["yamalar"])
    return await _yaz(request, dosya=kayit["dosya"], eylem="geri_al", ozet=f"Geri alındı: {kayit['ozet']}"[:300],
                      mesaj=f"geri al: {kayit['ozet']}"[:200], yamalar=yamalar, geri_alinan=kimlik,
                      geri_al_sha=kayit["commit_sha"])


GERI_SAYFA = {dogrula.AYAR: "/ayarlar", dogrula.KAYNAK: "/kaynaklar", dogrula.OZEL: "/ctrl-agame?bolum=sira"}
GERI_SAYFA.update({dogrula.ik.METIN: "/duzenleyiciler/haber", dogrula.ik.MODEL: "/duzenleyiciler/modeller-haber", dogrula.ik.YAYINCI: "/duzenleyiciler/yayincilar"})


@A.girisli()
async def geri_al(request: Request):
    form = await A.csrf_dogrula(request)
    if form is None:
        return A.ret_403(request)
    kimlik = request.path_params["kimlik"]
    if not dogrula.HEX32.match(kimlik):
        return A.ret_403(request)
    p = request.app.state.panel
    kayit = p.denetim.bul(kimlik)
    sonuc = await _geri_al(request, kimlik)
    hedef = str(form.get("geri") or "")
    if hedef not in ("/gecmis", *GERI_SAYFA.values()):
        hedef = GERI_SAYFA.get((kayit or {}).get("dosya"), "/gecmis")
    return _yonlendir(hedef, sonuc)


@A.girisli()
async def gecmis(request: Request):
    p = request.app.state.panel
    bekleyenleri_tazele(p)
    dosya = request.query_params.get("dosya", "")
    dosya = dosya if dosya in dogrula.DOSYALAR else ""
    return A.sayfa(request, "gecmis.html", {"aktif": "gecmis", "kayitlar": p.denetim.liste(150, dosya), "dosya": dosya,
                                            "dosya_ad": DOSYA_AD, "yazici": _yazici_bilgi(p), **_ortak_baglam(request)})


def _yazici_bilgi(p) -> dict:
    b = p.yazici.bilgi()
    b = b if isinstance(b, dict) else {}
    return {"zaman": dogrula.zaman(b.get("zaman")), "saatlik": b.get("saatlik"), "saatlik_sinir": b.get("saatlik_sinir")}


DOSYA_AD = {dogrula.AYAR: "Ayarlar", dogrula.KAYNAK: "Haber kaynakları", dogrula.OZEL: "Sıra düzeltmeleri",
            dogrula.KOMUT: "Şimdi paylaş komutları"}
DOSYA_AD.update({dogrula.ik.METIN: "Elle yazılan metinler", dogrula.ik.MODEL: "Model sırası", dogrula.ik.YAYINCI: "Yayıncılar"})


# ======================================================================= kaynaklar
ROL_AD = {"kesif": "Keşif", "resmi": "Resmî", "karma": "Karma"}


def _kaynak_turu(x: dict) -> str:
    if x.get("bicim") == "steam":
        return "Steam haberleri"
    if x.get("api"):
        return "Mağaza arayüzü"
    if x.get("rss"):
        return "RSS akışı"
    return "Sayfa"


@A.girisli()
async def kaynaklar(request: Request):
    p = request.app.state.panel
    k = _belge(p, dogrula.KAYNAK)
    k = k if isinstance(k, dict) else {}
    liste = []
    for x in k.get("kaynaklar") or []:
        if not isinstance(x, dict):
            continue
        adres = str(x.get("url") or "")
        liste.append({"id": str(x.get("id") or ""), "ad": str(x.get("ad") or x.get("id") or ""),
                      "rol": ROL_AD.get(str(x.get("rol")), str(x.get("rol") or "")), "tur": _kaynak_turu(x),
                      "adres": adres if adres.startswith(("https://", "http://")) else "",
                      "grup": str(x.get("yayin_grubu") or ""), "kapali": bool(x.get("kapali"))})
    sinirlar = [{"anahtar": a, "ad": A.SINIR_AD.get(a, (a, ""))[0], "aciklama": A.SINIR_AD.get(a, ("", ""))[1],
                 "deger": d, "en_az": dogrula.SINIR_ALANLARI.get(a, (0, 0))[0], "en_cok": dogrula.SINIR_ALANLARI.get(a, (0, 0))[1],
                 "duzenlenir": a in dogrula.SINIR_ALANLARI}
                for a, d in (k.get("sinirlar") or {}).items()]
    acik = sum(1 for x in liste if not x["kapali"])
    return A.sayfa(request, "kaynaklar.html", {
        "aktif": "kaynaklar", "kaynaklar": liste, "sinirlar": sinirlar, "acik_say": acik,
        "alanlar": [str(a) for a in k.get("resmi_alanlar") or []], **_ortak_baglam(request, dogrula.KAYNAK)})


def _kaynak_bul(belge: dict, kimlik: str) -> dict | None:
    return next((x for x in belge.get("kaynaklar") or [] if isinstance(x, dict) and x.get("id") == kimlik), None)


def kaynak_formu_coz(form: dict, eski: dict | None) -> tuple[dict, list[str]]:
    k = {key: v for key, v in (eski or {}).items()}
    for alan in ("id", "ad", "url", "rss", "api", "yol", "yayin_grubu"):
        if alan == "id" and eski:
            continue
        v = " ".join(str(form.get(alan) or "").split())
        if v:
            k[alan] = v
        else:
            k.pop(alan, None)
    rol = str(form.get("rol") or "")
    k["rol"] = rol
    if eski and eski.get("bicim") == "steam":
        pass        # Steam kaynağının biçimi ve uygulama numarası panelden değişmez
    hatalar = dogrula.kaynak_hatasi(k)
    return k, hatalar


class _Baglanti(http.client.HTTPSConnection):
    """Denetlenmiş IP'ye bağlanır (DNS ikinci kez çözülmez), sertifika yine alan adına göre doğrulanır."""

    def __init__(self, host: str, ip: str, port: int):
        super().__init__(host, port, timeout=10, context=ssl.create_default_context())
        self._ip = ip

    def connect(self):
        sock = socket.create_connection((self._ip, self.port), self.timeout)
        self.sock = self._context.wrap_socket(sock, server_hostname=self.host)


EN_COK_GOVDE = 2 * 1024 * 1024


def adres_getir(url: str, yonlendirme: int = 3) -> tuple[bytes, str, str]:
    """(gövde, içerik türü, son adres). Yalnız https, yalnız herkese açık IP; her yönlendirmede yeniden denetlenir."""
    for _ in range(yonlendirme + 1):
        if not dogrula.https_mi(url):
            raise dogrula.Hata("Adres https:// ile başlamalı.")
        u = urlsplit(url)
        port = u.port or 443
        try:
            bilgiler = socket.getaddrinfo(u.hostname, port, type=socket.SOCK_STREAM)
        except socket.gaierror:
            raise dogrula.Hata("Alan adı çözülemedi.") from None
        ipler = [b[4][0] for b in bilgiler]
        if not ipler or any(dogrula.ozel_adres_mi(ip) for ip in ipler):
            raise dogrula.Hata("Adres iç ağa ya da özel bir IP'ye çıkıyor; izin verilmez.")
        b = _Baglanti(u.hostname, ipler[0], port)
        try:
            yol = (u.path or "/") + (f"?{u.query}" if u.query else "")
            b.request("GET", yol, headers={"User-Agent": "Mozilla/5.0 (icerik-paneli kaynak denetimi)",
                                           "Accept": "application/rss+xml, application/atom+xml, application/json, text/html;q=0.9, */*;q=0.5"})
            r = b.getresponse()
            if r.status in (301, 302, 303, 307, 308) and r.getheader("Location"):
                from urllib.parse import urljoin
                url = urljoin(url, r.getheader("Location"))
                continue
            if r.status != 200:
                raise dogrula.Hata(f"Sunucu {r.status} döndürdü.")
            govde = r.read(EN_COK_GOVDE + 1)
            if len(govde) > EN_COK_GOVDE:
                raise dogrula.Hata("Yanıt 2 MB'tan büyük.")
            return govde, r.getheader("Content-Type") or "", url
        except (OSError, http.client.HTTPException) as e:
            raise dogrula.Hata(f"Adrese ulaşılamadı ({type(e).__name__}).") from None
        finally:
            b.close()
    raise dogrula.Hata("Çok fazla yönlendirme.")


def _ornek_basliklar(govde: bytes) -> tuple[int, list[str]]:
    try:
        kok = ET.fromstring(govde)
    except ET.ParseError:
        return 0, []
    ogeler = [e for e in kok.iter() if e.tag.rsplit("}", 1)[-1] in ("item", "entry")]
    basliklar = []
    for o in ogeler[:3]:
        t = next((c for c in o if c.tag.rsplit("}", 1)[-1] == "title"), None)
        if t is not None and (t.text or "").strip():
            basliklar.append(" ".join(t.text.split())[:120])
    return len(ogeler), basliklar


def kaynak_dene(k: dict) -> dict:
    """Kaynağı bir kez getirip okunabildiğini gösterir. {tamam, adres, tur, ayrinti, ornekler}."""
    adres = k.get("rss") or k.get("api") or k.get("url")
    try:
        govde, icerik_turu, son = adres_getir(adres)
    except dogrula.Hata as e:
        return {"tamam": False, "adres": adres, "tur": "", "ayrinti": str(e), "ornekler": []}
    tur = dogrula.akis_turu(govde, icerik_turu)
    sonuc = {"tamam": False, "adres": adres, "son_adres": son if son != adres else "", "tur": tur, "ornekler": []}
    if k.get("rss"):
        if tur not in ("rss", "atom", "rdf"):
            sonuc["ayrinti"] = "Adres bir RSS/Atom akışı gibi okunamadı."
            return sonuc
        n, ornek = _ornek_basliklar(govde)
        sonuc.update(tamam=n > 0, ornekler=ornek, ayrinti=f"{n} haber bulundu." if n else "Akışta haber yok.")
    elif k.get("api"):
        sonuc.update(tamam=tur == "json", ayrinti="Arayüz JSON döndürdü." if tur == "json" else "Arayüz JSON döndürmedi.")
    else:
        if tur != "html":
            sonuc["ayrinti"] = "Adres bir web sayfası gibi okunamadı."
            return sonuc
        yol = k.get("yol", "")
        var = yol.encode() in govde
        sonuc.update(tamam=var, ayrinti=f"Sayfada “{yol}” içeren bağlantı bulundu." if var
                     else f"Sayfada “{yol}” içeren bir bağlantı bulunamadı; süzgeç tutmuyor.")
    return sonuc


def _kaynak_satirlari(eski: dict | None, yeni: dict | None) -> list[dict]:
    adlar = {"ad": "Görünen ad", "id": "Kısa ad", "url": "Sayfa adresi", "rss": "RSS adresi", "api": "Arayüz adresi",
             "yol": "Yol süzgeci", "rol": "Rol", "yayin_grubu": "Yayın grubu", "kapali": "Durum"}
    out = []
    for a, ad in adlar.items():
        e, y = (eski or {}).get(a, YOK), (yeni or {}).get(a, YOK)
        if a == "kapali":
            e = "Kapalı" if e is True else ("Açık" if eski else YOK)
            y = "Kapalı" if y is True else ("Açık" if yeni else YOK)
        if a == "rol":
            e, y = (ROL_AD.get(v, v) if v is not YOK else v for v in (e, y))
        if e == y:
            continue
        out.append({"ad": ad, "eski": "—" if e is YOK else str(e), "yeni": "—" if y is YOK else str(y)})
    return out


@A.girisli()
async def kaynak_formu(request: Request):
    """Yeni kaynak ya da düzenleme formu (GET)."""
    p = request.app.state.panel
    kimlik = request.query_params.get("id", "")
    belge = _belge(p, dogrula.KAYNAK) or {}
    k = _kaynak_bul(belge, kimlik) if kimlik else None
    if kimlik and not k:
        return A.sayfa(request, "hata.html", {"baslik": "Kaynak bulunamadı", "mesaj": "Listeye dönüp yeniden seçin."}, 404)
    return A.sayfa(request, "kaynak_form.html", {"aktif": "kaynaklar", "k": k or {"rol": "resmi"}, "yeni": not k,
                                                 "hatalar": [], **_ortak_baglam(request)})


@A.girisli()
async def kaynak_onizle(request: Request):
    form = await A.csrf_dogrula(request)
    if form is None:
        return A.ret_403(request)
    p = request.app.state.panel
    belge = _belge(p, dogrula.KAYNAK)
    if not isinstance(belge, dict):
        return A.sayfa(request, "hata.html", {"baslik": "Kaynak dosyası okunamadı", "mesaj": "Biraz sonra yeniden deneyin."}, 503)
    kimlik = str(form.get("eski_id") or "")
    eski = _kaynak_bul(belge, kimlik) if kimlik else None
    if kimlik and not eski:
        return A.sayfa(request, "hata.html", {"baslik": "Kaynak bulunamadı", "mesaj": "Listeye dönüp yeniden seçin."}, 404)
    k, hatalar = kaynak_formu_coz(form, eski)
    if not eski and _kaynak_bul(belge, k.get("id", "")):
        hatalar.append("Bu kısa adla bir kaynak zaten var.")
    if hatalar:
        return A.sayfa(request, "kaynak_form.html", {"aktif": "kaynaklar", "k": k, "yeni": not eski, "hatalar": hatalar,
                                                     **_ortak_baglam(request)}, 400)
    adres_degisti = not eski or any(k.get(a) != eski.get(a) for a in ("url", "rss", "api", "yol"))
    deneme = await run_in_threadpool(kaynak_dene, k) if adres_degisti else None
    if deneme and not deneme["tamam"]:
        return A.sayfa(request, "kaynak_form.html", {"aktif": "kaynaklar", "k": k, "yeni": not eski, "deneme": deneme,
                                                     "hatalar": [f"Kaynak denendi ama kullanılamaz: {deneme['ayrinti']}"],
                                                     **_ortak_baglam(request)}, 400)
    yol = ["kaynaklar", f"#{k['id']}"]
    yama = {"yol": yol, "yeni": k}
    if eski:
        yama["eski"] = eski
    ozet = f"{'Kaynak eklendi' if not eski else 'Kaynak düzenlendi'}: {k['ad']}"
    return _onizleme_sayfasi(request, baslik="Kaynak değişikliğini onayla",
                             aciklama="Kaydedince haber hattı bir sonraki taramasında bu kaynağı kullanır.",
                             satirlar=_kaynak_satirlari(eski, k), dosya=dogrula.KAYNAK, yamalar=[yama], komut=None,
                             eylem="kaynak", ozet=ozet, mesaj=f"kaynaklar: {'ekle' if not eski else 'düzenle'} {k['id']}",
                             geri="/kaynaklar", dugme="Kaydet", ek={"deneme": deneme})


@A.girisli()
async def kaynak_ac_kapa(request: Request):
    form = await A.csrf_dogrula(request)
    if form is None:
        return A.ret_403(request)
    p = request.app.state.panel
    belge = _belge(p, dogrula.KAYNAK) or {}
    kimlik = str(form.get("id") or "")
    eski = _kaynak_bul(belge, kimlik)
    if not eski:
        return _yonlendir("/kaynaklar", {"mesaj": "Kaynak bulunamadı."})
    yeni = dict(eski)
    kapat = form.get("islem") == "kapat"
    if kapat:
        yeni["kapali"] = True
    else:
        yeni.pop("kapali", None)
    if yeni == eski:
        return _yonlendir("/kaynaklar", {"mesaj": "Kaynak zaten bu durumda."})
    ozet = f"Kaynak {'kapatıldı' if kapat else 'açıldı'}: {eski.get('ad', kimlik)}"
    sonuc = await _yaz(request, dosya=dogrula.KAYNAK, eylem="kaynak", ozet=ozet,
                       mesaj=f"kaynaklar: {'kapat' if kapat else 'aç'} {kimlik}",
                       yamalar=[{"yol": ["kaynaklar", f"#{kimlik}"], "eski": eski, "yeni": yeni}])
    return _yonlendir("/kaynaklar", sonuc)


@A.girisli()
async def sinir_onizle(request: Request):
    form = await A.csrf_dogrula(request)
    if form is None:
        return A.ret_403(request)
    p = request.app.state.panel
    belge = _belge(p, dogrula.KAYNAK)
    if not isinstance(belge, dict):
        return A.sayfa(request, "hata.html", {"baslik": "Kaynak dosyası okunamadı", "mesaj": "Biraz sonra yeniden deneyin."}, 503)
    yamalar, satirlar, hatalar = [], [], []
    for a, (en_az, en_cok) in dogrula.SINIR_ALANLARI.items():
        if a not in form:
            continue
        eski = (belge.get("sinirlar") or {}).get(a, YOK)
        ad = A.SINIR_AD.get(a, (a, ""))[0]
        try:
            v = _sayi_coz(str(form.get(a)), "tam", eski)
        except dogrula.Hata as e:
            hatalar.append(f"{ad}: {e}.")
            continue
        h = dogrula.alan_hatasi("tam", v, en_az, en_cok)
        if h:
            hatalar.append(f"{ad}: {h}.")
            continue
        if eski is not YOK and jsonmetin.ayni(eski, v):
            continue
        y = {"yol": ["sinirlar", a], "yeni": v}
        if eski is not YOK:
            y["eski"] = eski
        yamalar.append(y)
        satirlar.append({"ad": ad, "eski": "—" if eski is YOK else str(eski), "yeni": str(v)})
    if not yamalar and not hatalar:
        return RedirectResponse("/kaynaklar?" + urlencode({"uyari": "Hiçbir sınır değişmedi."}), status_code=303)
    ozet = "Sınırlar: " + "; ".join(f"{s['ad']} {s['eski']} → {s['yeni']}" for s in satirlar[:3])
    return _onizleme_sayfasi(request, baslik="Sınır değişikliğini onayla",
                             aciklama="Haber hattı bir sonraki çalışmasında yeni sınırları kullanır.",
                             satirlar=satirlar, dosya=dogrula.KAYNAK, yamalar=yamalar or None, komut=None, eylem="kaynak",
                             ozet=ozet[:300], mesaj="kaynaklar: sınırlar " + ", ".join(y["yol"][1] for y in yamalar),
                             geri="/kaynaklar", dugme="Kaydet", hatalar=hatalar)


# ======================================================================= sıra işlemleri (ctrl-agame)
def icerik_ogeleri(p) -> dict[str, dict]:
    try:
        veri = json.loads((p.kok / "data" / "icerik.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    out = {}
    for x in veri if isinstance(veri, list) else []:
        if isinstance(x, dict) and isinstance(x.get("id"), str) and dogrula.OGE_KIMLIK.match(x["id"]):
            out[x["id"]] = x
    return out


def _oge_ozet(x: dict) -> dict:
    d = x.get("diller") or {}
    tr = d.get("tr") or next((v for v in d.values() if isinstance(v, dict)), {}) or {}
    return {"id": x["id"], "baslik": str(tr.get("baslik") or x["id"]), "ozet": str(tr.get("ozet") or ""),
            "tarih": str(x.get("tarih") or ""), "tur": str(x.get("tur") or ""), "oyun": str(x.get("oyun") or ""),
            "diller": [k for k in d if k in dogrula.DILLER]}


def komut_sonuclari(p) -> dict:
    b = _belge(p, dogrula.SONUC)
    s = (b or {}).get("sonuclar") if isinstance(b, dict) else None
    return s if isinstance(s, dict) else {}


KOMUT_DURUM = {"tamam": ("Paylaşıldı", "iyi"), "atlandi": ("Atlandı", "uyari"), "hata": ("Hata", "kotu"),
               "suresi_doldu": ("Süresi doldu", "uyari"), "isleniyor": ("İşleniyor", "notr"),
               "iptal": ("İptal edildi", "notr"), "elle_bak": ("Elle bakılmalı", "kotu")}


def sira_baglami(p) -> dict:
    ozel = (_belge(p, dogrula.OZEL) or {}).get("ogeler") or {}
    icerik = icerik_ogeleri(p)
    duzeltmeler = []
    simdi = datetime.now(timezone.utc)
    for kimlik, o in ozel.items():
        if not isinstance(o, dict):
            continue
        x = icerik.get(kimlik)
        neler = []
        if o.get("iptal") is True:
            neler.append("İptal edildi")
        ek = dogrula.zaman(o.get("ertele_kadar"))
        if ek:
            neler.append(f"Ertelendi: {A._kisa(ek)}" + (" (süresi geçti)" if ek <= simdi else ""))
        if isinstance(o.get("oncelik"), int) and o["oncelik"]:
            neler.append("Öne alındı" if o["oncelik"] > 0 else "Sona atıldı")
        if o.get("metin"):
            neler.append("Metni düzenlendi")
        duzeltmeler.append({"id": kimlik, "baslik": _oge_ozet(x)["baslik"] if x else kimlik, "neler": neler,
                            "zaman": dogrula.zaman(o.get("zaman"))})
    komutlar = (_belge(p, dogrula.KOMUT) or {}).get("komutlar") or []
    sonuclar = komut_sonuclari(p)
    kl = []
    for k in sorted((k for k in komutlar if isinstance(k, dict)), key=lambda k: str(k.get("olusturma")), reverse=True)[:20]:
        s = sonuclar.get(k.get("id")) or {}
        son = dogrula.zaman(k.get("son"))
        yayin = k.get("tur") in ("yayin_guncelle", "yayin_geri_al")
        if s:
            if yayin:
                from . import yayinda
                ad, sinif = yayinda.durum_adi(k["tur"], s.get("durum"))
            else:
                ad, sinif = KOMUT_DURUM.get(s.get("durum"), (str(s.get("durum")), "notr"))
        elif son and son < simdi:
            ad, sinif = "Süresi doldu (işlenmedi)", "uyari"
        else:
            ad, sinif = "Paylaşım akışını bekliyor", "notr"
        x = icerik.get(k.get("oge"))
        kl.append({"baslik": "YouTube" if yayin else _oge_ozet(x)["baslik"] if x else k.get("oge"), "dil": k.get("dil"),
                   "hedef": ("İptal isteği" if k.get("tur") == "komixi_iptal" else "YouTube metni düzenleme" if yayin
                             else settings_tr.PLATFORM_AD.get(k.get("ad"), k.get("ad"))), "durum": ad, "sinif": sinif,
                   "ayrinti": "" if yayin else str(s.get("ayrinti") or "")[:200], "zaman": dogrula.zaman(k.get("olusturma"))})
    sira_ids = {o["kimlik"] for o in p.sira.ogeler}
    yakin = sorted((_oge_ozet(x) for x in icerik.values() if x["id"] not in sira_ids and x.get("tur") not in ("klip", "derleme")),
                   key=lambda o: o["tarih"], reverse=True)[:30]
    return {"duzeltmeler": duzeltmeler, "komutlar": kl, "diger_ogeler": yakin}


def _hedefler(p, oge: dict) -> list[dict]:
    ayar = _belge(p, dogrula.AYAR) or {}
    h = ayar.get("hesaplar") or {}
    out = []
    for dil in oge["diller"]:
        for ad in dogrula.PLATFORMLAR:
            if (h.get(dil) or {}).get(ad) is True:
                out.append({"deger": f"{dil}:{ad}", "ad": f"{settings_tr.DIL_AD.get(dil, dil)} · {settings_tr.PLATFORM_AD.get(ad, ad)}"})
    return out


@A.girisli()
async def oge_sayfasi(request: Request):
    p = request.app.state.panel
    kimlik = request.query_params.get("id", "")
    icerik = icerik_ogeleri(p)
    x = icerik.get(kimlik)
    if not x:
        return A.sayfa(request, "hata.html", {"baslik": "İçerik bulunamadı",
                                              "mesaj": "Bu içerik artık listede değil. Sıradakiler sekmesine dönün."}, 404)
    oge = _oge_ozet(x)
    ozel = ((_belge(p, dogrula.OZEL) or {}).get("ogeler") or {}).get(kimlik) or {}
    metinler = []
    for dil in oge["diller"]:
        d = (x.get("diller") or {}).get(dil) or {}
        m = (ozel.get("metin") or {}).get(dil) or {}
        metinler.append({"dil": dil, "ad": settings_tr.DIL_AD.get(dil, dil),
                         "baslik": m.get("baslik") or str(d.get("baslik") or ""), "ozet": m.get("ozet") or str(d.get("ozet") or ""),
                         "degisti": bool(m)})
    yuvalar = [o for o in p.sira.ogeler if o["kimlik"] == kimlik]
    ek = dogrula.zaman(ozel.get("ertele_kadar"))
    return A.sayfa(request, "oge.html", {
        "aktif": "ctrl", "oge": oge, "ozel": ozel, "metinler": metinler, "yuvalar": yuvalar, "hedefler": _hedefler(p, oge),
        "ertele": ek if ek and ek > datetime.now(timezone.utc) else None, **_ortak_baglam(request, dogrula.OZEL)})


def _ozel_yama(p, kimlik: str, degistir) -> tuple[dict | None, dict | None]:
    """(eski, yeni) öğe düzeltmesi; yeni None ise düzeltme kaldırılır."""
    ogeler = (_belge(p, dogrula.OZEL) or {}).get("ogeler") or {}
    eski = ogeler.get(kimlik)
    yeni = copy.deepcopy(eski) if isinstance(eski, dict) else {}
    degistir(yeni)
    yeni.pop("zaman", None)
    yeni.pop("kim", None)
    if not any(a in yeni for a in ("iptal", "ertele_kadar", "oncelik", "metin")):
        return eski, None
    yeni["zaman"] = dogrula.iso(datetime.now(timezone.utc))
    return eski, yeni


def _ozel_istegi(kimlik: str, eski, yeni) -> list[dict]:
    y = {"yol": ["ogeler", kimlik]}
    if eski is not None:
        y["eski"] = eski
    if yeni is not None:
        y["yeni"] = yeni
    return [y]


ISLEM_AD = {"one": "Öne alındı", "sona": "Sona atıldı", "normal": "Sıra normale döndü", "ertele": "Ertelendi",
            "ertele_kaldir": "Erteleme kaldırıldı", "iptal_kaldir": "İptal kaldırıldı", "kaldir": "Düzeltme kaldırıldı"}


@A.girisli()
async def oge_islem(request: Request):
    """Onay gerektirmeyen sıra işlemleri: öne al, sona at, normal, ertele, iptali/düzeltmeyi kaldır."""
    form = await A.csrf_dogrula(request)
    if form is None:
        return A.ret_403(request)
    p = request.app.state.panel
    kimlik = str(form.get("id") or "")
    islem = str(form.get("islem") or "")
    geri = "/ctrl-agame?bolum=sira" if form.get("geri") == "sira" else f"/ctrl-agame/oge?{urlencode({'id': kimlik})}"
    if not dogrula.OGE_KIMLIK.match(kimlik) or islem not in ISLEM_AD:
        return _yonlendir(geri, {"mesaj": "Geçersiz işlem."})
    saat = _int_sec(form.get("saat"), (2, 6, 24))

    def degistir(o: dict):
        if islem == "one":
            o["oncelik"] = 100
        elif islem == "sona":
            o["oncelik"] = -100
        elif islem == "normal":
            o.pop("oncelik", None)
        elif islem == "ertele":
            o["ertele_kadar"] = dogrula.iso(datetime.now(timezone.utc) + timedelta(hours=saat or 2))
        elif islem == "ertele_kaldir":
            o.pop("ertele_kadar", None)
        elif islem == "iptal_kaldir":
            o.pop("iptal", None)
        elif islem == "kaldir":
            o.clear()

    eski, yeni = _ozel_yama(p, kimlik, degistir)
    if eski is None and yeni is None:
        return _yonlendir(geri, {"mesaj": "Bu içerikte zaten düzeltme yok."})
    baslik = _oge_ozet(icerik_ogeleri(p).get(kimlik) or {"id": kimlik})["baslik"]
    ad = ISLEM_AD[islem] + (f" ({saat} saat)" if islem == "ertele" else "")
    sonuc = await _yaz(request, dosya=dogrula.OZEL, eylem="sira", ozet=f"{ad}: {baslik}"[:300],
                       mesaj=f"sıra: {islem} {kimlik}"[:200], yamalar=_ozel_istegi(kimlik, eski, yeni))
    return _yonlendir(geri, sonuc)


def _int_sec(v, izinli: tuple) -> int | None:
    try:
        n = int(str(v))
    except ValueError:
        return None
    return n if n in izinli else None


@A.girisli()
async def oge_onizle(request: Request):
    """Onay isteyen işlemler: iptal, metin düzenleme, şimdi paylaş."""
    form = await A.csrf_dogrula(request)
    if form is None:
        return A.ret_403(request)
    p = request.app.state.panel
    kimlik = str(form.get("id") or "")
    islem = str(form.get("islem") or "")
    x = icerik_ogeleri(p).get(kimlik)
    if not x or islem not in ("iptal", "metin", "paylas"):
        return A.sayfa(request, "hata.html", {"baslik": "İşlem yapılamadı", "mesaj": "İçerik bulunamadı ya da işlem geçersiz."}, 404)
    oge = _oge_ozet(x)
    geri = f"/ctrl-agame/oge?{urlencode({'id': kimlik})}"
    if islem == "iptal":
        eski, yeni = _ozel_yama(p, kimlik, lambda o: o.update(iptal=True))
        return _onizleme_sayfasi(
            request, baslik="Paylaşımı iptal et", tehlikeli=True,
            aciklama="Bu içerik hiçbir hesapta paylaşılmaz (bütün diller ve platformlar). Sonradan "
                     "“İptali kaldır” ile geri açabilirsin. Zaten paylaşılmış gönderiler silinmez.",
            satirlar=[{"ad": "İçerik", "eski": oge["baslik"], "yeni": "Paylaşılmayacak"}], dosya=dogrula.OZEL,
            yamalar=_ozel_istegi(kimlik, eski, yeni), komut=None, eylem="sira", ozet=f"İptal edildi: {oge['baslik']}"[:300],
            mesaj=f"sıra: iptal {kimlik}"[:200], geri=geri, dugme="İptal et")
    if islem == "metin":
        metin, hatalar, satirlar = {}, [], []
        for dil in oge["diller"]:
            d = (x.get("diller") or {}).get(dil) or {}
            b = " ".join(str(form.get(f"baslik.{dil}") or "").split())
            o = str(form.get(f"ozet.{dil}") or "").strip()
            girdi = {}
            if b and b != str(d.get("baslik") or ""):
                girdi["baslik"] = b
                satirlar.append({"ad": f"{settings_tr.DIL_AD.get(dil, dil)} başlık", "eski": str(d.get("baslik") or ""), "yeni": b})
            if o and o != str(d.get("ozet") or ""):
                girdi["ozet"] = o
                satirlar.append({"ad": f"{settings_tr.DIL_AD.get(dil, dil)} özet", "eski": str(d.get("ozet") or ""), "yeni": o})
            if girdi:
                metin[dil] = girdi
        hatalar = dogrula._metin_hatasi(metin) if metin else []

        def degistir(o: dict):
            if metin:
                o["metin"] = metin
            else:
                o.pop("metin", None)

        eski, yeni = _ozel_yama(p, kimlik, degistir)
        if eski == yeni or (not metin and not (eski or {}).get("metin")):
            return _yonlendir(geri, {"mesaj": "Metin değişmedi."})
        if not metin:
            satirlar = [{"ad": "Metin", "eski": "Panelde düzenlenmiş", "yeni": "Özgün metne döner"}]
        return _onizleme_sayfasi(
            request, baslik="Metin değişikliğini onayla",
            aciklama="Paylaşım metninde bu başlık ve özet kullanılır. Gönderi görseli daha önce üretildiyse görseldeki yazı "
                     "eski kalabilir; sitedeki haber değişmez.",
            satirlar=satirlar, dosya=dogrula.OZEL, yamalar=_ozel_istegi(kimlik, eski, yeni), komut=None, eylem="sira",
            ozet=f"Metin düzenlendi: {oge['baslik']}"[:300], mesaj=f"sıra: metin {kimlik}"[:200], geri=geri,
            dugme="Kaydet", hatalar=hatalar)
    # şimdi paylaş
    secim = str(form.get("hedef") or "")
    gecerli = {h["deger"]: h["ad"] for h in _hedefler(p, oge)}
    if secim not in gecerli:
        return _yonlendir(geri, {"mesaj": "Paylaşım hedefi seçilmedi ya da o hesap kapalı."})
    dil, ad = secim.split(":", 1)
    komut = {"id": secrets.token_hex(16), "tur": "simdi_paylas", "oge": kimlik, "dil": dil, "ad": ad}
    return _onizleme_sayfasi(
        request, baslik="Şimdi paylaş", tehlikeli=True,
        aciklama="Paylaşım akışı GitHub'da birkaç dakika içinde çalışır ve bu içeriği seçtiğin hesaba gönderir. Günlük "
                 "sınır korunur; aynı içerik aynı yere ikinci kez gitmez. Komut 6 saat içinde işlenmezse kendiliğinden düşer.",
        satirlar=[{"ad": "İçerik", "eski": "", "yeni": oge["baslik"]}, {"ad": "Hedef", "eski": "", "yeni": gecerli[secim]}],
        dosya=dogrula.KOMUT, yamalar=None, komut=komut, eylem="paylas",
        ozet=f"Şimdi paylaş: {oge['baslik']} → {gecerli[secim]}"[:300], mesaj=f"şimdi paylaş: {kimlik} {dil}/{ad}"[:200],
        geri=geri, dugme="Şimdi paylaş")


# ======================================================================= JSON API
async def _api_csrf(request: Request) -> dict | None:
    if A.capraz_site(request):
        return None
    if not auth.esit(request.headers.get("x-csrf-token"), getattr(request.state, "csrf", None)):
        return None
    if not (request.headers.get("content-type") or "").startswith("application/json"):
        return None
    try:
        govde = await request.body()
        if len(govde) > 64 * 1024:
            return None
        v = json.loads(govde or b"{}")
    except ValueError:
        return None
    return v if isinstance(v, dict) else None


def _api_yanit(sonuc: dict) -> JSONResponse:
    durum = sonuc.get("durum", "hata")
    return JSONResponse({k: v for k, v in sonuc.items() if k in ("durum", "mesaj", "commit", "denetim", "bekle")},
                        status_code=_sonuc_durum_kodu(durum))


@A.girisli(api=True)
async def api_settings(request: Request):
    p = request.app.state.panel
    belge = _belge(p, dogrula.AYAR)
    if request.method == "GET":
        acik, neden = yazma_durumu(p)
        degerler = {}
        if isinstance(belge, dict):
            for yol, *_ in dogrula.AYAR_ALANLARI:
                v = dogrula.deger_al(belge, yol)
                if v is not YOK:
                    degerler[_anahtar(yol)] = v
        return JSONResponse({"yazma": acik, "neden": neden, "degerler": degerler,
                             "kilitli": {_anahtar(k): v for k, v in dogrula.KILITLI.items()},
                             "not": "Saat alanları (…_utc.bas/son) UTC'dir."})
    govde = await _api_csrf(request)
    if govde is None:
        return JSONResponse({"hata": "Güvenlik denetimi tutmadı (x-csrf-token ve application/json gerekli)."}, status_code=403)
    if not isinstance(belge, dict):
        return JSONResponse({"durum": "hata", "mesaj": "Ayar dosyası okunamadı."}, status_code=503)
    deg = govde.get("degisiklikler")
    if not isinstance(deg, dict) or not deg or len(deg) > dogrula.EN_COK_YAMA:
        return JSONResponse({"durum": "red", "mesaj": "“degisiklikler” nesnesi gerekli."}, status_code=400)
    yeni = copy.deepcopy(belge)
    for ad, v in deg.items():
        yol = tuple(str(ad).split("."))
        if yol not in dogrula.AYAR_YOLLARI:
            return JSONResponse({"durum": "red", "mesaj": f"Bu alan panelden değiştirilemez: {ad}"}, status_code=400)
        dogrula._ata(yeni, list(yol), v)
    hatalar = dogrula.ayar_dogrula(yeni)
    if hatalar:
        return JSONResponse({"durum": "red", "mesaj": " ".join(hatalar[:3])}, status_code=400)
    yamalar = dogrula.fark_yamalari(belge, yeni)
    if not yamalar:
        return JSONResponse({"durum": "degisiklik_yok", "mesaj": "Hiçbir ayar değişmedi."})
    sonuc = await _yaz(request, dosya=dogrula.AYAR, eylem="ayar", ozet=_ayar_ozeti(yamalar), mesaj=_ayar_mesaji(yamalar),
                       yamalar=yamalar)
    return _api_yanit(sonuc)


@A.girisli(api=True)
async def api_history(request: Request):
    p = request.app.state.panel
    bekleyenleri_tazele(p)
    return JSONResponse({"kayitlar": [
        {"id": k["id"], "zaman": k["zaman"], "kim": k["kim"], "eylem": k["eylem"], "dosya": k["dosya"], "ozet": k["ozet"],
         "durum": k["durum"], "mesaj": k["mesaj"], "commit": k["commit_sha"], "geri_alinan": k["geri_alinan"],
         "geri_alan": k["geri_alan"], "geri_alinabilir": k["geri_alinabilir"]} for k in p.denetim.liste(100)]})


@A.girisli(api=True)
async def api_history_revert(request: Request):
    govde = await _api_csrf(request)
    if govde is None:
        return JSONResponse({"hata": "Güvenlik denetimi tutmadı (x-csrf-token ve application/json gerekli)."}, status_code=403)
    kimlik = request.path_params["kimlik"]
    if not dogrula.HEX32.match(kimlik):
        return JSONResponse({"durum": "red", "mesaj": "Kayıt kimliği geçersiz."}, status_code=400)
    return _api_yanit(await _geri_al(request, kimlik))
