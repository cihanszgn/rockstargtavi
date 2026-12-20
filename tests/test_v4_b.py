"""neon-astra v4 adım 6 — engel olayları (`bm_engel`, B1–B3), engel seçimi ve `gunluk_ozet` taban anahtarları.

T-B1, T-B2, T-B3, T-S4b. Bütün durum geçici dizinlerdedir; gerçek veri dizinine dokunulmaz.
Beklenen değerler plandan (TASARIM-v4 §2 B1–B3, §3.5, §4.3, §5.1) gelir, üretim kodundan türetilmez.
"""
import contextlib
import datetime
import json
import os
import pathlib
import re
import subprocess
import sys
import tarfile
import tempfile
import threading
import unittest
from unittest import mock

KOK = pathlib.Path(__file__).resolve().parent.parent
ARACLAR = KOK / "tools"
sys.path.insert(0, str(ARACLAR))

import bm_defter as bd  # noqa: E402
import bm_engel as be  # noqa: E402
import bm_goc as bg  # noqa: E402
import buyuk_model as bm  # noqa: E402
import gunluk_ozet as go  # noqa: E402

IST = datetime.timezone(datetime.timedelta(hours=3))
T0 = datetime.datetime(2026, 12, 19, 12, 0, tzinfo=IST).timestamp()
GUN_SONU = datetime.datetime(2026, 12, 20, 0, 0, tzinfo=IST).timestamp()
SAAT, GUN = 3600, 86400
DIZI = KOK / "tests" / "v4_oracle" / "engel_dizi.py"
ALANLAR = {"surum", "kanal", "oncelik", "hat", "neden", "yazim_ns", "bitis_epoch", "bitis_kaynak", "saglayicilar",
           "butce_siniri"}
TABAN_ALANLARI = {"zaman_utc", "tarih_ist", "hat", "neden", "en_erken_sifirlama", "butce_siniri", "saglayicilar"}
_TABAN = {}


def temiz_ortam():
    return {k: v for k, v in os.environ.items() if not k.startswith("BUYUK_MODEL_")}


def taban_araclari():
    """OFF tabanının (origin/main f6f3cfd56d) `tools/` ağacını git nesnesinden geçici dizine çıkarır."""
    if "d" not in _TABAN:
        d = pathlib.Path(tempfile.mkdtemp(prefix="v4-taban-araclar-"))
        r = subprocess.run(["git", "-C", str(KOK), "archive", "--format=tar", "-o", str(d / "t.tar"), "f6f3cfd56d",
                            "tools"], capture_output=True)
        if r.returncode != 0:
            raise AssertionError(f"başlangıç dalı arşivlenemedi: {r.stderr[-300:]}")
        with tarfile.open(d / "t.tar") as t:
            t.extractall(d)
        _TABAN["d"] = d / "tools"
    return _TABAN["d"]


def tearDownModule():
    import shutil
    if "d" in _TABAN:
        shutil.rmtree(_TABAN["d"].parent, ignore_errors=True)


def dizi_kos(arac_dizini, vd, adimlar):
    with tempfile.TemporaryDirectory() as g:
        gy = pathlib.Path(g) / "gorev.json"
        gy.write_text(json.dumps({"ayar": {}, "adimlar": adimlar}), encoding="utf-8")
        r = subprocess.run([sys.executable, "-B", str(DIZI), str(arac_dizini), str(vd), str(gy)],
                           capture_output=True, text=True, encoding="utf-8", env=temiz_ortam(), timeout=300)
    if r.returncode != 0:
        raise AssertionError(f"engel_dizi çıkış {r.returncode}: {r.stderr[-600:]}")
    return json.loads(r.stdout)


