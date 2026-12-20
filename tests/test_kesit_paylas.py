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
    metin = dict(metin or (dict(METIN, baslik="", etiketler=[]) if list(platformlar) == ["instagram"] else METIN))
    olusturma = olusturma or SIMDI - timedelta(minutes=5)
    platformlar = list(platformlar)
    k = {"id": kid, "tur": "kesit_paylas", "oge": "kesit-" + TASLAK, "dil": "tr",
         "ad": "youtube" if "youtube" in platformlar else "instagram_reel", "kanal": kanal,
         "platformlar": platformlar, "kip": kip, "metin": metin, "metin_ozeti": ks.metin_ozeti(metin),
         "video_sha256": sha, "surum_no": 2, "olusturma": olusturma.isoformat(),
         "son": (olusturma + timedelta(days=3)).isoformat(), "kim": "cio"}
    k.update(ham_sha256=sha, gizlilik="public", hesaplar={
        p: ("UC" + ("a" if kanal == "komixi" else "b") * 22 if p == "youtube" else "17841") for p in platformlar})
    if poster:
        k["poster"] = hashlib.sha256(b"cover").hexdigest() + ".jpg"
    if zaman is not None:
        k["zaman"] = zaman.isoformat()
    return k


class KomutSemasi(unittest.TestCase):
    def test_platform_metin_sinirlari(self):
        validate = dg.kesit_metin_hatalari
        m = dict(baslik="", aciklama="x"*2200, etiketler=[])
        self.assertEqual(validate(m, ["instagram"]), [])
        self.assertTrue(validate(dict(m, aciklama=m["aciklama"]+"x"), ["instagram"]))
        self.assertTrue(validate(m, ["youtube"]))
        for field in ("baslik", "aciklama"):
            for value in (None, 3, {}, []):
                for platform in ("youtube", "instagram"):
                    self.assertTrue(validate(dict(m, **{field:value}), [platform]))
        self.assertFalse(validate(dict(METIN, etiketler=["two words", "gaming", "#tag"]), ["youtube"]))
        self.assertTrue(validate(dict(METIN, etiketler=["two words", 3]), ["youtube"]))
        self.assertTrue(validate(dict(METIN, aciklama="💡"*1251), ["youtube"]))
        self.assertTrue(validate(dict(METIN, etiketler=["x"*501]), ["youtube"]))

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


def kaydet(path):
    def save(key, rec):
        d = json.loads(path.read_text(encoding="utf8")) if path.exists() else {}
        sy.kayit_yaz(path, {**d, key:rec})
        return True
    return save


class KimlikAg(KlipAg):
    def istek(self, method, url, **kw):
        if method == "GET" and "/youtube/v3/channels?" in url:
            return 200, {"items":[{"id":"UC"+("a" if self.yt_istemci[-1] == "klip-cid" else "b")*22}]}
        if method == "GET" and "/me?" in url:
            return 200, {"id":"17841"}
        code, body = super().istek(method, url, **kw)
        if url.endswith("/media_publish") and body.get("id") == "MED1":
            body = {"id":"12345"}
        return code, body

    def ham(self, method, url, **kw):
        code, headers, body = super().ham(method, url, **kw)
        if method == "PUT" and code in (200, 201) and json.loads(body).get("id") == "YT1":
            body = json.dumps({"id":"YT123456789", "status":{"privacyStatus":"public"}})
        return code, headers, body


