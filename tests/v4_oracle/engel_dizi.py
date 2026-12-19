"""neon-astra v4 T-S4b: bir araç ağacına (taban arşivi ya da aday) aynı engel işlem dizisini TEMİZ süreçte koşturur.

Kullanım: py engel_dizi.py <tools dizini> <veri dizini> <görev.json>   -> stdout'a JSON liste
Adımlar: ["kur", t] · ["kaydet", hat, neden, en_erken|null, butce_siniri, t, oncelik] · ["ozet", t]
Saat her adımda sabitlenir (`time.time` / `time.time_ns`); özet tamamen verilen boş sözlüklerle hesaplanır.
"""
import datetime
import inspect
import json
import os
import pathlib
import sys
import time

for ad in [a for a in os.environ if a.startswith("BUYUK_MODEL_")]:
    del os.environ[ad]
sys.path.insert(0, sys.argv[1])
import buyuk_model as bm  # noqa: E402
import gunluk_ozet as go  # noqa: E402

vd = pathlib.Path(sys.argv[2])
gorev = json.loads(pathlib.Path(sys.argv[3]).read_text(encoding="utf-8"))
IST = datetime.timezone(datetime.timedelta(hours=3))
sira = [0]


def saat_kur(t):
    sira[0] += 1
    time.time = lambda: t
    time.time_ns = lambda n=int(t * 1e9) + sira[0]: n


cikti = []
for adim in gorev["adimlar"]:
    tur = adim[0]
    if tur == "kur":
        import bm_goc

        bm_goc.kur(vd, simdi=adim[1], denetim=False)
        cikti.append([tur])
    elif tur == "kaydet":
        _, hat, neden, en_erken, butce, t, oncelik = adim
        saat_kur(t)
        ek = {"oncelik": oncelik} if "oncelik" in inspect.signature(bm.engelli_kaydet).parameters else {}
        bm.engelli_kaydet(hat, neden, en_erken_sifirlama=en_erken, saglayicilar={"x": {"durum": "kota"}},
                          butce_siniri=butce, veri_dizin=vd, simdi=t, **ek)
        cikti.append([tur])
    elif tur == "ozet":
        saat_kur(adim[1])
        o = go.ozet_hesapla(simdi=datetime.datetime.fromtimestamp(adim[1], IST), veri_dizin=vd, gonderilenler={},
                            klipler={}, videolar={}, icerik={}, ayarlar=gorev.get("ayar") or {}, yayin_durum={})
        cikti.append([tur, {"anahtarlar": sorted(o), "engelli": o["engelli"],
                            "nedenler": {k["ad"]: k["neden"] for k in o["kanallar"]}}])
print(json.dumps(cikti))
