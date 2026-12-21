"""neon-astra v4 oracle üreticisi (TASARIM-v4 §8.0): TEMİZ süreçte, anahtar kapalı davranışı sabitler.

Kullanım: py tests/v4_oracle/uret.py <depo kökü> <çıktı.json>
Ağ, model, ssh yok. Yalnız geçici dizine yazar. Çıktı belirlenimlidir (sabit saat, geçici yol maskelenir).
"""
import atexit
import datetime
import hashlib
import json
import os
import pathlib
import shutil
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

# Oracle anahtar-kapalı davranışı sabitler: depo dosyasında komixi_etkin açık olsa bile geçici kapalı kopya kullanılır.
_ORACLE_YALITIM = pathlib.Path(tempfile.mkdtemp(prefix="v4-oracle-ayar-"))
atexit.register(shutil.rmtree, _ORACLE_YALITIM, True)
_ORACLE_AYAR = _ORACLE_YALITIM / "ayarlar.json"
_ayar_ham = json.loads((KOK / "sosyal" / "ayarlar.json").read_text(encoding="utf-8"))
_ayar_ham.setdefault("buyuk_model", {})["komixi_etkin"] = False
_ORACLE_AYAR.write_text(json.dumps(_ayar_ham, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")

import klip_sosyal as _ks_oracle  # noqa: E402
_ks_oracle.BUYUK_AYAR_YOLU = _ORACLE_AYAR
import buyuk_model as _bm_oracle  # noqa: E402
_orig_bm_oku = _bm_oracle.sosyal_ayar_oku


def _oracle_bm_oku(kok=KOK):
    if pathlib.Path(kok).resolve() == KOK:
        return json.loads(_ORACLE_AYAR.read_text(encoding="utf-8"))
    return _orig_bm_oku(kok)


_bm_oracle.sosyal_ayar_oku = _oracle_bm_oku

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
    ayarlar = json.loads(_ORACLE_AYAR.read_text(encoding="utf-8"))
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

        import contextlib
        import io
        from unittest import mock
        d = kur("scheduled", f.temel_ogeler())
        (d / "sosyal").mkdir()
        a, k, i = d / "sosyal/ayarlar.json", d / "sosyal/gonderilenler.json", d / "icerik.json"
        a.write_text(json.dumps({**ayar(False, False), "buyuk_model": {"komixi_etkin": False}}), encoding="utf-8")
        k.write_bytes(b"{}\n")
        i.write_bytes(b"[]")
        ag = _Ag()
        with (mock.patch.multiple(sy, KOK=d, AYAR=a, KAYIT=k, ICERIK=i, Ag=lambda: ag,
                                  sirlari_oku=lambda: sirlar, klip_bildirimi_gonder=lambda _: None),
              mock.patch.object(sy.vs, "MANIFEST_YOLU", d / "videolar.json"), contextlib.redirect_stdout(io.StringIO())):
            rc = sy.main([])
        adimlar.append(["scheduled-main", temiz([rc, ag.cagrilar, {
            p.relative_to(d).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in d.rglob("*") if p.is_file()}])])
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
        orphan = {"k": {"id": "k2", "sosyal_tur": "klip", "durum": "sahipsiz",
                        "sahipsiz_kaydi": {"url": "https://example.org/old"}}}
        d = kur("rollback", f.temel_ogeler(), orphan)
        kos("rollback", d, ayar(True, False), klip_yalniz=set())
        adimlar[-1][1]["defter_ham"] = (d / "gonderilenler.json").read_bytes().decode()
        adimlar[-1][1]["writer"] = "klip_manifest" in sys.modules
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


def girisler() -> dict:
    """B8: §3.9 giris noktalari anahtar kapaliyken: klip_juri, klip_yayin (kalite/onay/red/yukle --kuru), yayin_klip."""
    import contextlib
    import copy
    import io
    import types
    import klip_gorunurluk as kg
    import klip_juri as kj
    import klip_sosyal as ks
    import klip_yayin as ky
    import yayin_klip as yk
    ks.simdi_iso = lambda: "2026-12-19T09:00:00+00:00"
    kj.saglik_yaz = lambda *a, **k: None    # saglik dosyasi gercek dizinde: yazma/okuma yok
    kj.saglik_oku = lambda *a, **k: {}
    specs = [{"ad": "gemini-4-neon", "tur": "gemini"}, {"ad": "gpt-6.3-astra", "tur": "codex"}, {"ad": "nemotron-ultra", "tur": "nvidia"}]
    puan = {"v": {"gemini-4-neon": 7.0, "gpt-6.3-astra": 8.0, "nemotron-ultra": 6.0}}
    sorulan = []

    def cagir(spec, prompt):
        sorulan.append(spec["ad"])
        v = puan["v"][spec["ad"]]
        if isinstance(v, Exception):
            raise v
        return json.dumps({k: d for k, d in f.kucuk_oy(spec["ad"], v).items() if k != "model"}, ensure_ascii=False)

    def sade(x):
        if isinstance(x, dict):
            return {k: sade(d) for k, d in x.items() if k != "sure_sn"}
        return [sade(d) for d in x] if isinstance(x, (list, tuple)) else x

    cikti = {"juri": [], "yayin": [], "yukle": [], "yayin_klip": []}
    with tempfile.TemporaryDirectory() as g:
        kok = pathlib.Path(g)

        def temiz(s):
            ham = json.dumps(sade(s), default=str, ensure_ascii=False)
            for yol in (json.dumps(str(kok))[1:-1], json.dumps(str(kok).replace(chr(92), "/"))[1:-1]):
                ham = ham.replace(yol, "<KOK>")
            return json.loads(ham)

        def kos(liste, ad, fn):
            sorulan.clear()
            try:
                s = fn()
            except Exception as e:  # noqa: BLE001 - istisna turu oracle'in parcasi
                s = {"hata": type(e).__name__, "mesaj": str(e)}
            liste.append([ad, temiz({"sonuc": s, "sorulan": list(sorulan)})])
            return s

        # ---- klip_juri: saf dogrulayicilar ve kucuk mod paneli
        paket = f.kucuk_paket()
        J = cikti["juri"]
        kos(J, "sabitler", lambda: {"surum": kj.SURUM, "imza": kj.imza(paket), "esik": [kj.esik_oku(None), kj.esik_oku({"juri_min_puan": 6}),
                                    kj.esik_oku({"juri_min_puan": "x"})], "aile": [kj.buyuk_aile(m) for m in
                                    ("gemini-4-neon", "codex/gpt-6.3-astra", "gpt-6.2-astra", "nemotron-ultra", None)]})
        for ad, oy in (("tam", f.kucuk_oy("gemini-4-neon", 7.0)), ("dusuk", f.kucuk_oy("gemini-4-neon", 2.0)),
                       ("alintisiz", {**f.kucuk_oy("gemini-4-neon", 7.0), "alinti": "uydurma söz"}), ("bos", {})):
            kos(J, f"neon_oy {ad}", lambda oy=oy: kj._neon_oy_dogrula(oy, paket, 4.0))
        j1 = kos(J, "panel onay", lambda: kj.denetle(dict(paket), {"juri_min_puan": 4}, cagir=cagir, specs=specs))
        kos(J, "panel sakli-oy", lambda: kj.denetle({**paket, "juri": j1}, {"juri_min_puan": 4}, cagir=cagir, specs=specs))
        kos(J, "panel esik-degisti", lambda: kj.denetle({**paket, "juri": j1}, {"juri_min_puan": 7.5}, cagir=cagir, specs=specs))
        puan["v"] = {"gemini-4-neon": 2.0, "gpt-6.3-astra": 3.0, "nemotron-ultra": 1.0}
        kos(J, "panel dusuk", lambda: kj.denetle(dict(paket), {"juri_min_puan": 4}, cagir=cagir, specs=specs))
        puan["v"] = {"gemini-4-neon": 7.0, "gpt-6.3-astra": RuntimeError("kota: 429"), "nemotron-ultra": OSError("ag yok")}
        kos(J, "panel tek-aile", lambda: kj.denetle(dict(paket), {"juri_min_puan": 4}, cagir=cagir, specs=specs))
        kos(J, "panel dokumsuz", lambda: kj.denetle({**paket, "dokum_cumleleri": []}, None, cagir=cagir, specs=specs))
        kos(J, "birlesik", lambda: kj.birlesik_puan({**paket, "juri": j1}))

        # ---- klip_yayin: kalite, red, onay, kurtarma, yukle --kuru
        gercek, gor = kj.denetle, {"onay": True}
        kj.denetle = lambda p, a=None, cagir_=None, specs_=None: gercek(p, a, cagir=cagir, specs=specs)
        kg.denetle = lambda mp4, p, ff=None: {"surum": kg.SURUM, "onay": gor["onay"], "neden": "tamam" if gor["onay"] else "kamera_yok",
                                              "yuz_orani": 0.93, "medyan_yuz_alani": 0.04, "mp4_sha256": "s" * 16}
        kg.dosya_imzasi = lambda yol: "s" * 16
        ky.sosyal_ayar_oku = lambda: {"klip": {"juri_min_puan": 4}}
        ayar = {"ayar": {}, "yayincilar": []}
        ky.ayar_oku = lambda: ayar

        def oge(kimlik, **ek):
            d = kok / "cikti" / "x"
            d.mkdir(parents=True, exist_ok=True)
            pk = {**f.kucuk_paket(), "vod_url": "https://kick.com/eray/videos/1", "kanal_url": "https://kick.com/eray",
                  "yayin_tarihi": "2026-12-18", "klip_baslangic_sn": 100.0 + 1000 * len(list(d.glob("*.json")))}
            pk["klip_bitis_sn"] = pk["klip_baslangic_sn"] + 40.0
            pk["dokum_cumleleri"] = [{**c, "bas": c["bas"] - 100.0 + pk["klip_baslangic_sn"], "bit": c["bit"] - 100.0 + pk["klip_baslangic_sn"]}
                                     for c in pk["dokum_cumleleri"]]
            (d / f"{kimlik}.json").write_text(json.dumps(pk, ensure_ascii=False), encoding="utf-8")
            (d / f"{kimlik}.mp4").write_bytes(("video-" + kimlik).encode())
            return {"id": kimlik, "tur": "klip", "json": d / f"{kimlik}.json", "mp4": d / f"{kimlik}.mp4", "goreli": f"cikti/x/{kimlik}.json",
                    "paket": pk, "metin": copy.deepcopy(f.METIN), "yayinci": "Eraycan", "oyun": "Potato Please",
                    "kanal_url": "https://kick.com/eray", "sure": 40.0, "yayin_tarihi": "2026-12-18", "platformlar": None,
                    "kucuk_resimler": [], **ek}

        def oyla(o):  # kucuk_oy sabit zamanlari bu ogenin kesitine tasir
            kayma = o["paket"]["klip_baslangic_sn"] - 100.0
            eski = f.kucuk_oy

            def yeni(model, p):
                oy = eski(model, p)
                return {**oy, "kurulum_sn": oy["kurulum_sn"] + kayma, "espri_sn": oy["espri_sn"] + kayma}
            f.kucuk_oy = yeni
            return lambda: setattr(f, "kucuk_oy", eski)

        Y = cikti["yayin"]
        m = {"surum": 1, "taban": "https://medya.test/v/", "ogeler": {}}
        iyi, kotu, oto, yuzsuz = oge("k-iyi"), oge("k-kotu"), oge("k-oto"), oge("k-yuzsuz")
        puan["v"] = {"gemini-4-neon": 7.0, "gpt-6.3-astra": 8.0, "nemotron-ultra": 6.0}
        kos(Y, "surum", lambda: [ky.gecerli_juri_surumu(), list(ky.JURI_REDDI)])
        geri = oyla(iyi)
        k1 = kos(Y, "kalite iyi", lambda: ky.kalite_denetle(iyi, ayar, esik=4.0))
        kos(Y, "kalite iyi onbellek", lambda: ky.kalite_denetle(iyi, ayar, esik=4.0) is k1)
        kos(Y, "kalite iyi tekrar", lambda: ky.kalite_denetle(iyi, ayar, tekrar=True))
        kos(Y, "onay iyi", lambda: ky.onayla_bir(iyi, [iyi, kotu, oto], m, None, ayar))
        kos(Y, "onay iyi yine", lambda: ky.onayla_bir(iyi, [iyi, kotu, oto], m, None, ayar))
        kos(Y, "onay kucuk-resim", lambda: ky.onayla_bir(iyi, [iyi], m, 2, ayar))
        geri()
        geri = oyla(oto)
        kos(Y, "onay otomatik", lambda: ky.onayla_bir(oto, [iyi, kotu, oto], m, None, ayar, otomatik=True))
        geri()
        puan["v"] = {"gemini-4-neon": 2.0, "gpt-6.3-astra": 3.0, "nemotron-ultra": 1.0}
        geri = oyla(kotu)
        k2 = kos(Y, "kalite kotu", lambda: ky.kalite_denetle(kotu, ayar, esik=4.0))
        kos(Y, "onay kotu", lambda: ky.onayla_bir(kotu, [iyi, kotu, oto], m, None, ayar, otomatik=True))
        kos(Y, "manifest red", lambda: copy.deepcopy(m))
        e = m["ogeler"].get("k-kotu")
        kos(Y, "kural degisti", lambda: [ky.juri_kurali_degisti(e, ky.gecerli_juri_surumu(), 4.0), ky.juri_kurali_degisti(e, ky.gecerli_juri_surumu(), 5.0),
                                         ky.juri_kurali_degisti(e, 1, 4.0), ky.juri_kurali_degisti(m["ogeler"].get("k-iyi"), 1, 9.0),
                                         ky.juri_kurali_degisti(None, 2, 4.0)])
        kos(Y, "onay kurtar", lambda: ky.onayla_bir(kotu, [iyi, kotu, oto], m, None, ayar, elle_kurtar=True))
        kos(Y, "manifest kurtar", lambda: copy.deepcopy(m["ogeler"]["k-kotu"]))
        kos(Y, "onay kurtar otomatik", lambda: ky.onayla_bir(kotu, [iyi, kotu, oto], m, None, ayar, otomatik=True, elle_kurtar=True))
        geri()
        gor["onay"] = False
        kos(Y, "kalite yuzsuz", lambda: ky.kalite_denetle(yuzsuz, ayar, esik=4.0))
        kos(Y, "red yuzsuz", lambda: ky.kalite_reddi(yuzsuz, m, yuzsuz["_kalite"]))
        gor["onay"] = True
        kufurlu = oge("k-kufur")
        kufurlu["metin"]["baslik"] = "amk bu ne"
        kos(Y, "onay kufur", lambda: ky.onayla_bir(kufurlu, [kufurlu], m, None, ayar))
        kos(Y, "kuyruk", lambda: [ky.kuyruga_yaz(iyi, m), ky.kuyruga_yaz(oto, m), ky.kuyruga_yaz(oto, m)])
        kos(Y, "manifest son", lambda: copy.deepcopy(m))

        # ---- yukle --kuru: hicbir sey yuklemez, manifest diskte degismez
        U = cikti["yukle"]
        yol = kok / "data" / "klipler.json"
        yol.parent.mkdir()
        ks.kaydet(m, yol)
        ky.yk.calisma_dizini = lambda: kok
        ogeler = [iyi, kotu, oto]
        ky.tara = lambda d=None, a=None: ogeler
        os.environ.pop("KLIP_YUKLEME_HEDEFI", None)
        puan["v"] = {"gemini-4-neon": 7.0, "gpt-6.3-astra": 8.0, "nemotron-ultra": 6.0}

        def yukle(ad, **ek):
            once = yol.read_bytes()
            tampon = io.StringIO()
            for o in ogeler:
                o.pop("_kalite", None)

            def fn():
                with contextlib.redirect_stdout(tampon):
                    kod = ky.komut_yukle(types.SimpleNamespace(manifest=str(yol), hedef=None, idler=[], kuru=True, **ek))
                return {"kod": kod, "cikti": tampon.getvalue().splitlines(), "manifest_degismedi": yol.read_bytes() == once}
            kos(U, ad, fn)

        yukle("kuru")
        (kok / "cikti" / "x" / "k-oto.mp4").write_bytes(b"baska video")
        yukle("kuru onay-dustu")
        ogeler = [kotu]
        yukle("kuru paket-yok")
        kos(U, "hedef", lambda: [ky.hedef_dogrula("oracle:/var/www/medya/v/"), ks.dosya_adlari("k-iyi", "klip", ks.medya_surumu(m["ogeler"]["k-iyi"]))])
        kos(U, "hedef bozuk", lambda: ky.hedef_dogrula("kotu hedef; rm"))

        # ---- yayin_klip: son dosya dogrulama, gorsel kanit, aciklama tamiri (verilen modelle)
        K = cikti["yayin_klip"]
        klip = {**f.kucuk_paket(), "neon_inceleme": {"juri_oyu": f.kucuk_oy("gemini/gemini-4-neon", 7.0)}}
        kos(K, "son dosya", lambda: yk._son_dosya_dogrula(copy.deepcopy(klip), 100.0, 40.0, {"juri_min_puan": 4}, 40.0))
        kos(K, "son dosya kurgu", lambda: yk._son_dosya_dogrula(copy.deepcopy(klip), 100.0, 40.0, {"juri_min_puan": 4}, 12.0,
                                                               {"korunan_araliklar": [[0.0, 5.0], [18.0, 25.0]]}))
        kos(K, "son dosya kayik", lambda: yk._son_dosya_dogrula(copy.deepcopy(klip), 90.0, 40.0, None, None))
        kos(K, "son dosya oysuz", lambda: yk._son_dosya_dogrula({**f.kucuk_paket()}, 100.0, 40.0, None, 40.0))
        kos(K, "gorsel", lambda: [yk._gorsel_kanitli_mi(copy.deepcopy(klip), 100.0, 40.0, None), yk._gorsel_kanitli_mi({}, 100.0, 40.0, None)])
        d = kok / "klip" / "cikti" / "y"
        d.mkdir(parents=True)
        for ad, ek in (("a", {}), ("b", {"kisa_aciklama": "var"}), ("c", {"dokum_metni": ""})):
            (d / f"{ad}.json").write_text(json.dumps({**f.kucuk_paket(), "yayinci": "Eraycan", "oyun": "Potato Please", "platform": "kick", **ek},
                                                     ensure_ascii=False), encoding="utf-8")
            (d / f"{ad}.mp4").write_bytes(b"v")
        istemler = []

        def model(istem):
            istemler.append(len(istem) > 0)
            return json.dumps({"aciklamalar": [{"id": "0", "kisa_aciklama": "Patates soyarken bıçağı soydu"}]}, ensure_ascii=False)
        kos(K, "aciklama kuru", lambda: yk.aciklama_doldur(ayar, kok / "klip", kuru=True))
        kos(K, "aciklama", lambda: yk.aciklama_doldur(ayar, kok / "klip", model=model))
        kos(K, "aciklama dosya", lambda: {y.name: json.loads(y.read_text(encoding="utf-8")).get("kisa_aciklama", "<yok>") for y in sorted(d.glob("*.json"))})
        kos(K, "aciklama cagri", lambda: list(istemler))
    return cikti


sonuc = {"okuyucu": okuyucu()}
os.environ.pop("BUYUK_MODEL_KOMIXI", None)
import defter_gonder as dg
ana = {"k": {"durum": "tamam", "onay_nesil": 1}}
degisti = dg.defter_birlestir(ana, {"k": {"durum": "niyet", "onay_nesil": 2}})
sonuc["geri_donus"] = [degisti, ana]
sonuc.update({"defter": defter(), "gunluk_ozet": gunluk(), "sosyal_yayinla": sosyal(), "girisler": girisler()})
metin = json.dumps(sonuc, ensure_ascii=False, indent=1, sort_keys=True)
makine = json.dumps(MAKINE, ensure_ascii=False)
CIKTI.write_text(metin.replace(makine, '"<MAKINE>"') + "\n", encoding="utf-8")