class Temel(unittest.TestCase):
    def setUp(self):
        self._g = tempfile.TemporaryDirectory()
        self.addCleanup(self._g.cleanup)
        self.vd = pathlib.Path(self._g.name) / "bm"
        self.vd.mkdir()
        yigin = contextlib.ExitStack()
        self.addCleanup(yigin.close)
        yigin.enter_context(mock.patch.dict(os.environ, temiz_ortam(), clear=True))
        yigin.enter_context(mock.patch.object(bd, "saat", lambda: T0))
        yigin.enter_context(mock.patch.object(bg, "_surec_listesi", lambda: []))
        yigin.enter_context(mock.patch.object(bg, "_esitleme_kokleri", lambda: []))
        yigin.enter_context(mock.patch.object(bg, "_sabit_surucu_mu", lambda yol: True))
        bd.kayit_sifirla()
        self.addCleanup(bd.kayit_sifirla)

    @property
    def E(self):
        return self.vd / "engeller"

    def yaz(self, simdi=T0, **kw):
        a = {"oncelik": "komixi", "hat": "komixi_klip_incele", "neden": "kota", "bitis_epoch": simdi + SAAT,
             "saglayicilar": {"gemini/neon": {"durum": "kota_soguma"}}, "butce_siniri": False}
        a.update(kw)
        return be.kaydet(veri_dizin=self.vd, simdi=simdi, **a)

    def olaylar(self):
        return sorted(p for p in self.E.glob("*.json")) if self.E.is_dir() else []

    def oku(self, yol):
        return json.loads(yol.read_text(encoding="utf-8"))

    def kur(self):
        bg.kur(self.vd, simdi=T0 - 5, denetim=False)


class TB1Olay(Temel):
    """B1: olayın kanalı, önceliği, hattı ve (şimdi, şimdi + 8 gün] aralığında SONLU bir bitişi vardır."""

    def test_gecerli_bitis_aynen_yazilir_alanlar_tam(self):
        self.assertIsNone(self.yaz())
        (yol,) = self.olaylar()
        self.assertRegex(yol.name, r"^\d+-\d+-[0-9a-z]+\.json$")
        v = self.oku(yol)
        self.assertEqual(set(v), ALANLAR)
        self.assertEqual((v["surum"], v["kanal"], v["oncelik"], v["hat"], v["neden"]),
                         (2, "komixi", "komixi", "komixi_klip_incele", "kota"))
        self.assertEqual(v["bitis_epoch"], T0 + SAAT)
        self.assertEqual(v["bitis_kaynak"], "saglayici")
        self.assertIs(v["butce_siniri"], False)
        self.assertEqual(v["saglayicilar"], {"gemini/neon": {"durum": "kota_soguma"}})
        self.assertEqual(str(v["yazim_ns"]), yol.name.split("-")[0])

    def test_butce_siniri_bitis_kaynagi(self):
        self.yaz(butce_siniri=True, bitis_epoch=GUN_SONU)
        v = self.oku(self.olaylar()[0])
        self.assertEqual((v["bitis_epoch"], v["bitis_kaynak"]), (GUN_SONU, "butce_gun_sonu"))

    def test_gecersiz_bitis_acik_gun_sonuyla_degistirilir(self):
        for i, kotu in enumerate((None, float("nan"), float("inf"), T0, T0 - 1, T0 + 8 * GUN + 1, "yarın", True, -5)):
            with self.subTest(bitis=repr(kotu)):
                self.yaz(bitis_epoch=kotu, hat=f"komixi_{i}")
                v = [self.oku(p) for p in self.olaylar()]
                (v,) = [x for x in v if x["hat"] == f"komixi_{i}"]
                self.assertEqual(v["bitis_epoch"], GUN_SONU)          # null / NaN değil: açık gün sonu
                self.assertEqual(v["bitis_kaynak"], "varsayilan_gun_sonu")

    def test_sekiz_gun_siniri_dahil(self):
        self.yaz(bitis_epoch=T0 + 8 * GUN)
        self.assertEqual(self.oku(self.olaylar()[0])["bitis_epoch"], T0 + 8 * GUN)

    def test_kanal_secimi(self):
        for oncelik, hat, kanal in (("komixi", "izle", "komixi"), (None, "komixi_vod_tara", "komixi"),
                                    ("news", "haber_yaz", "ctrl"), ("voice", "ses", "ctrl"),
                                    ("backfill", "dolgu", "ctrl"), (None, "haber", "ctrl"), ("hepsi", "bakim", "hepsi")):
            with self.subTest(oncelik=oncelik, hat=hat):
                self.yaz(oncelik=oncelik, hat=hat, neden=f"{oncelik}|{hat}")
                (v,) = [x for x in map(self.oku, self.olaylar()) if x["neden"] == f"{oncelik}|{hat}"]
                self.assertEqual(v["kanal"], kanal)

    def test_a12_ortuk_gun_sonu_sonra_ayni_saniyede_saat_ikili_kayit(self):
        """A12: bitişsiz kayıt (gün sonu), ardından aynı saniyede 02:00 bitişli kayıt."""
        t = datetime.datetime(2026, 12, 19, 0, 30, tzinfo=IST).timestamp()
        saat1, saat2, saat3 = (datetime.datetime(2026, 12, 19, s, 0, tzinfo=IST).timestamp() for s in (1, 2, 3))
        self.yaz(simdi=t, bitis_epoch=None, neden="ilk")
        self.yaz(simdi=t + 0.4, bitis_epoch=saat2, neden="ikinci")
        self.assertEqual(be.son_kayit(saat1, veri_dizin=self.vd).neden, "ikinci")
        d = be.kanal_durumu("komixi", saat1, veri_dizin=self.vd)
        self.assertEqual((d["engelli"], d["bitis_epoch"]), (True, GUN_SONU))
        self.assertEqual([k.neden for k in be.aktif(saat3, veri_dizin=self.vd)], ["ilk"])
        self.assertTrue(be.kanal_durumu("komixi", saat3, veri_dizin=self.vd)["engelli"])

    def test_esit_nanosaniyede_son_kayit_dosya_adiyla_belirlenir(self):
        self.yaz(neden="a")
        self.yaz(neden="b")                    # aynı `simdi` -> aynı yazim_ns
        adlar = [p.name for p in self.olaylar()]
        self.assertEqual(len({a.split("-")[0] for a in adlar}), 1)
        son = be.son_kayit(T0 + 1, veri_dizin=self.vd)
        self.assertEqual(son.ad, max(adlar))
        self.assertEqual(son.neden, "b")       # aynı süreçte sonra yazılan, adıyla da sonradır