class Ag(KimlikAg):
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
        return b"cover" if url.endswith(".jpg") else super().indir(url, azami)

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
        self.assertEqual(durum, "gonderilmedi")
        self.assertEqual(ayrinti["hedefler"], {"instagram":"gonderilmedi"})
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
        a["hesaplar"]["tr"].update(youtube_kanal_kimligi="UC"+"b"*22, instagram_kullanici_kimligi="17841")
        a["klip"]["youtube_kanal_kimligi"] = "UC"+"a"*22
        return a

    def paylas(self, k, ag, a=None, dry=False, simdi=None, iptal_denetle=None, save=None):
        return sy.kesit_paylas(k, a or self.ayar_(), kayit_yolu=self.kayit, tum={**SIRLAR, **KLIP_SIRLARI}, ag=ag,
                               dry_run=dry, simdi=simdi or SIMDI.replace(hour=12), taban=TABAN,
                               iptal_denetle=iptal_denetle or (lambda _:False), rezervasyon=save or kaydet(self.kayit), cikti=lambda *_: None)

    def kayitlar(self):
        return json.loads(self.kayit.read_text(encoding="utf-8")) if self.kayit.exists() else {}

    def yt_yuklemeleri(self, ag):
        return [c for c in ag.cagrilar if c == ("POST", sy.YT_UST)]

    def ig_kapsayicilari(self, ag):
        return [c for c in ag.cagrilar if c[0] == "POST" and c[1].endswith("/media")]

    def test_youtube_gizlilik_dogrulanmazsa_basarili_gorunmez(self):
        class Belirsiz(Ag):
            def ham(self, method, url, **kwargs):
                code, headers, body = super().ham(method, url, **kwargs)
                return code, headers, body.replace("public","private") if method == "PUT" else body
        ag = Belirsiz()
        k = kkomut(platformlar=["youtube"])
        self.assertEqual(self.paylas(k, ag)[0], "elle_bak")
        self.assertEqual(self.paylas(dict(k,id=ID2), YasakAg())[0], "atlandi")
        self.assertNotIn("dogrulandi", next(iter(self.kayitlar().values())))

    def test_yanlis_gercek_hesap_yayinlanmaz(self):
        class Yanlis(Ag):
            def istek(self, method, url, **kw):
                if method == "GET" and "/youtube/v3/channels?" in url:
                    return 200, {"items":[{"id":"UC"+"z"*22}]}
                if method == "GET" and "/me?" in url:
                    return 200, {"id":"123456"}
                return super().istek(method, url, **kw)
        for platform in ("youtube", "instagram"):
            ag = Yanlis()
            self.assertEqual(self.paylas(kkomut(platformlar=[platform]), ag)[0], "gonderilmedi")
            self.assertFalse(self.ig_kapsayicilari(ag) or self.yt_yuklemeleri(ag))
            self.assertEqual(self.kayitlar(), {})

    def test_ctrl_agame_youtube_ve_reels_tek_sefer(self):
        ag = Ag()
        durum, ayrinti = self.paylas(kkomut(), ag)
        self.assertEqual(durum, "tamam", ayrinti)
        self.assertEqual(ayrinti["hedefler"], {"youtube":"tamam", "instagram":"tamam"})
        self.assertEqual((len(self.yt_yuklemeleri(ag)), len(self.ig_kapsayicilari(ag))), (1, 1))
        self.assertEqual(sorted(self.kayitlar()), [f"kesit-{TASLAK}|tr|instagram|reel", f"kesit-{TASLAK}|tr|youtube|short"])
        self.assertEqual({v["durum"] for v in self.kayitlar().values()}, {"tamam"})
        g = ag.govdeler[0]
        self.assertEqual(g["status"]["privacyStatus"], "public")
        self.assertEqual(g["snippet"]["title"], METIN["baslik"])
        self.assertEqual(g["snippet"]["description"], METIN["aciklama"])
        self.assertEqual(g["snippet"]["tags"], METIN["etiketler"])
        self.assertEqual(ag.yt_istemci, ["cid"], "ctrl-agame TR YouTube hesabı")
        self.assertIn(MP4, ag.indirilen_url)

    def test_onayli_metin_aynen_gider(self):
        class Caption(Ag):
            def istek(self, method, url, **kw):
                if url.endswith("/media"):
                    self.caption = kw["veri"]["caption"]
                return super().istek(method, url, **kw)
        ag = Caption()
        m = dict(baslik="🎥 Başlık", aciklama="  🔥 #etiket\n  ", etiketler=["iki kelime", "#ham"])
        self.assertEqual(self.paylas(kkomut(metin=m), ag)[0], "tamam")
        self.assertEqual(ag.caption, m["aciklama"])
        snippet = ag.govdeler[0]["snippet"]
        self.assertEqual((snippet["title"],snippet["description"],snippet["tags"]), tuple(m.values()))

    def test_kapak_degismis(self):
        ag = Ag()
        k = kkomut(platformlar=["instagram"])
        k["poster"] = hashlib.sha256(b"other").hexdigest() + ".jpg"
        self.assertEqual(self.paylas(k, ag)[0], "gonderilmedi")
        self.assertFalse(self.ig_kapsayicilari(ag))
        self.assertEqual(self.kayitlar(), {})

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

    def test_iki_tur_iptal_sinirlari(self):
        for hedef in ("youtube", "instagram"):
            for sira in range(1, 7):
                for iptal in (None, True):
                    with self.subTest(hedef=hedef, sira=sira, iptal=iptal):
                        self.iki_tur([hedef], sira, iptal)

    def test_iki_tur_kismi_yayin(self):
        for sira in range(7, 12):
            for iptal in (None, True):
                with self.subTest(sira=sira, iptal=iptal):
                    self.iki_tur(["youtube", "instagram"], sira, iptal)

    def iki_tur(self, hedefler, sira, iptal):
        with tempfile.TemporaryDirectory() as d:
            sosyal = pathlib.Path(d)
            self.kayit = sosyal / "gonderilenler.json"
            self.kayit.write_text("{}")
            k = kkomut(platformlar=hedefler)
            (sosyal / pk.KOMUT_AD).write_text(json.dumps({"komutlar":[k]}), encoding="utf8")
            ag, denetimler = Ag(), []
            def denetle(kid):
                denetimler.append(kid)
                return iptal if len(denetimler) == sira else False
            def tur():
                return pk.komutlari_isle(sosyal, SIMDI, lambda cmd: self.paylas(
                    cmd, ag, iptal_denetle=denetle), dry_run=False, cikti=lambda *_: None)
            ilk, = tur()
            self.assertEqual(denetimler, [ID1] * sira)
            kayitlar = {v["platform"]:v["asama"] for v in self.kayitlar().values()}
            if sira <= 3:
                self.assertEqual(kayitlar, {})
                self.assertFalse(self.yt_yuklemeleri(ag) or self.ig_kapsayicilari(ag))
                self.assertEqual(ilk["durum"], "iptal" if iptal else "bekle")
                if iptal is None:
                    self.assertEqual([s["durum"] for s in tur()], ["tamam"])
                    self.assertEqual(len(self.yt_yuklemeleri(ag) + self.ig_kapsayicilari(ag)), 1)
            elif sira <= 6:
                self.assertEqual(ilk["durum"], "elle_bak" if sira == 6 else "gonderilmedi")
                self.assertEqual(kayitlar, {hedefler[0]: "belirsiz" if sira == 6 else "durdu"})
            else:
                self.assertEqual(ilk["durum"], "kismi")
                self.assertEqual(ilk["hedefler"], {"youtube":"tamam", "instagram":
                    "elle_bak" if sira == 11 else "gonderilmedi"})
                self.assertEqual(kayitlar["youtube"], "dogrulandi")
                self.assertEqual(len(self.yt_yuklemeleri(ag)), 1)
            once = list(ag.cagrilar)
            self.assertEqual(tur(), [])
            self.assertEqual(ag.cagrilar, once)

    def test_ack_kaybolursa_yukleme_yok(self):
        ag = Ag()
        durum, _ = self.paylas(kkomut(), ag, save=lambda *args: None)
        self.assertEqual(durum, "elle_bak")
        self.assertFalse(self.yt_yuklemeleri(ag) or self.ig_kapsayicilari(ag))

    def test_meta_400_yeniden_yayinlanmaz(self):
        ag = Ag(mutasyon_hatasi={"/media_publish": sy.PaylasimHatasi("2207051 raw-secret", kesin=True)})
        k = kkomut(platformlar=["instagram"])
        self.assertEqual(self.paylas(k, ag)[0], "elle_bak")
        self.assertNotIn("raw-secret", self.kayit.read_text())
        self.assertEqual(self.paylas(dict(k,id=ID2), YasakAg())[0], "atlandi")

    def test_iptal_kapsayicidan_sonra(self):
        ag = Ag()
        k = kkomut(platformlar=["instagram"])
        durum, _ = self.paylas(k, ag, iptal_denetle=lambda _: bool(self.ig_kapsayicilari(ag)))
        self.assertEqual(durum, "gonderilmedi")
        self.assertFalse(any(url.endswith("/media_publish") for _,url in ag.cagrilar))

    def test_iptal_iki_hedef_arasinda(self):
        ag = Ag()
        durum, d = self.paylas(kkomut(), ag, iptal_denetle=lambda _: any(
            v.get("durum") == "tamam" for v in self.kayitlar().values()))
        self.assertEqual((durum,d["hedefler"]), ("kismi",{"youtube":"tamam","instagram":"gonderilmedi"}))
        self.assertFalse(self.ig_kapsayicilari(ag))

    def test_kesin_hatada_yalniz_yeni_onay(self):
        ag = Ag(mutasyon_hatasi={"/media": sy.PaylasimHatasi("red", kesin=True)})
        durum, ayrinti = self.paylas(kkomut(), ag)
        self.assertEqual(durum, "kismi", ayrinti)
        self.assertEqual(ayrinti["hedefler"], {"youtube":"tamam","instagram":"gonderilmedi"})
        ag2 = Ag()
        self.assertEqual(self.paylas(kkomut(), ag2)[0], "atlandi")
        durum, ayrinti = self.paylas(kkomut(ID2, platformlar=["instagram"]), ag2)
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
            (sosyal / "gonderilenler.json").write_text("{}")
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

    def test_yarim_kesit_yuklemesi_otomatik_surmez(self):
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
        self.assertEqual(rec["durum"], "elle_bak", msj)
        self.assertFalse(ag.cagrilar or ag.indirilen_url)
        self.assertNotIn("oturum", rec)


def self_ayar():
    return ayar(youtube=True)


if __name__ == "__main__":
    unittest.main()
