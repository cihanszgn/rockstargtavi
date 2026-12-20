"""neon-astra v4 — T-Y1 … T-Y5 (TASARIM-v4 §3.2, §8.1): yayın okuyucusu büyük modda yalnız kural-4 kanıtını kabul eder.

Gerçek `klip_sosyal.adaylar` → gerçek `sosyal_yayinla.calistir`; yalnız ağ sahtedir. Model, ssh, yükleme yok.
Anahtar, deponun işlenmiş ayar dosyasından okunur: testler `ks.BUYUK_AYAR_YOLU` dikişini geçici dosyaya çevirir.
"""
import copy
import datetime
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

KOK = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(KOK / "tools"))
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import klip_kanit_oku as ko  # noqa: E402
import klip_sosyal as ks  # noqa: E402
import sosyal_yayinla as sy  # noqa: E402
import test_klip_yayin as tky  # noqa: E402
import test_sosyal_yayinla as tsy  # noqa: E402
import v4_fikstur as f  # noqa: E402

BEKLENEN = {a: d for a, d in json.loads((KOK / "tests" / "v4_oracle" / "beklenen" / "taban.json").read_text(
    encoding="utf-8"))["okuyucu"].items() if not a.startswith("girdi_")}   # girdi_* yalnız üreticinin kendi ölçümü
SIMDI_DT = datetime.datetime.fromtimestamp(f.SIMDI, datetime.timezone.utc)
ACIK = {"buyuk_model": {"komixi_etkin": True}, "klip": {"juri_min_puan": 4}}
KAPALI = {"buyuk_model": {"komixi_etkin": False}, "klip": {"juri_min_puan": 4}}


class GovdeAg(tky.KlipAg):
    """YouTube yükleme gövdesini (privacyStatus) kaydeder."""

    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.govdeler = []

    def ham(self, method, url, *, govde=None, basliklar=None, zaman=300):
        if "uploadType=resumable" in url:
            self.govdeler.append(json.loads(govde))
        return super().ham(method, url, govde=govde, basliklar=basliklar, zaman=zaman)

    def indir(self, url, azami=None):
        return b"v4-son-mp4"                            # sha256 == f.D: gönderim öncesi bayt denetimi (v4 adım 8)

    def gizlilikler(self):
        return [g["status"]["privacyStatus"] for g in self.govdeler]

    def instagram_cagrilari(self):
        return [c for c in self.cagrilar if "instagram" in str(c) or "facebook" in str(c)]


class AnahtarDikisi:
    """Geçici ayar dosyası + sabit saat. `anahtar(None)` = dosya yok."""

    def dikis_kur(self):
        self._gecici = tempfile.TemporaryDirectory()
        self.addCleanup(self._gecici.cleanup)
        self.ayar_yolu = pathlib.Path(self._gecici.name) / "sosyal" / "ayarlar.json"
        self.ayar_yolu.parent.mkdir()
        for hedef, deger in ((("BUYUK_AYAR_YOLU"), self.ayar_yolu), ("buyuk_simdi", lambda: f.SIMDI)):
            p = mock.patch.object(ks, hedef, deger)
            p.start()
            self.addCleanup(p.stop)

    def anahtar(self, ayar):
        if ayar is None:
            self.ayar_yolu.unlink(missing_ok=True)
        else:
            self.ayar_yolu.write_text(json.dumps(ayar), encoding="utf-8")


def kural3_oge() -> dict:
    """Baştan sona tutarlı (anahtarları, imzası, mührü tutan) ama kural sürümü 3 olan kayıt."""
    with mock.patch.dict(f.KURAL4, {"surum": 3}):
        return f.oge4()


def yeniden(o: dict) -> dict:
    f.kalite_muhurle(o["kalite"])
    return f.onay_muhurle(o)


def _koltuksuz(o):
    o["kalite"]["juri"]["koltuklar"].pop("astra")
    return yeniden(o)


def _teslimsiz_oy(o):
    o["kalite"]["juri"]["koltuklar"]["astra"].pop("teslim")
    return yeniden(o)


def _karisik_kanit(o):
    o["kalite"]["juri"]["koltuklar"]["astra"]["teslim"]["ebeveyn_sha256"] = f.h("baska-ham")
    for a in o["kalite"]["asamalar"]:
        if a["asama"] == "juri_astra":
            a["kanit"] = copy.deepcopy(o["kalite"]["juri"]["koltuklar"]["astra"]["teslim"])
    return yeniden(o)


