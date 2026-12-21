"""Komixi paylaşım komutu (panel → komut kuyruğu → yayın akışı): tek klip, HERKESE AÇIK YouTube Short,
aynı komut iki kez tek yükleme, süresi dolan komut yok sayılır, zamanlanmış turlar komutsuz klip yüklemez."""
import json
import tempfile
import pathlib
import sys
import unittest
from datetime import timedelta

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "tools"))
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import klip_sosyal as ks  # noqa: E402
import panel_komut as pk  # noqa: E402
import sosyal_yayinla as sy  # noqa: E402
from panel import dogrula as dg  # noqa: E402
from test_klip_yayin import KLIP_SIRLARI, KlipAg, KlipPaylasim, oge  # noqa: E402
from test_sosyal_yayinla import BUGUN, SIMDI, SIRLAR, YasakAg  # noqa: E402

ID1, ID2 = "a" * 32, "b" * 32
IMZA = "0123456789abcdef"


from test_kesit_paylas import KimlikAg, SHA, kaydet


class GovdeAg(KimlikAg):
    """YouTube yükleme isteğinin gövdesini de saklar (gizlilik denetimi için)."""

    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.govdeler = []

    def ham(self, method, url, *, govde=None, basliklar=None, zaman=300):
        if url.split("?")[0] == sy.YT_UST and method == "POST":
            self.govdeler.append(json.loads(govde))
        return super().ham(method, url, govde=govde, basliklar=basliklar, zaman=zaman)


def kkomut(kid=ID1, oge_id="k1", kip="paylas", zaman=None, son=None, olusturma=None, metin=None, eski=False):
    """Panelin onay anında dondurduğu sürüm: kütüphane imzası + gösterilen başlık/açıklama/etiket özeti."""
    olusturma = olusturma or SIMDI - timedelta(minutes=5)
    son = son or olusturma + timedelta(days=3)
    k = {"id": kid, "tur": "komixi_paylas", "oge": oge_id, "dil": "tr", "ad": "youtube", "kip": kip,
         "olusturma": olusturma.isoformat(), "son": son.isoformat(), "kim": "cio"}
    k.update(gizlilik="public", hesaplar={"youtube":"UC"+"a"*22})
    if not eski:
        k.update(imza=IMZA, metin_ozeti=ks.metin_ozeti(metin or oge()["metin"]), video_sha256=SHA)
    if zaman is not None:
        k["zaman"] = zaman.isoformat()
    return k


ID3 = "c" * 32


def ikomut(hedef=ID1, kid=ID3, oge_id="k1", olusturma=None):
    """Panelin "Paylaşımı iptal et" komutu: hedef = iptal edilen komixi_paylas komutunun kimliği."""
    olusturma = olusturma or SIMDI - timedelta(minutes=2)
    return {"id": kid, "tur": "komixi_iptal", "oge": oge_id, "dil": "tr", "ad": "youtube", "hedef": hedef,
            "olusturma": olusturma.isoformat(), "son": (olusturma + timedelta(days=3)).isoformat(), "kim": "cio"}


