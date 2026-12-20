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


class _Ag:
    """Sahte ag (B8): her cagriyi, YouTube govdesini ve gonderilen bayt sayisini kaydeder. Gercek ag yok."""

    def __init__(self, oturum_cevabi=None):
        self.cagrilar, self.govdeler, self.indirilen = [], [], []
        self.oturum_cevabi = oturum_cevabi

    def istek(self, method, url, *, veri=None, json_govde=None, basliklar=None, zaman=30):
        self.cagrilar.append([method, url.split("?")[0]])
        if url.endswith("/media") and method == "POST":
            return 200, {"id": "KAP1"}
        if "media_publish" in url:
            return 200, {"id": "MED1"}
        if "fields=status_code" in url:
            return 200, {"status_code": "FINISHED"}
        if "fields=permalink" in url:
            return 200, {"permalink": "https://www.instagram.com/reel/ABC/"}
        if "oauth2.googleapis.com" in url:
            return 200, {"access_token": "erisim"}
        raise AssertionError(f"beklenmeyen istek {method} {url}")

    def ham(self, method, url, *, govde=None, basliklar=None, zaman=300):
        b = basliklar or {}
        self.cagrilar.append([method, url.split("?")[0], len(govde or b""), b.get("Content-Range")])
        if "uploadType=resumable" in url:
            self.govdeler.append(json.loads(govde.decode("utf-8")))
            return 200, {"location": "https://upload.example/oturum1"}, ""
        if url.startswith("https://upload.example/"):
            if govde == b"":
                return self.oturum_cevabi or (308, {"range": "bytes=0-9"}, "")
            return 200, {}, json.dumps({"id": "YT1"})
        if "thumbnails/set" in url:
            return 200, {}, "{}"
        raise AssertionError(f"beklenmeyen ham {method} {url}")

    def indir(self, url, azami=None):
        self.indirilen.append(url)
        return b"0123456789ABCDEF"

    def yayinda_mi(self, url):
        return True

    def uyku(self, sn):
        pass