def _ozet_farki(yol):
    def uygula(o):
        hedef = o
        for parca in yol[:-1]:
            hedef = hedef[parca]
        hedef[yol[-1]] = f.h("baska-medya")
        return yeniden(o)
    return uygula


def _dosya_eksik(o):
    o["yayinda"]["dosyalar"].pop(o["yayinda"]["mp4_540"])
    return o


def _dosya_fazla(o):
    o["yayinda"]["dosyalar"]["klip-k4-" + f.h("fazla")[:32] + "-1080.mp4"] = f.h("fazla")
    return o


def _dosya_uyusmaz(o):
    y = o["yayinda"]
    y["dosyalar"][y["mp4_720"]] = f.h("baska-720")
    return o


def _ad_ozetsiz(o):
    y = o["yayinda"]
    y["dosyalar"] = {"klip-k4-1080.mp4": f.D, **{a: v for a, v in y["dosyalar"].items() if a != y["mp4_1080"]}}
    y["mp4_1080"] = "klip-k4-1080.mp4"
    return o


def _baska_1080(o):
    """Ad ve özet kendi içinde tutarlı, ama 1080p dosyası onaylanan medya değil (M-26)."""
    y, baska = o["yayinda"], f.h("baska-1080")
    yeni = y["mp4_1080"].replace(f.D[:32], baska[:32])
    assert yeni != y["mp4_1080"]
    y["dosyalar"] = {yeni: baska, **{a: v for a, v in y["dosyalar"].items() if a != y["mp4_1080"]}}
    y["mp4_1080"] = yeni
    return o


def _degistir(yol, deger, muhurle=False):
    def uygula(o):
        hedef = o
        for parca in yol[:-1]:
            hedef = hedef.setdefault(parca, {})
        hedef[yol[-1]] = deger
        return yeniden(o) if muhurle else o
    return uygula


def _dusuk(o):
    o["kalite"]["asamalar"][2]["dusuk"] = True
    return yeniden(o)


def _geri_cekilmis(o):
    o.pop("onay")
    o["otomatik_red"] = True
    return o


def _baska_hesap(o):
    o["hesap"] = "ana"
    o["yayinda"]["hesap"] = "ana"
    return f.onay_muhurle(o)


def _suresi_gecmis(o):
    o["buyuk"]["oto_son_epoch"] = f.SIMDI - 1
    return f.onay_muhurle(o)   # son gün mühre bağlı: süresi geçmiş kayıt da mühürlü haliyle sınanır


# ad → (kayıt üreticisi, beklenen ilk ret nedeni). Her biri tek başına sıfır aday vermelidir.
KONTROLLER = {
    "kural-3 kaydi": (kural3_oge, "eski_kural"),
    "kural-2 kaydi": (lambda: f.kucuk_oge(hesap="klip"), "eski_kural"),
    "karisik kanit": (lambda: _karisik_kanit(f.oge4()), "inceleme_bagi"),
    "tek koltuk eksik": (lambda: _koltuksuz(f.oge4()), "inceleme_bagi"),
    "teslim kanitsiz oy": (lambda: _teslimsiz_oy(f.oge4()), "inceleme_bagi"),
    "onay.medya_sha256 farkli": (lambda: _ozet_farki(("onay", "medya_sha256"))(f.oge4()), "medya_ozeti"),
    "onay.video_sha256 farkli": (lambda: _ozet_farki(("onay", "video_sha256"))(f.oge4()), "medya_ozeti"),
    "kalite.medya_sha256 farkli": (lambda: _ozet_farki(("kalite", "medya_sha256"))(f.oge4()), "medya_ozeti"),
    "gorunurluk.medya_sha256 farkli": (lambda: _ozet_farki(("kalite", "gorunurluk", "medya_sha256"))(f.oge4()), "medya_ozeti"),
    "juri.medya_sha256 farkli": (lambda: _ozet_farki(("kalite", "juri", "medya_sha256"))(f.oge4()), "medya_ozeti"),
    "yayinda.medya_sha256 farkli": (lambda: _ozet_farki(("yayinda", "medya_sha256"))(f.oge4()), "medya_ozeti"),
    "yayinda.video_sha256 farkli": (lambda: _ozet_farki(("yayinda", "video_sha256"))(f.oge4()), "medya_ozeti"),
    "dosyalar adi eksik": (lambda: _dosya_eksik(f.oge4()), "yayinda"),
    "dosyalar adi fazla": (lambda: _dosya_fazla(f.oge4()), "yayinda"),
    "dosyalar ozeti uyusmaz": (lambda: _dosya_uyusmaz(f.oge4()), "yayinda"),
    "ad ozeti tasimiyor": (lambda: _ad_ozetsiz(f.oge4()), "yayinda"),
    "1080p onaylanan medya degil": (lambda: _baska_1080(f.oge4()), "yayinda"),
    "yanlis onay_nesil": (lambda: _degistir(("yayinda", "onay_nesil"), 2)(f.oge4()), "yayinda"),
    "muhur tutmuyor": (lambda: _degistir(("onay", "muhur"), f.h("baska-muhur"))(f.oge4()), "muhur"),
    "muhur sonrasi metin degisti": (lambda: _degistir(("metin", "baslik"), "Baska baslik | Eray")(f.oge4()), "muhur"),
    "dusuk": (lambda: _dusuk(f.oge4()), "dusuk"),
    "geri cekilmis": (lambda: _geri_cekilmis(f.oge4()), "geri_cekildi"),
    "baska hesap": (lambda: _baska_hesap(f.oge4()), "hesap"),
    "kanitsiz kenar": (lambda: _degistir(("baglanti", "kanitli"), False)(f.oge4()), "inceleme_bagi"),
    "otomatik onay suresi gecmis": (lambda: _suresi_gecmis(f.oge4(otomatik=True)), "oto_suresi"),
}


