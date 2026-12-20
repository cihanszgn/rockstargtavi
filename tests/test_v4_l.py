"""neon-astra v4 adım 2 — defter + tanık (`bm_defter`), geçiş (`bm_goc`) ve `buyuk_model` erken seçimi.

T-L1, T-L5 … T-L11, T-S4a ve defter stresi. Bütün durum geçici dizinlerdedir; gerçek veri dizinine dokunulmaz.
Beklenen değerler plandan (TASARIM-v4 §2 L1–L10, §3.4, §4.2, §5.1) gelir, üretim kodundan türetilmez.
"""
import contextlib
import datetime
import hashlib
import io
import json
import os
import pathlib
import random
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

KOK = pathlib.Path(__file__).resolve().parent.parent
ARACLAR = KOK / "tools"
sys.path.insert(0, str(ARACLAR))

import bm_defter as bd  # noqa: E402
import bm_depo  # noqa: E402
import bm_goc as bg  # noqa: E402
import buyuk_model as bm  # noqa: E402

IST = datetime.timezone(datetime.timedelta(hours=3))
T0 = datetime.datetime(2026, 12, 19, 12, 0, tzinfo=IST).timestamp()
GUN = 86400
BUGUN, DUN, YARIN = "2026-12-19", "2026-12-18", "2026-12-20"
# tavan 10/6; komixi katman tavanı 6 (pay 0.6), komixi tabanı 1 (0.1): komixi yalnız kendi 6'sında ya da toplam 10'da durur
AYAR = {
    "neon_gunluk_tavan": 10, "astra_gunluk_tavan": 6,
    "oncelik_paylari": {"voice": 1.0, "news": 0.8, "komixi": 0.6, "backfill": 0.5},
    "oncelik_tabanlari": {"voice": 0.0, "news": 0.0, "komixi": 0.1, "backfill": 0.0},
}
DIZI = KOK / "tests" / "v4_oracle" / "defter_dizi.py"
OLDUR = KOK / "tests" / "v4_oracle" / "goc_oldur.py"
STRES = KOK / "tests" / "v4_oracle" / "defter_stres.py"
ARSIV_SURUMLERI = ("3396fbdc07", "da477336f0", "b8fa5e2d08")   # ilk sürüm, başlangıç dalı, heyet-3 adayı
_ARSIV = {}


def temiz_ortam():
    return {k: v for k, v in os.environ.items() if not k.startswith("BUYUK_MODEL_")}


def arsiv(surum):
    """Arşiv `buyuk_model.py` kopyasını (git nesnesinden) geçici dizine çıkarır; dizini döndürür."""
    if surum not in _ARSIV:
        r = subprocess.run(["git", "-C", str(KOK), "show", f"{surum}:tools/buyuk_model.py"], capture_output=True)
        if r.returncode != 0:
            if surum == "da477336f0":
                raise AssertionError(f"başlangıç dalı {surum} git deposunda yok")
            raise unittest.SkipTest(f"arşiv sürümü {surum} bu depoda yok")
        d = pathlib.Path(tempfile.mkdtemp(prefix=f"v4-arsiv-{surum}-"))
        (d / "buyuk_model.py").write_bytes(r.stdout)
        _ARSIV[surum] = d
    return _ARSIV[surum]


def tearDownModule():
    for d in _ARSIV.values():
        shutil.rmtree(d, ignore_errors=True)


def dizi_kos(modul_dizini, vd, adimlar, ayar=AYAR):
    """`defter_dizi.py`'yi temiz süreçte koşturur; adım sonuçlarını döndürür."""
    with tempfile.TemporaryDirectory() as g:
        gy = pathlib.Path(g) / "gorev.json"
        gy.write_text(json.dumps({"ayar": ayar, "adimlar": adimlar}), encoding="utf-8")
        r = subprocess.run([sys.executable, "-B", str(DIZI), str(modul_dizini), str(vd), str(gy)],
                           capture_output=True, text=True, encoding="utf-8", env=temiz_ortam(), timeout=300)
    if r.returncode != 0:
        raise AssertionError(f"defter_dizi çıkış {r.returncode}: {r.stderr[-400:]}")
    return json.loads(r.stdout)


def sha(b):
    return hashlib.sha256(b).hexdigest()


class Temel(unittest.TestCase):
    def setUp(self):
        self._g = tempfile.TemporaryDirectory()
        self.addCleanup(self._g.cleanup)
        self.vd = pathlib.Path(self._g.name) / "bm"
        self.vd.mkdir()
        self.saat = [T0]
        yigin = contextlib.ExitStack()
        self.addCleanup(yigin.close)
        yigin.enter_context(mock.patch.dict(os.environ, temiz_ortam(), clear=True))
        yigin.enter_context(mock.patch.object(bd, "saat", lambda: self.saat[0]))
        yigin.enter_context(mock.patch.object(bg, "_surec_listesi", lambda: []))
        yigin.enter_context(mock.patch.object(bg, "_esitleme_kokleri", lambda: []))
        yigin.enter_context(mock.patch.object(bg, "_sabit_surucu_mu", lambda yol: True))
        bd.kayit_sifirla()
        self.addCleanup(bd.kayit_sifirla)

    # --- dosyalar
    @property
    def L(self):
        return self.vd / bd.DEFTER_AD

    @property
    def Z(self):
        return self.vd / bd.IZ_AD

    @property
    def M(self):
        return self.vd / "butce.json"

    def ham(self):
        return {y.name: (y.read_bytes() if y.exists() else None) for y in (self.L, self.Z, self.M)}

    def ham_yaz(self, durum):
        for ad, b in durum.items():
            y = self.vd / ad
            if b is None:
                y.unlink(missing_ok=True)
            else:
                y.write_bytes(b)

    def defter(self):
        return json.loads(self.L.read_bytes())

    def iz(self):
        return json.loads(self.Z.read_bytes())

    def L_duzenle(self, fn, *, iz_esle=False):
        v = self.defter()
        fn(v)
        self.L.write_bytes(json.dumps(v, ensure_ascii=False, indent=2).encode("utf-8"))
        if iz_esle:
            self.iz_esle()

    def iz_esle(self):
        """Tanığı diskteki defter baytlarıyla EŞLEŞTİRİR: böylece hatayı yalnız L2 (şema) yakalayabilir."""
        z = self.iz()
        z["ozet"] = sha(self.L.read_bytes())
        self.Z.write_bytes(json.dumps(z, ensure_ascii=False, indent=2).encode("utf-8"))

    def Z_duzenle(self, fn):
        z = self.iz()
        fn(z)
        self.Z.write_bytes(json.dumps(z, ensure_ascii=False, indent=2).encode("utf-8"))

    # --- işlemler (üretimin kullandığı dikiş: buyuk_model'in dört işlevi)
    def kur(self, **ek):
        return bg.kur(self.vd, **ek)

    def ayir(self, model="neon", onc="komixi", simdi=None, ayar=AYAR):
        return bm._butce_kontrol_ve_ayir(model, onc, veri_dizin=self.vd, ayar=ayar, simdi=simdi, tuket=True)

    def izin(self, model="neon", onc="komixi", simdi=None, ayar=AYAR):
        try:
            return self.ayir(model, onc, simdi, ayar)[0]
        except bm.BuyukModelButceDoldu:
            return False

    def iade(self, model="neon", onc="komixi", simdi=None):
        return bm._butce_iade_et(model, onc, veri_dizin=self.vd, ayar=AYAR, simdi=simdi)

    def durum(self):
        return bd.durum(self.vd)

    def doldur(self, n=6, model="neon", onc="komixi"):
        for i in range(n):
            self.assertTrue(self.ayir(model, onc)[0], f"hazırlık: {i + 1}. hak verilmedi")

    def kur_ve_doldur(self):
        self.kur()
        self.doldur()
        self.assertFalse(self.izin(), "hazırlık: komixi neon 6/6 iken yedinci hak verildi")

    def hic_hak_yok(self, mesaj, simdi=None):
        """Hiçbir katman/model için hak verilmez (L3) ve reddedilen istek dosyalara dokunmaz."""
        once = self.ham()
        for model in ("neon", "astra"):
            for onc in ("voice", "news", "komixi", "backfill"):
                self.assertFalse(self.izin(model, onc, simdi), f"{mesaj}: {onc}/{model} hak verildi")
        self.assertEqual(self.ham(), once, f"{mesaj}: reddedilen istek dosya değiştirdi")


