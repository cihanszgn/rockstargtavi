"""neon-astra v4 §3.2: büyük mod kanıt okuyucusu (saf; dosya açmaz, saat okumaz, ortam değişkenine bakmaz).

Yayın kararı yalnız manifest kaydının O ANKİ alanlarından ve çağıranın verdiği `ayar` + `simdi` değerlerinden
çıkar. Üretici modüller (buyuk_model, klip_yayin, bm_*) burada içe aktarılmaz.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
import statistics
from collections import namedtuple

Karar = namedtuple("Karar", "gecerli neden")
Eylem = namedtuple("Eylem", "tur neden url niyet")

KURAL_SURUM = 4
HESAP = "klip"
ASAMALAR = ("prob", "gorunurluk", "inceleme", "juri_neon", "juri_astra")
KOLTUKLAR = {"neon": "gemini", "astra": "gpt"}
GIRDI_ALANLARI = frozenset(("rol", "kural", "istem_surumu", "girdi_ozetleri", "metin_ozeti", "esikler"))
YAYINDA_TABAN = ("zaman", "yuklenen_ozet", "sure", "mp4_1080", "mp4_720", "mp4_540", "kapak")
DOSYA_ROLLERI = ("mp4_1080", "mp4_720", "mp4_540", "kapak")
MIN_YUZ_ORANI, MIN_YUZ_ALANI = 0.8, 0.01
ZINCIR_SINIRI = 8
_HEX64 = re.compile(r"[0-9a-f]{64}")


def _kanon(o) -> bytes:
    return json.dumps(o, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")


def _ozet(o) -> str:
    return hashlib.sha256(_kanon(o)).hexdigest()


def _hex(v) -> bool:
    return isinstance(v, str) and _HEX64.fullmatch(v) is not None


def _sayi(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def _s(v) -> dict:
    return v if isinstance(v, dict) else {}


def buyuk_mod(ayar) -> bool:
    """Yalnız verilen (commit'li) ayar sözlüğü; ortam değişkeni okuyucuyu etkilemez."""
    return _s(_s(ayar).get("buyuk_model")).get("komixi_etkin") is True


def asama_anahtari(asama, girdi) -> str:
    return _ozet({"asama": asama, **_s(girdi)})


def karar_imza(asamalar, esikler, kurallar) -> str:
    kayitlar = [{"asama": a.get("asama"), "anahtar": a.get("anahtar"), "sonuc_ozeti": a.get("sonuc_ozeti"),
                 "medya_sha256": a.get("medya_sha256"), "kanit": a.get("kanit"), "dusuk": a.get("dusuk") is True}
                for a in (asamalar or []) if isinstance(a, dict)]
    kayitlar.sort(key=lambda x: (str(x["asama"]), str(x["anahtar"])))
    return _ozet({"asamalar": kayitlar, "esikler": esikler, "kurallar": kurallar})


def _metin_ozeti(metin) -> str:
    m = _s(metin)
    k = {"baslik": m.get("baslik", ""), "aciklama": m.get("aciklama", ""), "etiketler": list(m.get("etiketler") or [])}
    return hashlib.sha256(json.dumps(k, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()


def onay_muhru(oge) -> str:
    """Kaydın O ANKİ alanlarından mühür: onaydan sonra değişen her mühürlü alan mührü bozar."""
    oge = _s(oge)
    onay, p = _s(oge.get("onay")), _s(oge.get("platformlar"))
    return _ozet({"nesil": onay.get("nesil"), "medya_sha256": onay.get("medya_sha256"),
                  "karar_imza": _s(oge.get("kalite")).get("karar_imza"), "metin_ozeti": _metin_ozeti(oge.get("metin")),
                  "hesap": oge.get("hesap"), "platformlar": {k: p.get(k) is not False for k in ("instagram", "youtube")},
                  "otomatik": onay.get("otomatik") is True, "gizli": onay.get("gizli") is True})


def _nesil(v) -> bool:
    return isinstance(v, int) and not isinstance(v, bool) and v >= 1


def _juri_esigi(esikler: dict, ayar) -> float:
    import klip_juri as kj  # yalnız stdlib; üretici değil

    ayar_esik = kj.esik_oku(_s(_s(ayar).get("klip")))
    kayit_esik = esikler.get("juri_min_puan")
    return max(ayar_esik, float(kayit_esik)) if _sayi(kayit_esik) else ayar_esik


def _zincir_ulasir(bas: str, ebeveynler: dict, hedefler: set) -> bool:
    gorulen, su = set(), bas
    for _ in range(ZINCIR_SINIRI):
        if su in hedefler:
            return True
        if su in gorulen or su not in ebeveynler:
            return False
        gorulen.add(su)
        su = ebeveynler[su]
    return su in hedefler


def _degerlendir(oge, ayar, simdi) -> str:
    """İlk tutmayan koşulun adı; hepsi tutuyorsa ''."""
    import klip_juri as kj

    # 1 — klip, klip hesabı, onay var, sahibi geri çekmemiş, düşürülmemiş
    if not isinstance(oge, dict) or oge.get("tur") != "klip":
        return "klip_degil"
    y, onay, k = _s(oge.get("yayinda")), oge.get("onay"), _s(oge.get("kalite"))
    if oge.get("hesap") != HESAP or (y.get("hesap") or HESAP) != HESAP:
        return "hesap"
    if oge.get("otomatik_red"):
        return "geri_cekildi"
    if not isinstance(onay, dict) or not onay.get("zaman"):
        return "onay_yok"
    asamalar = k.get("asamalar") if isinstance(k.get("asamalar"), list) else []
    if k.get("dusuk") or oge.get("dusuk") or any(not isinstance(a, dict) or a.get("dusuk") is not False for a in asamalar):
        return "dusuk"
    # 2 — kural 4 (elle_kurtarma hiç okunmaz)
    juri = _s(k.get("juri"))
    for kural in (k.get("kural"), juri.get("kural")):
        if not (isinstance(kural, dict) and kural.get("tur") == "buyuk" and kural.get("surum") == KURAL_SURUM
                and not isinstance(kural.get("surum"), bool)):
            return "eski_kural"
    # 3 — tek medya özeti
    gor = _s(k.get("gorunurluk"))
    ozetler = [onay.get("medya_sha256"), onay.get("video_sha256"), k.get("medya_sha256"), gor.get("medya_sha256"),
               juri.get("medya_sha256"), y.get("medya_sha256"), y.get("video_sha256")]
    d = ozetler[0]
    if not _hex(d) or any(x != d for x in ozetler):
        return "medya_ozeti"
    # 4 — inceleme aşamasının tutamacı: ya D ya da kanıtlı R (R→F ve R→P kenarlarıyla)
    adlar = [a.get("asama") for a in asamalar]
    if sorted(map(str, adlar)) != sorted(ASAMALAR):
        return "inceleme_bagi"
    asama = {a["asama"]: a for a in asamalar}
    tutamac = asama["inceleme"].get("medya_sha256")
    koltuklar = _s(juri.get("koltuklar"))
    teslimler = {ad: _s(_s(koltuklar.get(ad)).get("teslim")) for ad in KOLTUKLAR}
    if tutamac != d:
        b = _s(oge.get("baglanti"))
        if not (_hex(tutamac) and b.get("ham_sha256") == tutamac and b.get("mp4_sha256") == d and b.get("kanitli") is True
                and all(t.get("ebeveyn_sha256") == tutamac for t in teslimler.values())):
            return "inceleme_bagi"
    kokler = {d, tutamac}
    # 5 — her aşama anahtarı kayıtlı girdilerinden yeniden hesaplanır; karar imzası tutar
    esikler = k.get("esikler")
    if not isinstance(esikler, dict):
        return "asama_anahtari"
    for a in asamalar:
        g = a.get("girdi")
        if not (isinstance(g, dict) and set(g) == GIRDI_ALANLARI and g.get("rol") == a["asama"]
                and a.get("kural") == k.get("kural") and g.get("kural") == k.get("kural") and g.get("esikler") == esikler
                and a.get("medya_sha256") in kokler and _hex(a.get("sonuc_ozeti"))
                and a.get("anahtar") == asama_anahtari(a["asama"], g)):
            return "asama_anahtari"
    if asama["gorunurluk"]["sonuc_ozeti"] != _ozet(gor):
        return "asama_anahtari"
    for ad in KOLTUKLAR:
        if asama["juri_" + ad]["sonuc_ozeti"] != _ozet(koltuklar.get(ad)) or asama["juri_" + ad].get("kanit") != teslimler[ad]:
            return "asama_anahtari"
    if not _hex(k.get("karar_imza")) or k["karar_imza"] != karar_imza(asamalar, esikler, {"kalite": k.get("kural"), "juri": juri.get("kural")}):
        return "karar_imza"
    # 6 — iki koltuk da tamamlanmış, kanıtlı, teslim kanıtı D ya da R'ye bağlı; yeniden hesaplanan sonuç onay
    if set(koltuklar) != set(KOLTUKLAR):
        return "juri"
    esik = _juri_esigi(esikler, ayar)
    paket = _s(juri.get("paket"))
    ebeveynler = {}
    for kanit in [a.get("kanit") for a in asamalar] + list(teslimler.values()):
        if isinstance(kanit, dict) and _hex(kanit.get("sha256")) and _hex(kanit.get("ebeveyn_sha256")):
            if ebeveynler.setdefault(kanit["sha256"], kanit["ebeveyn_sha256"]) != kanit["ebeveyn_sha256"]:
                return "juri"  # aynı vekil için iki ayrı ebeveyn: karışık kanıt
    puanlar = []
    for ad, aile in KOLTUKLAR.items():
        oy, t = koltuklar[ad], teslimler[ad]
        if not isinstance(oy, dict) or oy.get("tamam") is not True:
            return "juri"
        model_ailesi = kj.buyuk_aile(oy.get("model"))
        if model_ailesi != aile and not (ad == "astra" and model_ailesi == "gemini" and oy.get("kopru") is True):
            return "juri"
        if not (_hex(t.get("sha256")) and t.get("tur") and t.get("donusum") and _zincir_ulasir(t["sha256"], ebeveynler, kokler)):
            return "juri"
        try:
            sonuc = kj._neon_oy_dogrula(oy, paket, esik)
        except (TypeError, ValueError):
            return "juri"
        if sonuc.get("kanitli") is not True or sonuc.get("onay") is not True:
            return "juri"
        puanlar.append(float(oy["puan"]))
    if statistics.median(puanlar) < esik:
        return "juri"
    # 7 — görünürlük
    if not (_sayi(gor.get("yuz_orani")) and gor["yuz_orani"] >= MIN_YUZ_ORANI
            and _sayi(gor.get("medyan_yuz_alani")) and gor["medyan_yuz_alani"] >= MIN_YUZ_ALANI and gor.get("onay") is True):
        return "gorunurluk"
    # 8 — onay nesli, mühür, eski onay özeti bağı
    if not (_nesil(onay.get("nesil")) and _hex(onay.get("muhur")) and onay["muhur"] == onay_muhru(oge)
            and k.get("onay_ozeti") and k.get("onay_ozeti") == onay.get("ozet")):
        return "muhur"
    # 9 — yayındaki dosyalar bu onay nesline ve bu özetlere ait
    if y.get("onay_nesil") != onay["nesil"] or isinstance(y.get("onay_nesil"), bool) or any(a not in y for a in YAYINDA_TABAN):
        return "yayinda"
    dosyalar, adlar4 = y.get("dosyalar"), [y.get(r) for r in DOSYA_ROLLERI]
    if not (isinstance(dosyalar, dict) and all(isinstance(a, str) and a for a in adlar4) and len(set(adlar4)) == 4
            and set(dosyalar) == set(adlar4)):
        return "yayinda"
    if any(not _hex(dosyalar[a]) or dosyalar[a][:32] not in a for a in adlar4) or dosyalar[y["mp4_1080"]] != d:
        return "yayinda"
    # 10 — otomatik onayın son günü
    if onay.get("otomatik") is True:
        son = _s(oge.get("buyuk")).get("oto_son_epoch")
        if not (_sayi(son) and _sayi(simdi) and simdi <= son):
            return "oto_suresi"
    return ""


def yayin_gecerli(oge, ayar, simdi) -> Karar:
    try:
        neden = _degerlendir(oge, ayar, simdi)
    except (TypeError, ValueError, KeyError, AttributeError, RecursionError):
        neden = "bozuk_kayit"  # okunamayan kayıt yayınlanamaz (kapalı tarafa düşer)
    return Karar(not neden, neden)


def gonderim_karari(oge, rec, oturum_durumu, ayar, simdi) -> Eylem:
    """YouTube Shorts gizli gönderim kararı (§3.2 tablosu). Girdileri değiştirmez.

    `oturum_durumu`: 'bilinmiyor' | 'eksik' | 'yok' | {'durum': 'tamam', 'url': ...} (ya da aynı adların sözlük hali).
    """
    if buyuk_mod(ayar):
        karar = yayin_gecerli(oge, ayar, simdi)
    else:
        karar = Karar(False, "anahtar_kapali")
    oge = _s(oge)
    onay = _s(oge.get("onay"))
    durum = oturum_durumu.get("durum") if isinstance(oturum_durumu, dict) else oturum_durumu
    url = oturum_durumu.get("url") if isinstance(oturum_durumu, dict) else None
    acik_niyet = isinstance(rec, dict) and rec.get("durum") == "niyet"
    if isinstance(rec, dict):
        if rec.get("platform") != "youtube" or rec.get("bicim") != "short":
            return Eylem("DUR", "platform", None, None)
        if rec.get("gizli") is not True:
            return Eylem("DUR", "gizli_degil", None, None)
    if acik_niyet:
        if durum == "bilinmiyor":
            return Eylem("BEKLE", "oturum_bilinmiyor", None, None)
        if durum == "tamam" and rec.get("oturum"):
            ayni = (karar.gecerli and _nesil(rec.get("onay_nesil")) and rec.get("onay_nesil") == onay.get("nesil")
                    and rec.get("medya_sha256") == onay.get("medya_sha256")
                    and rec.get("metin_ozeti") == _metin_ozeti(oge.get("metin")))
            return Eylem("BAGLA", "", url, None) if ayni else Eylem("SAHIPSIZ", karar.neden or "nesil_uyusmuyor", url, None)
        return Eylem("BIRAK", "oturum_" + str(durum), None, None)  # yarım oturum hiç sürdürülmez
    if not karar.gecerli:
        return Eylem("DUR", karar.neden, None, None)
    if isinstance(rec, dict) and rec.get("durum") == "tamam" and rec.get("onay_nesil") == onay.get("nesil"):
        return Eylem("DUR", "tamamlandi", None, None)
    if onay.get("gizli") is not True:
        return Eylem("DUR", "gizli_degil", None, None)
    if _s(oge.get("platformlar")).get("youtube") is False:
        return Eylem("DUR", "platform", None, None)
    niyet = {"onay_nesil": onay["nesil"], "medya_sha256": onay["medya_sha256"], "metin_ozeti": _metin_ozeti(oge.get("metin")),
             "hesap": oge.get("hesap"), "gizli": True, "boyut": _s(oge.get("yayinda")).get("boyut")}
    return Eylem("YENI_NIYET", "", None, niyet)
