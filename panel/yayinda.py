"""E1: paylaşılanı düzenleme ekranları (yalnız ctrl-agame YouTube başlık / açıklama / etiket).

Akış: liste → düzenleme formu (şu anki metin) → önizleme (yalnız değişen alanlar) → /onay (ikinci onay) → komut
kuyruğuna `yayin_guncelle`. Sonuç sosyal/panel-komut-sonuc.json'dan okunur; son başarılı düzenleme geri alınabilir
(`yayin_geri_al`). Panel YouTube'a hiç bağlanmaz: yazmayı GitHub'daki iş yapar, kanal kimliğini ve videonun
o arada değişip değişmediğini orada denetler. Instagram açıklaması API ile değiştirilemez; Komixi bu aşamada
yalnız görüntülenir. Silme / değiştirme / yeniden paylaşma yok.
"""
from __future__ import annotations

import hashlib
import json
import secrets
import threading
from datetime import datetime, timezone

from starlette.requests import Request
from starlette.routing import Route

from . import app as A
from . import data_loader as dl
from . import dogrula
from . import paylasim_kurallari as pk
from . import yazma

KANAL = "sosyal/kanal-liste.json"
DEFTER = "sosyal/gonderilenler.json"
MARKA = "sosyal/marka-kimlik.json"
YT = "ctrl_agame_youtube"
HESAPLAR = (YT, "ctrl_agame_instagram", "komixi_youtube")
TURLER = ("yayin_guncelle", "yayin_geri_al")
# panel_komut.komutlari_isle: "bekle" defterden silinir. Manuel paylaşımların ek sonuçları vardır.
DUZENLEME_DURUMLARI = frozenset({"tamam", "atlandi", "hata", "elle_bak", "isleniyor", "suresi_doldu"})
KOMUT_DURUMLARI = DUZENLEME_DURUMLARI | {"iptal", "kismi", "gonderilmedi"}
ALAN_AD = {"baslik": "Başlık", "aciklama": "Açıklama", "etiketler": "Etiketler"}
SAYFA_BOYU = 25

IG_NEDEN = ("Instagram'ın paylaşım arayüzü (API) yayınlanmış gönderinin açıklamasını değiştirmeye izin vermiyor; "
            "açıklamayı Instagram uygulamasından düzenleyebilirsin.")
KOMIXI_NEDEN = "Yayınlanmış Komixi videolarını burada düzenleyemezsin."
PANEL_DISI = "Bu video panelden paylaşılmadığı için şimdilik düzenlenemez (paylaşım kaydı yok)."
BEKLEYEN = ("Bu video için bekleyen bir düzenleme var. Sonucu birkaç dakika içinde bu sayfada görünür; "
            "ondan sonra yeniden düzenleyebilirsin.")
KOTA = "Günlük 3.000 birimlik düzenleme kotasından 53 birim ayrılır."

DURUM = {"tamam": None, "atlandi": ("Yapılmadı", "uyari"), "hata": ("Hata", "kotu"),
         "elle_bak": ("Elle bakılmalı", "kotu"), "isleniyor": ("İşleniyor", "notr"),
         "suresi_doldu": ("Süresi doldu", "uyari"), "iptal": ("İptal edildi", "notr")}

_kilit = threading.RLock()


def _bellek(p) -> dict:
    """Panel başına bellek (testlerde her panel ayrı): 'onaylanan' = onay sırasında ayrılmış videolar (iki sekme / çift
    basış); 'yazilan' = yazıcıya bırakılmış ama panelin kendi kopyasında henüz görünmeyen komutlar:
    video → (komut kimliği, son geçerlilik)."""
    with _kilit:
        b = getattr(p, "_yayin_bellek", None)
        if b is None:
            b = {"onaylanan": set(), "yazilan": {}}
            setattr(p, "_yayin_bellek", b)
        return b