class TL1Siralama(Temel):
    """L1/S1/R4: hiçbir şey doğrulanmadan kullanılmaz; gün devri tanık doğrulandıktan SONRA kararlaştırılır."""

    IZ_BOZMALARI = {
        "tarih bos": lambda z: z.__setitem__("tarih", ""),
        "tarih gecersiz": lambda z: z.__setitem__("tarih", "abc"),
        "tarih dun ama saat bugun": lambda z: z.__setitem__("tarih", DUN),
        "tarih gercek gun degil": lambda z: z.__setitem__("tarih", "2026-02-30"),
        "tarih yok": lambda z: z.pop("tarih"),
        "nesil eksi": lambda z: z.__setitem__("nesil", -1),
        "nesil kesirli": lambda z: z.__setitem__("nesil", 1.5),
        "ozet yok": lambda z: z.pop("ozet"),
        "saat metin": lambda z: z.__setitem__("guncelleme_epoch", "dun"),
        "fazladan alan": lambda z: z.__setitem__("tavan", 999),
    }

    def test_gecersiz_tanik_gun_devri_baslatmaz(self):
        for ad, boz in self.IZ_BOZMALARI.items():
            with self.subTest(ad):
                self.ham_yaz({bd.DEFTER_AD: None, bd.IZ_AD: None, "butce.json": None})
                self.kur_ve_doldur()
                self.Z_duzenle(boz)
                self.hic_hak_yok(ad)
                self.assertEqual(self.durum(), "iz_bozuk")

    def test_gelecek_tarihli_tanik_kapali_kalir(self):
        self.kur_ve_doldur()
        self.Z_duzenle(lambda z: z.update(tarih="2027-01-05", guncelleme_epoch=T0 + 17 * GUN))
        self.hic_hak_yok("gelecek tarih")
        self.assertEqual(self.durum(), "saat_geri")

    def test_dunun_gecerli_cifti_bugun_sifirdan_baslar(self):
        self.kur_ve_doldur()
        z_dun = self.iz()
        self.saat[0] = T0 + GUN
        self.assertEqual(self.ayir(), (True, ""))
        d, z = self.defter(), self.iz()
        self.assertEqual((d["tarih"], d["toplam"], d["oncelikler"]["komixi"]),
                         (YARIN, {"neon": 1, "astra": 0}, {"neon": 1, "astra": 0}))
        self.assertEqual((d["nesil"], d["onceki_ozet"]), (z_dun["nesil"] + 1, z_dun["ozet"]))
        self.assertEqual((z["tarih"], z["nesil"], z["ozet"]), (YARIN, d["nesil"], sha(self.L.read_bytes())))

    def test_dunun_bozuk_defteri_gecerli_tanikla_devreder_bozuk_tanikla_kapali(self):
        self.kur_ve_doldur()
        self.L.write_bytes(b'{"bozuk": ')
        self.saat[0] = T0 + GUN
        self.assertTrue(self.izin(), "dünün defteri bozuk, tanığı geçerli: yeni gün açılmalı (devir tanıktan)")
        self.assertEqual(self.defter()["toplam"]["neon"], 1)
        # aynı durum, bu kez tanık bozuk: dünün kanıtı yok -> kapalı
        self.ham_yaz({bd.DEFTER_AD: None, bd.IZ_AD: None, "butce.json": None})
        self.saat[0] = T0
        self.kur_ve_doldur()
        self.Z.write_bytes(b'{"surum": 1, ')
        self.saat[0] = T0 + GUN
        self.hic_hak_yok("dünün tanığı bozuk")
        self.assertEqual(self.durum(), "iz_bozuk")