class KomutSemasi(unittest.TestCase):
    def test_gecerli_komixi_komutu(self):
        self.assertEqual(dg.komut_hatasi(kkomut()), [])
        self.assertTrue(pk.komut_gecerli(kkomut()))
        z = kkomut(kip="zamanla", zaman=SIMDI + timedelta(hours=3))
        self.assertEqual(dg.komut_hatasi(z), [])
        self.assertTrue(pk.komut_gecerli(z))

    def test_instagram_ve_yanlis_kip_reddedilir(self):
        k = kkomut()
        k["ad"] = "instagram_reel"
        self.assertTrue(any("YouTube Shorts" in h for h in dg.komut_hatasi(k)))
        self.assertFalse(pk.komut_gecerli(k))
        k = kkomut(kip="gizli")
        self.assertIn("Paylaşım kipi geçersiz.", dg.komut_hatasi(k))
        self.assertFalse(pk.komut_gecerli(k))

    def test_zaman_denetimi(self):
        self.assertIn("Zamanlanan saat geçersiz.", dg.komut_hatasi(kkomut(kip="zamanla")))
        self.assertIn("Zamanlanan saat geçersiz.",
                      dg.komut_hatasi(kkomut(kip="zamanla", zaman=SIMDI + timedelta(days=9))))
        self.assertIn("Zaman yalnız zamanlanmış paylaşımda verilir.",
                      dg.komut_hatasi(kkomut(kip="simdi", zaman=SIMDI)))
        self.assertIn("Komut süresi geçersiz.", dg.komut_hatasi(kkomut(son=SIMDI + timedelta(days=10))))

    def test_eski_simdi_paylas_24_saat_sinirini_korur(self):
        k = {"id": ID1, "tur": "simdi_paylas", "oge": "x", "dil": "tr", "ad": "x", "kip": "simdi",
             "olusturma": SIMDI.isoformat(), "son": (SIMDI + timedelta(hours=6)).isoformat(), "kim": "cio"}
        self.assertIn("Komutta bilinmeyen alan.", dg.komut_hatasi(k))

    def test_yeni_komut_onaylanan_surumu_tasimali_eski_kuyruk_bozulmaz(self):
        istek = {"surum": 1, "id": "c" * 32, "son": (SIMDI + timedelta(minutes=10)).isoformat(), "mesaj": "Komixi paylaş",
                 "kim": "cio", "tur": "komut_ekle", "dosya": dg.KOMUT, "komut": kkomut(eski=True)}
        with self.assertRaisesRegex(dg.Hata, "onaylanan sürüm"):
            dg.istek_dogrula(istek, SIMDI)
        for alan, bozuk in (("imza", "i-kl1"), ("metin_ozeti", "x" * 64)):
            k = kkomut()
            k[alan] = bozuk
            self.assertIn("Onaylanan sürüm bilgisi geçersiz.", dg.komut_hatasi(k, yeni=True))
        # kuyrukta duran eski biçim komut yeni yazmaları engellemez (iş akışı onu açık bir sonuçla reddeder)
        self.assertEqual(dg.komutlar_dogrula({"surum": 1, "komutlar": [kkomut(eski=True), kkomut(ID2)]}), [])
        self.assertTrue(pk.komut_gecerli(kkomut(eski=True)))

    def test_panelin_metin_ozeti_is_akisininkiyle_ayni(self):
        from panel import komixi_c
        m = {"baslik": "Eray şaşırdı 🎮 ĞÜŞİÖÇ", "aciklama": "a\nb", "etiketler": ["#Eray", "#Kick"]}
        self.assertEqual(komixi_c.metin_ozeti(m), ks.metin_ozeti(m))

    def test_iptal_komutu_semasi(self):
        self.assertEqual(dg.komut_hatasi(ikomut(), yeni=True), [])
        self.assertTrue(pk.komut_gecerli(ikomut()))
        for bozuk in ({"hedef": "x" * 32}, {"hedef": None}, {"ad": "instagram"}, {"kip": "paylas"}):
            k = {**ikomut(), **bozuk}
            self.assertTrue(dg.komut_hatasi(k, yeni=True), bozuk)
            self.assertFalse(pk.komut_gecerli(k), bozuk)
        self.assertTrue(dg.komut_hatasi({**ikomut(), "hedef": ID3}, yeni=True), "komut kendini iptal edemez")

    def test_kuyruga_ayni_komut_iki_kez_eklenmez(self):
        an = SIMDI
        istek = {"surum": 1, "id": "c" * 32, "son": (an + timedelta(minutes=10)).isoformat(), "mesaj": "Komixi paylaş",
                 "kim": "cio", "tur": "komut_ekle", "dosya": dg.KOMUT, "komut": kkomut()}
        dg.istek_dogrula(istek, an)
        with tempfile.TemporaryDirectory() as d:
            kok = pathlib.Path(d)
            (kok/"sosyal").mkdir()
            (kok/dg.AYAR).write_text(json.dumps({"klip":{"youtube_kanal_kimligi":"UC"+"a"*22}}))
            (kok/dg.DEFTER).write_text("{}")
            m1 = dg.uygula(dg.KOMUT, None, istek, an, kok=kok)
            m2 = dg.uygula(dg.KOMUT, m1, istek, an, kok=kok)
        self.assertEqual(m1, m2)
        self.assertEqual(len(json.loads(m2)["komutlar"]), 1)


