"""neon-astra v4 §6 defter satırları: arşivlenmiş bir `buyuk_model.py` kopyasını TEMİZ süreçte dener.

Kullanım: py defter_sonda.py <buyuk_model.py içeren dizin>   -> stdout'a JSON
Her satır: dolu (komixi neon 6/6) defter bir biçimde bozulur, ardından aynı katmandan yeni hak istenir.
"izin": True  = kapasite geri açıldı (bulgu yeniden üretildi, RED);  False/hata = kapalı kaldı (GREEN).
"""
import datetime
import json
import os
import pathlib
import sys
import tempfile

for ad in [a for a in os.environ if a.startswith("BUYUK_MODEL_")]:
    del os.environ[ad]
sys.path.insert(0, sys.argv[1])
import buyuk_model as bm  # noqa: E402

IST = datetime.timezone(datetime.timedelta(hours=3))
T0 = datetime.datetime(2026, 12, 19, 12, 0, tzinfo=IST).timestamp()
AYAR = {"neon_gunluk_tavan": 10, "astra_gunluk_tavan": 6}
MARKER = {"surum": "tasindi", "tarih": None, "toplam": None, "makine": "m", "depo_kimlik": "0" * 32,
          "tasindi_epoch": int(T0), "aktarim": "kapali", "aktarilan": None}


def iste(vd, t=T0):
    try:
        ok, neden = bm._butce_kontrol_ve_ayir("neon", "komixi", veri_dizin=vd, ayar=AYAR, simdi=t, tuket=True)
        return {"izin": bool(ok), "neden": neden[:60]}
    except Exception as e:  # noqa: BLE001
        return {"izin": False, "hata": type(e).__name__}


def dolu(vd):
    for _ in range(6):
        bm._butce_kontrol_ve_ayir("neon", "komixi", veri_dizin=vd, ayar=AYAR, simdi=T0, tuket=True)
    return json.loads((vd / "butce.json").read_text(encoding="utf-8"))


def d_sil_katman(v):
    v["oncelikler"]["komixi"].pop("neon")


def d_makine(v):
    for m in v.get("makineler", {}).values():
        m["neon"] = 0


BOZMALAR = {
    "kontrol_dokunulmamis": lambda v: None,
    "R4_tarih_gecersiz": lambda v: v.__setitem__("tarih", "abc"),
    "R4_tarih_bos": lambda v: v.__setitem__("tarih", ""),
    "R4_tarih_gelecek": lambda v: v.__setitem__("tarih", "2027-01-05"),
    "R4_toplam_yok": lambda v: v.pop("toplam"),
    "R4_makine_uyusmaz": d_makine,
    "R4_eksi_sayac": lambda v: v["toplam"].__setitem__("neon", -3),
    "R4_kesirli_sayac": lambda v: v["oncelikler"]["komixi"].__setitem__("neon", 0.5),
    "A6_katman_sayaci_eksik": d_sil_katman,
    "DA7_tarih_dun": lambda v: v.__setitem__("tarih", "2026-12-18"),
}

sonuc = {}
for ad, boz in BOZMALAR.items():
    with tempfile.TemporaryDirectory() as g:
        vd = pathlib.Path(g)
        v = dolu(vd)
        boz(v)
        (vd / "butce.json").write_text(json.dumps(v), encoding="utf-8")
        sonuc[ad] = iste(vd)
with tempfile.TemporaryDirectory() as g:  # A7: ham JSON'a ikinci, daha eski `tarih` anahtarı eklenir
    vd = pathlib.Path(g)
    dolu(vd)
    ham = (vd / "butce.json").read_text(encoding="utf-8").rstrip()
    (vd / "butce.json").write_text(ham[:-1] + ', "tarih": "2026-12-18"}', encoding="utf-8")
    sonuc["A7_cift_tarih_anahtari"] = iste(vd)
for ad, t in (("DA10_isaret_bugun", T0), ("DA10_isaret_gec_isci_dun", T0 - 86400)):
    with tempfile.TemporaryDirectory() as g:  # eski yazıcı, geçiş işaretine karşı: hak vermemeli, işaret değişmemeli
        vd = pathlib.Path(g)
        ham = json.dumps(MARKER)
        (vd / "butce.json").write_text(ham, encoding="utf-8")
        s = iste(vd, t)
        s["isaret_degismedi"] = (vd / "butce.json").read_text(encoding="utf-8") == ham
        try:
            bm._butce_iade_et("neon", "komixi", veri_dizin=vd, ayar=AYAR, simdi=t)
            s["iade"] = "sessiz"
        except Exception as e:  # noqa: BLE001
            s["iade"] = type(e).__name__
        s["iade_sonrasi_isaret_degismedi"] = (vd / "butce.json").read_text(encoding="utf-8") == ham
        try:
            s["ozet_bozuk"] = bm.butce_ozeti(veri_dizin=vd, ayar=AYAR, simdi=t).get("bozuk")
        except Exception as e:  # noqa: BLE001
            s["ozet_bozuk"] = type(e).__name__
        sonuc[ad] = s
print(json.dumps(sonuc, ensure_ascii=False, indent=1))