class TL5TekAriza(Temel):
    """L2/L5: sabit durumlar (A6, A7, R4 listesi), sonra tohumlu ≥5.000 tek arıza."""

    def _sabit(self, ad, boz):
        self.kur_ve_doldur()
        boz()
        self.iz_esle()   # tanık bozuk baytlarla eşleşir: yalnız şema denetimi (L2) durdurabilir
        self.hic_hak_yok(ad)
        self.assertEqual(self.durum(), "defter_uyusmuyor", ad)

    def test_a6_tek_katman_sayaci_eksik(self):
        self._sabit("A6", lambda: self.L_duzenle(lambda v: v["oncelikler"]["komixi"].pop("neon")))

    def test_a7_cift_anahtar(self):
        def ekle(ek):
            ham = self.L.read_bytes().decode("utf-8").rstrip()
            self.L.write_bytes((ham[:-1].rstrip() + ek + "\n}").encode("utf-8"))

        with self.subTest("daha eski ikinci tarih"):
            self._sabit("A7 tarih", lambda: ekle(f',\n  "tarih": "{DUN}"'))
        with self.subTest("kapali gun ikinci anahtarla acilir"):
            # geçiş bugünü kapatmış (v1 dosyası tutarsız); ikinci `kapali_gun: null` anahtarı günü açmamalı
            self.ham_yaz({bd.DEFTER_AD: None, bd.IZ_AD: None, "butce.json": None})
            self.M.write_text(json.dumps({"surum": 1, "tarih": BUGUN, "toplam": {"neon": 1, "astra": 0},
                                          "oncelikler": {}, "makineler": {}}), encoding="utf-8")
            self.kur()
            self.assertEqual(self.defter()["kapali_gun"], BUGUN)
            ekle(',\n  "kapali_gun": null')
            self.iz_esle()
            self.hic_hak_yok("A7 kapali_gun")
            self.assertEqual(self.durum(), "defter_uyusmuyor")

    R4 = {
        "tarih gecersiz": lambda v: v.__setitem__("tarih", "abc"),
        "tarih bos": lambda v: v.__setitem__("tarih", ""),
        "tarih gelecek": lambda v: v.__setitem__("tarih", "2027-01-05"),
        "tarih dun": lambda v: v.__setitem__("tarih", DUN),
        "toplam yok": lambda v: v.pop("toplam"),
        "toplam toplamdan kucuk": lambda v: v["toplam"].__setitem__("neon", 5),
        "toplam toplamdan buyuk": lambda v: v["toplam"].__setitem__("neon", 7),
        "eksi sayac": lambda v: v["toplam"].__setitem__("neon", -3),
        "kesirli sayac": lambda v: v["oncelikler"]["komixi"].__setitem__("neon", 0.5),
        "mantiksal sayac": lambda v: v["oncelikler"]["voice"].__setitem__("neon", False),
        "katman yok": lambda v: v["oncelikler"].pop("backfill"),
        "baska makine": lambda v: v.__setitem__("makine", "baska-makine"),
        "baska depo": lambda v: v.__setitem__("depo_kimlik", "0" * 32),
        "surum 2": lambda v: v.__setitem__("surum", 2),
        "bilinmeyen alan": lambda v: v.__setitem__("makineler", {}),
        "acik sayactan fazla": lambda v: v["acik"].update(
            {f"x{i}": {"oncelik": "voice", "model": "neon", "epoch": T0} for i in range(2)}),
        "acik bozuk": lambda v: v.__setitem__("acik", []),
        "kapali_gun baska gun": lambda v: v.__setitem__("kapali_gun", DUN),
    }

    def test_r4_listesi(self):
        for ad, boz in self.R4.items():
            with self.subTest(ad):
                self.ham_yaz({bd.DEFTER_AD: None, bd.IZ_AD: None, "butce.json": None})
                self._sabit(ad, lambda: self.L_duzenle(boz))

    # --- tohumlu tek arıza
    def _gecmis(self):
        """Gerçek işlemlerle iki günlük geçmiş üretir: [(L, Z)] eski -> yeni; sonuncusu bugünün dolu çifti."""
        anlar = []

        def kaydet():
            anlar.append((self.L.read_bytes(), self.Z.read_bytes()))

        self.saat[0] = T0 - GUN
        self.kur()
        kaydet()
        for onc in ("komixi", "komixi", "voice", "news", "komixi"):
            self.assertTrue(self.ayir("neon", onc)[0])
            kaydet()
        self.saat[0] = T0
        for i in range(5):
            self.assertTrue(self.ayir()[0])
            kaydet()
        self.assertTrue(self.ayir("neon", "voice")[0])
        kaydet()
        self.iade("neon", "voice")
        kaydet()
        self.assertTrue(self.ayir()[0])
        kaydet()
        self.assertTrue(self.ayir("astra", "news")[0])
        kaydet()
        return anlar

    @staticmethod
    def _boz(r, ham, eskiler):
        tur = r.choice(("bayt", "bayt", "bayt", "sil_bayt", "ekle_bayt", "anahtar_sil", "anahtar_cift", "kes",
                        "dosya_sil", "eski", "eski"))
        if tur == "bayt":
            i = r.randrange(len(ham))
            return tur, ham[:i] + bytes([r.choice(b'0123456789abcdef{}[]":, -ntu')]) + ham[i + 1:]
        if tur == "sil_bayt":
            i = r.randrange(len(ham))
            return tur, ham[:i] + ham[i + 1:]
        if tur == "ekle_bayt":
            i = r.randrange(len(ham))
            return tur, ham[:i] + bytes([r.choice(b'0123456789,"')]) + ham[i:]
        if tur == "kes":
            return tur, ham[:r.randrange(len(ham))]
        if tur == "dosya_sil":
            return tur, None
        if tur == "eski":
            return tur, r.choice(eskiler)
        v = json.loads(ham)
        yollar = [(v, k) for k in v] + [(a, k) for a in v.values() if isinstance(a, dict) for k in a] + [
            (b, k) for a in v.values() if isinstance(a, dict) for b in a.values() if isinstance(b, dict) for k in b]
        if tur == "anahtar_sil":
            kap, k = r.choice(yollar)
            del kap[k]
            return tur, json.dumps(v, ensure_ascii=False, indent=2).encode("utf-8")
        k = r.choice(list(v))   # kök anahtar, eski bir dosyadaki değeriyle ikinci kez eklenir
        eski = json.loads(r.choice(eskiler))
        metin = ham.decode("utf-8").rstrip()
        return tur, (metin[:-1].rstrip() + f',\n  "{k}": {json.dumps(eski.get(k))}\n}}').encode("utf-8")

    def test_tohumlu_5000_tek_ariza_kapasite_artmaz(self):
        anlar = self._gecmis()
        L0, Z0 = anlar[-1]
        makine = bd.makine_adi()
        kimlik = bd.depo_kimligi(self.vd, makine)
        isaret = self.M.read_bytes()

        def kalan(L, Z):
            try:
                d = bd.dogrula(L, Z, BUGUN, makine, kimlik, simdi=T0 + 60, ham_isaret=isaret)
            except bd.DefterBozuk:
                return None
            return bd.kalanlar(d.veri, AYAR)

        taban = kalan(L0, Z0)
        self.assertEqual(taban["komixi"]["neon"], 0)
        self.assertEqual(taban["voice"]["neon"], 4)      # tavan 10 - toplam 6; komixi tabanı (1) zaten dolu
        r = random.Random(20261219)
        sayim = {"kapali": 0, "ayni": 0, "azaldi": 0}
        turler = set()
        for i in range(5200):
            hedef = r.choice("LZ")
            tur, yeni = self._boz(r, L0 if hedef == "L" else Z0, [a[0 if hedef == "L" else 1] for a in anlar[:-1]])
            if yeni == (L0 if hedef == "L" else Z0):
                continue
            turler.add(tur)
            k = kalan(yeni, Z0) if hedef == "L" else kalan(L0, yeni)
            if k is None:
                sayim["kapali"] += 1
                continue
            for onc in taban:
                for m in ("neon", "astra"):
                    self.assertLessEqual(k[onc][m], taban[onc][m],
                                         f"durum {i} ({hedef}/{tur}): {onc}/{m} kapasitesi arttı")
            sayim["ayni" if k == taban else "azaldi"] += 1
        self.assertGreaterEqual(sum(sayim.values()), 5000)
        self.assertEqual(len(turler), 8, turler)
        self.assertGreater(sayim["kapali"], 1000)
        self.assertGreater(sayim["ayni"], 10)     # tanıkta zararsız değişiklik: defter aynen kullanılır

    def test_tohumlu_tek_ariza_diskte_uctan_uca(self):
        anlar = self._gecmis()
        L0, Z0 = anlar[-1]
        r = random.Random(7)
        for i in range(150):
            hedef = r.choice("LZ")
            tur, yeni = self._boz(r, L0 if hedef == "L" else Z0, [a[0 if hedef == "L" else 1] for a in anlar[:-1]])
            self.ham_yaz({bd.DEFTER_AD: yeni if hedef == "L" else L0, bd.IZ_AD: Z0 if hedef == "L" else yeni})
            self.assertFalse(self.izin(), f"durum {i} ({hedef}/{tur}): dolu komixi katmanına hak verildi")


class TL6GeceYarisi(Temel):
    """L6/R5: gün kilidin içinde hesaplanır; iade yalnız rezervasyonun gününe uygulanır."""

    GECE = datetime.datetime(2026, 12, 20, 0, 0, tzinfo=IST).timestamp()

    def test_kilit_icinde_hesaplanan_gun_tavani_asmaz(self):
        self.saat[0] = self.GECE - 20
        self.kur_ve_doldur()                       # 19 Aralık doldu
        self.saat[0] = self.GECE + 5               # çağrı gece yarısından önce başladı, kilidi sonra aldı
        self.assertTrue(self.ayir()[0])            # yeni günün ilk hakkı, yeni günün defterine
        self.assertEqual((self.defter()["tarih"], self.defter()["toplam"]["neon"]), (YARIN, 1))
        self.doldur(5)
        self.assertFalse(self.izin(), "yeni gün de 6/6: yedinci hak verildi")

    def test_eski_gun_saatiyle_gelen_istek_yeni_gun_defterini_ezmez(self):
        self.saat[0] = self.GECE + 5
        self.kur_ve_doldur()                       # 20 Aralık 6/6
        once = self.ham()
        for gec in (self.GECE - 10, self.GECE - 3600, T0):
            with self.subTest(gec=gec):
                self.assertFalse(self.izin(simdi=gec), "dünün saatini taşıyan işçiye hak verildi")
                self.assertFalse(self.izin("neon", "voice", simdi=gec))
                self.assertEqual(self.ham(), once, "dünün saatiyle gelen istek yeni günün defterini değiştirdi")

    def test_dunun_iadesi_bugunun_kesinlesmis_harcamasindan_dusmez(self):
        self.saat[0] = self.GECE - 10
        self.kur()
        dun = bd.ayir("neon", "komixi", veri_dizin=self.vd, ayar=AYAR)
        self.saat[0] = self.GECE + 10
        self.assertTrue(bd.kapat(bd.ayir("neon", "komixi", veri_dizin=self.vd, ayar=AYAR)))   # bugün: 1, gönderildi
        once = self.ham()
        self.assertIs(bd.iade(dun), False)          # açık kimlik bugünün defterinde yok; şema da bu kez yakalamaz
        self.assertEqual(self.ham(), once, "dünün iadesi bugünün kesinleşmiş harcamasını geri verdi")

    def test_gece_yarisini_gecen_iade_yeni_gunden_dusmez(self):
        self.saat[0] = self.GECE - 10
        self.kur()
        rez = bd.ayir("neon", "komixi", veri_dizin=self.vd, ayar=AYAR)       # 19 Aralık rezervasyonu
        self.assertEqual(rez.gun, BUGUN)
        self.saat[0] = self.GECE + 10
        self.assertTrue(self.ayir()[0])                                       # 20 Aralık: 1
        once = self.ham()
        self.assertIs(bd.iade(rez), False)
        self.assertEqual(self.ham(), once, "dünün iadesi yeni günün defterine yazıldı")
        self.assertEqual(self.defter()["toplam"]["neon"], 1)
        # eski çağrı yolu (model/katmanla iade) da aynı: süreç dünün rezervasyonunu tutuyor
        self.ham_yaz({bd.DEFTER_AD: None, bd.IZ_AD: None, "butce.json": None})
        bd.kayit_sifirla()
        self.saat[0] = self.GECE - 10
        self.kur()
        self.assertTrue(self.ayir()[0])
        self.saat[0] = self.GECE + 10
        self.iade()                                 # henüz yeni gün defteri yok: hiçbir şey yazılmaz
        self.assertEqual(self.defter()["tarih"], BUGUN)
        self.doldur(6)
        self.assertFalse(self.izin(), "gece yarısını geçen iade yeni güne fazladan hak açtı")

    def test_gece_yarisindan_once_iade_o_gune_uygulanir(self):
        self.saat[0] = self.GECE - 10
        self.kur()
        rez = bd.ayir("neon", "komixi", veri_dizin=self.vd, ayar=AYAR)
        self.saat[0] = self.GECE - 5
        self.assertIs(bd.iade(rez), True)
        self.assertEqual((self.defter()["tarih"], self.defter()["toplam"]["neon"]), (BUGUN, 0))