class TB2Yazim(Temel):
    """B2: olay başına değişmez tek dosya, geçici dosya + atomik yeniden adlandırma; kilit yok, kayıp yok."""

    def test_gecici_dosya_sonra_yeniden_adlandirma_ve_arada_okuma(self):
        asil, gorulen = os.replace, []

        def izle(kaynak, hedef, *a, **k):
            if pathlib.Path(hedef).parent == self.E:
                gorulen.append((pathlib.Path(kaynak).name, pathlib.Path(hedef).exists(),
                                json.loads(pathlib.Path(kaynak).read_text(encoding="utf-8"))["hat"],
                                be.aktif(T0 + 1, veri_dizin=self.vd), be.okunamayanlar(veri_dizin=self.vd)))
            return asil(kaynak, hedef, *a, **k)

        with mock.patch("os.replace", izle):
            self.yaz()
        self.assertEqual(len(gorulen), 1, "olay dosyası yeniden adlandırma ile yerine konmalı")
        ad, hedef_vardi, hat, arada_aktif, arada_bozuk = gorulen[0]
        self.assertTrue(ad.endswith(".tmp"))
        self.assertFalse(hedef_vardi)
        self.assertEqual(hat, "komixi_klip_incele")               # geçici dosya yeniden adlandırılmadan önce tamdır
        self.assertEqual((arada_aktif, arada_bozuk), ([], []))    # yarım dosya okunmaz, bozuk diye de bildirilmez
        self.assertEqual(len(be.aktif(T0 + 1, veri_dizin=self.vd)), 1)

    def test_sol_p2_bekleyen_yazici_digerini_ezmez(self):
        """Sol P2 / A11: ilk yazıcı yerine koymadan hemen önce durur, ikincisi yazar; ikisi de kalır."""
        asil, durdu, birak = os.replace, threading.Event(), threading.Event()

        def bekleten(kaynak, hedef, *a, **k):
            if threading.current_thread().name == "ilk" and pathlib.Path(hedef).parent == self.E:
                durdu.set()
                assert birak.wait(20)
            return asil(kaynak, hedef, *a, **k)

        with mock.patch("os.replace", bekleten):
            ilk = threading.Thread(target=lambda: self.yaz(hat="komixi_ilk"), name="ilk")
            ilk.start()
            self.assertTrue(durdu.wait(20))
            self.yaz(oncelik="news", hat="haber_ikinci", simdi=T0 + 1)      # beklemeden, kilitsiz biter
            self.assertEqual([k.hat for k in be.aktif(T0 + 2, veri_dizin=self.vd)], ["haber_ikinci"])
            birak.set()
            ilk.join(20)
        self.assertEqual(sorted(k.kanal for k in be.aktif(T0 + 2, veri_dizin=self.vd)), ["ctrl", "komixi"])
        self.assertEqual(be.okunamayanlar(veri_dizin=self.vd), [])

    def test_yarim_gecici_dosya_okunmaz(self):
        self.yaz()
        (self.E / "1-1-aa.json.77.88.tmp").write_bytes(b'{"surum": 2, "kan')
        self.assertEqual(len(be.aktif(T0 + 1, veri_dizin=self.vd)), 1)
        self.assertEqual(be.okunamayanlar(veri_dizin=self.vd), [])

    def test_okunamayan_olay_yok_sayilir_ve_bildirilir(self):
        self.yaz()
        iyi = self.oku(self.olaylar()[0])
        kotuler = {
            "5-1-bozuk.json": b"{",
            "5-1-surum.json": json.dumps({**iyi, "surum": 1}).encode(),
            "5-1-eksik.json": json.dumps({k: v for k, v in iyi.items() if k != "bitis_epoch"}).encode(),
            "5-1-kanal.json": json.dumps({**iyi, "kanal": "baska"}).encode(),
            "5-1-nan.json": json.dumps({**iyi, "bitis_epoch": float("nan")}).encode(),
            "5-1-metin.json": json.dumps({**iyi, "bitis_epoch": "yarın"}).encode(),
            "5-1-fazla.json": json.dumps({**iyi, "ek": 1}).encode(),
            "5-1-liste.json": b"[]",
        }
        for ad, ham in kotuler.items():
            (self.E / ad).write_bytes(ham)
        self.assertEqual([k.hat for k in be.aktif(T0 + 1, veri_dizin=self.vd)], ["komixi_klip_incele"])
        self.assertEqual(be.okunamayanlar(veri_dizin=self.vd), sorted(kotuler))
        self.assertTrue(be.kanal_durumu("komixi", T0 + 1, veri_dizin=self.vd)["engelli"])

    def test_yazim_hatasi_yukseltmez_uyari_yoluna_duser_kilit_almaz(self):
        asil = os.replace

        def bozuk(kaynak, hedef, *a, **k):
            if pathlib.Path(hedef).parent == self.E:
                raise OSError(28, "disk dolu")
            return asil(kaynak, hedef, *a, **k)

        with mock.patch("os.replace", bozuk):
            self.assertIsNone(self.yaz(hat="komixi_yazilamayan"))
        self.assertEqual(self.olaylar(), [])
        self.assertEqual([p.name for p in self.vd.rglob("*.tmp")], [])
        self.assertEqual([p.name for p in self.vd.rglob("*.lock")], [])
        satirlar = [json.loads(s) for s in (self.vd / "cagri-gunluk.jsonl").read_text(encoding="utf-8").splitlines()]
        (s,) = [x for x in satirlar if x.get("olay") == "engel_yazilamadi"]
        self.assertEqual((s["hat"], s["hata"]), ("komixi_yazilamayan", "OSError"))

    def test_yazilamayan_olayda_islem_yine_bekler(self):
        """Başarısız olay yazımı: çağıran yine `BuyukModelEngelli` alır (bekleme olayın yazılmasına bağlı değildir)."""
        self.kur()
        asil = os.replace

        def bozuk(kaynak, hedef, *a, **k):
            if pathlib.Path(hedef).parent == self.E:
                raise OSError(28, "disk dolu")
            return asil(kaynak, hedef, *a, **k)

        soguma = mock.patch.object(bm, "saglayici_soguma_bitisi", lambda *a, **k: (T0 + SAAT, "kota panosu"))
        with soguma, mock.patch("os.replace", bozuk):
            with self.assertRaises(bm.BuyukModelEngelli) as c:
                bm.cagir("komixi_klip_incele", "p", veri_dizin=self.vd, simdi=T0, oncelik="komixi")
        self.assertEqual(c.exception.en_erken_sifirlama, "2026-12-19 13:00")
        self.assertEqual(self.olaylar(), [])
        with soguma:                                   # yazılabildiğinde: olay, çağrının önceliği ve bitişiyle
            with self.assertRaises(bm.BuyukModelEngelli):
                bm.cagir("izle", "p", veri_dizin=self.vd, simdi=T0, oncelik="komixi")
        (v,) = map(self.oku, self.olaylar())
        self.assertEqual((v["kanal"], v["oncelik"], v["hat"], v["bitis_epoch"], v["bitis_kaynak"]),
                         ("komixi", "komixi", "izle", T0 + SAAT, "saglayici"))
        self.assertFalse((self.vd / "engelli.json").exists())


