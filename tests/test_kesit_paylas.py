"""Faz D paylaşım: panelden yüklenen kesitin "Paylaş" komutu (kesit_paylas) -> komut kuyruğu -> yayın akışı.
Komixi yalnız YouTube Shorts; aynı komut / aynı taslak ikinci kez yüklenmez (GH yeniden koşusu, çift basış);
medya genel dizinde yoksa bekler; dosya özeti onaylanan sürümle aynı değilse gönderilmez."""
import hashlib
import json
import pathlib
import sys
import tempfile
import unittest
from datetime import timedelta

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "tools"))
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import klip_sosyal as ks  # noqa: E402
import panel_komut as pk  # noqa: E402
import sosyal_yayinla as sy  # noqa: E402
from panel import dogrula as dg  # noqa: E402
from test_klip_yayin import KLIP_SIRLARI, KlipAg  # noqa: E402
from test_sosyal_yayinla import SIMDI, SIRLAR, YasakAg, ayar  # noqa: E402

ID1, ID2, ID3 = "a" * 32, "b" * 32, "c" * 32
TASLAK = "d" * 32
BAYT = b"0123456789ABCDEF"          # sahte ağın indirdiği video
SHA = hashlib.sha256(BAYT).hexdigest()
METIN = {"baslik": "Son saniyede gelen kurtarış", "aciklama": "Takım arkadaşı son anda yetişti.",
         "etiketler": ["#oyun", "#kurtaris"]}


def kkomut(kid=ID1, kanal="ctrl-agame", platformlar=("youtube", "instagram"), kip="paylas", zaman=None,
           metin=None, sha=SHA, poster=True, olusturma=None):
    metin = dict(metin or METIN)
    olusturma = olusturma or SIMDI - timedelta(minutes=5)
    platformlar = list(platformlar)
    k = {"id": kid, "tur": "kesit_paylas", "oge": "kesit-" + TASLAK, "dil": "tr",
         "ad": "youtube" if "youtube" in platformlar else "instagram_reel", "kanal": kanal,
         "platformlar": platformlar, "kip": kip, "metin": metin, "metin_ozeti": ks.metin_ozeti(metin),
         "video_sha256": sha, "surum_no": 2, "olusturma": olusturma.isoformat(),
         "son": (olusturma + timedelta(days=3)).isoformat(), "kim": "cio"}
    if poster:
        k["poster"] = "e" * 64 + ".jpg"
    if zaman is not None:
        k["zaman"] = zaman.isoformat()
    return k


class KomutSemasi(unittest.TestCase):
    def test_gecerli_komutlar(self):
        for k in (kkomut(), kkomut(kanal="komixi", platformlar=["youtube"]),
                  kkomut(platformlar=["instagram"]), kkomut(kip="zamanla", zaman=SIMDI + timedelta(hours=2))):
            self.assertEqual(dg.komut_hatasi(k, yeni=True), [], k)
            self.assertTrue(pk.komut_gecerli(k), k)

    def test_komixi_instagram_reddedilir(self):
        for p in (["youtube", "instagram"], ["instagram"]):
            k = kkomut(kanal="komixi", platformlar=p)
            self.assertTrue(any("YouTube Shorts" in h for h in dg.komut_hatasi(k, yeni=True)), p)
            self.assertFalse(pk.komut_gecerli(k), p)

    def test_alan_denetimi(self):
        k = kkomut()
        k["metin"] = {**METIN, "baslik": "Başka başlık"}
        self.assertIn("Onaylanan metin özeti tutmuyor.", dg.komut_hatasi(k, yeni=True))
        k = kkomut(sha="xyz")
        self.assertTrue(any("video özeti" in h for h in dg.komut_hatasi(k, yeni=True)))
        k = kkomut(platformlar=["youtube", "x"])
        self.assertIn("Paylaşım hedefi geçersiz.", dg.komut_hatasi(k, yeni=True))
        self.assertFalse(pk.komut_gecerli(k))
        k = kkomut(platformlar=[])
        self.assertIn("Paylaşım hedefi geçersiz.", dg.komut_hatasi(k, yeni=True))
        k = kkomut(kanal="baska")
        self.assertIn("Kanal geçersiz.", dg.komut_hatasi(k, yeni=True))
        k = kkomut()
        k["fazla"] = 1
        self.assertIn("Komutta bilinmeyen alan.", dg.komut_hatasi(k, yeni=True))
        k = kkomut(metin={**METIN, "baslik": "x" * 101})
        self.assertTrue(any("Başlık" in h for h in dg.komut_hatasi(k, yeni=True)))
        k = kkomut(kip="zamanla")
        self.assertIn("Zamanlanan saat geçersiz.", dg.komut_hatasi(k, yeni=True))
        k = kkomut()
        k["poster"] = "../x.jpg"
        self.assertIn("Kapak adı geçersiz.", dg.komut_hatasi(k, yeni=True))

    def test_zamanlanan_kesit_saatinden_once_islenmez(self):
        k = kkomut(kip="zamanla", zaman=SIMDI + timedelta(hours=2))
        self.assertFalse(pk.komut_vakti_geldi(k, SIMDI))
        self.assertTrue(pk.komut_vakti_geldi(k, SIMDI + timedelta(hours=3)))