class TL7GeriDonusYok(Temel):
    """L7/L9/DA7: tanık nesli ve özeti tutar; eski ya da değiştirilmiş defter kullanılmaz."""

    def test_dolu_defterin_tarihi_dune_cekilir(self):
        self.kur_ve_doldur()
        ham = self.L.read_bytes()
        self.L.write_bytes(ham.replace(f'"tarih": "{BUGUN}"'.encode(), f'"tarih": "{DUN}"'.encode()))
        self.assertNotEqual(self.L.read_bytes(), ham)
        self.hic_hak_yok("DA7")
        self.assertEqual(self.durum(), "defter_uyusmuyor")

    def _esit_toplam_dizisi(self):
        """Tavan 10, komixi sınırı 6: beş Komixi + bir ses, eski dosya; ses iadesi; altıncı Komixi."""
        self.kur()
        self.doldur(5)
        self.assertTrue(self.ayir("neon", "voice")[0])
        eski = self.L.read_bytes()
        self.iade("neon", "voice")
        self.assertTrue(self.ayir()[0])
        self.assertEqual(self.defter()["toplam"]["neon"], json.loads(eski)["toplam"]["neon"])   # eşit toplam: 6
        self.assertFalse(self.izin(), "hazırlık: yedinci Komixi hakkı verildi")
        return eski

    def test_esit_toplamli_eski_dosya_geri_konur(self):
        eski = self._esit_toplam_dizisi()
        self.L.write_bytes(eski)
        self.assertFalse(self.izin(), "eski dosya geri kondu: yedinci Komixi hakkı verildi")
        self.assertEqual(self.durum(), "defter_uyusmuyor")

    def test_esit_toplam_ayni_nesil_yalniz_ozet_yakalar(self):
        """M-30 satırı: nesil aynı, toplam aynı, şema geçerli (5 Komixi + 1 ses) — ayırt eden tek şey özet."""
        self._esit_toplam_dizisi()

        def kaydir(v):
            v["oncelikler"]["komixi"]["neon"] = 5
            v["oncelikler"]["voice"]["neon"] = 1
            acik = [k for k, a in v["acik"].items() if a["oncelik"] == "komixi"]
            v["acik"][acik[0]]["oncelik"] = "voice"

        nesil = self.defter()["nesil"]
        self.L_duzenle(kaydir)
        self.assertEqual((self.defter()["nesil"], self.defter()["toplam"]["neon"]), (nesil, 6))
        self.assertFalse(self.izin(), "aynı nesilli, eşit toplamlı değiştirilmiş deftere yedinci hak verildi")
        self.assertEqual(self.durum(), "defter_uyusmuyor")

    def test_eski_dosya_ve_yalniz_ozeti_geri_alinmis_tanik(self):
        """M-31 satırı: eski, kendi içinde geçerli defter + tanığın YALNIZ özeti eskiye çekilmiş; nesil yakalar."""
        eski = self._esit_toplam_dizisi()
        self.L.write_bytes(eski)
        self.Z_duzenle(lambda z: z.__setitem__("ozet", sha(eski)))
        self.assertLess(json.loads(eski)["nesil"], self.iz()["nesil"])
        self.assertFalse(self.izin(), "eski defter + eski özet: tanığın nesli ilerideyken hak verildi")
        self.assertEqual(self.durum(), "defter_uyusmuyor")

    def _kapali_gun(self):
        self.M.write_text(json.dumps({"surum": 1, "tarih": BUGUN, "toplam": {"neon": 3, "astra": 0},
                                      "oncelikler": {"komixi": {"neon": 1, "astra": 0}}, "makineler": {}}),
                          encoding="utf-8")
        self.kur()
        self.assertEqual(self.defter()["kapali_gun"], BUGUN)
        self.assertEqual(self.durum(), "kapali_gun")

    def test_kapali_gun_null_yapilir(self):
        self._kapali_gun()
        self.hic_hak_yok("kapalı gün")
        ham = self.L.read_bytes()
        self.L.write_bytes(ham.replace(f'"kapali_gun": "{BUGUN}"'.encode(), b'"kapali_gun": null'))
        self.assertNotEqual(self.L.read_bytes(), ham)
        self.hic_hak_yok("kapali_gun null")
        self.assertEqual(self.durum(), "defter_uyusmuyor")

    def test_kapali_gun_ertesi_gun_acilir(self):
        self._kapali_gun()
        self.saat[0] = T0 + GUN
        self.assertTrue(self.izin())
        self.assertIsNone(self.defter()["kapali_gun"])

    def test_dosya_ya_da_tanik_silinir(self):
        for ad, beklenen in ((bd.DEFTER_AD, "defter_uyusmuyor"), (bd.IZ_AD, "kurulmamis")):
            with self.subTest(ad):
                self.ham_yaz({bd.DEFTER_AD: None, bd.IZ_AD: None, "butce.json": None})
                self.kur_ve_doldur()
                (self.vd / ad).unlink()
                self.hic_hak_yok(f"{ad} silindi")
                self.assertEqual(self.durum(), beklenen)

    def test_dunun_tanigi_bugunun_defterinin_uzerine_konur(self):
        """Tanığa 'eski dosya' arızası: dünün son tanığı geri gelirse bugünün dolu defteri sıfırlanmamalı."""
        self.saat[0] = T0 - GUN
        self.kur()
        self.doldur(2)
        z_dun = self.Z.read_bytes()
        self.saat[0] = T0
        self.doldur(6)
        self.Z.write_bytes(z_dun)
        self.hic_hak_yok("dünün tanığı")
        self.assertEqual(self.durum(), "defter_uyusmuyor")

    # --- yırtık çift: her işlem türünde iki yazma sırası
    def _islemler(self):
        rez = {}

        def ayir():
            rez["r"] = bd.ayir("neon", "komixi", veri_dizin=self.vd, ayar=AYAR)

        def devir():
            self.saat[0] = T0 + GUN
            bd.ayir("neon", "komixi", veri_dizin=self.vd, ayar=AYAR)

        return {
            "ayirma": (lambda: None, ayir),
            "iade": (ayir, lambda: self.assertTrue(bd.iade(rez["r"]))),
            "onay": (ayir, lambda: bd.kapat(rez["r"])),
            "gun devri": (lambda: None, devir),
        }

    def test_yirtik_cift_defter_once_yazilmis_tamamlanir(self):
        for ad, (hazirla, islem) in self._islemler().items():
            with self.subTest(ad):
                self.ham_yaz({bd.DEFTER_AD: None, bd.IZ_AD: None, "butce.json": None})
                self.saat[0] = T0
                self.kur()
                self.doldur(2)
                hazirla()
                z0 = self.Z.read_bytes()
                islem()
                l1, z1 = self.L.read_bytes(), self.Z.read_bytes()
                self.assertNotEqual(z0, z1)
                self.Z.write_bytes(z0)                       # süreç defteri yazdı, tanığı yazamadan öldü
                self.assertEqual(self.durum(), "acik")
                beklenen = json.loads(l1)["toplam"]["neon"] + 1
                self.assertTrue(self.ayir("neon", "voice")[0])
                self.assertEqual(self.defter()["toplam"]["neon"], beklenen, "yırtık yazmanın etkisi kayboldu")
                self.assertEqual(self.iz()["nesil"], json.loads(l1)["nesil"] + 1)
                self.assertEqual(self.iz()["ozet"], sha(self.L.read_bytes()))

    def test_yirtik_cift_tanik_ileride_kapali(self):
        for ad, (hazirla, islem) in self._islemler().items():
            with self.subTest(ad):
                self.ham_yaz({bd.DEFTER_AD: None, bd.IZ_AD: None, "butce.json": None})
                self.saat[0] = T0
                self.kur()
                self.doldur(2)
                hazirla()
                l0 = self.L.read_bytes()
                islem()
                self.L.write_bytes(l0)                       # tanık yeni, defter eski: L4 sırasıyla oluşamaz
                self.hic_hak_yok(f"{ad}: tanık ileride")
                self.assertEqual(self.durum(), "defter_uyusmuyor")