class TB3Kanal(Temel):
    """B3: X kanalı, kanalı X ya da `hepsi` olan etkin olayların en büyük bitişine kadar engellidir."""

    def durum(self, kanal, simdi):
        d = be.kanal_durumu(kanal, simdi, veri_dizin=self.vd)
        return d["engelli"], d["bitis_epoch"]

    def test_s7_sonraki_kisa_ilgisiz_engel_komixi_engelini_gizlemez(self):
        self.yaz(bitis_epoch=T0 + 2 * SAAT)                                            # komixi, 14:00
        self.yaz(simdi=T0 + 60, oncelik="news", hat="haber", bitis_epoch=T0 + SAAT)    # ctrl, 13:00 (sonra yazıldı)
        self.assertEqual(self.durum("komixi", T0 + 120), (True, T0 + 2 * SAAT))
        self.assertEqual(self.durum("ctrl", T0 + 120), (True, T0 + SAAT))
        self.assertEqual(self.durum("ctrl", T0 + SAAT), (False, None))
        self.assertEqual(self.durum("komixi", T0 + SAAT), (True, T0 + 2 * SAAT))
        self.assertEqual(be.kanal_durumu("komixi", T0 + 120, veri_dizin=self.vd)["son"].hat, "komixi_klip_incele")

    def test_hepsi_olayi_her_kanali_engeller(self):
        self.yaz(bitis_epoch=T0 + SAAT)
        self.yaz(simdi=T0 + 1, oncelik="hepsi", hat="bakim", bitis_epoch=T0 + 3 * SAAT)
        self.assertEqual(self.durum("komixi", T0 + 2), (True, T0 + 3 * SAAT))
        self.assertEqual(self.durum("ctrl", T0 + 2), (True, T0 + 3 * SAAT))

    def test_tam_bitis_aninda_engel_kalkar(self):
        self.yaz(bitis_epoch=T0 + SAAT)
        self.assertEqual(self.durum("komixi", T0 + SAAT - 0.001), (True, T0 + SAAT))
        self.assertEqual(self.durum("komixi", T0 + SAAT), (False, None))
        self.assertEqual(be.aktif(T0 + SAAT, veri_dizin=self.vd), [])
        self.assertIsNone(be.son_kayit(T0 + SAAT, veri_dizin=self.vd))

    def test_gece_yarisini_asan_engel_ertesi_gun_surer(self):
        t23 = datetime.datetime(2026, 12, 19, 23, 0, tzinfo=IST).timestamp()
        t01, t02 = t23 + 2 * SAAT, t23 + 3 * SAAT
        self.yaz(simdi=t23, bitis_epoch=t02)
        self.assertEqual(self.durum("komixi", t01), (True, t02))
        self.assertEqual(self.durum("komixi", t02), (False, None))

    def test_son_kayit_sayisal_siradadir_metin_degil(self):
        self.E.mkdir()
        for ns in (999, 1000):                       # metin sırasında "999" > "1000"
            (self.E / f"{ns}-1-a.json").write_text(json.dumps({
                "surum": 2, "kanal": "komixi", "oncelik": "komixi", "hat": "komixi_x", "neden": f"ns-{ns}",
                "yazim_ns": ns, "bitis_epoch": T0 + SAAT, "bitis_kaynak": "saglayici", "saglayicilar": {},
                "butce_siniri": False}), encoding="utf-8")
        self.assertEqual(sorted(k.yazim_ns for k in be.aktif(T0, veri_dizin=self.vd)), [999, 1000])
        self.assertEqual(be.son_kayit(T0, veri_dizin=self.vd).neden, "ns-1000")
        self.assertEqual(be.kanal_durumu("komixi", T0, veri_dizin=self.vd)["son"].neden, "ns-1000")

    def test_suresi_dolan_olay_eskiye_tasinir(self):
        self.yaz(bitis_epoch=T0 + SAAT, neden="dolacak")
        (eski,) = self.olaylar()
        ham = eski.read_bytes()
        (self.E / "5-1-bozuk.json").write_bytes(b"{")
        self.yaz(simdi=T0 + SAAT, neden="yeni", bitis_epoch=T0 + 2 * SAAT)
        hedef = self.E / "_eski" / "2026-12" / eski.name
        self.assertEqual(hedef.read_bytes(), ham)
        self.assertFalse(eski.exists())
        self.assertEqual([k.neden for k in be.aktif(T0 + SAAT, veri_dizin=self.vd)], ["yeni"])
        self.assertEqual(be.okunamayanlar(veri_dizin=self.vd), ["5-1-bozuk.json"])    # okunamayan taşınmaz, bildirilir