def durum_adi(tur: str, durum: str) -> tuple[str, str]:
    if durum == "tamam":
        return ("Geri alındı" if tur == "yayin_geri_al" else "Güncellendi"), "iyi"
    return DURUM.get(durum) or yazma.KOMUT_DURUM.get(durum, (str(durum), "notr"))


def _sozluk(v) -> dict:
    return v if isinstance(v, dict) else {}


# ======================================================================= veri
def yt_kayit_dizini(defter: dict) -> dict[str, dict]:
    """Video kimliği → {oge, bicim}: yalnız ctrl-agame YouTube'dan panel hattıyla paylaşılmış, işin de kabul edeceği
    kayıtlar (tools/yayin_duzenle._on_kontrol ile aynı koşullar). Aynı video iki kayıtta geçiyorsa belirsizdir: düşer."""
    out: dict[str, dict] = {}
    gorulen, cift = set(), set()
    for anahtar, rec in _sozluk(defter).items():
        if not isinstance(anahtar, str) or not isinstance(rec, dict):
            continue
        parca = anahtar.split("|")
        kimlik = rec.get("kimlik")
        if not isinstance(kimlik, str) or not dogrula.YT_VIDEO_KIMLIK.fullmatch(kimlik):
            continue
        if rec.get("platform") == "youtube" or "youtube" in parca:
            if kimlik in gorulen:
                cift.add(kimlik)
            gorulen.add(kimlik)
        if len(parca) != 4 or parca[1] != "tr" or parca[2] != "youtube":
            continue
        oge, bicim = parca[0], parca[3]
        if (rec.get("durum") != "tamam" or rec.get("platform") != "youtube" or rec.get("gizli")
                or rec.get("hesap", "tr") != "tr" or rec.get("dil", "tr") != "tr"
                or rec.get("id", oge) != oge or rec.get("bicim", bicim) != bicim
                or not dogrula.OGE_KIMLIK.fullmatch(oge) or not dogrula.YAYIN_BICIM.fullmatch(bicim)):
            continue
        out[kimlik] = {"oge": oge, "bicim": bicim}
    for k in cift:
        out.pop(k, None)
    return out


def _hesap(p, anahtar: str) -> dict:
    kl = _sozluk(yazma._belge(p, KANAL))
    return dl.kanal_hesaplari(kl, yazma._belge(p, MARKA)).get(anahtar, {})


def _ogeler(p, anahtar: str) -> list[dict]:
    return [o for o in (_hesap(p, anahtar).get("ogeler") or []) if isinstance(o, dict) and isinstance(o.get("kimlik"), str)]


def _zaman(v) -> datetime | None:
    return dogrula.zaman(v)


def _onay_gecmisi(p):
    """Boş geçmiş geçerli, okunamayan geçmişle onay verilemez."""
    if any((p.kok / ad).is_symlink() for ad in (dogrula.KOMUT, dogrula.SONUC)):
        raise dogrula.Hata("Yayın geçmişi doğrulanamadı.")
    komutlar = dogrula.yayin_belge(p.kok, dogrula.KOMUT, {"komutlar": []}).get("komutlar")
    sonuclar = dogrula.yayin_belge(p.kok, dogrula.SONUC, {"sonuclar": {}}).get("sonuclar")
    if (not isinstance(komutlar, list) or not isinstance(sonuclar, dict)
            or any(not isinstance(k, dict) or not isinstance(k.get("id"), str) or not k["id"]
                   or not isinstance(k.get("tur"), str) or not k["tur"]
                   or k["tur"] in TURLER and (not isinstance(k.get("kimlik"), str) or not k["kimlik"])
                   for k in komutlar)
            or len({k["id"] for k in komutlar}) != len(komutlar)):
        raise dogrula.Hata("Yayın geçmişi doğrulanamadı.")
    duzenlemeler = {k["id"] for k in komutlar if k["tur"] in TURLER}
    for sid, s in sonuclar.items():
        if not sid or not isinstance(s, dict) or s.get("id", sid) != sid:
            raise dogrula.Hata("Yayın geçmişi doğrulanamadı.")
        durumlar = DUZENLEME_DURUMLARI if sid in duzenlemeler or "yayin" in s else KOMUT_DURUMLARI
        if not isinstance(s.get("durum"), str) or s["durum"] not in durumlar:
            raise dogrula.Hata("Yayın geçmişi doğrulanamadı.")
        if "yayin" not in s:
            continue
        y = s["yayin"]
        if (not isinstance(y, dict) or y.get("islem") not in ("guncelle", "geri_al")
                or not isinstance(y.get("kimlik"), str) or not y["kimlik"]
                or not isinstance(y.get("alanlar", []), (list, dict))):
            raise dogrula.Hata("Yayın geçmişi doğrulanamadı.")
    return komutlar, sonuclar