class Y1Yayin(tsy.Temel, AnahtarDikisi):
    """T-Y1: gerçek seçici + sahte ağ."""

    def setUp(self):
        super().setUp()
        self.dikis_kur()
        self.anahtar(ACIK)
        self.klip = self.kok / "data" / "klipler.json"
        self.klip.parent.mkdir(exist_ok=True)

    def klip_yaz(self, ogeler):
        m = ks.bos_manifest()
        m["taban"] = "https://medya.test/v/"
        m["ogeler"] = ogeler
        for o in ogeler.values():                       # `yayinda` mühre girmez; boyut sahte indirmeyle aynı
            if isinstance(o.get("yayinda"), dict) and o["yayinda"].get("boyut") == 1000:
                o["yayinda"]["boyut"] = 10
        ks.kaydet(m, self.klip)

    def ayarlar(self, otomatik_gizli, instagram=True):
        a = tsy.ayar(instagram_reel=instagram, youtube=True)
        a["turler"] = {"haber": True, "klip": True, "derleme": True}
        a["youtube"] = {"gizlilik": "public"}
        a["klip"] = {"gunluk_en_fazla": {"instagram_reel": 2, "youtube": 2}, "derleme_gunluk_en_fazla": 1,
                     "instagram": instagram, "youtube": True, "youtube_kategori": "20", "otomatik_gizli": otomatik_gizli,
                     "gizli_gunluk_en_fazla": 4, "juri_min_puan": 4}
        return a

    def kos(self, ag, ayar_, **ek):
        return sy.calistir(ayar_, [], kayit_yolu=self.kayit, manifest_yolu=self.manifest,
                           tum={**tsy.SIRLAR, **tky.KLIP_SIRLARI}, ag=ag, dry_run=False, bugun=SIMDI_DT.date(), simdi=SIMDI_DT,
                           cikti=lambda *_: None, klip_yolu=self.klip, **ek)

    def test_fikstur_gecerli_kayit_buyuk_modda_adaydir(self):
        for otomatik in (False, True):
            with self.subTest(otomatik=otomatik):
                o = f.oge4(otomatik=otomatik)
                self.assertEqual(ko.yayin_gecerli(o, ACIK, f.SIMDI), ko.Karar(True, ""))
                self.assertEqual([a["id"] for a in ks.adaylar(f.manifest({"k4": o}), None)], ["k4"])

    def test_fikstur1_yalniz_anahtar_acik_otomatik_gonderim_sifir(self):
        self.klip_yaz({"k4-oto": f.oge4(otomatik=True)})
        ag = GovdeAg()
        g, hata, _ = self.kos(ag, self.ayarlar(otomatik_gizli=False))
        self.assertEqual((g, hata, ag.govdeler, self.kayitlar()), (0, [], [], {}))

    def test_fikstur2_gizli_otomasyon_acik_tek_gizli_short_instagram_sifir(self):
        self.klip_yaz({"k4-oto": f.oge4(otomatik=True)})
        ag, gizli = GovdeAg(), []
        g, hata, _ = self.kos(ag, self.ayarlar(otomatik_gizli=True), gizli_yuklenen=gizli)
        self.assertEqual((g, hata), (1, []))
        self.assertEqual(ag.gizlilikler(), ["private"])
        self.assertEqual(list(self.kayitlar()), ["k4-oto|klip|youtube|short"])
        self.assertTrue(self.kayitlar()["k4-oto|klip|youtube|short"]["gizli"])
        self.assertEqual(ag.instagram_cagrilari(), [])
        self.assertEqual([x["id"] for x in gizli], ["k4-oto"])

    def test_zamanlanmis_cevrimdisi_kosu_klip_gondermez(self):
        self.klip_yaz({"k4-oto": f.oge4(otomatik=True), "k4": f.oge4()})
        ag = GovdeAg()
        self.kos(ag, self.ayarlar(otomatik_gizli=True), klip_yalniz=set())
        self.assertEqual((ag.govdeler, self.kayitlar()), ([], {}))

    def test_elle_komut_gecerli_kaydi_bir_kez_gonderir_gecersizi_gondermez(self):
        self.klip_yaz({"k4": f.oge4(), "k-kurtarma4": f.kurtarma_oge(kural4=True)})
        ag = GovdeAg()
        self.kos(ag, self.ayarlar(otomatik_gizli=True, instagram=False), klip_yalniz={"k-kurtarma4"})
        self.assertEqual((ag.govdeler, self.kayitlar()), ([], {}))
        self.kos(ag, self.ayarlar(otomatik_gizli=True, instagram=False), klip_yalniz={"k4"})
        self.assertEqual(len(ag.govdeler), 1)
        self.assertEqual(list(self.kayitlar()), ["k4|klip|youtube|short"])

    def test_olumsuz_kontrollerin_her_biri_sifir_aday(self):
        for ad, (uret, neden) in KONTROLLER.items():
            with self.subTest(kontrol=ad):
                o = uret()
                self.assertEqual(ko.yayin_gecerli(o, ACIK, f.SIMDI), ko.Karar(False, neden))
                m = f.manifest({"x": o})
                self.assertIs(ks.kalite_gecerli(o), False)
                self.assertIsNone(ks.bul(m, "x"))
                self.assertEqual(ks.adaylar(m, None), [])

    def test_olumsuz_kontroller_hicbir_yoldan_gonderilmez(self):
        ogeler = {f"x{i:02d}": uret() for i, (uret, _) in enumerate(KONTROLLER.values())}
        for o in ogeler.values():   # otomatik yolun da denemesi için: onayı olanları otomatik say, mührü yenileme
            if isinstance(o.get("onay"), dict):
                o["onay"].setdefault("otomatik", False)
        self.klip_yaz(ogeler)
        ag = GovdeAg()
        self.kos(ag, self.ayarlar(otomatik_gizli=True))
        self.kos(ag, self.ayarlar(otomatik_gizli=True), klip_yalniz=set())
        for kimlik in ogeler:
            self.kos(ag, self.ayarlar(otomatik_gizli=True), klip_yalniz={kimlik})
        self.assertEqual((ag.govdeler, ag.instagram_cagrilari(), self.kayitlar()), ([], [], {}))

    def test_bozuk_ayar_dosyasi_klibi_yayinlatmaz_derlemeyi_etkilemez(self):
        self.ayar_yolu.write_text("{bozuk", encoding="utf-8")
        m = f.manifest(f.temel_ogeler())
        self.assertEqual([a["id"] for a in ks.adaylar(m, None)], ["d1"])