class Secim(Temel):
    """Geçişten önce başlangıç dalının engel kodu; geçişten sonra aynı seçimle `bm_engel`."""

    def test_gecisten_once_taban_dosyasi_gecisten_sonra_olay(self):
        bm.engelli_kaydet("komixi_x", "n", en_erken_sifirlama="2026-12-19 13:00", veri_dizin=self.vd, simdi=T0)
        self.assertTrue((self.vd / "engelli.json").exists())
        self.assertFalse(self.E.exists())
        (self.vd / "engelli.json").unlink()
        self.kur()
        bm.engelli_kaydet("komixi_x", "n", en_erken_sifirlama="2026-12-19 13:00", veri_dizin=self.vd, simdi=T0)
        self.assertFalse((self.vd / "engelli.json").exists())
        (v,) = map(self.oku, self.olaylar())
        self.assertEqual((v["kanal"], v["bitis_epoch"], v["oncelik"]), ("komixi", T0 + SAAT, None))
        with mock.patch("time.time", lambda: T0 + 60):
            e = bm.engelli_oku(self.vd)
        self.assertEqual(set(e), TABAN_ALANLARI)
        self.assertEqual((e["hat"], e["en_erken_sifirlama"], e["tarih_ist"], e["zaman_utc"]),
                         ("komixi_x", "2026-12-19 13:00", "2026-12-19", "2026-12-19T09:00:00Z"))
        with mock.patch("time.time", lambda: T0 + SAAT):
            self.assertIsNone(bm.engelli_oku(self.vd))

    def test_eski_engelli_json_gecis_sirasinda_bir_kez_aktarilir(self):
        bm.engelli_kaydet("komixi_x", "eski", en_erken_sifirlama="2026-12-19 15:00", veri_dizin=self.vd, simdi=T0 - 600)
        ham = (self.vd / "engelli.json").read_bytes()
        self.kur()
        self.kur()                                                     # yinelenen geçiş ikinci kez aktarmaz
        self.assertEqual(len(self.olaylar()), 1)
        (v,) = map(self.oku, self.olaylar())
        self.assertEqual((v["hat"], v["neden"], v["kanal"], v["bitis_epoch"], v["bitis_kaynak"]),
                         ("komixi_x", "eski", "komixi", T0 + 3 * SAAT, "saglayici"))
        self.assertEqual(v["yazim_ns"], int((T0 - 600) * 1e9))
        self.assertEqual((self.vd / "engelli.json").read_bytes(), ham)  # eski dosya yerinde kalır, artık okunmaz

    def test_eski_kayit_bitissizse_kendi_gununun_sonu_suresi_dolmussa_aktarilmaz(self):
        bm.engelli_kaydet("haber", "bitissiz", veri_dizin=self.vd, simdi=T0 - 600)
        self.kur()
        (v,) = map(self.oku, self.olaylar())
        self.assertEqual((v["kanal"], v["bitis_epoch"], v["bitis_kaynak"]), ("ctrl", GUN_SONU, "varsayilan_gun_sonu"))
        with tempfile.TemporaryDirectory() as g:
            self.vd = pathlib.Path(g)
            bm.engelli_kaydet("haber", "dünkü", veri_dizin=self.vd, simdi=T0 - GUN)       # gün sonu geçti
            self.kur()
            self.assertEqual(self.olaylar(), [])
            (self.vd / "engelli.json").write_text("{", encoding="utf-8")                  # okunamayan eski dosya
            self.kur()
            self.assertEqual(self.olaylar(), [])

    def ozet(self, vd, simdi):
        return go.ozet_hesapla(simdi=datetime.datetime.fromtimestamp(simdi, IST), veri_dizin=vd, gonderilenler={},
                               klipler={}, videolar={}, icerik={}, ayarlar={}, yayin_durum={})

    def test_d2_ozet_gecisten_sonra_taban_anahtarlariyla_ayni(self):
        with tempfile.TemporaryDirectory() as g:
            taban_vd = pathlib.Path(g)
            bm.engelli_kaydet("komixi_klip_incele", "Neon+Astra kota dolu", en_erken_sifirlama="2026-12-19 14:00",
                              saglayicilar={"a": {"durum": "kota"}}, veri_dizin=taban_vd, simdi=T0)
            taban = self.ozet(taban_vd, T0 + 60)
        self.kur()
        bm.engelli_kaydet("komixi_klip_incele", "Neon+Astra kota dolu", en_erken_sifirlama="2026-12-19 14:00",
                          saglayicilar={"a": {"durum": "kota"}}, veri_dizin=self.vd, simdi=T0, oncelik="komixi")
        aday = self.ozet(self.vd, T0 + 60)
        self.assertEqual(set(aday), set(taban))
        self.assertEqual(aday["engelli"], taban["engelli"])
        self.assertEqual(set(aday["engelli"]), TABAN_ALANLARI)
        self.assertEqual(aday["kanallar"][0], taban["kanallar"][0])
        self.assertEqual(aday["kanallar"][0]["neden"], "büyük model engelli (sıfırlanma: 2026-12-19 14:00)")
        self.assertEqual({k: v for k, v in aday.items() if k != "kanallar"},
                         {k: v for k, v in taban.items() if k != "kanallar"})
        self.assertIn("Engelli: Neon+Astra kota dolu (sıfırlanma: 2026-12-19 14:00)", go.ozet_metni(aday))