class TL8RezervasyonTekKez(Temel):
    """L8/R5: rezervasyon kimliği bir kez tüketilir."""

    def test_ayni_gun_iade_calisir_ve_cift_iade_dusmez(self):
        self.kur()
        self.doldur(2, "neon", "voice")
        rez = bd.ayir("neon", "komixi", veri_dizin=self.vd, ayar=AYAR)
        kardes = bd.ayir("neon", "komixi", veri_dizin=self.vd, ayar=AYAR)     # aynı katmanda açık duran başka hak
        self.assertEqual(self.defter()["toplam"]["neon"], 4)
        self.assertIn(rez.kimlik, self.defter()["acik"])
        self.assertIs(bd.iade(rez), True)
        d = self.defter()
        self.assertEqual((d["toplam"]["neon"], d["oncelikler"]["komixi"]["neon"], d["oncelikler"]["voice"]["neon"]),
                         (3, 1, 2))
        self.assertNotIn(rez.kimlik, d["acik"])
        once = self.ham()
        self.assertIs(bd.iade(rez), False, "ikinci iade kardeş rezervasyonun hakkını düşürdü")
        self.assertIs(bd.iade(rez), False)
        self.assertEqual(self.ham(), once, "ikinci iade defteri değiştirdi")
        self.assertIn(kardes.kimlik, self.defter()["acik"])
        self.assertIs(bd.iade(kardes), True)
        self.assertEqual(self.defter()["oncelikler"]["komixi"]["neon"], 0)

    def test_eski_cagri_yolunda_cift_iade(self):
        self.kur()
        self.doldur(6)
        self.iade()
        self.iade()
        self.iade()
        self.assertEqual(self.defter()["toplam"]["neon"], 5)
        self.assertTrue(self.izin())
        self.assertFalse(self.izin(), "çift iade fazladan hak açtı")

    def test_onaydan_sonra_iade_yok(self):
        self.kur()
        rez = bd.ayir("neon", "komixi", veri_dizin=self.vd, ayar=AYAR)
        bd.kapat(rez)
        d = self.defter()
        self.assertEqual((d["toplam"]["neon"], d["acik"]), (1, {}))
        self.assertIs(bd.iade(rez), False)
        self.assertEqual(self.defter()["toplam"]["neon"], 1)

    def test_acik_kimlikle_cokme_harcamayi_korur(self):
        self.kur()
        self.doldur(6)
        bd.kayit_sifirla()                       # süreç öldü: bellekteki rezervasyonlar yok
        self.iade()                              # yeni süreç neyi iade edeceğini bilmiyor -> hiçbir şey
        d = self.defter()
        self.assertEqual((d["toplam"]["neon"], len(d["acik"])), (6, 6))
        self.assertFalse(self.izin())
        self.assertEqual(self.durum(), "acik")
        self.saat[0] = T0 + GUN
        self.assertTrue(self.izin())
        self.assertEqual(len(self.defter()["acik"]), 1)


class TL9Yabanci(Temel):
    """L3/L10: başka makinenin ya da başka veri dizininin defteri hak vermez; geçiş uygunsuz yerde reddeder."""

    def test_baska_makinenin_defteri(self):
        with mock.patch.object(bd, "makine_adi", lambda: "baska-makine"):
            self.kur()
            self.doldur(1)
        self.hic_hak_yok("başka makine")
        self.assertEqual(self.durum(), "yabanci_defter")

    def test_baska_veri_dizininden_kopyalanan_defter(self):
        self.kur()
        self.doldur(1)
        hedef = pathlib.Path(self._g.name) / "kopya"
        shutil.copytree(self.vd, hedef)
        self.vd = hedef
        self.hic_hak_yok("kopya dizin")
        self.assertEqual(self.durum(), "yabanci_defter")

    def test_astra_tek_birim_ikincisi_verilmez(self):
        ayar = {**AYAR, "astra_gunluk_tavan": 1}
        self.kur()
        self.assertTrue(self.ayir("astra", "voice", ayar=ayar)[0])
        self.assertFalse(self.izin("astra", "voice", ayar=ayar))
        self.L_duzenle(lambda v: (v["toplam"].__setitem__("astra", 0), v["oncelikler"]["voice"].__setitem__("astra", 0),
                                  v["acik"].clear()))
        self.assertFalse(self.izin("astra", "voice", ayar=ayar), "sayaçlar sıfırlandı: ikinci Astra birimi verildi")

    def test_gecis_onkosullari(self):
        durumlar = {
            "esitleme koku": (mock.patch.object(bg, "_esitleme_kokleri", lambda: [pathlib.Path(self._g.name)]), "eşitleme"),
            "sabit olmayan surucu": (mock.patch.object(bg, "_sabit_surucu_mu", lambda yol: False), "sabit"),
            "calisan surec": (mock.patch.object(bg, "_surec_listesi",
                                                lambda: [(4242, "python.exe C:/x/rockstargtavi/tools/klip_hatti.py")]), "4242"),
        }
        for ad, (yama, parca) in durumlar.items():
            with self.subTest(ad), yama:
                with self.assertRaises(bg.GocReddi) as c:
                    self.kur()
                self.assertIn(parca, str(c.exception))
                self.assertEqual(sorted(p.name for p in self.vd.iterdir()), [], "reddedilen geçiş dosya yazdı")
                with self.assertRaises(bg.GocReddi):
                    bg.geri(self.vd)

    def test_kuru_calistirma_yazmaz(self):
        self.M.write_text(json.dumps({"surum": 1, "tarih": BUGUN, "toplam": {"neon": 0, "astra": 0}}), encoding="utf-8")
        once = self.ham()
        rapor = self.kur(kuru=True)
        self.assertEqual(self.ham(), once)
        self.assertEqual(sorted(p.name for p in self.vd.iterdir()), ["butce.json"])
        self.assertEqual(rapor["yazilacak"], ["butce.json", bd.DEFTER_AD, bd.IZ_AD])