class Ag(KlipAg):
    """Hangi medya adresinin denetlendiğini/indirildiğini ve YouTube yükleme gövdesini kaydeder."""

    def __init__(self, *a, yayinda_degil=(), **k):
        super().__init__(*a, **k)
        self.yayinda_degil = set(yayinda_degil)
        self.denetlenen, self.indirilen_url, self.govdeler = [], [], []

    def yayinda_mi(self, url):
        self.denetlenen.append(url)
        return url not in self.yayinda_degil

    def indir(self, url, azami=None):
        self.indirilen_url.append(url)
        return super().indir(url, azami)

    def ham(self, method, url, *, govde=None, basliklar=None, zaman=300):
        if url.split("?")[0] == sy.YT_UST and method == "POST":
            self.govdeler.append(json.loads(govde))
        return super().ham(method, url, govde=govde, basliklar=basliklar, zaman=zaman)


TABAN = "https://medya.test/v/"
MP4 = TABAN + f"kesit-{SHA}.mp4"


class KesitPaylas(unittest.TestCase):
    def test_instagram_kapsayicidan_once_hash_adli_videoyu_yeniden_denetler(self):
        class DegisenAg(Ag):
            def __init__(self):
                super().__init__()
                self.okuma = 0

            def indir(self, url, azami=None):
                self.okuma += 1
                return BAYT if self.okuma == 1 else b"X" * len(BAYT)

        ag = DegisenAg()
        durum, ayrinti = self.paylas(kkomut(platformlar=["instagram"]), ag)
        self.assertEqual(durum, "hata")
        self.assertIn("onaylanan", ayrinti)
        self.assertEqual(self.ig_kapsayicilari(ag), [])

    def test_youtube_720_yedek_yolu_da_video_hashini_denetler(self):
        class BozukAg(Ag):
            def indir(self, url, azami=None):
                return b"X" * len(BAYT)

        with self.assertRaisesRegex(sy.PaylasimHatasi, "onaylanan"):
            sy.yt_paylas(BozukAg(), {"CLIENT_ID": "cid", "CLIENT_SECRET": "fixture", "REFRESH_TOKEN": "fixture"},
                         "tr", {"sosyal_tur": "klip", "diller": {"tr": {"baslik": "fixture", "yt_aciklama": "fixture",
                                                                          "etiketler": []}}}, "", self.ayar_(),
                         lambda **kw: None, {"mp4_720": MP4, "sha256": SHA})

    def test_youtube_yalniz_dogrulanan_baytlari_yukler(self):
        class DegisenAg(Ag):
            def __init__(self):
                super().__init__()
                self.okuma, self.yuklenen = 0, []

            def indir(self, url, azami=None):
                self.okuma += 1
                return BAYT if self.okuma == 1 else b"X" * len(BAYT)

            def ham(self, method, url, *, govde=None, **kw):
                if method == "PUT" and govde:
                    self.yuklenen.append(govde)
                return super().ham(method, url, govde=govde, **kw)

        for kanal in ("ctrl-agame", "komixi"):
            with self.subTest(kanal=kanal):
                self.kayit = pathlib.Path(self.d.name) / kanal / "gonderilenler.json"
                ag = DegisenAg()
                durum, ayrinti = self.paylas(kkomut(kanal=kanal, platformlar=["youtube"]), ag)
                self.assertEqual(durum, "tamam", ayrinti)
                self.assertEqual(ag.yuklenen, [BAYT])

    def setUp(self):
        self.d = tempfile.TemporaryDirectory()
        self.addCleanup(self.d.cleanup)
        self.kayit = pathlib.Path(self.d.name) / "sosyal" / "gonderilenler.json"

    def ayar_(self, **klip):
        a = ayar(instagram_reel=True, youtube=True)
        a["youtube"] = {"gizlilik": "private"}   # ortak ayar gizli olsa da panelden paylaşılan kesit açık gider
        a["klip"] = {"youtube": True, "instagram": False, "komixi_gunluk_toplam": 8, **klip}
        return a

    def paylas(self, k, ag, a=None, dry=False, simdi=None, iptal_denetle=None):
        return sy.kesit_paylas(k, a or self.ayar_(), kayit_yolu=self.kayit, tum={**SIRLAR, **KLIP_SIRLARI}, ag=ag,
                               dry_run=dry, simdi=simdi or SIMDI.replace(hour=12), taban=TABAN,
                               iptal_denetle=iptal_denetle, cikti=lambda *_: None)

    def kayitlar(self):
        return json.loads(self.kayit.read_text(encoding="utf-8")) if self.kayit.exists() else {}

    def yt_yuklemeleri(self, ag):
        return [c for c in ag.cagrilar if c == ("POST", sy.YT_UST)]

    def ig_kapsayicilari(self, ag):
        return [c for c in ag.cagrilar if c[0] == "POST" and c[1].endswith("/media")]

    def test_ctrl_agame_youtube_ve_reels_tek_sefer(self):
        ag = Ag()
        durum, ayrinti = self.paylas(kkomut(), ag)
        self.assertEqual(durum, "tamam", ayrinti)
        self.assertIn("youtube.com/shorts/", ayrinti)
        self.assertEqual((len(self.yt_yuklemeleri(ag)), len(self.ig_kapsayicilari(ag))), (1, 1))
        self.assertEqual(sorted(self.kayitlar()), [f"kesit-{TASLAK}|tr|instagram|reel", f"kesit-{TASLAK}|tr|youtube|short"])
        self.assertEqual({v["durum"] for v in self.kayitlar().values()}, {"tamam"})
        g = ag.govdeler[0]
        self.assertEqual(g["status"]["privacyStatus"], "public")
        self.assertEqual(g["snippet"]["title"], METIN["baslik"])
        self.assertIn("#oyun", g["snippet"]["description"])
        self.assertIn("#Shorts", g["snippet"]["description"])
        self.assertEqual(ag.yt_istemci, ["cid"], "ctrl-agame TR YouTube hesabı")
        self.assertIn(MP4, ag.indirilen_url)

    def test_gh_yeniden_kosusu_ve_ikinci_komut_yeniden_yuklemez(self):
        ag = Ag()
        self.assertEqual(self.paylas(kkomut(), ag)[0], "tamam")
        once = list(ag.cagrilar)
        durum, ayrinti = self.paylas(kkomut(), ag)            # aynı komut yeniden koşuldu
        self.assertEqual(durum, "atlandi", ayrinti)
        self.assertIn("zaten", ayrinti)
        durum, _ = self.paylas(kkomut(ID2), ag)              # çift basıştan doğan ikinci komut
        self.assertEqual(durum, "atlandi")
        self.assertEqual(ag.cagrilar, once, "ikinci kez hiçbir platform çağrısı yapılmadı")

    def test_niyet_kaydi_varsa_yeniden_denenmez(self):
        self.kayit.parent.mkdir(parents=True)
        self.kayit.write_text(json.dumps({f"kesit-{TASLAK}|tr|youtube|short": {
            "id": f"kesit-{TASLAK}", "dil": "tr", "hesap": "tr", "platform": "youtube", "bicim": "short",
            "durum": "niyet", "sosyal_tur": "klip", "niyet_zamani": SIMDI.isoformat()}}), encoding="utf-8")
        ag = Ag()
        durum, ayrinti = self.paylas(kkomut(platformlar=["youtube"]), ag)
        self.assertEqual(durum, "atlandi", ayrinti)
        self.assertEqual(self.yt_yuklemeleri(ag), [])

    def test_komixi_klip_hesabina_yalniz_youtube(self):
        ag = Ag()
        durum, ayrinti = self.paylas(kkomut(kanal="komixi", platformlar=["youtube"]), ag)
        self.assertEqual(durum, "tamam", ayrinti)
        self.assertEqual(ag.yt_istemci, ["klip-cid"])
        self.assertEqual(list(self.kayitlar()), [f"kesit-{TASLAK}|klip|youtube|short"])
        self.assertEqual(ag.govdeler[0]["status"]["privacyStatus"], "public")
        durum, ayrinti = self.paylas(kkomut(ID2, kanal="komixi", platformlar=["youtube", "instagram"]), YasakAg())
        self.assertEqual(durum, "atlandi")
        self.assertIn("YouTube Shorts", ayrinti)

    def test_medya_yayinda_degilse_bekler(self):
        ag = Ag(yayinda_degil={MP4})
        durum, ayrinti = self.paylas(kkomut(), ag)
        self.assertEqual(durum, "bekle", ayrinti)
        self.assertEqual((self.kayitlar(), self.yt_yuklemeleri(ag)), ({}, []))

    def test_dosya_ozeti_tutmazsa_gonderilmez(self):
        ag = Ag()
        durum, ayrinti = self.paylas(kkomut(sha="f" * 64), Ag(yayinda_degil=set()))
        self.assertEqual(durum, "atlandi", ayrinti)
        self.assertIn("onaylanan", ayrinti)
        self.assertEqual((self.kayitlar(), self.yt_yuklemeleri(ag)), ({}, []))

    def test_metin_ozeti_tutmazsa_gonderilmez(self):
        k = kkomut()
        k["metin"]["baslik"] = "Sonradan değişti"
        durum, ayrinti = self.paylas(k, YasakAg())
        self.assertEqual(durum, "atlandi")
        self.assertEqual(self.kayitlar(), {})

    def test_sessiz_saatte_paylas_bekler_simdi_gider(self):
        a = self.ayar_()
        a["video_sessiz_saat_utc"] = {"bas": 21, "son": 4}
        gece = SIMDI.replace(hour=22)
        durum, _ = self.paylas(kkomut(platformlar=["youtube"]), YasakAg(), a=a, simdi=gece)
        self.assertEqual(durum, "bekle")
        ag = Ag()
        durum, ayrinti = self.paylas(kkomut(platformlar=["youtube"], kip="simdi"), ag, a=a, simdi=gece)
        self.assertEqual(durum, "tamam", ayrinti)

    def test_gunluk_sinir_doluysa_bekler(self):
        a = self.ayar_()
        a["gunluk_en_fazla"]["youtube"] = 0
        durum, ayrinti = self.paylas(kkomut(platformlar=["youtube"], kip="simdi"), YasakAg(), a=a)
        self.assertEqual(durum, "bekle", ayrinti)
        a = self.ayar_(komixi_gunluk_toplam=0)
        durum, _ = self.paylas(kkomut(kanal="komixi", platformlar=["youtube"], kip="simdi"), YasakAg(), a=a)
        self.assertEqual(durum, "bekle")

    def test_iptal_ve_deneme(self):
        durum, _ = self.paylas(kkomut(), YasakAg(), iptal_denetle=lambda kid: True)
        self.assertEqual(durum, "iptal")
        durum, _ = self.paylas(kkomut(), YasakAg(), iptal_denetle=lambda kid: None)
        self.assertEqual(durum, "bekle")
        durum, ayrinti = self.paylas(kkomut(), YasakAg(), dry=True)
        self.assertEqual(durum, "tamam", ayrinti)
        self.assertEqual(self.kayitlar(), {})

    def test_kesin_hatada_kayit_silinir_digeri_kalir(self):
        ag = Ag(mutasyon_hatasi={"/media": sy.PaylasimHatasi("red", kesin=True)})
        durum, ayrinti = self.paylas(kkomut(), ag)
        self.assertEqual(durum, "hata", ayrinti)
        self.assertEqual(list(self.kayitlar()), [f"kesit-{TASLAK}|tr|youtube|short"])
        ag2 = Ag()
        durum, ayrinti = self.paylas(kkomut(), ag2)      # sonraki tur yalnız eksik Reels'i dener
        self.assertEqual(durum, "tamam", ayrinti)
        self.assertEqual((len(self.yt_yuklemeleri(ag2)), len(self.ig_kapsayicilari(ag2))), (0, 1))