def islemler(p, *, onay=False) -> list[dict]:
    """Panelden verilmiş yayın düzenleme komutları + sonuçları, yeniden eskiye. Sonucu kuyruktan düşmüş (2 gün)
    ama sonuç dosyasında duran düzenlemeler de sonuçtan kurulur (geri alma onlara dayanır)."""
    simdi = datetime.now(timezone.utc)
    if onay:
        kayitlar, sonuclar = _onay_gecmisi(p)
    else:
        kayitlar = _sozluk(yazma._belge(p, dogrula.KOMUT)).get("komutlar") or []
        sonuclar = yazma.komut_sonuclari(p)
    komutlar = [k for k in kayitlar
                if isinstance(k, dict) and k.get("tur") in TURLER and isinstance(k.get("id"), str)
                and isinstance(k.get("kimlik"), str)]
    out, gorulen = [], set()
    for k in komutlar:
        s = _sozluk(sonuclar.get(k["id"]))
        gorulen.add(k["id"])
        out.append(_islem(k["id"], k.get("tur"), k, s, simdi))
    for sid, s in sonuclar.items():
        y = _sozluk(_sozluk(s).get("yayin"))
        if (sid in gorulen or not y or y.get("islem") not in ("guncelle", "geri_al")
                or s.get("ad") != "youtube" or s.get("dil") != "tr" or not isinstance(y.get("kimlik"), str)):
            continue
        tur = "yayin_geri_al" if y["islem"] == "geri_al" else "yayin_guncelle"
        out.append(_islem(sid, tur, {"oge": s.get("oge"), "kimlik": y.get("kimlik")}, s, simdi))
    # Eski sonuçlar da yalnız güncel, açık ve aynı kayda bağlı bir video için metin sağlayabilir.
    if out:
        dizin = yt_kayit_dizini(_sozluk(yazma._belge(p, DEFTER)))
        acik = {o["kimlik"] for o in _ogeler(p, YT)}
        for i in out:
            kayit = dizin.get(i["kimlik"])
            if (i["kimlik"] not in acik or not kayit or i["oge"] != kayit["oge"]
                    or i["bicim"] is not None and i["bicim"] != kayit["bicim"]):
                i.update(onceki={}, sonraki={}, yazildi=False, ayrinti="")
    out.sort(key=lambda i: (pk.yayin_sirasi(i), i["id"]), reverse=True)
    _geri_alinabilir_isaretle(out, sonuclar)
    return out