class TS4bTabanlaEsit(unittest.TestCase):
    """T-S4b: engel kararları başlangıç dalıyla aynıdır; yalnız R9 / S7 / A12'nin düzeltilmiş cevapları ayrılır."""

    KOMIXI, CTRL = "Komixi YT Shorts", "CTRL IG Kartlar"
    ENGEL = "büyük model engelli (sıfırlanma: {})"

    def ikisi(self, adimlar):
        with tempfile.TemporaryDirectory() as g:
            taban = dizi_kos(taban_araclari(), pathlib.Path(g), adimlar)
        with tempfile.TemporaryDirectory() as g:
            aday = dizi_kos(ARACLAR, pathlib.Path(g), [["kur", T0 - 5]] + adimlar)[1:]
        return taban[-1][1], aday[-1][1]

    def test_ayni_gun_komixi_engeli_ayni_cevap(self):
        taban, aday = self.ikisi([["kaydet", "komixi_klip_incele", "kota", "2026-12-19 14:00", False, T0, "komixi"],
                                  ["ozet", T0 + 60]])
        self.assertEqual(aday["anahtarlar"], taban["anahtarlar"])
        self.assertEqual(aday["engelli"], taban["engelli"])
        self.assertEqual(aday["engelli"]["en_erken_sifirlama"], "2026-12-19 14:00")
        self.assertEqual(aday["nedenler"][self.KOMIXI], taban["nedenler"][self.KOMIXI])
        self.assertEqual(aday["nedenler"][self.KOMIXI], self.ENGEL.format("2026-12-19 14:00"))
        # onaylı sapma (R9, kanal): taban komixi engelini CTRL satırlarında da gösterir; B3'te CTRL yalnız kendi olayını görür
        self.assertEqual(taban["nedenler"][self.CTRL], self.ENGEL.format("2026-12-19 14:00"))
        self.assertNotIn("engelli", aday["nedenler"][self.CTRL])

    def test_ayni_gun_butce_engeli_ctrl_ayni_cevap(self):
        taban, aday = self.ikisi([["kaydet", "haber_yaz", "bütçe", "2026-12-20 00:00", True, T0, "news"],
                                  ["ozet", T0 + 60]])
        self.assertEqual(aday, taban)
        self.assertIs(aday["engelli"]["butce_siniri"], True)
        self.assertEqual(aday["nedenler"][self.CTRL], self.ENGEL.format("2026-12-20 00:00"))
        self.assertNotIn("engelli", aday["nedenler"][self.KOMIXI])

    def test_engel_yokken_ayni_cevap(self):
        taban, aday = self.ikisi([["ozet", T0]])
        self.assertEqual(aday, taban)
        self.assertIsNone(aday["engelli"])

    def test_onayli_sapma_r9_gece_yarisi(self):
        t23 = T0 + 11 * SAAT
        taban, aday = self.ikisi([["kaydet", "komixi_klip_incele", "kota", "2026-12-20 02:00", False, t23, "komixi"],
                                  ["ozet", t23 + 2 * SAAT]])
        self.assertIsNone(taban["engelli"])                       # taban: gün değişince engel kaybolur (R9)
        self.assertEqual(aday["engelli"]["en_erken_sifirlama"], "2026-12-20 02:00")
        self.assertEqual(aday["nedenler"][self.KOMIXI], self.ENGEL.format("2026-12-20 02:00"))

    def test_onayli_sapma_a12_bitissiz_kayit_acik_gun_sonu(self):
        taban, aday = self.ikisi([["kaydet", "komixi_klip_incele", "kota", None, False, T0, "komixi"],
                                  ["ozet", T0 + 60]])
        self.assertEqual(taban["nedenler"][self.KOMIXI], self.ENGEL.format("?"))
        self.assertEqual(aday["nedenler"][self.KOMIXI], self.ENGEL.format("2026-12-20 00:00"))
        self.assertEqual({k: v for k, v in aday["engelli"].items() if k != "en_erken_sifirlama"},
                         {k: v for k, v in taban["engelli"].items() if k != "en_erken_sifirlama"})

    def test_onayli_sapma_s7_kanal_basina(self):
        taban, aday = self.ikisi([["kaydet", "komixi_klip_incele", "kota", "2026-12-19 16:00", False, T0, "komixi"],
                                  ["kaydet", "haber_yaz", "kota", "2026-12-19 13:00", False, T0 + 60, "news"],
                                  ["ozet", T0 + 120]])
        self.assertNotIn("engelli", taban["nedenler"][self.KOMIXI])      # taban: sonraki kayıt komixi engelini ezer
        self.assertEqual(aday["nedenler"][self.KOMIXI], self.ENGEL.format("2026-12-19 16:00"))
        self.assertEqual(aday["nedenler"][self.CTRL], taban["nedenler"][self.CTRL])
        self.assertEqual(aday["nedenler"][self.CTRL], self.ENGEL.format("2026-12-19 13:00"))
        self.assertEqual(aday["engelli"], taban["engelli"])               # "son kayıt" ikisinde de sonra yazılandır


if __name__ == "__main__":
    unittest.main()