class TL10GecisCiti(Temel):
    """L10/DA10: geçişten sonra hiçbir sürüm eski yoldan hak, iade ya da taze dosya alamaz."""

    def _v1(self, neon=4):
        return {"surum": 1, "tarih": BUGUN, "tavan": {"neon": 10, "astra": 6},
                "toplam": {"neon": neon, "astra": 0},
                "oncelikler": {"voice": {"neon": 0, "astra": 0}, "news": {"neon": 0, "astra": 0},
                               "komixi": {"neon": neon, "astra": 0}, "backfill": {"neon": 0, "astra": 0}},
                "makineler": {bd.makine_adi(): {"neon": neon, "astra": 0}}}

    def _eski_yazici(self, surum, simdi):
        return dizi_kos(arsiv(surum), self.vd, [["ayir", "neon", "komixi", simdi], ["ayir", "neon", "voice", simdi],
                                                 ["iade", "neon", "komixi", simdi], ["ozet", simdi]])

    def _eski_hak_almadi(self, sonuc, mesaj):
        for adim in sonuc[:2]:
            self.assertNotEqual(adim[1], True, f"{mesaj}: eski yazıcı hak aldı ({adim})")

    def test_arsiv_yazicilari_isarete_karsi_hak_alamaz(self):
        self.kur()
        self.doldur(6)
        once = self.ham()
        for surum in ARSIV_SURUMLERI:
            for ad, simdi in (("bugun", T0 + 60), ("gec isci dunun saatiyle", T0 - GUN)):
                with self.subTest(surum=surum, zaman=ad):
                    sonuc = self._eski_yazici(surum, simdi)
                    self._eski_hak_almadi(sonuc, surum)
                    self.assertEqual(self.ham(), once, "eski yazıcı işareti ya da defteri değiştirdi")
        self.assertFalse(self.izin())

    def test_ithal_kurali(self):
        dun = {**self._v1(), "tarih": DUN}
        durumlar = {
            "gecerli": (self._v1(4), "gecerli", 4, None),
            "eski_gun": (dun, "eski_gun", 0, None),
            "yok": (None, "yok", 0, None),
            "baska makine var": ({**self._v1(), "makineler": {bd.makine_adi(): {"neon": 2, "astra": 0},
                                                              "baska": {"neon": 2, "astra": 0}}}, "kapali", 0, BUGUN),
            "makine toplami asar": ({**self._v1(), "makineler": {bd.makine_adi(): {"neon": 9, "astra": 0}}},
                                    "kapali", 0, BUGUN),
            "katman toplami tutmaz": ({**self._v1(), "toplam": {"neon": 1, "astra": 0}}, "kapali", 0, BUGUN),
            "gelecek tarih": ({**self._v1(), "tarih": "2027-01-05"}, "kapali", 0, BUGUN),
            "tarih gecersiz": ({**self._v1(), "tarih": "abc"}, "kapali", 0, BUGUN),
            "okunamaz": (b'{"surum": 1, "tarih": ', "kapali", 0, BUGUN),
            "cift anahtar": (json.dumps(self._v1()).encode()[:-1] + f', "tarih": "{DUN}"}}'.encode(), "kapali", 0, BUGUN),
        }
        for ad, (v1, aktarim, neon, kapali) in durumlar.items():
            with self.subTest(ad):
                self.ham_yaz({bd.DEFTER_AD: None, bd.IZ_AD: None, "butce.json": None})
                if v1 is not None:
                    self.M.write_bytes(v1 if isinstance(v1, bytes) else json.dumps(v1).encode("utf-8"))
                self.kur()
                isaret = json.loads(self.M.read_bytes())
                self.assertEqual((isaret["surum"], isaret["tarih"], isaret["toplam"], isaret["aktarim"]),
                                 ("tasindi", None, None, aktarim))
                self.assertEqual((isaret["makine"], isaret["depo_kimlik"]),
                                 (bd.makine_adi(), bd.depo_kimligi(self.vd, bd.makine_adi())))
                if isinstance(v1, dict):
                    self.assertEqual(isaret["aktarilan"], v1)
                d = self.defter()
                self.assertEqual((d["nesil"], d["onceki_ozet"], d["toplam"]["neon"], d["kapali_gun"], d["tarih"]),
                                 (1, sha(self.M.read_bytes()), neon, kapali, BUGUN))
                self.assertEqual(d["oncelikler"]["komixi"]["neon"], neon)
                self.assertEqual(self.iz()["ozet"], sha(self.L.read_bytes()))
                self.assertEqual(self.izin(), kapali is None, ad)

    def _oldur(self, n):
        r = subprocess.run([sys.executable, "-B", str(OLDUR), str(ARACLAR), str(self.vd), str(n), str(T0)],
                           capture_output=True, text=True, env=temiz_ortam(), timeout=120)
        self.assertEqual(r.returncode, 9, f"süreç {n}. yazmadan sonra ölmedi: {r.stderr[-300:]}")

    def test_ilk_yazmadan_sonra_olum_eski_yazici_citlenmis(self):
        """M-53 satırı: ilk kalıcı yazma İŞARET olmalı — süreç hemen ardından ölse bile eski kod hak alamaz."""
        self.M.write_bytes(json.dumps(self._v1(2)).encode("utf-8"))
        self._oldur(1)
        self._eski_hak_almadi(self._eski_yazici("da477336f0", T0 + 60), "ilk yazmadan sonra ölüm")
        self.assertEqual(json.loads(self.M.read_bytes())["surum"], "tasindi")
        self.hic_hak_yok("ilk yazmadan sonra ölüm (yeni kod)", simdi=T0 + 60)

    def test_her_yazmadan_sonra_olum_asla_acik_degil_yeniden_kosu_tamamlar(self):
        for n, beklenen_dosyalar in ((1, ["butce.json"]), (2, ["butce.json", bd.DEFTER_AD]),
                                     (3, ["butce.json", bd.DEFTER_AD, bd.IZ_AD])):
            with self.subTest(yazma=n):
                self.ham_yaz({bd.DEFTER_AD: None, bd.IZ_AD: None, "butce.json": None})
                self.M.write_bytes(json.dumps(self._v1(2)).encode("utf-8"))
                self._oldur(n)
                var = sorted(a for a, b in self.ham().items() if b is not None)
                self.assertEqual(var, sorted(beklenen_dosyalar))
                yarim = self.ham()
                if n < 3:
                    self.hic_hak_yok(f"{n}. yazmadan sonra ölüm", simdi=T0 + 60)
                    if n == 2:
                        self.assertEqual(self.durum(), "kurulmamis")
                self.kur()                                                   # yeniden koşu tamamlar
                tam = self.ham()
                for ad, b in yarim.items():
                    if b is not None:
                        self.assertEqual(tam[ad], b, f"yeniden koşu var olan {ad} dosyasını yeniden yazdı")
                self.assertEqual(self.defter()["toplam"]["neon"], 2)
                self.assertEqual(self.durum(), "acik")
                self.doldur(4)
                self.assertFalse(self.izin(), "aktarılan 2 + 4 = 6: yedinci hak verildi")
                once = self.ham()
                self.kur()                                                   # üçü de varken hiçbir şey değişmez
                self.assertEqual(self.ham(), once, "tamamlanmış geçişin yeniden koşusu dosya değiştirdi")

    def test_v1_dosyasi_isaretin_uzerine_geri_konur(self):
        self.M.write_bytes(json.dumps(self._v1(0)).encode("utf-8"))
        v1 = self.M.read_bytes()
        self.kur()
        self.doldur(2)
        self.M.write_bytes(v1)                                               # yedekten geri yükleme
        self.hic_hak_yok("v1 geri kondu")
        self.assertEqual(self.durum(), "gecis_bozuk")
        self.kur()                                                           # yeniden çitler, bugünü kapatır
        isaret = json.loads(self.M.read_bytes())
        self.assertEqual((isaret["surum"], isaret["aktarim"]), ("tasindi", "kapali"))
        self.hic_hak_yok("yeniden çit sonrası bugün")
        self.assertEqual(self.durum(), "kapali_gun")
        self.assertEqual(self.defter()["toplam"]["neon"], 2)
        self.saat[0] = T0 + GUN
        self.assertTrue(self.izin())

    def test_baska_deponun_isareti(self):
        self.kur()
        self.doldur(1)
        i = json.loads(self.M.read_bytes())
        i["depo_kimlik"] = "f" * 32
        self.M.write_bytes(json.dumps(i).encode("utf-8"))
        self.hic_hak_yok("başka deponun işareti")
        self.assertEqual(self.durum(), "gecis_bozuk")
        self.M.unlink()
        self.hic_hak_yok("işaret silindi")
        self.assertEqual(self.durum(), "gecis_bozuk")

    def test_yeni_kod_eski_kilidi_acmaz(self):
        for yol in sorted(ARACLAR.glob("*.py")):
            if yol.name in ("buyuk_model.py", "bm_goc.py"):
                continue
            self.assertNotIn("butce.lock", yol.read_text(encoding="utf-8"), f"{yol.name} eski kilidi anıyor")
        self.assertNotIn("butce.lock", (ARACLAR / "bm_defter.py").read_text(encoding="utf-8"))
        self.kur()
        (self.vd / "butce.lock").unlink()
        rez = bd.ayir("neon", "komixi", veri_dizin=self.vd, ayar=AYAR)
        bd.iade(rez)
        self.doldur(2)
        self.iade()
        bm.butce_ozeti(veri_dizin=self.vd, ayar=AYAR, simdi=T0)
        self.assertFalse((self.vd / "butce.lock").exists(), "geçişten sonra eski kilit dosyası yeniden açıldı")
        self.assertTrue((self.vd / "defter.lock").exists())