def _islem(sid: str, tur, k: dict, s: dict, simdi: datetime) -> dict:
    y = _sozluk(s.get("yayin"))
    if s and (s.get("id", sid) != sid or s.get("oge") != k.get("oge")
              or s.get("dil") != "tr" or s.get("ad") != "youtube"
              or k.get("dil", "tr") != "tr" or k.get("ad", "youtube") != "youtube"
              or (y and (y.get("kimlik") != k.get("kimlik") or "yayin_" + str(y.get("islem")) != tur))):
        # Başka hedefe ait sonuçtan metin veya geri alma yetkisi alınmaz.
        s, y = {}, {}
    son = _zaman(k.get("son"))
    durum = s.get("durum")
    if not s:
        bekliyor = not son or son > simdi
        ad, sinif = ("Sırada, iş bekleniyor", "notr") if bekliyor else ("Süresi doldu (işlenmedi)", "uyari")
    else:
        bekliyor = durum == "isleniyor" and (not son or son > simdi)
        ad, sinif = durum_adi(tur, durum)
    alanlar = [a for a in ALAN_AD if a in (_sozluk(k.get("alanlar")) or y.get("alanlar") or [])]
    ayrinti = "Başlık güncellendi." if durum == "tamam" and tur == "yayin_guncelle" and alanlar == ["baslik"] else ""
    return {"sira": s.get("sira"), "id": sid, "tur": tur, "kimlik": k.get("kimlik") or y.get("kimlik"), "oge": k.get("oge") or s.get("oge"),
            "durum": durum or "", "durum_ad": ad, "sinif": sinif, "bekliyor": bekliyor,
            "ayrinti": ayrinti, "alanlar": [ALAN_AD[a] for a in alanlar], "bicim": k.get("bicim", s.get("bicim")),
            "yazildi": y.get("yazildi") is True, "onceki": _sozluk(y.get("onceki")), "sonraki": _sozluk(y.get("sonraki")),
            "hedef": k.get("hedef"), "zaman": _zaman(s.get("zaman")) or _zaman(k.get("olusturma")),
            "geri_alinabilir": False}


def _geri_alinabilir_isaretle(islemler_: list[dict], sonuclar: dict) -> None:
    bekleyen = {i["kimlik"] for i in islemler_ if i["bekliyor"]}
    for i in islemler_:
        i["geri_alinabilir"] = (i["tur"] == "yayin_guncelle" and i["yazildi"] and i["kimlik"] not in bekleyen
                                and dogrula.HEX32.fullmatch(i["id"]) is not None
                                and not pk.yayin_geri_engeli(sonuclar, i["id"], i["kimlik"], i["oge"]))


def bekleyen_var(p, kimlik: str, isl: list[dict] | None = None) -> bool:
    isl = islemler(p) if isl is None else isl
    if any(i["bekliyor"] and i["kimlik"] == kimlik for i in isl):
        return True
    yazilan = _bellek(p)["yazilan"]
    with _kilit:
        y = yazilan.get(kimlik)
        if y and (y[1] <= datetime.now(timezone.utc) or any(i["id"] == y[0] for i in isl)):
            yazilan.pop(kimlik, None)            # kopyada görünüyor (durumu oradan okunur) ya da süresi geçti
            y = None
        return y is not None


def _kanit(kanal: str, komut: dict, hedef: dict | None = None) -> str:
    # Yalnız önizleme belleğinde tutulur. Yazıcı komutunun şeması değişmez.
    veriler = [kanal, komut]
    if hedef:
        veriler.extend([hedef["onceki"], hedef["sonraki"]])
    return hashlib.sha256(json.dumps(veriler, sort_keys=True).encode()).hexdigest()


