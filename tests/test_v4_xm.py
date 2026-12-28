"""neon-astra v4 adım 8 — T-X1…T-X6, T-M9 (yükleme satırları), T-race (yükleme satırı), B1 (T-X4f), B3 (T-X5f).

Manifest yazıcısı, uzak yayın ve YouTube niyet/uzlaştırma bağlantısı. Gerçek `klip_manifest`, gerçek `klip_sosyal`
yazıcıları ve gerçek `sosyal_yayinla.calistir`; yalnız ağ, uzak sunucu ve git deposu sahtedir (ssh, yükleme, model yok).
"""
import ast
import copy
import hashlib
import json
import pathlib
import sys
import tempfile
import unittest
from unittest import mock

KOK = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(KOK / "tools"))
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import bm_anlik as ba  # noqa: E402
import bm_depo  # noqa: E402
import bm_sonuc as bs  # noqa: E402
import klip_kanit_oku as ko  # noqa: E402
import klip_manifest as km  # noqa: E402
import klip_sosyal as ks  # noqa: E402
import sosyal_yayinla as sy  # noqa: E402
import test_klip_yayin as tky  # noqa: E402
import test_sosyal_yayinla as tsy  # noqa: E402
import v4_fikstur as f  # noqa: E402
from test_v4_k import _sil  # noqa: E402
from test_v4_y import ACIK, KAPALI, SIMDI_DT, AnahtarDikisi, GovdeAg, _geri_cekilmis  # noqa: E402

BAYT, BAYT_B = b"v4-son-mp4", b"V4-SON-MP4"          # eşit uzunluk; sha256(BAYT) == f.D
TUREV = {"mp4_720": b"v4-720", "mp4_540": b"v4-540", "kapak": b"v4-kapak"}
ZAMAN = "2026-12-19T11:00:00Z"
K = "k4|klip|youtube|short"


def sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def ad(rol: str, ozet: str, oge_id: str = "k4") -> str:
    return f"{oge_id}-{rol}-{ozet[:32]}." + ("jpg" if rol == "kapak" else "mp4")


def onaysiz_yayin(o: dict) -> dict:
    o.pop("yayinda")
    return o


def yeniden_onay(o: dict) -> dict:
    """Geri çekip AYNI baytları yeniden onaylama: yeni nesil, yeni mühür, aynı `onay.ozet`."""
    o["onay"]["nesil"] += 1
    return f.onay_muhurle(o)


class SahteUzak:
    """Medya sunucusu: ad → bayt. `ozet/gonder/bagla/sil` dışında yetenek yok (bagla = `ln`: ad varsa başarısız)."""

    def __init__(self):
        self.d, self.gonderimler, self.kanca, self.boz = {}, [], None, False

    def ozet(self, ad_):
        return sha(self.d[ad_]) if ad_ in self.d else None

    def gonder(self, yerel, ad_):
        self.gonderimler.append(ad_)
        v = pathlib.Path(yerel).read_bytes()
        if self.kanca:
            self.kanca(ad_, v)
        self.d[ad_] = v[:-1] + b"?" if self.boz else v

    def bagla(self, gecici, ad_):
        if ad_ in self.d:
            return False
        self.d[ad_] = self.d[gecici]
        return True

    def sil(self, ad_):
        self.d.pop(ad_, None)

    def son_adlar(self):
        return sorted(a for a in self.d if ".yukleniyor-" not in a)


class _Taban(unittest.TestCase, AnahtarDikisi):
    def setUp(self):
        self.dikis_kur()
        self.anahtar(ACIK)
        self.tmp = pathlib.Path(tempfile.mkdtemp(prefix="v4xm-"))
        self.addCleanup(_sil, self.tmp)
        y = mock.patch.object(ba, "_bos_alan", lambda kok: 1 << 50)
        y.start()
        self.addCleanup(y.stop)
        self.yol = self.tmp / "data" / "klipler.json"
        self.yol.parent.mkdir()
        self.canli = self.tmp / "canli.mp4"
        self.canli.write_bytes(BAYT)
        s = ba.al(self.canli, kok=self.tmp / "depo")
        self.assertIs(s.durum, bs.Durum.TAMAM, s.neden)
        self.anlik, self.uzak, self.turev = s.deger, SahteUzak(), dict(TUREV)
        self.ff_kanca = None

    def yaz(self, ogeler, rev=5):
        self.yol.write_bytes(ks.e_json({**f.manifest(ogeler), "rev": rev}).encode("utf-8"))

    def disk(self):
        return json.loads(self.yol.read_text(encoding="utf-8"))

    def oge(self, kimlik="k4"):
        return self.disk()["ogeler"][kimlik]

    def ff(self, rol, kaynak, hedef):
        self.ff_cagri = getattr(self, "ff_cagri", 0) + 1
        if self.ff_kanca and self.ff_cagri == 2:      # "ikinci dosya hazırlandıktan sonra dur"
            self.ff_kanca()
        pathlib.Path(hedef).write_bytes(self.turev[rol])

    def yayinla(self, **ek):
        self.ff_cagri = 0
        return km.yayinla("k4", self.anlik, self.canli, self.ff, self.uzak, yol=self.yol, kok=self.tmp / "yuklenecek",
                          sure=40.0, simdi=f.SIMDI, zaman=ZAMAN, **ek)

    def degistir(self, fn, kimlik="k4"):
        km.guncelle(kimlik, lambda o: (fn(o), None), yol=self.yol)