class Y2AnahtarKapali(unittest.TestCase, AnahtarDikisi):
    """T-Y2: anahtar kapalıyken okuyucu cevabı oracle ile aynı."""

    def setUp(self):
        self.dikis_kur()

    def olc(self):
        m = f.manifest(f.temel_ogeler())
        satir = {k: {"onay_gecerli": ks.onay_gecerli(o), "yayinda_gecerli": ks.yayinda_gecerli(o),
                     "kalite_gecerli": ks.kalite_gecerli(o), "bul": ks.bul(m, k)} for k, o in sorted(m["ogeler"].items())}
        return {"ogeler": satir, "adaylar": ks.adaylar(m, None),
                "adaylar_klip_kapali": [a["id"] for a in ks.adaylar(m, {"turler": {"klip": False}})],
                "adaylar_derleme_kapali": [a["id"] for a in ks.adaylar(m, {"turler": {"derleme": False}})]}

    def test_kapali_ve_eksik_anahtar_oracle_ile_ayni(self):
        durumlar = {"acikca kapali": KAPALI, "alan yok": {"klip": {}}, "dosya yok": None, "bolum bos": {"buyuk_model": {}}}
        for ad, ayar in durumlar.items():
            with self.subTest(durum=ad):
                self.anahtar(ayar)
                self.assertEqual(json.loads(json.dumps(self.olc())), BEKLENEN)

    def test_anahtar_acilinca_cevap_degisir(self):
        """Dikişin gerçekten okunduğunun kanıtı: aynı manifest, anahtar açık → yalnız kural-4 klipleri ve derleme."""
        self.anahtar(ACIK)
        o = self.olc()
        self.assertEqual({k for k, v in o["ogeler"].items() if v["bul"]}, {"k4", "k4-oto", "d1"})
        self.assertEqual(o["adaylar_klip_kapali"], ["d1"])


