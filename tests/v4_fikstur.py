"""neon-astra v4: elle kurulmuş kayıt fikstürleri (TASARIM-v4 §4.6, adım 0-1).

Buradaki özetler `tools/` altındaki hiçbir modül çağrılmadan, yalnız hashlib + json ile hesaplanır:
beklenen değerler test edilen koddan bağımsızdır ve dosya taban (base) kodunda da çalışır (oracle).
"""
from __future__ import annotations

import copy
import hashlib
import json

SIMDI = 1797768000  # sabit "şimdi" (epoch)


def kanon(o) -> bytes:
    return json.dumps(o, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")


def ozet(o) -> str:
    return hashlib.sha256(kanon(o)).hexdigest()


def h(etiket: str) -> str:
    return hashlib.sha256(etiket.encode("utf-8")).hexdigest()


D, R, P = h("v4-son-mp4"), h("v4-ham"), h("v4-vekil")
D720, D540, DK = h("v4-720"), h("v4-540"), h("v4-kapak")
KURAL4 = {"tur": "buyuk", "surum": 4}
ESIKLER = {"juri_min_puan": 4.0, "yuz_orani": 0.8, "medyan_yuz_alani": 0.01}
METIN = {"baslik": "Eray patates soyuyor | Eray", "aciklama": "Kaynak: https://kick.com/eray", "etiketler": ["#Eray", "#Kick"]}
C1 = "Arkadaşlar bugün patates soyma yarışması yapıyoruz hazır mısınız"
C2 = "Patatesi soyacağım derken bıçağı soydum resmen elimde sap kaldı"
PAKET = {"klip_baslangic_sn": 100.0, "klip_bitis_sn": 140.0,
         "dokum_cumleleri": [{"bas": 100.5, "bit": 103.5, "metin": C1}, {"bas": 120.0, "bit": 124.0, "metin": C2}]}
DOKUM_OZETI = ozet(PAKET)


def metin_ozeti(metin: dict) -> str:
    """klip_sosyal.metin_ozeti ile aynı kanon; bağımsız yazıldı."""
    k = {"baslik": metin.get("baslik", ""), "aciklama": metin.get("aciklama", ""), "etiketler": list(metin.get("etiketler") or [])}
    return hashlib.sha256(json.dumps(k, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()


def girdi(rol: str, girdi_ozetleri: list) -> dict:
    return {"rol": rol, "kural": dict(KURAL4), "istem_surumu": 1, "girdi_ozetleri": list(girdi_ozetleri),
            "metin_ozeti": DOKUM_OZETI, "esikler": dict(ESIKLER)}


def anahtar(asama: str, g: dict) -> str:
    return ozet({"asama": asama, **g})


def asama_kaydi(asama: str, medya: str, rol: str, girdi_ozetleri: list, sonuc_ozeti: str, kanit=None) -> dict:
    g = girdi(rol, girdi_ozetleri)
    return {"asama": asama, "medya_sha256": medya, "kural": dict(KURAL4), "anahtar": anahtar(asama, g), "girdi": g,
            "sonuc_ozeti": sonuc_ozeti, "kanit": kanit, "dusuk": False, "zaman": "2026-12-19T09:00:00Z"}


def imza_hesapla(asamalar: list, esikler: dict, kurallar: dict) -> str:
    kayitlar = [{"asama": a.get("asama"), "anahtar": a.get("anahtar"), "sonuc_ozeti": a.get("sonuc_ozeti"),
                 "medya_sha256": a.get("medya_sha256"), "kanit": a.get("kanit"), "dusuk": a.get("dusuk") is True}
                for a in asamalar]
    kayitlar.sort(key=lambda x: (str(x["asama"]), str(x["anahtar"])))  # sıra imzaya girmez
    return ozet({"asamalar": kayitlar, "esikler": esikler, "kurallar": kurallar})


def _tek_oylu(oge: dict) -> bool:
    astra = (((oge.get("kalite") or {}).get("juri") or {}).get("koltuklar") or {}).get("astra")
    return isinstance(astra, dict) and astra.get("bos") is True


def muhur_hesapla(oge: dict) -> str:
    onay, p = oge.get("onay") or {}, oge.get("platformlar") if isinstance(oge.get("platformlar"), dict) else {}
    return ozet({"nesil": onay.get("nesil"), "medya_sha256": onay.get("medya_sha256"),
                 "karar_imza": (oge.get("kalite") or {}).get("karar_imza"), "metin_ozeti": metin_ozeti(oge.get("metin") or {}),
                 "hesap": oge.get("hesap"), "platformlar": {k: p.get(k) is not False for k in ("instagram", "youtube")},
                 "otomatik": onay.get("otomatik") is True, "gizli": onay.get("gizli") is True,
                 "oto_son_epoch": (oge.get("buyuk") or {}).get("oto_son_epoch"), "ozet": onay.get("ozet"),
                 **({"onay_zamani": onay.get("zaman")} if _tek_oylu(oge) else {})})


def teslim(ebeveyn: str = R) -> dict:
    return {"tur": "vekil", "sha256": P, "ebeveyn_sha256": ebeveyn, "donusum": "vekil_720", "donusum_surumu": 1}


def oy(model: str, puan: float, ebeveyn: str = R) -> dict:
    return {"model": model, "tamam": True, "puan": puan, "kurulum_alintisi": C1, "kurulum_sn": 101.0,
            "alinti": C2, "espri_sn": 121.0, "teslim": teslim(ebeveyn)}


def kalite_muhurle(k: dict) -> dict:
    """asamalar/juri/gorunurluk değiştikten sonra aşama sonuç özetlerini ve karar imzasını yeniden hesaplar."""
    for a in k["asamalar"]:
        if a["asama"] == "gorunurluk":
            a["sonuc_ozeti"] = ozet(k["gorunurluk"])
        elif a["asama"].startswith("juri_"):
            a["sonuc_ozeti"] = ozet(k["juri"]["koltuklar"].get(a["asama"][5:]))
    k["karar_imza"] = imza_hesapla(k["asamalar"], k["esikler"], {"kalite": k["kural"], "juri": k["juri"]["kural"]})
    return k


def kalite4(inceleme_medya: str = R) -> dict:
    gor = {"surum": 2, "onay": True, "yuz_orani": 0.93, "medyan_yuz_alani": 0.04, "medya_sha256": D, "mp4_sha256": D}
    juri = {"kural": dict(KURAL4), "medya_sha256": D, "paket": copy.deepcopy(PAKET), "onay": True, "puan": 7.5,
            "koltuklar": {"neon": oy("gemini-4-neon", 7.0, inceleme_medya), "astra": oy("gpt-6.3-astra", 8.0, inceleme_medya)}}
    asamalar = [
        asama_kaydi("prob", D, "prob", [D], h("prob-sonuc")),
        asama_kaydi("gorunurluk", D, "gorunurluk", [D], ""),
        asama_kaydi("inceleme", inceleme_medya, "inceleme", [inceleme_medya, P], h("inceleme-sonuc"), teslim(inceleme_medya)),
        asama_kaydi("juri_neon", D, "juri_neon", [inceleme_medya, P], "", teslim(inceleme_medya)),
        asama_kaydi("juri_astra", D, "juri_astra", [inceleme_medya, P], "", teslim(inceleme_medya)),
    ]
    return kalite_muhurle({"medya_sha256": D, "kural": dict(KURAL4), "asamalar": asamalar, "esikler": dict(ESIKLER),
                           "karar_imza": "", "zaman": "2026-12-19T09:00:00Z", "gorunurluk": gor, "juri": juri,
                           "onay": True, "onay_ozeti": "ozet1", "puan": 7.5})


def adlar4() -> dict:
    return {"mp4_1080": f"klip-k4-{D[:32]}-1080.mp4", "mp4_720": f"klip-k4-{D720[:32]}-720.mp4",
            "mp4_540": f"klip-k4-{D540[:32]}-540.mp4", "kapak": f"klip-k4-{DK[:32]}-kapak.jpg"}


def onay_muhurle(o: dict) -> dict:
    """Yeniden onay: onaylanan metnin özeti ve mühür birlikte yenilenir."""
    o["onay"]["metin_ozeti"] = metin_ozeti(o["metin"])
    o["onay"]["muhur"] = muhur_hesapla(o)
    return o


def oge4(otomatik: bool = False, inceleme_medya: str = R) -> dict:
    """Büyük modda yayınlanabilir, kural-4 kanıtlı tam klip kaydı."""
    a = adlar4()
    o = {"tur": "klip", "hesap": "klip", "paket": "cikti/x/klip-04.json", "yayinci": "Eraycan", "oyun": "Potato Please",
         "kanal_url": "https://kick.com/eray", "sure": 40.0, "yayin_tarihi": "2026-12-18", "metin": copy.deepcopy(METIN),
         "platformlar": {"instagram": False, "youtube": True},
         "kalite": kalite4(inceleme_medya),
         "baglanti": {"ham_sha256": R, "mp4_sha256": D, "kanitli": True},
         "buyuk": {"oto_son_epoch": SIMDI + 3600, "sahipsiz_video": []},
         "onay": {"zaman": "2026-12-19T10:00:00Z", "ozet": "ozet1", "metin_ozeti": metin_ozeti(METIN), "video_sha256": D,
                  "medya_sha256": D, "nesil": 1, "muhur": "", "otomatik": otomatik, "gizli": True},
         "yayinda": {"zaman": "2026-12-19T11:00:00Z", "yuklenen_ozet": "ozet1", "sure": 40.0, "video_sha256": D, **a,
                     "medya_sha256": D, "onay_nesil": 1, "hesap": "klip", "boyut": 1000,
                     "dosyalar": {a["mp4_1080"]: D, a["mp4_720"]: D720, a["mp4_540"]: D540, a["kapak"]: DK}}}
    return onay_muhurle(o)


# ---------------------------------------------------------------- küçük mod (bugünkü kural) kayıtları
def kucuk_oy(model: str, puan: float) -> dict:
    return {"model": model, "puan": puan, "kurulum_alintisi": C1, "kurulum_sn": 101.0, "alinti": C2, "espri_sn": 121.0}


def kucuk_paket() -> dict:
    return {**copy.deepcopy(PAKET), "dokum_metni": C1 + " " + C2}


def kucuk_imza(paket: dict, surum: int = 2) -> str:
    """klip_juri.imza ile aynı kanon; bağımsız yazıldı."""
    veri = [surum, paket.get("dokum_cumleleri"), paket.get("dokum_metni"), paket.get("klip_baslangic_sn"), paket.get("klip_bitis_sn")]
    return hashlib.sha256(json.dumps(veri, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def kucuk_oge(tur: str = "klip", kimlik: str = "k2", **ek) -> dict:
    """Bugünkü (anahtar kapalı) kuralla yayınlanabilir kayıt: iki ayrı aileden kanıtlı jüri oyu, sürüm 2."""
    adlar = ({"mp4_1080": f"{kimlik}.mp4", "kapak": f"{kimlik}-kapak.jpg"} if tur == "derleme" else
             {"mp4_1080": f"klip-{kimlik}-1080.mp4", "mp4_720": f"klip-{kimlik}-720.mp4",
              "mp4_540": f"klip-{kimlik}-540.mp4", "kapak": f"klip-{kimlik}-kapak.jpg"})
    o = {"tur": tur, "paket": f"cikti/x/{kimlik}.json", "yayinci": "Eraycan", "oyun": "Potato Please",
         "kanal_url": "https://kick.com/eray", "sure": 40.0, "yayin_tarihi": "2026-11-12", "metin": copy.deepcopy(METIN),
         "onay": {"zaman": "2026-11-18T10:00:00Z", "ozet": "ozet1", "metin_ozeti": metin_ozeti(METIN)},
         "yayinda": {"zaman": "2026-11-18T11:00:00Z", "yuklenen_ozet": "ozet1", "sure": 40.0, **adlar}}
    if tur == "klip":
        paket = kucuk_paket()
        oylar = [kucuk_oy("nvidia/nemotron-ultra", 7.0), kucuk_oy("deepseek-ai/deepseek-v4", 6.0)]
        o["kalite"] = {"onay": True, "onay_ozeti": "ozet1", "puan": 6.5, "kanit": paket,
                       "gorunurluk": {"surum": 2, "onay": True, "yuz_orani": 0.93, "medyan_yuz_alani": 0.04, "mp4_sha256": D},
                       "juri": {"surum": 2, "esik": 4.0, "onay": True, "imza": kucuk_imza(paket), "oylar": oylar}}
    o.update(ek)
    return o


def kurtarma_oge(kural4: bool = False) -> dict:
    """Eski elle kurtarma kaydı (jüri kanıtı yok). kural4=True: üstüne kural-4 alanları eklenmiş hali (P3)."""
    o = oge4() if kural4 else kucuk_oge(kimlik="k-kurtarma")
    k = o["kalite"]
    if not kural4:
        k["juri"] = {}
        k["onay"] = False
    else:
        k["juri"]["koltuklar"].pop("astra")
        kalite_muhurle(k)
        onay_muhurle(o)
    k["elle_kurtarma"] = {"zaman": "2026-12-01T10:00:00Z", "neden": "sahip kurtardi"}
    return o


def manifest(ogeler: dict) -> dict:
    return {"surum": 1, "taban": "https://medya.test/v/", "ogeler": ogeler}


def temel_ogeler() -> dict:
    """Oracle ve T-Y2/T-Y5 için: her sınıftan bir kayıt."""
    bozuk_juri = kucuk_oge(kimlik="k-tekoy")
    bozuk_juri["kalite"]["juri"]["oylar"].pop()
    yuzsuz = kucuk_oge(kimlik="k-yuzsuz")
    yuzsuz["kalite"]["gorunurluk"]["yuz_orani"] = 0.5
    onaysiz = kucuk_oge(kimlik="k-onaysiz")
    onaysiz.pop("onay")
    yuklenmemis = kucuk_oge(kimlik="k-yuklenmemis")
    yuklenmemis.pop("yayinda")
    eski_imza = kucuk_oge(kimlik="k-eski-imza")       # A13: kapalı modda dolu ama pakete uymayan (eski) jüri imzası
    eski_imza["kalite"]["juri"]["imza"] = h("eski paketin imzasi")
    return {"k2": kucuk_oge(), "d1": kucuk_oge("derleme", "d1"), "k-kurtarma": kurtarma_oge(),
            "k4": oge4(), "k4-oto": oge4(otomatik=True), "k-kurtarma4": kurtarma_oge(kural4=True),
            "k-tekoy": bozuk_juri, "k-yuzsuz": yuzsuz, "k-onaysiz": onaysiz, "k-yuklenmemis": yuklenmemis,
            "k-eski-imza": eski_imza}
