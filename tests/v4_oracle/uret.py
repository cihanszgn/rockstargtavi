"""neon-astra v4 oracle üreticisi (TASARIM-v4 §8.0): TEMİZ süreçte, anahtar kapalı davranışı sabitler.

Kullanım: py tests/v4_oracle/uret.py <depo kökü> <çıktı.json>
Ağ, model, ssh yok. Yalnız geçici dizine yazar. Çıktı belirlenimlidir (sabit saat, geçici yol maskelenir).
"""
import datetime
import hashlib
import json
import os
import pathlib
import sys
import tempfile

KOK = pathlib.Path(sys.argv[1]).resolve()
CIKTI = pathlib.Path(sys.argv[2])
for ad in [a for a in os.environ if a.startswith("BUYUK_MODEL_")]:
    del os.environ[ad]
if os.environ.get("V4_ORACLE_KOMIXI_ACIK") == "1":  # okuyucu saflığı (Y3): okuyucu bu değişkene bakmamalı
    os.environ["BUYUK_MODEL_KOMIXI"] = "1"
sys.path.insert(0, str(KOK / "tools"))
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import v4_fikstur as f  # noqa: E402

import socket  # noqa: E402
MAKINE = socket.gethostname() or "bilinmeyen"
IST = datetime.timezone(datetime.timedelta(hours=3))
T0 = datetime.datetime(2026, 12, 19, 12, 0, tzinfo=IST).timestamp()


def okuyucu() -> dict:
    import klip_sosyal as ks
    m = f.manifest(f.temel_ogeler())
    once = json.dumps(m, sort_keys=True, ensure_ascii=False)
    satir = {}
    for kimlik, oge in sorted(m["ogeler"].items()):
        satir[kimlik] = {"onay_gecerli": ks.onay_gecerli(oge), "yayinda_gecerli": ks.yayinda_gecerli(oge),
                         "kalite_gecerli": ks.kalite_gecerli(oge), "bul": ks.bul(m, kimlik)}
    cevap = {"ogeler": satir,
             "adaylar": ks.adaylar(m, None),
             "adaylar_klip_kapali": [a["id"] for a in ks.adaylar(m, {"turler": {"klip": False}})],
             "adaylar_derleme_kapali": [a["id"] for a in ks.adaylar(m, {"turler": {"derleme": False}})]}
    sonra = json.dumps(m, sort_keys=True, ensure_ascii=False)  # okuyucu girdisine dokunmaz: bayt bayt aynı kalmalı
    return {**cevap, "girdi_degismedi": sonra == once, "girdi_ozeti": hashlib.sha256(sonra.encode("utf-8")).hexdigest()}


def defter() -> dict:
    import buyuk_model as bm
    ayar = {"neon_gunluk_tavan": 10, "astra_gunluk_tavan": 6}
    adimlar = []
    with tempfile.TemporaryDirectory() as g:
        vd = pathlib.Path(g)

        def kos(ad, fn):
            try:
                s = fn()
                s = list(s) if isinstance(s, tuple) else s
            except Exception as e:  # noqa: BLE001 - istisna türü oracle'ın parçası
                s = {"hata": type(e).__name__, "mesaj": str(e)}
            adimlar.append([ad, json.loads(json.dumps(s, default=str).replace(json.dumps(str(vd))[1:-1], "<VD>"))])

        def ayir(m, o, t=T0, **k):
            kos(f"ayir {m} {o}", lambda: bm._butce_kontrol_ve_ayir(m, o, veri_dizin=vd, ayar=ayar, simdi=t, **k))

        def iade(m, o, t=T0):
            kos(f"iade {m} {o}", lambda: bm._butce_iade_et(m, o, veri_dizin=vd, ayar=ayar, simdi=t))

        def ozet(t=T0):
            kos("ozet", lambda: bm.butce_ozeti(veri_dizin=vd, ayar=ayar, simdi=t))

        def dosya():
            y = vd / "butce.json"
            kos("dosya", lambda: json.loads(y.read_text(encoding="utf-8")) if y.exists() else None)
            kos("ham", lambda: y.read_bytes().decode("utf-8").replace(MAKINE, "<MAKINE>") if y.exists() else None)  # disk baytları

        ozet()
        ayir("neon", "komixi", tuket=False)
        for _ in range(8):
            ayir("neon", "komixi", tuket=True)
        for _ in range(4):
            ayir("neon", "voice", tuket=True)
        ayir("neon", "backfill", tuket=True)
        for _ in range(5):
            ayir("astra", "backfill", tuket=True)
        ayir("astra", "news", tuket=True)
        ayir("neon", "bilinmeyen", tuket=True)
        iade("neon", "voice")
        ayir("neon", "komixi", tuket=True)
        ayir("neon", "voice", tuket=True)
        iade("astra", "voice")
        ozet()
        dosya()
        ertesi = T0 + 86400
        ayir("neon", "komixi", ertesi, tuket=True)
        ozet(ertesi)
        dosya()
        ayir("neon", "komixi", T0, tuket=True)  # saat geri: dünkü tarihle geç kalan işçi
        dosya()
        for ad, ham in (("bos", ""), ("cop", "{bozuk"), ("liste", "[]"), ("surumsuz", "{}"),
                        ("eksi", json.dumps({"surum": 1, "tarih": "2026-12-20", "tavan": {"neon": 10, "astra": 6},
                                             "toplam": {"neon": -1, "astra": 0}, "oncelikler": {}, "makineler": {}})),
                        ("gelecek", json.dumps({"surum": 1, "tarih": "2027-01-05", "tavan": {"neon": 10, "astra": 6},
                                                "toplam": {"neon": 1, "astra": 0}, "oncelikler": {}, "makineler": {}}))):
            (vd / "butce.json").write_text(ham, encoding="utf-8")
            adimlar.append([f"bozuk:{ad}", None])
            ayir("neon", "komixi", ertesi, tuket=True)
            ozet(ertesi)
            iade("neon", "komixi", ertesi)
        kos("artik", lambda: sorted(p.name for p in vd.iterdir() if not p.name.startswith("butce.json")))
    return {"adimlar": adimlar}


def gunluk() -> dict:
    import gunluk_ozet as go
    ayarlar = json.loads((KOK / "sosyal" / "ayarlar.json").read_text(encoding="utf-8"))
    with tempfile.TemporaryDirectory() as g:
        vd = pathlib.Path(g)
        try:
            o = go.ozet_hesapla(simdi=datetime.datetime(2026, 12, 19, 19, 0, tzinfo=IST), alarm_saat=18, veri_dizin=vd,
                                yayin_dizin=vd / "yayin", gonderilenler={}, klipler=f.manifest(f.temel_ogeler()),
                                videolar={"videolar": {}}, icerik={"haberler": []}, ayarlar=ayarlar, yayin_durum={})
            return json.loads(json.dumps({"ozet": o, "metin": go.ozet_metni(o)}, default=str).replace(json.dumps(str(vd))[1:-1], "<VD>"))
        except Exception as e:  # noqa: BLE001
            return {"hata": type(e).__name__, "mesaj": str(e)}


sonuc = {"okuyucu": okuyucu()}
os.environ.pop("BUYUK_MODEL_KOMIXI", None)
sonuc.update({"defter": defter(), "gunluk_ozet": gunluk()})
metin = json.dumps(sonuc, ensure_ascii=False, indent=1, sort_keys=True)
makine = json.dumps(MAKINE, ensure_ascii=False)
CIKTI.write_text(metin.replace(makine, '"<MAKINE>"') + "\n", encoding="utf-8")