SAF_OKUYUCU = r"""
import json, os, pathlib, sys
kok, manifest_yolu, ayar_yolu = sys.argv[1:4]
acilan = []
def kanca(olay, arg):
    if olay == "open" and isinstance(arg[0], (str, bytes, os.PathLike)):
        acilan.append(os.path.abspath(os.fsdecode(arg[0])))
sys.addaudithook(kanca)
sys.path.insert(0, os.path.join(kok, "tools"))
import klip_sosyal as ks
ks.BUYUK_AYAR_YOLU = pathlib.Path(ayar_yolu)
ks.buyuk_simdi = lambda: float(sys.argv[4])
m = ks.yukle(pathlib.Path(manifest_yolu))
cevap = {k: ks.bul(m, k) is not None for k in sorted(m["ogeler"])}
adaylar = [a["id"] for a in ks.adaylar(m, None)]
kaynak = (".py", ".pyc", ".pyd", ".dll", ".pth", ".zip", ".cfg")
veri = sorted({a for a in acilan if not a.lower().endswith(kaynak) and not os.path.isdir(a)})
ureticiler = sorted(ad for ad in sys.modules if ad in ("buyuk_model", "klip_yayin", "klip_otomatik") or ad.startswith("bm_"))
print(json.dumps({"cevap": cevap, "adaylar": adaylar, "veri": veri, "ureticiler": ureticiler}))
"""


class Y3SafOkuyucu(unittest.TestCase):
    """T-Y3: temiz süreç, veri dizini yok, üretici modüller yüklenmez, yalnız manifest ve ayar açılır."""

    def kos(self, ayar, ortam=None):
        with tempfile.TemporaryDirectory() as d:
            d = pathlib.Path(d).resolve()
            (d / "m.json").write_text(json.dumps(f.manifest(f.temel_ogeler())), encoding="utf-8")
            (d / "ayarlar.json").write_text(json.dumps(ayar), encoding="utf-8")
            env = {k: v for k, v in os.environ.items() if not k.startswith("BUYUK_MODEL_")}
            env.update({"BUYUK_MODEL_VERI_DIZINI": str(d / "yok" / "veri"), "PYTHONDONTWRITEBYTECODE": "1", **(ortam or {})})
            r = subprocess.run([sys.executable, "-c", SAF_OKUYUCU, str(KOK), str(d / "m.json"), str(d / "ayarlar.json"), str(f.SIMDI)],
                               capture_output=True, text=True, encoding="utf-8", env=env, timeout=120)
            self.assertEqual(r.returncode, 0, r.stderr[-2000:])
            self.assertFalse((d / "yok").exists(), "okuyucu veri dizini oluşturdu")
            c = json.loads(r.stdout)
            python = os.path.normcase(sys.base_prefix)
            c["veri"] = [("<gecici>/" + pathlib.Path(v).name) if pathlib.Path(v).parent == d else v
                         for v in c["veri"] if not os.path.normcase(v).startswith(python)]
            return c

    def test_acik_modda_uretici_yuklenmez_yalniz_manifest_ve_ayar_acilir(self):
        c = self.kos(ACIK)
        self.assertEqual(c["ureticiler"], [])
        self.assertEqual(c["veri"], ["<gecici>/ayarlar.json", "<gecici>/m.json"])
        self.assertEqual(c["adaylar"], ["k4", "k4-oto", "d1"])

    def test_ortam_degiskeni_cevabi_degistirmez(self):
        for ayar, deger, beklenen in ((KAPALI, "1", ["k-kurtarma4", "k-kurtarma", "k2", "d1"]), (ACIK, "0", ["k4", "k4-oto", "d1"])):
            with self.subTest(ortam=deger):
                self.assertEqual(self.kos(ayar, {"BUYUK_MODEL_KOMIXI": deger})["adaylar"], beklenen)