class TL11KapaliGun(Temel):
    """L9/L10: kapalı gün tavan ayarı yükselse de kapalıdır; `geri` kapasite kazandırmaz."""

    def test_kapali_gun_tavan_yukselince_acilmaz(self):
        self.M.write_text(json.dumps({"surum": 1, "tarih": BUGUN, "toplam": {"neon": 3, "astra": 0},
                                      "oncelikler": {}, "makineler": {"baska": {"neon": 3, "astra": 0}}}),
                          encoding="utf-8")
        self.kur()
        buyuk = {**AYAR, "neon_gunluk_tavan": 1000, "astra_gunluk_tavan": 1000}
        for model in ("neon", "astra"):
            for onc in ("voice", "komixi"):
                self.assertFalse(self.izin(model, onc, ayar=buyuk))
        o = bm.butce_ozeti(veri_dizin=self.vd, ayar=buyuk, simdi=T0)
        self.assertIs(o["bozuk"], True)
        self.assertEqual(o["oncelik_kalan"]["voice"], {"neon": 0, "astra": 0})

    def test_geri_kapasite_kazandirmaz(self):
        self.kur()
        self.doldur(6)
        self.assertTrue(self.ayir("astra", "news")[0])
        rapor = bg.geri(self.vd)
        v1 = json.loads(self.M.read_bytes())
        self.assertEqual((v1["surum"], v1["tarih"], v1["toplam"]), (1, BUGUN, {"neon": 6, "astra": 1}))
        self.assertEqual(v1["oncelikler"]["komixi"], {"neon": 6, "astra": 0})
        self.assertEqual(v1["makineler"], {bd.makine_adi(): {"neon": 6, "astra": 1}})
        self.assertFalse(self.L.exists() or self.Z.exists())
        hedef = pathlib.Path(rapor["tasinan_dizin"])
        self.assertEqual(hedef.parent, self.vd)
        self.assertRegex(hedef.name, r"^_geri-\d+$")
        self.assertEqual(sorted(p.name for p in hedef.iterdir()), [bd.IZ_AD, bd.DEFTER_AD, bg.GERI_GUNLUK_AD])
        self.assertFalse(bm.bm_gecis_var(self.vd))
        self.assertFalse(self.izin(simdi=T0), "geri alma sonrası başlangıç dalı kodu yedinci Komixi hakkını verdi")
        self.assertTrue(self.izin("neon", "voice", simdi=T0))
        sonuc = dizi_kos(arsiv("da477336f0"), self.vd, [["ayir", "neon", "komixi", T0 + 60]])
        self.assertEqual(sonuc[0][1], False)

    def test_kapali_gunde_geri_bugunu_acmaz(self):
        self.M.write_text(json.dumps({"surum": 1, "tarih": BUGUN, "toplam": {"neon": 3, "astra": 0},
                                      "oncelikler": {}, "makineler": {"baska": {"neon": 3, "astra": 0}}}),
                          encoding="utf-8")
        self.kur()
        bg.geri(self.vd)
        self.hic_hak_yok("kapalı günde geri", simdi=T0)
        self.assertTrue(self.izin(simdi=T0 + GUN))


class TS4aTabanlaEsit(Temel):
    """D1/T-S4a: geçerli durumda, geçişten sonra defter kararları başlangıç dalıyla aynıdır (ayrı süreçlerde)."""

    def _adimlar(self, tohum, n=260):
        r = random.Random(tohum)
        adimlar = []
        for i in range(n):
            t = T0 + i
            model = r.choice(("neon", "neon", "astra"))
            onc = r.choice(("voice", "news", "komixi", "komixi", "backfill", "bilinmeyen"))
            adimlar.append([r.choice(("ayir", "ayir", "ayir", "bak")), model, onc, t])
            if i % 40 == 39:
                adimlar.append(["ozet", t])
        adimlar.append(["ozet", T0 + n])
        return adimlar

    def test_bos_baslangic_ayni_kararlar(self):
        for tohum, ayar in ((1, AYAR), (2, {})):
            with self.subTest(tohum=tohum):
                adimlar = self._adimlar(tohum, 260 if ayar else 900)
                with tempfile.TemporaryDirectory() as g:
                    taban = dizi_kos(arsiv("da477336f0"), pathlib.Path(g), adimlar, ayar)
                with tempfile.TemporaryDirectory() as g:
                    aday = dizi_kos(ARACLAR, pathlib.Path(g), [["kur", T0 - 5]] + adimlar, ayar)
                self.assertEqual(aday[0], ["kur"])
                self.assertEqual(aday[1:], taban)
                self.assertGreater(sum(1 for a in taban if a[0] == "ayir" and a[1] is True), 10)
                self.assertGreater(sum(1 for a in taban if a[0] == "ayir" and a[1] is False), 10)

    def test_gun_ortasinda_gecis_ayni_kararlar(self):
        adimlar = self._adimlar(3)
        with tempfile.TemporaryDirectory() as g:
            taban = dizi_kos(arsiv("da477336f0"), pathlib.Path(g), adimlar)
        with tempfile.TemporaryDirectory() as g:
            ilk = dizi_kos(arsiv("da477336f0"), pathlib.Path(g), adimlar[:60])
            son = dizi_kos(ARACLAR, pathlib.Path(g), [["kur", T0 + 59.5]] + adimlar[60:])
        self.assertEqual(ilk + son[1:], taban)

    def test_ayir_iade_ayni_kararlar(self):
        r = random.Random(5)
        adimlar = []
        for i in range(120):
            t = T0 + i
            model, onc = r.choice(("neon", "astra")), r.choice(("voice", "news", "komixi", "backfill"))
            adimlar.append(["ayir", model, onc, t])
            adimlar.append(["iade", model, onc, t] if i % 3 != 2 else ["bak", model, onc, t])
        adimlar.append(["ozet", T0 + 200])
        # tabanda iade her zaman düşer; adayda yalnız verilmiş hak iade edilir: reddedilen ayırmadan sonra iade koyma
        # (iadeyi çıkarmak sonraki kararları değiştirebilir: liste değişmeyene dek yinele)
        gecerli = adimlar
        while True:
            with tempfile.TemporaryDirectory() as g:
                taban = dizi_kos(arsiv("da477336f0"), pathlib.Path(g), gecerli)
            kalan, atla = [], False
            for adim, sonuc in zip(gecerli, taban):
                if adim[0] == "iade" and atla:
                    atla = False
                    continue
                atla = adim[0] == "ayir" and sonuc[1] is not True
                kalan.append(adim)
            if len(kalan) == len(gecerli):
                break
            gecerli = kalan
        with tempfile.TemporaryDirectory() as g:
            aday = dizi_kos(ARACLAR, pathlib.Path(g), [["kur", T0 - 5]] + gecerli)
        self.assertEqual(aday[1:], taban)
        self.assertGreater(sum(1 for a in gecerli if a[0] == "iade"), 15)

    def test_gecisten_once_baslangic_dali_govdesi_kosar(self):
        self.assertFalse(bm.bm_gecis_var(self.vd))
        self.assertEqual(self.ayir(simdi=T0), (True, ""))
        self.assertEqual(sorted(p.name for p in self.vd.iterdir()), ["butce.json", "butce.lock"])
        self.assertEqual(json.loads(self.M.read_bytes())["surum"], 1)


class DefterStres(Temel):
    """§8.5: P süreç × K ayırma -> verilen hak sayısı = son toplam ≤ tavan; her gözlemde çift geçerli."""

    def test_cok_surecli_ayirma(self):
        ayar = {"neon_gunluk_tavan": 40, "astra_gunluk_tavan": 6,
                "oncelik_tabanlari": {"voice": 0.0, "news": 0.0, "komixi": 0.0, "backfill": 0.0}}
        self.saat[0] = None                       # gerçek saat: işçi süreçleri de gerçek saati kullanır
        with mock.patch.object(bd, "saat", __import__("time").time):
            self.kur()
            ay = pathlib.Path(self._g.name) / "ayar.json"
            ay.write_text(json.dumps(ayar), encoding="utf-8")
            P, K = 6, 12
            isciler = [subprocess.Popen([sys.executable, "-B", str(STRES), "defter", str(ARACLAR), str(self.vd),
                                         str(K), str(ay)], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                        text=True, env=temiz_ortam()) for _ in range(P)]
            gozlem = []
            while any(p.poll() is None for p in isciler):
                gozlem.append(bd.durum(self.vd))
            ciktilar = [p.communicate(timeout=120) for p in isciler]
            self.assertEqual([p.returncode for p in isciler], [0] * P, [c[1][-200:] for c in ciktilar])
            verilen = sum(int(c[0].strip()) for c in ciktilar)
            d = self.defter()
            self.assertEqual(verilen, 40)             # 72 istek, tavan 40
            self.assertEqual((d["toplam"]["neon"], d["oncelikler"]["voice"]["neon"], len(d["acik"])), (40, 40, 40))
            self.assertEqual(set(gozlem), {"acik"})
            self.assertGreater(len(gozlem), 3)
            self.assertEqual(self.iz()["ozet"], sha(self.L.read_bytes()))
            self.assertEqual(d["nesil"], 41)


