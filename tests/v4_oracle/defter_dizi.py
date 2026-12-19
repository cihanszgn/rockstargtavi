"""neon-astra v4: bir `buyuk_model.py` sürümüne (arşiv ya da aday) aynı defter işlem dizisini TEMİZ süreçte koşturur.

Kullanım: py defter_dizi.py <buyuk_model.py dizini> <veri dizini> <görev.json>   -> stdout'a JSON liste
Görev: {"ayar": {...}, "adimlar": [["ayir", model, katman, simdi], ["bak", ...], ["iade", model, katman, simdi],
        ["ozet", simdi], ["kur", simdi]]}
"""
import json
import os
import pathlib
import sys

for ad in [a for a in os.environ if a.startswith("BUYUK_MODEL_")]:
    del os.environ[ad]
sys.path.insert(0, sys.argv[1])
import buyuk_model as bm  # noqa: E402

vd = pathlib.Path(sys.argv[2])
gorev = json.loads(pathlib.Path(sys.argv[3]).read_text(encoding="utf-8"))
ayar = gorev["ayar"]
OZET_ALANLARI = ("tarih", "tavan", "toplam", "oncelikler", "oncelik_kalan", "bozuk", "oncelik_tavanlari")
cikti = []
for adim in gorev["adimlar"]:
    tur = adim[0]
    try:
        if tur in ("ayir", "bak"):
            ok, neden = bm._butce_kontrol_ve_ayir(
                adim[1], adim[2], veri_dizin=vd, ayar=ayar, simdi=adim[3], tuket=(tur == "ayir"))
            cikti.append([tur, bool(ok), neden])
        elif tur == "iade":
            bm._butce_iade_et(adim[1], adim[2], veri_dizin=vd, ayar=ayar, simdi=adim[3])
            cikti.append([tur])
        elif tur == "ozet":
            o = bm.butce_ozeti(veri_dizin=vd, ayar=ayar, simdi=adim[1])
            cikti.append([tur, {k: o.get(k) for k in OZET_ALANLARI}])
        elif tur == "kur":
            import bm_goc

            bm_goc.kur(vd, simdi=adim[1], denetim=False)
            cikti.append([tur])
        else:
            cikti.append([tur, "bilinmeyen"])
    except Exception as e:  # noqa: BLE001
        cikti.append([tur, "hata", type(e).__name__])
print(json.dumps(cikti))   # ASCII: konsol kod sayfasından bağımsız