class Y4ElleKurtarma(unittest.TestCase, AnahtarDikisi):
    """T-Y4: büyük modda elle kurtarma kaydı, kural-4 alanları taşısa da yayınlanamaz."""

    def setUp(self):
        self.dikis_kur()
        self.anahtar(ACIK)

    def test_kural4_alanli_eski_kurtarma_kaydi_yayinlanamaz(self):
        o = f.kurtarma_oge(kural4=True)
        self.assertTrue(o["kalite"]["elle_kurtarma"]["zaman"])
        self.assertIs(ks.kalite_gecerli(o), False)
        self.assertEqual(ks.adaylar(f.manifest({"k-kurtarma4": o}), None), [])

    def test_eski_kurtarma_kaydi_da_buyuk_modda_yayinlanamaz(self):
        o = f.kurtarma_oge()
        o["hesap"] = "klip"
        self.assertIs(ks.kalite_gecerli(o), False)

    def test_kurtarma_alani_gecerli_kayda_ne_ekler_ne_cikarir(self):
        o = f.oge4()
        o["kalite"]["elle_kurtarma"] = {"zaman": "2026-12-01T10:00:00Z", "neden": "x"}
        self.assertIs(ks.kalite_gecerli(o), True)

    def test_okuyucu_kurtarma_alanini_hic_okumaz(self):
        import ast
        agac = ast.parse((KOK / "tools" / "klip_kanit_oku.py").read_text(encoding="utf-8"))
        sabitler = {n.value for n in ast.walk(agac) if isinstance(n, ast.Constant) and isinstance(n.value, str)}
        adlar = {n.attr for n in ast.walk(agac) if isinstance(n, ast.Attribute)} | {n.id for n in ast.walk(agac) if isinstance(n, ast.Name)}
        self.assertNotIn("elle_kurtarma", sabitler | adlar)


class Y5Derleme(unittest.TestCase, AnahtarDikisi):
    """T-Y5: derlemeler iki anahtar konumunda da oracle ile aynı."""

    def setUp(self):
        self.dikis_kur()

    def test_derleme_iki_konumda_da_ayni(self):
        m = f.manifest(f.temel_ogeler())
        for ad, ayar in (("kapali", KAPALI), ("acik", ACIK), ("bozuk", "bozuk")):
            with self.subTest(anahtar=ad):
                if ayar == "bozuk":
                    self.ayar_yolu.write_text("[1,", encoding="utf-8")
                else:
                    self.anahtar(ayar)
                self.assertIs(ks.kalite_gecerli(m["ogeler"]["d1"]), True)
                self.assertEqual(json.loads(json.dumps(ks.bul(m, "d1"))), BEKLENEN["ogeler"]["d1"]["bul"])
                self.assertEqual([a["id"] for a in ks.adaylar(m, {"turler": {"klip": False}})], BEKLENEN["adaylar_klip_kapali"])
                derleme = [a for a in ks.adaylar(m, None) if a["id"] == "d1"]
                self.assertEqual(json.loads(json.dumps(derleme)), [a for a in BEKLENEN["adaylar"] if a["id"] == "d1"])

    def test_derleme_icin_ayar_dosyasi_hic_okunmaz(self):
        self.anahtar(ACIK)
        with mock.patch.object(ks, "buyuk_ayar", side_effect=AssertionError("derleme için ayar okundu")):
            self.assertIs(ks.kalite_gecerli(f.kucuk_oge("derleme", "d1")), True)


if __name__ == "__main__":
    unittest.main()