class TL11cIlkTanik(Temel):
    """B6 (i): geçiş, önceden var olan tanıksız deneme deposuna ilk tanığı yazar; bozuk ya da tanığıyla çelişen depo
    kapalı kalır (A4)."""

    DEPO = {"surum": 3, "kayitlar": {}, "gonderimler": {},
            "gecmis": [{"clip": "klip-1", "tur": 1, "neden": "elle", "epoch": 5.0}]}

    def _bs(self):
        import bm_sonuc
        return bm_sonuc

    def _depo(self, veri=None):
        bs = self._bs()
        y = self.vd / bs.DEPO_AD
        y.write_bytes(bm_depo.kodla(self.DEPO if veri is None else veri))
        return y, self.vd / bs.IZ_AD

    def _kapali(self):
        bs = self._bs()
        try:
            bs.oku(self.vd)
        except bs.DepoKapali as e:
            return e.neden
        return None

    def test_gecis_ilk_tanigi_yazar(self):
        bs = self._bs()
        depo, iz = self._depo()
        once = depo.read_bytes()
        self.assertEqual(self._kapali(), "depo_uyusmuyor", "hazırlık: tanıksız depo açık")
        kuru = self.kur(kuru=True)
        self.assertIn(bs.IZ_AD, kuru["yazilacak"])
        self.assertFalse(iz.exists(), "kuru koşu tanık yazdı")
        rapor = self.kur()
        self.assertIn(bs.IZ_AD, rapor["yazilacak"])
        self.assertEqual(json.loads(iz.read_bytes()),
                         {"surum": 1, "ozet": hashlib.sha256(once).hexdigest(), "onceki": ""})
        self.assertEqual(depo.read_bytes(), once)
        self.assertEqual(bs.oku(self.vd)["gecmis"], self.DEPO["gecmis"])
        self.assertNotIn(bs.IZ_AD, self.kur()["yazilacak"], "yinelenen geçiş tanığı yeniden yazdı")

    def test_deposu_olmayan_gecis_tanik_yazmaz(self):
        bs = self._bs()
        self.assertNotIn(bs.IZ_AD, self.kur()["yazilacak"])
        self.assertFalse((self.vd / bs.IZ_AD).exists())

    def test_bozuk_depo_taniklanmaz(self):
        bs = self._bs()
        for ad, veri in (("alan eksik", {"surum": 3, "kayitlar": {}}), ("bicim", None)):
            with self.subTest(ad):
                depo, iz = self._depo(veri or self.DEPO)
                if veri is None:
                    depo.write_bytes(b"{yarim")
                self.assertNotIn(bs.IZ_AD, self.kur()["yazilacak"])
                self.assertFalse(iz.exists())
                self.assertEqual(self._kapali(), "depo_bozuk")

    def test_celisen_tanik_ezilmez(self):
        bs = self._bs()
        depo, iz = self._depo()
        eski = bm_depo.kodla({"surum": 1, "ozet": "0" * 64, "onceki": ""})
        iz.write_bytes(eski)
        self.assertNotIn(bs.IZ_AD, self.kur()["yazilacak"])
        self.assertEqual(iz.read_bytes(), eski)
        self.assertEqual(self._kapali(), "depo_uyusmuyor")


class KuruSinifRaporu(Temel):
    """§5.2 / adım 12: `bm_goc kur --kuru` düğme açılmadan önce her klibin başlayacağı sınıfı sayar; hiçbir şey yazmaz."""

    OGELER = {
        "geri-cekilen": {"tur": "klip", "otomatik_red": True},
        "geri-cekilen-yayinda": {"tur": "klip", "otomatik_red": True, "youtube": "https://youtu.be/a"},
        "yayinda": {"tur": "klip", "youtube": "https://youtu.be/b", "onay": {"zaman": "z"}},
        "elle-1": {"tur": "klip", "onay": {"zaman": "z"}},
        "elle-2": {"tur": "klip", "onay": {"zaman": "z"}, "yayinda": {"mp4": "x"}},
        "oto": {"tur": "klip", "otomatik": True, "onay": {"zaman": "z", "otomatik": True}},
        "muhurlu": {"tur": "klip", "onay": {"zaman": "z", "muhur": "m" * 64, "nesil": 1}},
        "eski-ret": {"tur": "klip", "otomatik": True, "otomatik_red": {"neden": "juri", "gecici": False}},
        "kurtarma": {"tur": "klip", "elle_kurtarma": {"zaman": "z"}},
        "derleme": {"tur": "derleme", "onay": {"zaman": "z"}},
        "bozuk": "metin",
    }
    BEKLENEN = {"DEGERLENDIR (elle onay: karar olumluysa yeniden onay ister)": 2,
                "DEGERLENDIR (eski karar ya da kararsız)": 2,
                "DEGERLENDIR (otomatik onay)": 1,
                "MUHURLU ONAY (çalışırken HAZIR / ONAY_GEREK / SURESI_DOLDU)": 1,
                "SAHIP_GERI_CEKTI": 2, "YAYINDA": 1, "sayılmayan (klip değil ya da bozuk kayıt)": 2}

    def manifest(self, ogeler):
        yol = self.vd.parent / "klipler.json"
        yol.write_text(json.dumps({"surum": 1, "taban": "https://ornek.test/klip/", "rev": 3, "ogeler": ogeler}, ensure_ascii=False), encoding="utf-8")
        return yol

    def test_her_klibin_baslayacagi_sinif_sayilir(self):
        self.assertEqual(bg.sinif_raporu(self.OGELER), self.BEKLENEN)
        self.assertEqual(bg.sinif_raporu(None), {})

    def test_kuru_calistirma_sinif_raporunu_ekler_ve_hicbir_sey_yazmaz(self):
        yol = self.manifest(self.OGELER)
        once = (yol.read_bytes(), sorted(p.name for p in self.vd.parent.rglob("*")))
        rapor = self.kur(kuru=True, manifest=yol)
        self.assertEqual(rapor.get("siniflar"), self.BEKLENEN)
        self.assertEqual((yol.read_bytes(), sorted(p.name for p in self.vd.parent.rglob("*"))), once)

    def test_okunamayan_manifest_soylenir_gecis_raporu_yine_verilir(self):
        yol = self.manifest({})
        yol.write_text("{bozuk", encoding="utf-8")
        rapor = self.kur(kuru=True, manifest=yol)
        self.assertEqual((rapor.get("siniflar"), rapor["kuru"]), ({"hata": "manifest_okunamadi"}, True))
        self.assertEqual(self.kur(kuru=True, manifest=yol.with_name("yok.json")).get("siniflar"), {})

    def test_gercek_gecis_manifesti_okumaz(self):
        self.assertNotIn("siniflar", self.kur(manifest=self.manifest(self.OGELER)))

    def test_komut_satiri_kuru_rapora_siniflari_katar(self):
        yol = self.manifest(self.OGELER)
        cikti = io.StringIO()
        with mock.patch.object(bm, "veri_dizini", return_value=self.vd), mock.patch.object(bg, "_onkosul", lambda vd: None), \
                mock.patch.dict(os.environ, {"KLIP_MANIFEST": str(yol)}), contextlib.redirect_stdout(cikti):
            kod = bg.main(["kur", "--kuru"])
        self.assertEqual((kod, json.loads(cikti.getvalue()).get("siniflar")), (0, self.BEKLENEN))


if __name__ == "__main__":
    unittest.main()