class KuyrukIsleme(unittest.TestCase):
    def test_iptal_edilen_kesit_komutu_paylasilmaz(self):
        with tempfile.TemporaryDirectory() as d:
            sosyal = pathlib.Path(d)
            iptal = {"id": ID3, "tur": "komixi_iptal", "oge": "kesit-" + TASLAK, "dil": "tr", "ad": "youtube",
                     "hedef": ID1, "olusturma": SIMDI.isoformat(), "son": (SIMDI + timedelta(days=3)).isoformat(),
                     "kim": "cio"}
            self.assertEqual(dg.komut_hatasi(iptal, yeni=True), [])
            (sosyal / pk.KOMUT_AD).write_text(json.dumps({"surum": 1, "komutlar": [kkomut(), iptal]}), encoding="utf-8")
            sonuc = pk.komutlari_isle(sosyal, SIMDI, lambda k: self.fail("yürütülmemeli"), dry_run=False,
                                      cikti=lambda *_: None)
            self.assertEqual({s["id"]: s["durum"] for s in sonuc}[ID1], "iptal")


class Uzlastirma(unittest.TestCase):
    def test_yarim_kesitte_ayni_boydaki_baska_video_yuklenmez(self):
        class BozukAg(Ag):
            def indir(self, url, azami=None):
                return b"X" * len(BAYT)

        for hesap in ("tr", "klip"):
            with self.subTest(hesap=hesap), tempfile.TemporaryDirectory() as d:
                rec = {"id": f"kesit-{TASLAK}", "dil": hesap, "hesap": hesap, "platform": "youtube",
                       "bicim": "short", "durum": "niyet", "sosyal_tur": "klip",
                       "niyet_zamani": SIMDI.isoformat(), "oturum": "https://upload.example/oturum1",
                       "boyut": len(BAYT), "medya_url": MP4}
                kayit = {f"kesit-{TASLAK}|{hesap}|youtube|short": rec}
                ag = BozukAg()
                sy.uzlastir(ag, kayit, {**SIRLAR, **KLIP_SIRLARI}, self_ayar(), pathlib.Path(d) / "m.json",
                            lambda: None, SIMDI, klip_yolu=pathlib.Path(d) / "klip.json", cikti=lambda *_: None)
                self.assertEqual(rec["durum"], "elle_bak")
                self.assertIn("onaylanan", rec["not"])

    def test_yarim_kesit_yuklemesi_kendi_medyasindan_surer(self):
        rec = {"id": f"kesit-{TASLAK}", "dil": "tr", "hesap": "tr", "platform": "youtube", "bicim": "short",
               "durum": "niyet", "sosyal_tur": "klip", "niyet_zamani": SIMDI.isoformat(),
               "oturum": "https://upload.example/oturum1", "boyut": len(BAYT), "medya_url": MP4}
        kayit = {f"kesit-{TASLAK}|tr|youtube|short": rec}
        ag = Ag()
        with tempfile.TemporaryDirectory() as d:
            klip = pathlib.Path(d) / "klipler.json"
            ks.kaydet(ks.bos_manifest(), klip)
            msj = sy.uzlastir(ag, kayit, {**SIRLAR}, self_ayar(), pathlib.Path(d) / "m.json", lambda: None, SIMDI,
                              klip_yolu=klip, cikti=lambda *_: None)
        self.assertEqual(rec["durum"], "tamam", msj)
        self.assertIn(MP4, ag.indirilen_url)


def self_ayar():
    return ayar(youtube=True)


if __name__ == "__main__":
    unittest.main()