class X1Yazici(_Taban):
    def test_t_x1_eski_rev_tam_yazim_reddedilir_ilgisiz_degisiklik_korunur(self):
        self.yaz({"k4": onaysiz_yayin(f.oge4()), "diger": f.kucuk_oge(kimlik="diger")})
        eski = ks.yukle(self.yol)                      # bayat tam-dosya yazıcısının elindeki kopya
        self.assertEqual(eski.get("rev"), 5)
        s = self.yayinla()
        self.assertIs(s.durum, bs.Durum.TAMAM, s.neden)
        self.degistir(lambda o: {**o, "sure": 41.0}, "diger")
        eski["ogeler"]["k4"]["sure"] = 1.0
        with self.assertRaises(km.ManifestDegisti):
            ks.kaydet(eski, self.yol)
        d = self.disk()
        self.assertEqual((d["rev"], d["ogeler"]["diger"]["sure"], d["ogeler"]["k4"]["sure"]), (7, 41.0, 40.0))
        self.assertEqual(ko.yayin_gecerli(d["ogeler"]["k4"], ACIK, f.SIMDI), ko.Karar(True, ""))

    def test_t_x1_guncel_rev_tam_yazim_kabul_edilir_ve_rev_artar(self):
        self.yaz({"k4": f.oge4()})
        m = ks.yukle(self.yol)
        m["ogeler"]["k4"]["sure"] = 39.0
        ks.kaydet(m, self.yol)
        self.assertEqual((self.disk()["rev"], self.oge()["sure"], m["rev"]), (6, 39.0, 6))

    def test_t_x1_baglanti_kilit_altinda_tek_ogeyi_degistirir(self):
        self.yaz({"k4": f.oge4(), "diger": f.kucuk_oge(kimlik="diger")})
        once = self.disk()
        self.assertIs(ks.baglanti_yaz(self.yol, "k4", "youtube", "https://youtu.be/a"), True)
        d = self.disk()
        self.assertEqual(d["rev"], 6)                                    # M-42: kilitsiz eski yol rev'i artırmaz
        once["ogeler"]["k4"]["youtube"], once["rev"] = "https://youtu.be/a", 6
        self.assertEqual(d, once)
        ham = self.yol.read_bytes()
        with bm_depo.kilit(bm_depo.kilit_yolu(self.yol), 1.0), mock.patch.object(km, "BEKLE_SN", 0.2):
            self.assertIs(ks.baglanti_yaz(self.yol, "k4", "youtube", "https://youtu.be/b"), False)   # M-42
        self.assertEqual(self.yol.read_bytes(), ham)
        self.assertIs(ks.baglanti_yaz(self.yol, "yok", "youtube", "https://youtu.be/a"), False)
        self.assertIs(ks.baglanti_yaz(self.yol, "k4", "youtube", "http://acik"), False)
        self.assertEqual(self.yol.read_bytes(), ham)

    def test_t_x1_bozuk_manifest_hata_verir_bos_manifest_sayilmaz_ve_ezilmez(self):
        for ham in (b"{bozuk", b'{"surum": 1, "taban": "x", "ogeler": {}}', b'{"surum":1,"taban":"https://a/","ogeler":{},"rev":"1"}'):
            with self.subTest(ham=ham):
                self.yol.write_bytes(ham)
                with self.assertRaises(ko.ManifestBozuk):
                    ks.yukle(self.yol)
                with self.assertRaises(bm_depo.DepoBozuk):
                    ks.kaydet(f.manifest({"k4": f.oge4()}), self.yol)
                self.assertIs(ks.baglanti_yaz(self.yol, "k4", "youtube", "https://youtu.be/a"), False)
                self.assertEqual(self.yol.read_bytes(), ham)

    def test_t_x1_anahtar_kapaliyken_yazicilar_bugunku_baytlari_uretir(self):
        for ayar in (KAPALI, None):
            with self.subTest(ayar=ayar):
                self.anahtar(ayar)
                self.yol.unlink(missing_ok=True)
                m = f.manifest({"k2": f.kucuk_oge()})
                ks.kaydet(m, self.yol)
                self.assertEqual(self.yol.read_bytes().replace(b"\r\n", b"\n"), ks.e_json(m).encode("utf-8"))
                self.assertNotIn("rev", self.disk())
                self.assertIs(ks.baglanti_yaz(self.yol, "k2", "youtube", "https://youtu.be/a"), True)
                self.assertNotIn("rev", self.disk())
                self.yol.write_bytes(b"{bozuk")
                self.assertEqual(ks.yukle(self.yol), ks.bos_manifest())

    def test_t_x1s_manifest_dosyasina_yalniz_iki_dallanan_yazici_yazar(self):
        yazma = {"write_text", "write_bytes", "replace", "rename"}

        def yazan_islevler(kaynak, isaret=None):
            agac, bulunan = ast.parse(kaynak), {}
            for dugum in ast.walk(agac):
                if not isinstance(dugum, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    continue
                for c in ast.walk(dugum):
                    if isinstance(c, ast.Call) and isinstance(c.func, ast.Attribute) and c.func.attr in yazma:
                        parca = ast.get_source_segment(kaynak, c) or ""
                        if c.func.attr in ("replace", "rename") and not isinstance(c.func.value, (ast.Name, ast.Attribute)):
                            continue
                        if isaret is None or any(i in parca for i in isaret):
                            bulunan.setdefault(dugum.name, dugum)
            return bulunan

        ks_kaynak = (KOK / "tools" / "klip_sosyal.py").read_text(encoding="utf-8")
        ks_yazan = {a: d for a, d in yazan_islevler(ks_kaynak).items()
                    if any(i in (ast.get_source_segment(ks_kaynak, d) or "") for i in ("e_json(", "yol"))
                    and a not in ("kucuk",)}
        ks_yazan = {a: d for a, d in ks_yazan.items() if "e_json(" in ast.get_source_segment(ks_kaynak, d)}
        self.assertEqual(sorted(ks_yazan), ["baglanti_yaz", "kaydet"])
        for a, d in ks_yazan.items():
            govde = ast.get_source_segment(ks_kaynak, d)
            dal, ilk_yazma = govde.find("klip_manifest."), min(govde.find("." + y + "(") % (10 ** 9) for y in yazma if "." + y + "(" in govde)
            self.assertTrue(0 <= dal < ilk_yazma, f"{a}: büyük mod dalı ilk doğrudan yazmadan önce gelmeli")
            self.assertIn("_buyuk_mod(", govde[:dal], a)
        isaret = ("klip_yolu", "ks.MANIFEST_YOLU", "klipler.json", "manifest_yolu()")
        for p in sorted((KOK / "tools").glob("*.py")):
            if p.name in ("klip_manifest.py", "klip_sosyal.py"):
                continue
            kaynak = p.read_text(encoding="utf-8")
            dogrudan = [a for a, d in yazan_islevler(kaynak, isaret).items()]
            self.assertEqual(dogrudan, [], f"{p.name}: klipler.json'a doğrudan yazan işlev")

    def test_t_x1r_reddedilen_itme_cekilip_yeniden_uygulanir_iki_degisiklik_de_kalir(self):
        self.yaz({"k4": f.oge4(), "diger": f.kucuk_oge(kimlik="diger")})
        uzak_hal = self.disk()
        uzak_hal["ogeler"]["diger"]["sure"], uzak_hal["rev"] = 41.0, 6      # başka makinenin ittiği değişiklik
        test = self

        class Depo:
            itme, cekme, itilen = 0, 0, None

            def it(self):
                self.itme += 1
                if self.itme == 1:
                    return False                     # zorlamasız itme reddedildi
                self.itilen = test.disk()
                return True

            def cek(self):
                self.cekme += 1
                test.yol.write_bytes(ks.e_json(uzak_hal).encode("utf-8"))

        depo = Depo()
        s = km.geri_bagla(self.yol, "k4", "youtube", "https://youtu.be/a", depo, niyet=ko.niyet_kimligi(f.oge4()))
        self.assertIs(s.durum, bs.Durum.TAMAM, s.neden)
        self.assertEqual((depo.itme, depo.cekme), (2, 1))
        self.assertEqual((depo.itilen["ogeler"]["k4"]["youtube"], depo.itilen["ogeler"]["diger"]["sure"]), ("https://youtu.be/a", 41.0))

        class Kapali(Depo):
            def it(self):
                self.itme += 1
                return False

        k = Kapali()
        s = km.geri_bagla(self.yol, "k4", "youtube", "https://youtu.be/b", k, niyet=ko.niyet_kimligi(f.oge4()))
        self.assertEqual((s.durum, s.neden, k.itme), (bs.Durum.GECICI, "itme_reddedildi", 3))


class X2Tamamlama(_Taban):
    def setUp(self):
        super().setUp()
        self.yaz({"k4": onaysiz_yayin(f.oge4())})

    def test_tam_akis_gecerli_yayinda_kaydi_yazar(self):
        s = self.yayinla()
        self.assertIs(s.durum, bs.Durum.TAMAM, s.neden)
        adlar = {"mp4_1080": ad("mp4_1080", f.D), "mp4_720": ad("mp4_720", f.D720), "mp4_540": ad("mp4_540", f.D540),
                 "kapak": ad("kapak", f.DK)}
        self.assertEqual(self.oge()["yayinda"], {
            "zaman": ZAMAN, "yuklenen_ozet": "ozet1", "sure": 40.0, "video_sha256": f.D, **adlar, "medya_sha256": f.D,
            "onay_nesil": 1, "hesap": "klip", "boyut": len(BAYT),
            "dosyalar": {adlar["mp4_1080"]: f.D, adlar["mp4_720"]: f.D720, adlar["mp4_540"]: f.D540, adlar["kapak"]: f.DK}})
        self.assertEqual(self.disk()["rev"], 6)
        self.assertEqual(ko.yayin_gecerli(self.oge(), ACIK, f.SIMDI), ko.Karar(True, ""))
        self.assertEqual({a: sha(v) for a, v in self.uzak.d.items()}, self.oge()["yayinda"]["dosyalar"])
        self.assertEqual(list((self.tmp / "yuklenecek").iterdir()), [])

    def _reddedilir(self, kanca, neden):
        self.ff_kanca = kanca
        s = self.yayinla()
        self.assertEqual((s.durum, s.neden), (bs.Durum.GECICI, neden))
        self.assertNotIn("yayinda", self.oge())
        self.assertEqual(s.deger, {"sahipsiz_dosyalar": self.uzak.son_adlar()})   # yetim dosyalar listelenir
        self.assertEqual(len(self.uzak.son_adlar()), 4)
        return s

    def test_t_x2a_hazirliktan_sonra_geri_cekme_yayinda_yazdirmaz(self):
        self._reddedilir(lambda: self.degistir(_geri_cekilmis), "geri_cekildi")
        self.assertIs(self.oge().get("otomatik_red"), True)             # M-35: bayat kopya geri çekmeyi ezmez
        self.assertNotIn("onay", self.oge())

    def test_t_x2b_ozet_ayni_kalirken_metin_degisirse_yazilmaz(self):
        def metin(o):
            o["metin"]["baslik"] = "Baska baslik | Eray"
            return o
        self._reddedilir(lambda: self.degistir(metin), "onay_degisti")   # M-41
        self.assertEqual(self.oge()["onay"]["ozet"], "ozet1")

    def test_t_x2c_gizlilik_degisirse_yazilmaz(self):
        def gizli(o):
            o["onay"]["gizli"] = False
            return o
        self._reddedilir(lambda: self.degistir(gizli), "onay_degisti")   # M-41

    def test_t_x2d_geri_cekip_ayni_baytlari_yeniden_onaylama_eski_nesle_kayit_yazdirmaz(self):
        self._reddedilir(lambda: self.degistir(yeniden_onay), "onay_degisti")   # M-41: özet aynı, nesil 2
        self.assertEqual((self.oge()["onay"]["nesil"], self.oge()["onay"]["ozet"]), (2, "ozet1"))

    def test_t_x2_anahtar_kapanirsa_ve_canli_dosya_degisirse_yazilmaz(self):
        self._reddedilir(lambda: self.anahtar(KAPALI), "anahtar")
        self.anahtar(ACIK)
        self._reddedilir(lambda: self.canli.write_bytes(BAYT_B), "canli_degisti")

    def test_t_x2e_tamamlamadan_hemen_sonra_olum_gecerli_durum_birakir(self):
        with mock.patch.object(km, "_temizle", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            self.yayinla()
        self.assertEqual(ko.yayin_gecerli(self.oge(), ACIK, f.SIMDI), ko.Karar(True, ""))
        once, gonderim = self.oge(), len(self.uzak.gonderimler)
        s = self.yayinla()                                                # yeniden koşu: aynı adlar, yeniden aktarım yok
        self.assertIs(s.durum, bs.Durum.TAMAM, s.neden)
        self.assertEqual((self.oge(), len(self.uzak.gonderimler)), (once, gonderim))

    def test_t_race_yukleme_satiri_canli_yol_degisse_de_anlik_baytlari_gider(self):
        self.canli.write_bytes(BAYT_B)                                    # anlık alındıktan sonra eşit uzunlukta B
        s = self.yayinla()
        self.assertEqual({sha(v) for a, v in self.uzak.d.items() if "-mp4_1080-" in a}, {f.D})   # M-23
        self.assertEqual((s.durum, s.neden), (bs.Durum.GECICI, "canli_degisti"))
        self.assertNotIn("yayinda", self.oge())

    def test_t_m9_yukleme_dosyalarinin_hepsi_anliktan_turer(self):
        h = km.hazirla("k4", self.anlik, self.ff, kok=self.tmp / "yuklenecek")
        self.assertEqual(h.dosyalar, {"mp4_1080": (ad("mp4_1080", f.D), f.D), "mp4_720": (ad("mp4_720", f.D720), f.D720),
                                      "mp4_540": (ad("mp4_540", f.D540), f.D540), "kapak": (ad("kapak", f.DK), f.DK)})
        self.assertEqual((h.dizin / h.dosyalar["mp4_1080"][0]).read_bytes(), BAYT)
        self.assertEqual(sorted(h.kenarlar, key=lambda k: k["tur"]), sorted(
            ({"tur": r, "sha256": o, "ebeveyn_sha256": self.anlik.sha256, "donusum": "yukleme_" + r, "donusum_surumu": 1}
             for r, o in (("mp4_720", f.D720), ("mp4_540", f.D540), ("kapak", f.DK))), key=lambda k: k["tur"]))
        self.assertEqual(h.dizin.parent, self.tmp / "yuklenecek")
        self.assertRegex(h.dizin.name, r"^k4-" + f.D[:12] + r"-\d+-[0-9a-f]+$")

    def test_t_m9_ham_donusturucu_1080i_bozarsa_hazirlik_durur(self):
        def bozan(rol, kaynak, hedef):
            pathlib.Path(kaynak).write_bytes(BAYT_B)
            pathlib.Path(hedef).write_bytes(TUREV[rol])
        with self.assertRaises(ba.AnlikBozuldu):
            km.hazirla("k4", self.anlik, bozan, kok=self.tmp / "yuklenecek")


class X3Uzak(_Taban):
    def hazir(self):
        return km.hazirla("k4", self.anlik, self.ff, kok=self.tmp / "yuklenecek")

    def test_t_x3a_ayni_rolun_iki_aktarimi_tek_ada_varir(self):
        h, son = self.hazir(), ad("mp4_720", f.D720)

        def yarisan(gecici_ad, veri):                 # öteki aktarım araya girip adı bağladı
            if gecici_ad.startswith(son):
                self.uzak.d[son] = TUREV["mp4_720"]
        self.uzak.kanca = yarisan
        s = km.uzaga_yayinla(h, self.uzak)
        self.assertIs(s.durum, bs.Durum.TAMAM, s.neden)
        self.assertEqual(s.deger, {a: o for a, o in h.dosyalar.values()})
        self.assertEqual(sorted(self.uzak.d), sorted(s.deger))            # geçici ad kalmadı

    def test_t_x3a_dolu_ad_farkli_ozetle_asla_ezilmez(self):
        h, son = self.hazir(), ad("mp4_720", f.D720)
        self.uzak.d[son] = b"baska-icerik"
        s = km.uzaga_yayinla(h, self.uzak)
        self.assertEqual((s.durum, s.neden), (bs.Durum.GECICI, "uzak_ad_dolu"))
        self.assertEqual(self.uzak.d[son], b"baska-icerik")              # M-44
        self.assertNotIn(son, self.uzak.gonderimler)
        self.assertNotIn("yayinda", self._yayin_dener())

    def _yayin_dener(self):
        self.yaz({"k4": onaysiz_yayin(f.oge4())})
        s = self.yayinla()
        self.assertIs(s.durum, bs.Durum.GECICI)
        return self.oge()

    def test_t_x3b_aktarim_ortasinda_cokme_sonra_yeniden_deneme(self):
        h, sayac = self.hazir(), []

        def cok(gecici_ad, veri):
            sayac.append(gecici_ad)
            if len(sayac) == 2:
                self.uzak.d[gecici_ad] = veri[:3]     # yarım dosya uzakta kaldı
                raise OSError("bağlantı koptu")
        self.uzak.kanca = cok
        s = km.uzaga_yayinla(h, self.uzak)
        self.assertEqual((s.durum, s.neden), (bs.Durum.GECICI, "aktarim"))
        self.assertEqual(len(self.uzak.son_adlar()), 1)                  # yarım dosya hiçbir son ada bağlanmadı
        self.uzak.kanca = None
        s = km.uzaga_yayinla(h, self.uzak)
        self.assertIs(s.durum, bs.Durum.TAMAM, s.neden)
        self.assertEqual({a: sha(self.uzak.d[a]) for a in self.uzak.son_adlar()}, {a: o for a, o in h.dosyalar.values()})

    def test_t_x3c_degisen_turev_yeni_ad_alir_eski_ad_dokunulmaz(self):
        s1 = km.uzaga_yayinla(self.hazir(), self.uzak)
        self.turev["mp4_720"] = b"v4-720-yeni"
        s2 = km.uzaga_yayinla(self.hazir(), self.uzak)
        yeni = ad("mp4_720", sha(b"v4-720-yeni"))
        self.assertEqual((s1.durum, s2.durum), (bs.Durum.TAMAM, bs.Durum.TAMAM))
        self.assertEqual(set(s2.deger) - set(s1.deger), {yeni})
        self.assertEqual((self.uzak.d[ad("mp4_720", f.D720)], self.uzak.d[yeni]), (b"v4-720", b"v4-720-yeni"))
        self.assertEqual(self.uzak.gonderimler.count(ad("mp4_1080", f.D)), 0)
        self.assertEqual(len(self.uzak.gonderimler), 5)                  # ikinci turda yalnız değişen dosya aktarıldı

    def test_t_x3d_uzak_ozet_tutmazsa_ad_baglanmaz_yayinda_yazilmaz(self):
        self.uzak.boz = True
        o = self._yayin_dener()
        self.assertNotIn("yayinda", o)
        self.assertEqual(self.uzak.d, {})                                # son ad yok, geçici silindi
        s = km.uzaga_yayinla(self.hazir(), self.uzak)
        self.assertEqual((s.durum, s.neden), (bs.Durum.GECICI, "uzak_ozet"))


# ---------------------------------------------------------------- gönderici: gerçek sosyal_yayinla.calistir
class OturumAg(GovdeAg):
    """Yükleme oturumlarını ayrı ayrı sayar: hangi oturuma kaç bayt gitti, hangi oturum yalnız sorgulandı."""

    def __init__(self, bayt=BAYT):
        super().__init__()
        self.bayt, self.oturumlar, self.sorgu_yaniti, self.sorgular, self.indirilenler = bayt, {}, {}, [], []
        self.acilis_kancasi = self.yukleme_kancasi = None

    def indir(self, url, azami=None):
        self.indirilenler.append(url)
        return self.bayt

    def ham(self, method, url, *, govde=None, basliklar=None, zaman=300):
        if "uploadType=resumable" in url:
            self.govdeler.append(json.loads(govde))
            if self.acilis_kancasi:
                self.acilis_kancasi()
            u = f"https://upload.example/yeni{len(self.govdeler)}"
            self.oturumlar[u] = 0
            return 200, {"location": u}, ""
        if url.startswith("https://upload.example/"):
            if govde == b"":
                self.sorgular.append(url)
                return self.sorgu_yaniti.get(url, (308, {"range": "bytes=0-4"}, ""))
            self.oturumlar[url] = self.oturumlar.get(url, 0) + len(govde)
            if self.yukleme_kancasi:
                self.yukleme_kancasi()
            return 200, {}, json.dumps({"id": "YT-" + url.rsplit("/", 1)[1]})
        return super().ham(method, url, govde=govde, basliklar=basliklar, zaman=zaman)


ESKI = "https://upload.example/eski"


class _Gonderici(tsy.Temel, AnahtarDikisi):
    def setUp(self):
        super().setUp()
        self.dikis_kur()
        self.anahtar(ACIK)
        self.klip = self.kok / "data" / "klipler.json"
        self.klip.parent.mkdir(exist_ok=True)

    def oge(self, **ek):
        o = f.oge4(**ek)
        o["yayinda"]["boyut"] = len(BAYT)               # `yayinda` mühre girmez
        return o

    def klip_yaz(self, ogeler, rev=5):
        self.klip.write_bytes(ks.e_json({**f.manifest(ogeler), "rev": rev}).encode("utf-8"))

    def k4(self):
        return json.loads(self.klip.read_text(encoding="utf-8"))["ogeler"]["k4"]

    def ayarlar(self):
        a = tsy.ayar(instagram_reel=False, youtube=True)
        a["turler"] = {"haber": True, "klip": True, "derleme": True}
        a["youtube"] = {"gizlilik": "public"}
        a["klip"] = {"gunluk_en_fazla": {"instagram_reel": 2, "youtube": 2}, "derleme_gunluk_en_fazla": 1, "instagram": False,
                     "youtube": True, "youtube_kategori": "20", "otomatik_gizli": True, "gizli_gunluk_en_fazla": 4,
                     "juri_min_puan": 4}
        return a

    def kos(self, ag, **ek):
        ek.setdefault("klip_yalniz", {"k4"})
        return sy.calistir(self.ayarlar(), [], kayit_yolu=self.kayit, manifest_yolu=self.manifest,
                           tum={**tsy.SIRLAR, **tky.KLIP_SIRLARI}, ag=ag, dry_run=False, bugun=SIMDI_DT.date(), simdi=SIMDI_DT,
                           cikti=lambda *_: None, klip_yolu=self.klip, **ek)

    def niyet_yaz(self, oge, **ek):
        rec = {"id": "k4", "dil": "klip", "hesap": "klip", "durum": "niyet", "sosyal_tur": "klip",
               "niyet_zamani": "2026-12-19T10:30:00+00:00", **ko.niyet_kimligi(oge), "oturum": ESKI, **ek}
        self.kayit.write_text(json.dumps({K: rec}), encoding="utf-8")
        return rec

    def geri_cek(self):
        m = json.loads(self.klip.read_text(encoding="utf-8"))
        _geri_cekilmis(m["ogeler"]["k4"])
        self.klip.write_bytes(ks.e_json(m).encode("utf-8"))


class X5Gonderici(_Gonderici):
    def test_t_x5f_niyet_kaydi_okuyucunun_verdigi_sozlukle_ayni_yazilir(self):   # B3
        self.klip_yaz({"k4": self.oge()})
        ag, gorulen = OturumAg(), []
        ag.acilis_kancasi = lambda: gorulen.append(self.kayitlar()[K])
        g, hata, _ = self.kos(ag)
        self.assertEqual((g, hata), (1, []))
        kimlik = ko.niyet_kimligi(self.oge())
        self.assertEqual(kimlik["boyut"], len(BAYT))
        self.assertEqual(gorulen, [{"id": "k4", "dil": "klip", "hesap": "klip", "durum": "niyet", "sosyal_tur": "klip",
                                    "niyet_zamani": SIMDI_DT.isoformat(timespec="seconds"), **kimlik}])
        self.assertEqual(ag.gizlilikler(), ["private"])                  # X4: elle komut da gizli gider
        rec = self.kayitlar()[K]
        self.assertEqual((rec["durum"], rec["url"], rec["onay_nesil"]), ("tamam", "https://www.youtube.com/shorts/YT-yeni1", 1))
        self.assertEqual(self.k4()["youtube"], rec["url"])
        self.assertEqual(self.k4()["buyuk"]["sahipsiz_video"], [])

    def test_baglantisiz_eski_yukleme_bir_satirla_soylenir(self):
        """Otomatik onay aynı dosyayı ikinci kez yüklemez; klip YAYINDA görünüp sessizce bağlantısız kalmasın."""
        url = "https://www.youtube.com/shorts/YT1"
        for durum, ek, satir in (("tamam", {}, 1), ("sahipsiz", {}, 1), ("tamam", {"bekleyen_url": url}, 0)):
            with self.subTest(durum=durum, **ek):
                o = self.oge(otomatik=True)
                self.klip_yaz({"k4": o})
                self.niyet_yaz(o, durum=durum, url=url, gizli=True, oturum=None, **ek)
                ag, satirlar = OturumAg(), []
                sy.calistir(self.ayarlar(), [], kayit_yolu=self.kayit, manifest_yolu=self.manifest,
                            tum={**tsy.SIRLAR, **tky.KLIP_SIRLARI}, ag=ag, dry_run=False, bugun=SIMDI_DT.date(), simdi=SIMDI_DT,
                            cikti=satirlar.append, klip_yolu=self.klip, klip_yalniz={"k4"})
                self.assertEqual(ag.govdeler, [])
                self.assertEqual(len([s for s in satirlar if "daha önce" in s and "k4" in s]), satir, satirlar)

    def test_t_x5f_oturum_sorgusu_dort_duruma_cevrilir(self):            # B3
        ag = OturumAg()
        rec = {"oturum": ESKI, "boyut": 10}
        self.assertEqual(sy.yt_oturum_durumu(ag, rec), "eksik")
        ag.sorgu_yaniti[ESKI] = (200, {}, json.dumps({"id": "YT9"}))
        self.assertEqual(sy.yt_oturum_durumu(ag, rec), {"durum": "tamam", "url": "https://www.youtube.com/shorts/YT9"})
        for kod, beklenen in ((404, "yok"), (410, "yok"), (500, "bilinmiyor"), (403, "bilinmiyor")):
            ag.sorgu_yaniti[ESKI] = (kod, {}, "")
            self.assertEqual(sy.yt_oturum_durumu(ag, rec), beklenen, kod)
        ag.sorgu_yaniti[ESKI] = (200, {}, "{}")                          # bitti ama kimlik yok: belirsiz
        self.assertEqual(sy.yt_oturum_durumu(ag, rec), "bilinmiyor")
        onceki = len(ag.sorgular)
        for bozuk in ({}, {"oturum": "", "boyut": 10}, {"oturum": ESKI}, {"oturum": ESKI, "boyut": 0}, {"oturum": 5, "boyut": 10}):
            self.assertEqual(sy.yt_oturum_durumu(ag, bozuk), "yok", bozuk)
        self.assertEqual(len(ag.sorgular), onceki)

    def test_t_x4f_gonderimden_once_baytlar_dogrulanir_ve_boyut_yazilir(self):   # B1 (gönderim payı)
        for bayt in (BAYT_B, BAYT + b"!"):
            with self.subTest(bayt=bayt):
                self.klip_yaz({"k4": self.oge()})
                ag = OturumAg(bayt)
                g, hata, _ = self.kos(ag)
                self.assertEqual((g, ag.govdeler, ag.oturumlar, self.kayitlar()), (0, [], {}, {}))
                self.assertEqual(len(hata), 1)
                self.assertIn("onaylanan baytlarla aynı değil", hata[0])
                self.assertNotIn("youtube", self.k4())
        ag = OturumAg()
        self.assertEqual(self.kos(ag)[:2], (1, []))
        self.assertEqual(ag.indirilenler, ["https://medya.test/v/" + self.oge()["yayinda"]["mp4_1080"]])
        self.assertEqual((ag.oturumlar, self.kayitlar()[K]["boyut"]), ({"https://upload.example/yeni1": len(BAYT)}, len(BAYT)))

    def test_t_x5a_esit_uzunlukta_ab_eski_oturuma_sifir_bayt(self):
        self.klip_yaz({"k4": self.oge()})
        self.niyet_yaz(self.oge())
        ag = OturumAg(BAYT_B)                                             # sunucudaki dosya artık B, uzunluk aynı
        g, hata, _ = self.kos(ag)
        self.assertEqual(ag.oturumlar.get(ESKI, 0), 0)                   # M-43
        self.assertEqual(ag.sorgular, [ESKI])
        self.assertEqual((g, ag.govdeler), (0, []))                      # B ile yeni oturum da açılmaz
        rec = self.kayitlar()[K]
        self.assertEqual((rec["durum"], rec["not"]), ("birakildi", "oturum_eksik"))
        self.assertNotIn("youtube", self.k4())

    def test_t_x5a_birakilan_oturumdan_sonra_yeni_niyet_yeni_oturuma_gider(self):
        self.klip_yaz({"k4": self.oge()})
        self.niyet_yaz(self.oge())
        ag = OturumAg()
        g, hata, _ = self.kos(ag)
        self.assertEqual((g, hata), (1, []))
        self.assertEqual(ag.oturumlar, {"https://upload.example/yeni1": len(BAYT)})
        self.assertEqual(self.kayitlar()[K]["oturum"], "https://upload.example/yeni1")

    def test_t_x5b_yukleme_sirasinda_geri_cekme_sahipsiz_video_birakir(self):
        self.klip_yaz({"k4": self.oge()})
        ag = OturumAg()
        ag.yukleme_kancasi = self.geri_cek
        g, hata, _ = self.kos(ag)
        rec, o = self.kayitlar()[K], self.k4()
        url = "https://www.youtube.com/shorts/YT-yeni1"
        self.assertEqual((g, rec["durum"], rec.get("url")), (0, "sahipsiz", url))
        self.assertNotIn("youtube", o)
        self.assertEqual(o["buyuk"]["sahipsiz_video"], [{"url": url, "onay_nesil": 1, "medya_sha256": f.D,
                                                         "zaman": SIMDI_DT.isoformat(timespec="seconds")}])
        self.assertTrue(any("sahipsiz" in h for h in hata), hata)

    def test_t_x5c_yukleme_sirasinda_anahtar_degisirse_baglanmaz(self):
        self.klip_yaz({"k4": self.oge()})
        ag = OturumAg()
        ag.yukleme_kancasi = lambda: self.anahtar(KAPALI)
        g, hata, _ = self.kos(ag)
        rec, o = self.kayitlar()[K], self.k4()
        self.assertEqual((g, rec["durum"], rec["not"]), (0, "sahipsiz", "anahtar_kapali"))
        self.assertNotIn("youtube", o)
        self.assertEqual([s["url"] for s in o["buyuk"]["sahipsiz_video"]], [rec["url"]])

    def test_t_x5d_bitmis_oturum_yalniz_ayni_nesle_baglanir(self):
        bitti = (200, {}, json.dumps({"id": "YT9"}))
        url = "https://www.youtube.com/shorts/YT9"
        with self.subTest("aynı nesil"):
            self.klip_yaz({"k4": self.oge()})
            self.niyet_yaz(self.oge())
            ag = OturumAg()
            ag.sorgu_yaniti[ESKI] = bitti
            self.kos(ag, klip_yalniz=set())
            self.assertEqual((self.kayitlar()[K]["durum"], self.kayitlar()[K]["url"], self.k4()["youtube"]), ("tamam", url, url))
            self.assertEqual((ag.oturumlar, ag.govdeler), ({}, []))
        with self.subTest("nesil değişti"):
            eski = self.oge()
            yeni = yeniden_onay(self.oge())
            yeni["yayinda"]["onay_nesil"] = 2
            self.assertEqual(ko.yayin_gecerli(yeni, ACIK, f.SIMDI), ko.Karar(True, ""))
            self.klip_yaz({"k4": yeni})
            self.niyet_yaz(eski)
            ag = OturumAg()
            ag.sorgu_yaniti[ESKI] = bitti
            _, hata, _ = self.kos(ag, klip_yalniz=set())
            rec, o = self.kayitlar()[K], self.k4()
            self.assertEqual((rec["durum"], rec["url"], rec["onay_nesil"]), ("sahipsiz", url, 1))
            self.assertNotIn("youtube", o)
            self.assertEqual(o["buyuk"]["sahipsiz_video"], [{"url": url, "onay_nesil": 1, "medya_sha256": f.D,
                                                             "zaman": SIMDI_DT.isoformat(timespec="seconds")}])
            self.assertEqual((ag.oturumlar, ag.govdeler), ({}, []))

    def test_t_x5e_bilinmeyen_oturum_durumu_ne_gonderir_ne_yeni_niyet_yazar(self):
        self.klip_yaz({"k4": self.oge()})
        rec = self.niyet_yaz(self.oge())
        ag = OturumAg()
        ag.sorgu_yaniti[ESKI] = (500, {}, "")
        g, hata, _ = self.kos(ag)
        self.assertEqual((g, ag.oturumlar, ag.govdeler, ag.indirilenler), (0, {}, [], []))
        self.assertEqual(self.kayitlar(), {K: rec})
        self.assertNotIn("youtube", self.k4())

    def test_t_x5_bozuk_manifest_buyuk_modda_hata_sayilir_gonderim_olmaz(self):
        self.klip.write_bytes(b"{bozuk")
        ag = OturumAg()
        g, hata, _ = self.kos(ag)
        self.assertEqual((g, ag.govdeler), (0, []))
        self.assertTrue(any("klipler.json okunamadı" in h for h in hata), hata)
        self.assertEqual(self.klip.read_bytes(), b"{bozuk")

    def test_t_x6_eski_elle_onay_yuklenmis_beklese_de_gonderilmez(self):
        eski = f.kucuk_oge(hesap="klip")                                  # bugünkü kuralla onaylı ve yüklenmiş, bekliyor
        self.assertEqual(ko.gonderim_karari(eski, None, "bilinmiyor", ACIK, f.SIMDI), ko.Eylem("DUR", "eski_kural", None, None))
        self.klip_yaz({"k2": eski})
        ag = OturumAg()
        g, hata, _ = self.kos(ag, klip_yalniz={"k2"})
        self.assertEqual((g, ag.govdeler, ag.indirilenler, self.kayitlar()), (0, [], [], {}))


if __name__ == "__main__":
    unittest.main()