def onay_al(p, komut: dict, kanit: str | None = None) -> str | None:
    """yazma.onay çağırır (yazmadan hemen önce). None dönerse `onay_birak` çağrılana dek video ayrılır."""
    engel = "Video, kanal veya paylaşım kaydı doğrulanamadı. Önizlemeyi yeniden açın."
    if not isinstance(komut, dict) or komut.get("tur") not in TURLER:
        return engel
    kimlik = komut.get("kimlik")
    if not isinstance(kimlik, str):
        return engel
    b = _bellek(p)
    with _kilit:
        try:
            isl = islemler(p, onay=True)
        except (dogrula.Hata, OSError, ValueError, TypeError, RecursionError):
            return "Yayın geçmişi okunamadı. İşlem yapılmadı."
        if kimlik in b["onaylanan"] or bekleyen_var(p, kimlik, isl):
            return BEKLEYEN
        oge, kayit, neden = _hedef_bul(p, kimlik)
        kanal = _kanal_kimligi(p)
        if (neden or not kanal or komut.get("dil") != "tr" or komut.get("ad") != "youtube"
                or komut.get("oge") != kayit["oge"] or komut.get("bicim") != kayit["bicim"]):
            return engel
        hedef = None
        if komut["tur"] == "yayin_geri_al":
            adaylar = [i for i in isl if i["id"] == komut.get("hedef")]
            if len(adaylar) != 1:
                return engel
            hedef = adaylar[0]
            if not hedef["geri_alinabilir"] or hedef["kimlik"] != kimlik or hedef["oge"] != kayit["oge"]:
                return engel
        if not kanit or kanit != _kanit(kanal, komut, hedef):
            return engel
        metin = _guncel_metin(p, oge, isl)
        alanlar = hedef["sonraki"] if hedef else komut["alanlar"]
        beklenen = pk.yt_alan_ozeti(alanlar) if hedef else komut["onceki_ozet"]
        if not alanlar.keys() <= metin.keys() or pk.yt_alan_ozeti({a: metin[a] for a in alanlar}) != beklenen:
            return engel
        b["onaylanan"].add(kimlik)
    return None


def onay_birak(p, komut: dict, sonuc: dict | None) -> None:
    kimlik = str(komut.get("kimlik") or "")
    b = _bellek(p)
    with _kilit:
        b["onaylanan"].discard(kimlik)
        if (sonuc or {}).get("durum") in ("tamam", "bekliyor"):
            b["yazilan"][kimlik] = (str(komut.get("id")), datetime.now(timezone.utc) + dogrula.KOMUT_SURESI)


def _guncel_metin(p, oge: dict, islemler_: list[dict], hesap=None) -> dict:
    """Ekranda gösterilen 'şu anki' metin. Kanal listesi günde bir ölçülür; ondan sonra panelden başarılı bir yazma
    olduysa onun yazdığı alanlar esas alınır (YouTube'da o an ne olduğunu yine iş, yazmadan önce yeniden okur)."""
    m = {"baslik": str(oge.get("baslik") or ""), "aciklama": str(oge.get("aciklama") or "")}
    if isinstance(oge.get("etiketler"), list):
        m["etiketler"] = [str(e) for e in oge["etiketler"] if isinstance(e, str)]
    liste = _zaman((_hesap(p, YT) if hesap is None else hesap).get("guncelleme"))
    for i in sorted(islemler_, key=lambda x: (pk.yayin_sirasi(x), x.get("id", ""))):
        if i["kimlik"] == oge["kimlik"] and i["durum"] == "tamam" and i["yazildi"]:
            if i["zaman"] and (not liste or i["zaman"] > liste):
                for a, v in i["sonraki"].items():
                    if a in ("baslik", "aciklama") or (a == "etiketler" and "etiketler" in m):
                        m[a] = [str(e) for e in v] if a == "etiketler" else str(v)
    return m


def etiketleri_coz(ham: str) -> list[str]:
    """Her satır bir etiket; virgül, tırnak ve # etiketin parçasıdır."""
    etiketler = {}
    for satir in str(ham or "").splitlines():
        anahtar = pk.yt_alan_kanon({"etiketler": [satir]})["etiketler"][0].casefold()
        if anahtar:
            etiketler.setdefault(anahtar, satir)
    return list(etiketler.values())


def _kanal_kimligi(p) -> str:
    return dl.yt_kanal_bagi(yazma._belge(p, MARKA), "tr")


def _kanal_ayarli(p) -> bool:
    return bool(_kanal_kimligi(p))


def _yayin_onizle(request, komut, hedef=None, hatalar=None, **alanlar):
    kanal = _kanal_kimligi(request.app.state.panel)
    if not kanal:
        hatalar = ["Önce ctrl-agame YouTube kanal kimliğini doğrulayın."]
    return yazma._onizleme_sayfasi(request, komut=komut, hatalar=hatalar,
                                    yayin_kaniti=_kanit(kanal, komut, hedef), **alanlar)