class KomixiPaylas(KlipPaylasim):
    def setUp(self):
        super().setUp()
        self.sosyal = self.kok / "sosyal"
        self.sosyal.mkdir(exist_ok=True)
        (self.sosyal / "gonderilenler.json").write_text("{}")

    def klip_yaz(self, ogeler, bagla=ID1):
        """Bilgisayar hazırlığı bitmiş say: onay, panel komutuna bağlı (panel_ajan.is_paylas_hazirla yazar)."""
        for o in ogeler.values():
            if bagla and isinstance(o.get("onay"), dict):
                o["onay"].setdefault("panel_komut", bagla)
                o['onay'].setdefault('video_sha256', SHA)
                if isinstance(o.get('yayinda'), dict):
                    o['yayinda'].setdefault('video_sha256', SHA)
        return super().klip_yaz(ogeler)

    def ayar_(self, **ek):
        a = self.hesap_ayari(instagram=False, **ek)
        a["youtube"] = {"gizlilik": "private"}   # ortak ayar gizli olsa bile panel paylaşımı açık gider
        a["klip"]["youtube_kanal_kimligi"] = "UC"+"a"*22
        return a

    def test_komixi_ayni_boyda_farkli_video(self):
        self.klip_yaz({"k1": oge()})
        ag = GovdeAg()
        ag.indir = lambda *args: b"x"*16
        durum, _ = self.paylas(kkomut(kip="simdi"), self.ayar_(), ag)
        self.assertEqual(durum, "atlandi")
        self.assertFalse(self.yuklemeler(ag))

    def paylas(self, k, a, ag, dry=False, simdi=SIMDI, tum=None):
        return sy.komixi_paylas(k, a, [], kayit_yolu=self.kayit, manifest_yolu=self.manifest,
                                tum={**SIRLAR, **KLIP_SIRLARI} if tum is None else tum, ag=ag, dry_run=dry,
                                simdi=simdi, klip_yolu=self.klip, cikti=lambda *_: None,
                                iptal_denetle=lambda _:False, rezervasyon=kaydet(self.kayit))

    def yuklemeler(self, ag):
        return [c for c in ag.cagrilar if c == ("POST", sy.YT_UST)]

    def test_zamanlanmis_tur_komutsuz_klip_yuklemez(self):
        self.klip_yaz({"k1": oge()})
        ag = GovdeAg()
        g, hata, _ = self.kos(ag, self.ayar_(), klip_yalniz=set())
        self.assertEqual((g, hata, ag.cagrilar, self.kayitlar()), (0, [], [], {}))

    def test_paylas_tek_herkese_acik_short_ikinci_komut_atlanir(self):
        self.klip_yaz({"k1": oge(onay={"zaman": "2026-11-18T10:00:00Z", "ozet": "ozet1", "otomatik": True,
                                       "metin_ozeti": oge()["onay"]["metin_ozeti"]})})
        ag = GovdeAg()
        durum, ayrinti = self.paylas(kkomut(), self.ayar_(), ag, simdi=SIMDI.replace(hour=12))
        self.assertEqual(durum, "tamam", ayrinti)
        self.assertEqual(len(self.yuklemeler(ag)), 1)
        self.assertEqual(ag.govdeler[0]["status"]["privacyStatus"], "public", "otomatik onaylı klip de açık gider")
        snippet = ag.govdeler[0]["snippet"]
        m = ks.aday_metni(oge())
        self.assertEqual((snippet["title"], snippet["description"], snippet["tags"]),
                         (m["baslik"], m["aciklama"], m["etiketler"]))
        self.assertEqual(list(self.kayitlar()), ["k1|klip|youtube|short"])
        self.assertTrue(ks.yukle(self.klip)["ogeler"]["k1"]["youtube"].startswith("https://www.youtube.com/shorts/"))
        durum, ayrinti = self.paylas(kkomut(ID2), self.ayar_(), ag, simdi=SIMDI.replace(hour=13))
        self.assertEqual(durum, "atlandi")
        self.assertEqual(len(self.yuklemeler(ag)), 1)

    def test_herkese_acik_govde(self):
        x = ks.aday_uret("k1", oge(onay={"zaman": "z", "ozet": "o", "otomatik": True, "metin_ozeti": "m"}))
        self.assertTrue(x["otomatik_gizli"])
        a = sy.komixi_ayari(self.ayar_(), False)
        g = sy.yt_govde("tr", {**x, "otomatik_gizli": False}, "", a)
        self.assertEqual(g["status"]["privacyStatus"], "public")
        self.assertFalse(any(any(h.values()) for h in a["hesaplar"].values()), "haber hesapları kapalı")
        self.assertEqual((a["klip"]["instagram"], a["klip"]["otomatik_gizli"], a["turler"]["derleme"]), (False, False, False))

    def test_manual_paylas_cannot_insert_while_automatic_private_receipt_exists(self):
        # A serialized workflow may see a new manual approval before the old automatic
        # upload URL reaches the manifest. The real receipt guard must still stop it.
        for durum in ("niyet", "tamam", "sahipsiz"):
            with self.subTest(durum):
                self.klip_yaz({"k1": oge()})
                self.kayit.write_text(json.dumps({"k1|klip|youtube|short": {
                    "id": "k1", "hesap": "klip", "platform": "youtube", "sosyal_tur": "klip",
                    "gizli": True, "durum": durum, "onay_nesil": 1, "medya_sha256": SHA,
                }}), encoding="utf-8")
                ag = GovdeAg()
                sonuc, neden = self.paylas(kkomut(kip="simdi"), self.ayar_(), ag)
                self.assertEqual(sonuc, "atlandi", neden)
                self.assertIn("zaten paylaşılmış", neden)
                self.assertEqual(self.yuklemeler(ag), [])
                self.assertEqual(ag.cagrilar, [])

    def test_sessiz_saatte_paylas_bekler_simdi_gider(self):
        self.klip_yaz({"k1": oge()})
        a = self.ayar_(sessiz_saat_utc={"bas": 19, "son": 10})
        ag = GovdeAg()
        durum, ayrinti = self.paylas(kkomut(), a, ag, simdi=SIMDI.replace(hour=22))
        self.assertEqual(durum, "bekle", ayrinti)
        self.assertEqual((ag.cagrilar, self.kayitlar()), ([], {}))
        durum, ayrinti = self.paylas(kkomut(kip="simdi"), a, ag, simdi=SIMDI.replace(hour=22))
        self.assertEqual(durum, "tamam", ayrinti)
        self.assertEqual(len(self.yuklemeler(ag)), 1)

    def test_komixi_gunluk_toplam_simdi_ile_de_asilmaz(self):
        self.klip_yaz({"k1": oge()})
        a = self.ayar_(komixi_gunluk_toplam=0)
        durum, _ = self.paylas(kkomut(kip="simdi"), a, YasakAg(), simdi=SIMDI.replace(hour=12))
        self.assertEqual(durum, "bekle")

    def test_shorts_siniri_hazir_olmayan_ve_instagram(self):
        uzun = oge()
        uzun["yayinda"]["sure"] = 181.0
        self.klip_yaz({"k1": uzun, "k2": oge(yayinda=False)})
        durum, ayrinti = self.paylas(kkomut(), self.ayar_(), YasakAg())
        self.assertEqual(durum, "atlandi")
        self.assertIn("Shorts", ayrinti)
        durum, ayrinti = self.paylas(kkomut(oge_id="k2"), self.ayar_(), YasakAg())
        self.assertEqual(durum, "bekle")   # PC medyayı hazırlayana dek komut süresince bekler, ağa çıkılmaz
        self.assertIn("hazır değil", ayrinti)
        durum, _ = self.paylas(kkomut(oge_id="yok"), self.ayar_(), YasakAg())
        self.assertEqual(durum, "atlandi")

    def test_eski_bicim_komut_tahminle_paylasilmaz(self):
        self.klip_yaz({"k1": oge()})
        durum, ayrinti = self.paylas(kkomut(eski=True, kip="simdi"), self.ayar_(), YasakAg(), simdi=SIMDI.replace(hour=12))
        self.assertEqual(durum, "atlandi")
        self.assertIn("eski biçimde", ayrinti)
        self.assertIn("yeniden Paylaş", ayrinti)
        self.assertEqual(self.kayitlar(), {})

    def test_onaydan_sonra_degisen_metin_paylasilmaz(self):
        self.klip_yaz({"k1": oge(baslik="Sonradan değişen başlık | Eray")})
        durum, ayrinti = self.paylas(kkomut(kip="simdi"), self.ayar_(), YasakAg(), simdi=SIMDI.replace(hour=12))
        self.assertEqual(durum, "atlandi")
        self.assertIn("Başlık/açıklama", ayrinti)
        self.assertEqual(self.kayitlar(), {})

    def test_baska_komuta_bagli_ya_da_sonradan_yeniden_onaylanan_klip_paylasilmaz(self):
        self.klip_yaz({"k1": oge()}, bagla=ID2)
        durum, ayrinti = self.paylas(kkomut(kip="simdi"), self.ayar_(), YasakAg(), simdi=SIMDI.replace(hour=12))
        self.assertEqual(durum, "atlandi")
        self.assertIn("daha yeni bir Paylaş", ayrinti)
        # hazırlık henüz yok (onay komuttan eski): bekler
        o = oge()
        o["onay"]["zaman"] = (SIMDI - timedelta(days=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
        self.klip_yaz({"k1": o}, bagla=None)
        durum, ayrinti = self.paylas(kkomut(kip="simdi"), self.ayar_(), YasakAg(), simdi=SIMDI.replace(hour=12))
        self.assertEqual(durum, "bekle")
        self.assertIn("bilgisayar", ayrinti)
        # komuttan SONRA başka yoldan yeniden onaylandı (bu komuta bağlı değil): onaylanan sürüm bu değil
        o = oge()
        o["onay"]["zaman"] = (SIMDI - timedelta(minutes=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
        self.klip_yaz({"k1": o}, bagla=None)
        durum, ayrinti = self.paylas(kkomut(kip="simdi"), self.ayar_(), YasakAg(), simdi=SIMDI.replace(hour=12))
        self.assertEqual(durum, "atlandi")
        self.assertIn("onaydan sonra değişti", ayrinti)
        self.assertEqual(self.kayitlar(), {})

    def test_deneme_agsiz_ve_deftersiz(self):
        self.klip_yaz({"k1": oge()})
        durum, ayrinti = self.paylas(kkomut(kip="simdi"), self.ayar_(), YasakAg(), dry=True)
        self.assertEqual(durum, "tamam", ayrinti)
        self.assertEqual(self.kayitlar(), {})

    def _kuyruk(self, *komutlar):
        (self.sosyal / pk.KOMUT_AD).write_text(json.dumps({"surum": 1, "komutlar": list(komutlar)}), encoding="utf-8")

    def _isle(self, ag, simdi, a=None):
        a = a or self.ayar_()
        return pk.komutlari_isle(self.sosyal, simdi, lambda k: self.paylas(k, a, ag, simdi=simdi),
                                 dry_run=False, cikti=lambda *_: None)

    def test_ayni_komut_iki_kez_ve_is_akisi_yeniden_denemesi_tek_yukleme(self):
        self.klip_yaz({"k1": oge()})
        self._kuyruk(kkomut(), kkomut())          # aynı kimlik kuyrukta iki kez
        ag = GovdeAg()
        s = SIMDI.replace(hour=12)
        self._isle(ag, s)
        self._isle(ag, s + timedelta(minutes=20))  # iş akışı yeniden denemesi / sonraki tur
        self.assertEqual(len(self.yuklemeler(ag)), 1)
        self.assertEqual(len(self.kayitlar()), 1)
        sonuc = pk.sonuclari_oku(self.sosyal)
        self.assertEqual(sonuc[ID1]["durum"], "tamam")

    def test_bekleyen_komut_sonraki_turda_gider_suresi_dolan_yok_sayilir(self):
        self.klip_yaz({"k1": oge(), "k2": oge(baslik="Eray ikinci klip | Eray")})
        a = self.ayar_(sessiz_saat_utc={"bas": 19, "son": 10})
        gec = kkomut(ID2, "k2", olusturma=SIMDI - timedelta(days=4), son=SIMDI - timedelta(days=1))
        self._kuyruk(kkomut(), gec)
        ag = GovdeAg()
        self._isle(ag, SIMDI.replace(hour=22), a)
        sonuc = pk.sonuclari_oku(self.sosyal)
        self.assertNotIn(ID1, sonuc, "bekleyen komut deftere yazılmaz, yeniden denenir")
        self.assertEqual(sonuc[ID2]["durum"], "suresi_doldu")
        self.assertEqual(ag.cagrilar, [])
        self._isle(ag, (SIMDI + timedelta(days=1)).replace(hour=12), a)
        self.assertEqual(pk.sonuclari_oku(self.sosyal)[ID1]["durum"], "tamam")
        self.assertEqual(len(self.yuklemeler(ag)), 1)
        self.assertEqual(list(self.kayitlar()), ["k1|klip|youtube|short"])

    def test_iptal_edilen_komut_yuklenmez_iptal_sonucu_yazilir(self):
        self.klip_yaz({"k1": oge()})
        self._kuyruk(kkomut(), ikomut())
        ag = GovdeAg()
        self._isle(ag, SIMDI.replace(hour=12))
        self.assertEqual(self.yuklemeler(ag), [])
        s = pk.sonuclari_oku(self.sosyal)
        self.assertEqual(s[ID1]["durum"], "iptal")
        self.assertIn("iptal", s[ID1]["ayrinti"])
        self.assertEqual(s[ID3]["durum"], "tamam")
        self.assertIn("iptal edildi", s[ID3]["ayrinti"])
        self._isle(ag, SIMDI.replace(hour=13))
        self.assertEqual(self.yuklemeler(ag), [], "sonraki turda da gitmez")

    def test_zamanlanmis_komut_saatinden_once_iptal_edilir(self):
        self.klip_yaz({"k1": oge()})
        self._kuyruk(kkomut(kip="zamanla", zaman=SIMDI.replace(hour=15)), ikomut())
        ag = GovdeAg()
        self._isle(ag, SIMDI.replace(hour=12))
        self.assertEqual(pk.sonuclari_oku(self.sosyal)[ID1]["durum"], "iptal")
        self._isle(ag, SIMDI.replace(hour=15, minute=5))
        self.assertEqual(self.yuklemeler(ag), [])

    def test_gec_kalan_iptal_durustce_yazilir(self):
        self.klip_yaz({"k1": oge()})
        self._kuyruk(kkomut())
        ag = GovdeAg()
        self._isle(ag, SIMDI.replace(hour=12))
        self.assertEqual(pk.sonuclari_oku(self.sosyal)[ID1]["durum"], "tamam")
        self._kuyruk(kkomut(), ikomut())
        self._isle(ag, SIMDI.replace(hour=13))
        s = pk.sonuclari_oku(self.sosyal)
        self.assertEqual(s[ID1]["durum"], "tamam", "paylaşılmış komutun sonucu değişmez")
        self.assertEqual(s[ID3]["durum"], "atlandi")
        self.assertIn("geç kaldı", s[ID3]["ayrinti"])
        self.assertEqual(len(self.yuklemeler(ag)), 1)

    def test_yuklemeden_hemen_once_iptal_denetlenir(self):
        self.klip_yaz({"k1": oge()})
        ag = GovdeAg()
        gorulen = []

        def iptal_var(kid):
            gorulen.append(kid)
            return True
        d, a = sy.komixi_paylas(kkomut(), self.ayar_(), [], kayit_yolu=self.kayit, manifest_yolu=self.manifest,
                                tum={**SIRLAR, **KLIP_SIRLARI}, ag=ag, dry_run=False, simdi=SIMDI.replace(hour=12),
                                klip_yolu=self.klip, cikti=lambda *_: None, rezervasyon=kaydet(self.kayit), iptal_denetle=iptal_var)
        self.assertEqual((d, gorulen, self.yuklemeler(ag)), ("iptal", [ID1], []))
        # iptal durumu okunamazsa tahminle yüklenmez: bu tur bekler
        d, a = sy.komixi_paylas(kkomut(), self.ayar_(), [], kayit_yolu=self.kayit, manifest_yolu=self.manifest,
                                tum={**SIRLAR, **KLIP_SIRLARI}, ag=ag, dry_run=False, simdi=SIMDI.replace(hour=12),
                                klip_yolu=self.klip, cikti=lambda *_: None, rezervasyon=kaydet(self.kayit), iptal_denetle=lambda kid: None)
        self.assertEqual((d, self.yuklemeler(ag)), ("bekle", []))
        d, a = sy.komixi_paylas(kkomut(), self.ayar_(), [], kayit_yolu=self.kayit, manifest_yolu=self.manifest,
                                tum={**SIRLAR, **KLIP_SIRLARI}, ag=ag, dry_run=False, simdi=SIMDI.replace(hour=12),
                                klip_yolu=self.klip, cikti=lambda *_: None, rezervasyon=kaydet(self.kayit), iptal_denetle=lambda kid: False)
        self.assertEqual(d, "tamam", a)

    def test_uzak_kuyruktan_iptal_okunur(self):
        kuyruk = json.dumps({"surum": 1, "komutlar": [kkomut(), ikomut()]})
        cagri = []

        def kos(arg, **kw):
            cagri.append(arg)
            import subprocess
            cikti = kuyruk if arg[1:3] == ["show", "FETCH_HEAD:sosyal/" + pk.KOMUT_AD] else ""
            return subprocess.CompletedProcess(arg, 0, stdout=cikti, stderr="")
        self.assertEqual(pk.uzak_iptal_hedefleri(self.kok, kos=kos), {ID1})
        self.assertEqual(cagri[0][:3], ["git", "fetch", "-q"])

        def bozuk(arg, **kw):
            import subprocess
            return subprocess.CompletedProcess(arg, 1, stdout="", stderr="ag yok")
        self.assertIsNone(pk.uzak_iptal_hedefleri(self.kok, kos=bozuk))

    def test_zamanlanmis_komut_saatinden_once_islenmez(self):
        self.klip_yaz({"k1": oge()})
        self._kuyruk(kkomut(kip="zamanla", zaman=SIMDI.replace(hour=15)))
        ag = GovdeAg()
        self._isle(ag, SIMDI.replace(hour=12))
        self.assertEqual((ag.cagrilar, pk.sonuclari_oku(self.sosyal)), ([], {}))
        self._isle(ag, SIMDI.replace(hour=15, minute=5))
        self.assertEqual(pk.sonuclari_oku(self.sosyal)[ID1]["durum"], "tamam")


if __name__ == "__main__":
    unittest.main()