def sosyal() -> dict:
    """B8: `sosyal_yayinla` klip yollari (aday secimi, gonderim, baglanti yazimi, yarim oturum) anahtar kapaliyken."""
    import klip_sosyal as ks
    import sosyal_yayinla as sy
    simdi = datetime.datetime(2026, 12, 19, 9, 0, tzinfo=datetime.timezone.utc)
    sirlar = {"YT_KLIP_CLIENT_ID": "klip-cid", "YT_KLIP_CLIENT_SECRET": "klip-sec", "YT_KLIP_REFRESH_TOKEN": "klip-rt",
              "IG_KLIP_USER_ID": "99001", "IG_KLIP_TOKEN": "klip-tok"}

    def ayar(otomatik_gizli, instagram):
        h = {"x": False, "reddit": False, "instagram": False, "instagram_reel": instagram, "youtube": True}
        return {"en_eski_gun": 3, "calisma_basina_en_fazla": 1,
                "gunluk_en_fazla": {"x": 2, "reddit": 2, "instagram": 2, "instagram_reel": 2, "youtube": 2},
                "x_baglanti": "gonderide", "instagram_api_surumu": "v27.0", "hesaplar": {d: dict(h) for d in sy.DILLER},
                "youtube": {"gizlilik": "public"}, "reddit_topluluk": {},
                "turler": {"haber": True, "klip": True, "derleme": True},
                "klip": {"gunluk_en_fazla": {"instagram_reel": 2, "youtube": 2}, "derleme_gunluk_en_fazla": 1,
                         "instagram": instagram, "youtube": True, "youtube_kategori": "20", "otomatik_gizli": otomatik_gizli,
                         "gizli_gunluk_en_fazla": 4, "juri_min_puan": 4}}

    adimlar = []
    with tempfile.TemporaryDirectory() as g:
        kok = pathlib.Path(g)

        def temiz(s):
            return json.loads(json.dumps(s, default=str, ensure_ascii=False).replace(json.dumps(str(kok))[1:-1], "<KOK>"))

        def durum(d):
            kayit, klip = d / "gonderilenler.json", d / "data" / "klipler.json"
            ham = klip.read_bytes() if klip.exists() else b""
            return {"kayit": json.loads(kayit.read_text(encoding="utf-8")) if kayit.exists() else None,
                    "klipler_ozet": hashlib.sha256(ham).hexdigest(), "klipler_ham": ham.decode("utf-8"),
                    "dosyalar": sorted(str(p.relative_to(d)).replace("\\", "/") for p in d.rglob("*") if p.is_file())}

        def kur(ad, ogeler, kayit=None):
            d = kok / ad
            (d / "data").mkdir(parents=True)
            ks.kaydet(f.manifest(ogeler), d / "data" / "klipler.json")
            if kayit is not None:
                (d / "gonderilenler.json").write_text(json.dumps(kayit), encoding="utf-8")
            return d

        def kos(ad, d, a, ag=None, dry=False, **ek):
            ag, satirlar, gizli = ag or _Ag(), [], []
            try:
                s = list(sy.calistir(a, [], kayit_yolu=d / "gonderilenler.json", manifest_yolu=d / "videolar.json", tum=sirlar,
                                     ag=ag, dry_run=dry, bugun=simdi.date(), simdi=simdi, cikti=lambda *x: satirlar.append(x),
                                     klip_yolu=d / "data" / "klipler.json", gizli_yuklenen=gizli, **ek))
            except Exception as e:  # noqa: BLE001 - istisna turu oracle'in parcasi
                s = {"hata": type(e).__name__, "mesaj": str(e)}
            adimlar.append([ad, temiz({"sonuc": s, "cikti": satirlar, "gizli": [x.get("id") for x in gizli], "cagrilar": ag.cagrilar,
                                       "govdeler": ag.govdeler, "indirilen": ag.indirilen, **durum(d)})])

        d = kur("oto", f.temel_ogeler())
        kos("kuru", d, ayar(True, True), dry=True)
        kos("otomatik", d, ayar(True, True))
        kos("otomatik-yine", d, ayar(True, True))
        kos("zamanlanmis-bos", d, ayar(True, True), klip_yalniz=set())
        d = kur("elle", f.temel_ogeler())
        kos("elle-k2", d, ayar(True, False), klip_yalniz={"k2"})
        kos("elle-k2-yine", d, ayar(True, False), klip_yalniz={"k2"})
        kos("elle-k4", d, ayar(True, False), klip_yalniz={"k4"})
        kos("elle-kurtarma", d, ayar(True, False), klip_yalniz={"k-kurtarma"})
        kos("acik-otomasyon", kur("acik", f.temel_ogeler()), ayar(False, True))
        niyet = {"k2|klip|youtube|short": {"id": "k2", "dil": "klip", "hesap": "klip", "platform": "youtube", "bicim": "short",
                                           "durum": "niyet", "sosyal_tur": "klip", "niyet_zamani": "2026-12-19T08:00:00+00:00",
                                           "oturum": "https://upload.example/eski", "boyut": 16}}
        kos("yarim-surmekte", kur("yarim1", f.temel_ogeler(), niyet), ayar(True, False), klip_yalniz=set())
        kos("yarim-bitti", kur("yarim2", f.temel_ogeler(), niyet), ayar(True, False),
            ag=_Ag((200, {}, json.dumps({"id": "YT9"}))), klip_yalniz=set())
        kos("yarim-yok", kur("yarim3", f.temel_ogeler(), niyet), ayar(True, False), ag=_Ag((404, {}, "")), klip_yalniz=set())
        d = kur("bag", f.temel_ogeler())
        for alan, url in (("youtube", "https://www.youtube.com/shorts/A"), ("youtube", "https://www.youtube.com/shorts/A"),
                          ("instagram", "https://www.instagram.com/reel/B/"), ("youtube", "http://duz"), ("x", "https://x.com/1")):
            try:
                s = sy.video_baglanti_yaz(d / "videolar.json", d / "data" / "klipler.json", "klip", "k2", "klip", alan, url)
            except Exception as e:  # noqa: BLE001
                s = {"hata": type(e).__name__, "mesaj": str(e)}
            adimlar.append([f"baglanti {alan} {url}", temiz({"sonuc": s, **durum(d)})])
        s = sy.video_baglanti_yaz(d / "videolar.json", d / "data" / "klipler.json", "klip", "yok", "klip", "youtube", "https://y/1")
        adimlar.append(["baglanti yok-oge", temiz({"sonuc": s, **durum(d)})])
    return {"adimlar": adimlar}


sonuc = {"okuyucu": okuyucu()}
os.environ.pop("BUYUK_MODEL_KOMIXI", None)
sonuc.update({"defter": defter(), "gunluk_ozet": gunluk(), "sosyal_yayinla": sosyal()})
metin = json.dumps(sonuc, ensure_ascii=False, indent=1, sort_keys=True)
makine = json.dumps(MAKINE, ensure_ascii=False)
CIKTI.write_text(metin.replace(makine, '"<MAKINE>"') + "\n", encoding="utf-8")