def _hedef_bul(p, kimlik: str) -> tuple[dict | None, dict | None, str]:
    """(kanal öğesi, paylaşım kaydı, düzenlenemezse neden)."""
    if not (isinstance(kimlik, str) and 0 < len(kimlik) <= 64):
        return None, None, "Video bulunamadı."
    for anahtar, neden in (("komixi_youtube", "Komixi videoları bu aşamada düzenlenemez; " + KOMIXI_NEDEN),
                           ("ctrl_agame_instagram", IG_NEDEN)):
        if any(o["kimlik"] == kimlik for o in _ogeler(p, anahtar)):
            return None, None, neden
    oge = next((o for o in _ogeler(p, YT) if o["kimlik"] == kimlik), None)
    if oge is None:
        return None, None, "Video ctrl-agame YouTube listesinde bulunamadı. Liste günde bir yenilenir."
    kayit = yt_kayit_dizini(_sozluk(yazma._belge(p, DEFTER))).get(kimlik)
    if kayit is None:
        return oge, None, PANEL_DISI
    return oge, kayit, ""


def _bulunamadi(request: Request, neden: str):
    return A.sayfa(request, "hata.html", {"baslik": "Bu video düzenlenemez", "mesaj": neden}, 404)


# ======================================================================= sayfalar
async def liste(request: Request):
    from . import tekrar
    p = request.app.state.panel
    hesap = request.query_params.get("hesap") or YT
    if hesap not in HESAPLAR:
        hesap = YT
    q = (request.query_params.get("q") or "").strip()[:100]
    try:
        sayfa_no = max(1, min(int(request.query_params.get("sayfa") or 1), 1000))
    except ValueError:
        sayfa_no = 1
    ogeler = sorted(_ogeler(p, hesap), key=lambda o: str(o.get("zaman") or ""), reverse=True)
    isl = islemler(p) if hesap == YT else []
    h = _hesap(p, hesap)
    if isl:
        gecmis = {}
        for i in isl:
            gecmis.setdefault(i["kimlik"], []).append(i)
        ogeler = [{**o, **_guncel_metin(p, o, gecmis[o["kimlik"]], h)} if o["kimlik"] in gecmis else o
                  for o in ogeler]
    adlar = {o["kimlik"]: o.get("baslik") or "" for o in ogeler}
    if q:
        ogeler = [o for o in ogeler if q.casefold() in f"{o.get('baslik') or ''} {o.get('aciklama') or ''}".casefold()]
    toplam = len(ogeler)
    ogeler = ogeler[(sayfa_no - 1) * SAYFA_BOYU: sayfa_no * SAYFA_BOYU]
    dizin = yt_kayit_dizini(_sozluk(yazma._belge(p, DEFTER))) if hesap == YT else {}
    satirlar = []
    for o in ogeler:
        son = next((i for i in isl if i["kimlik"] == o["kimlik"]), None)
        satirlar.append({"kimlik": o["kimlik"], "baslik": o.get("baslik") or "", "aciklama": o.get("aciklama") or "",
                         "zaman": _zaman(o.get("zaman")), "url": o.get("url") or "", "tur": o.get("tur") or "",
                         "gorunurluk": o.get("gorunurluk") or "", "duzenlenebilir": o["kimlik"] in dizin,
                         "son": son, "tekrar_acik": tekrar.kaynak_acik(p, hesap, o["kimlik"])})
    if isl:   # "Son düzenlemeler" satırında alan adı değil videonun adı görünsün
        isl = [{**i, "video": adlar[i["kimlik"]]} for i in isl if i["kimlik"] in adlar]
    return A.sayfa(request, "yayinda.html", {
        "dogrulanamadi": hesap.endswith("_youtube") and h.get("durum") in ("hata", "kismi"),
        "aktif": "yayinda", "hesap": hesap, "hesaplar": [(a, dl.HESAP_AD.get(a, a)) for a in HESAPLAR],
        "satirlar": satirlar, "toplam": toplam, "q": q, "sayfa_no": sayfa_no,
        "sayfa_sayisi": max(1, -(-toplam // SAYFA_BOYU)), "liste_zaman": _zaman(h.get("guncelleme")),
        "neden": {YT: PANEL_DISI, "ctrl_agame_instagram": IG_NEDEN, "komixi_youtube": KOMIXI_NEDEN}[hesap],
        "islemler": isl[:10], "kanal_ayarli": _kanal_ayarli(p), **yazma._ortak_baglam(request)})


async def duzenle(request: Request):
    p = request.app.state.panel
    kimlik = request.query_params.get("kimlik") or ""
    oge, kayit, neden = _hedef_bul(p, kimlik)
    if neden:
        return _bulunamadi(request, neden)
    isl = [i for i in islemler(p) if i["kimlik"] == kimlik]
    m = _guncel_metin(p, oge, isl)
    return A.sayfa(request, "yayinda_duzenle.html", {
        "aktif": "yayinda", "oge": oge, "kayit": kayit, "metin": m, "etiket_var": "etiketler" in m,
        "etiket_metin": "\n".join(m.get("etiketler") or []), "islemler": isl[:10],
        "bekliyor": bekleyen_var(p, kimlik, isl), "kanal_ayarli": _kanal_ayarli(p),
        "liste_zaman": _zaman(_hesap(p, YT).get("guncelleme")),
        "sinir": {"baslik": pk.YT_BASLIK_KARAKTER, "aciklama": pk.YT_ACIKLAMA_KARAKTER,
                  "aciklama_bayt": pk.YT_ACIKLAMA_BAYT, "etiket": pk.YT_ETIKET_TOPLAM},
        **yazma._ortak_baglam(request)})


def _goster(a: str, v) -> str:
    if a == "etiketler":
        return ", ".join(v) if v else "(etiket yok)"
    return v if v else "(boş)"


async def onizle(request: Request):
    form = await A.csrf_dogrula(request)
    if form is None:
        return A.ret_403(request)
    p = request.app.state.panel
    kimlik = str(form.get("kimlik") or "")
    oge, kayit, neden = _hedef_bul(p, kimlik)
    if neden:
        return _bulunamadi(request, neden)
    geri = f"/yayinda/duzenle?kimlik={kimlik}"
    isl = [i for i in islemler(p) if i["kimlik"] == kimlik]
    if bekleyen_var(p, kimlik, isl):
        return yazma._yonlendir(geri, {"mesaj": BEKLEYEN})
    simdiki = _guncel_metin(p, oge, isl)
    gelen = {"baslik": str(form.get("baslik") or ""), "aciklama": str(form.get("aciklama") or "")}
    if "etiketler" in simdiki and "etiketler" in form:
        gelen["etiketler"] = etiketleri_coz(str(form.get("etiketler") or ""))
    yeni, eski = pk.yt_alan_kanon(gelen), pk.yt_alan_kanon({a: simdiki[a] for a in gelen})
    degisen = {a: yeni[a] for a in pk.YT_DUZENLENEN_ALANLAR if a in yeni and yeni[a] != eski[a]}
    if not degisen:
        return yazma._yonlendir(geri, {"mesaj": "Metin değişmedi."})
    onceki = {a: eski[a] for a in degisen}
    satirlar = [{"ad": ALAN_AD[a], "eski": _goster(a, onceki[a]), "yeni": _goster(a, degisen[a])} for a in degisen]
    satirlar += [{"ad": "Hesap", "eski": "", "yeni": "ctrl-agame YouTube (yalnız bu video)"},
                 {"ad": "YouTube kotası", "eski": "", "yeni": KOTA},
                 {"ad": "Geri alma", "eski": "", "yeni": "İş bitince bu sayfadan tek tuşla geri al"}]
    komut = {"id": secrets.token_hex(16), "tur": "yayin_guncelle", "oge": kayit["oge"], "dil": "tr", "ad": "youtube",
             "bicim": kayit["bicim"], "kimlik": kimlik, "alanlar": degisen, "onceki_ozet": pk.yt_alan_ozeti(onceki),
             "metin_ozeti": pk.yt_alan_ozeti(degisen)}
    ad = ", ".join(ALAN_AD[a].lower() for a in degisen)
    return _yayin_onizle(
        request, baslik="YouTube videosunu güncelle",
        aciklama="Yalnız aşağıdaki alanlar değişir; videonun görünürlüğü, küçük resmi ve diğer bilgileri olduğu gibi "
                 "kalır. Güncelle'ye basınca komut sıraya girer; iş birkaç dakika içinde videoyu YouTube'dan yeniden "
                 "okur. Bu arada metin YouTube Studio'da değiştiyse hiçbir şey yazmaz ve sana söyler. Komut 6 saat "
                 "içinde işlenmezse kendiliğinden düşer.",
        satirlar=satirlar, dosya=dogrula.KOMUT, yamalar=None, komut=komut, eylem="yayin",
        ozet=f"YouTube {ad} güncelle", mesaj=f"yayın düzenle: {kimlik} ({ad})"[:200],
        geri=geri, dugme="Güncelle", hatalar=pk.yt_metin_hatalari(degisen))


async def geri_al(request: Request):
    form = await A.csrf_dogrula(request)
    if form is None:
        return A.ret_403(request)
    p = request.app.state.panel
    hedef = str(form.get("hedef") or "")
    i = next((i for i in islemler(p) if i["id"] == hedef), None) if dogrula.HEX32.match(hedef) else None
    if i is None:
        return yazma._yonlendir("/yayinda", {"mesaj": "Geri alınacak düzenleme bulunamadı; hiçbir şey yazılmadı."})
    geri = f"/yayinda/duzenle?kimlik={i['kimlik']}"
    oge, kayit, neden = _hedef_bul(p, str(i["kimlik"] or ""))
    if neden:
        return _bulunamadi(request, neden)
    if not i["geri_alinabilir"] or kayit["oge"] != i["oge"]:
        return yazma._yonlendir(geri, {"mesaj": "Bu düzenleme artık geri alınamıyor (ya bekleyen bir iş var ya da "
                                                "sonrasında başka bir değişiklik yapıldı); hiçbir şey yazılmadı."})
    satirlar = [{"ad": ALAN_AD.get(a, a), "eski": _goster(a, i["sonraki"][a]), "yeni": _goster(a, i["onceki"][a])}
                for a in pk.YT_DUZENLENEN_ALANLAR if a in i["sonraki"]]
    satirlar += [{"ad": "YouTube kotası", "eski": "", "yeni": KOTA}]
    komut = {"id": secrets.token_hex(16), "tur": "yayin_geri_al", "oge": kayit["oge"], "dil": "tr", "ad": "youtube",
             "bicim": kayit["bicim"], "kimlik": i["kimlik"], "hedef": hedef}
    return _yayin_onizle(
        request, hedef=i, baslik="Düzenlemeyi geri al",
        aciklama="Video, bu düzenlemeden önceki metnine döner. Düzenlemeden sonra metin YouTube Studio'da "
                 "değiştirildiyse iş hiçbir şey yazmaz ve sana söyler; o durumda metni elle düzeltmen gerekir.",
        satirlar=satirlar, dosya=dogrula.KOMUT, yamalar=None, komut=komut, eylem="yayin",
        ozet="YouTube düzenlemesini geri al",
        mesaj=f"yayın geri al: {i['kimlik']} ({hedef[:8]})"[:200], geri=geri, dugme="Geri al")


def rotalar(girisli):
    return [Route("/yayinda", girisli()(liste)),
            Route("/yayinda/duzenle", girisli()(duzenle)),
            Route("/yayinda/onizle", girisli()(onizle), methods=["POST"]),
            Route("/yayinda/geri-al", girisli()(geri_al), methods=["POST"])]
