import json
import pathlib
import sys
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "tools"))
import sosyal_yayinla as sy  # noqa: E402
import video_site as vs  # noqa: E402

SIMDI = datetime(2026, 11, 15, 12, 0, tzinfo=timezone.utc)
BUGUN = date(2026, 11, 15)


def haber(oid="oyun-yama-1", konu=None):
    return {"id": oid, "tarih": "2026-11-15", "oyun": "Oyun",
            "kaynaklar": [{"url": "https://example.com/a", "ad": "Kaynak"}],
            "diller": {d: {"baslik": "Yeni oyun yaması", "ozet": "Yama yayımlandı.", "metin": "Bilgi " * 40,
                           "etiketler": ["#Oyun", "#Yama"]} for d in sy.DILLER},
            "otomasyon": {"konu": konu or oid}}


def ayar(**hesap):
    h = {"x": False, "reddit": False, "instagram": False, "instagram_reel": False, "youtube": False}
    h.update(hesap)
    return {"en_eski_gun": 3, "calisma_basina_en_fazla": 1,
            "gunluk_en_fazla": {"x": 2, "reddit": 2, "instagram": 2, "instagram_reel": 2, "youtube": 2},
            "x_baglanti": "gonderide", "instagram_api_surumu": "v27.0",
            "hesaplar": {d: dict(h) for d in sy.DILLER}, "youtube": {"gizlilik": "private"}, "reddit_topluluk": {}}


SIRLAR = {"IG_TR_USER_ID": "17841", "IG_TR_TOKEN": "tok",
          "YT_TR_CLIENT_ID": "cid", "YT_TR_CLIENT_SECRET": "csec", "YT_TR_REFRESH_TOKEN": "rt",
          "X_TR_API_KEY": "a", "X_TR_API_SECRET": "b", "X_TR_ACCESS_TOKEN": "c", "X_TR_ACCESS_SECRET": "d"}


class SahteAg:
    """Ağ yerine geçer: her çağrıyı kaydeder; `yanit` ile istenen çağrı için yanıt/hata verilir."""

    def __init__(self, durumlar=None, mutasyon_hatasi=None):
        self.cagrilar = []
        self.durumlar = list(durumlar or ["FINISHED"])  # kapsayıcı durum dizisi
        self.hata = mutasyon_hatasi or {}  # {"media_publish": PaylasimHatasi(...)}
        self.yayinda = True
        self.indirilen = 0

    def _hata(self, url):
        for k, h in self.hata.items():
            if k in url:
                raise h

    def istek(self, method, url, *, veri=None, json_govde=None, basliklar=None, zaman=30):
        self.cagrilar.append((method, url.split("?")[0]))
        self._hata(url)
        if url.endswith("/media") and method == "POST":
            return 200, {"id": "KAP1"}
        if "media_publish" in url:
            return 200, {"id": "MED1"}
        if "fields=status_code" in url:
            d = self.durumlar.pop(0) if len(self.durumlar) > 1 else self.durumlar[0]
            return 200, {"status_code": d}
        if "fields=permalink" in url:
            return 200, {"permalink": "https://www.instagram.com/reel/ABC/"}
        if "oauth2.googleapis.com" in url:
            return 200, {"access_token": "erisim"}
        if "api.x.com" in url:
            return 200, {"data": {"id": "TW1"}}
        raise AssertionError(f"beklenmeyen istek {method} {url}")

    def ham(self, method, url, *, govde=None, basliklar=None, zaman=300):
        self.cagrilar.append((method, url.split("?")[0]))
        self._hata(url)
        if "uploadType=resumable" in url:
            return 200, {"location": "https://upload.example/oturum1"}, ""
        if url == "https://upload.example/oturum1":
            if govde == b"":  # oturum sorgusu
                return 308, {"range": "bytes=0-9"}, ""
            return 200, {}, json.dumps({"id": "YT1"})
        if "thumbnails/set" in url:
            return 200, {}, "{}"
        raise AssertionError(f"beklenmeyen ham {method} {url}")

    def indir(self, url):
        self.indirilen += 1
        return b"0123456789ABCDEF"

    def yayinda_mi(self, url):
        return self.yayinda

    def uyku(self, sn):
        pass


class YasakAg(SahteAg):
    """Dry-run denemesi: herhangi bir ağ çağrısı testi düşürür."""

    def istek(self, *a, **k):
        raise AssertionError("dry-run ağ çağrısı yaptı (istek)")

    def ham(self, *a, **k):
        raise AssertionError("dry-run ağ çağrısı yaptı (ham)")

    def indir(self, *a, **k):
        raise AssertionError("dry-run ağ çağrısı yaptı (indir)")

    def yayinda_mi(self, *a, **k):
        raise AssertionError("dry-run ağ çağrısı yaptı (yayinda_mi)")


class Temel(unittest.TestCase):
    def setUp(self):
        self.gecici = tempfile.TemporaryDirectory()
        self.kok = pathlib.Path(self.gecici.name)
        self.kayit = self.kok / "gonderilenler.json"
        self.manifest = self.kok / "videolar.json"

    def tearDown(self):
        self.gecici.cleanup()

    def manifest_yaz(self, hid="oyun-yama-1", dil="tr"):
        self.manifest.write_text(json.dumps({"surum": 1, "taban": "https://medya.test/v/", "videolar": {hid: {dil: {
            "anahtar": "k", "sure": 30.0, "mp4_1080": "a1080.mp4", "mp4_720": "a720.mp4", "mp4_540": "a540.mp4",
            "kapak": "a.jpg", "vtt": "a.vtt", "uretildi": "2026-11-15T10:00:00+00:00", "ozel": "kalsin", "onay": True}}}}), encoding="utf-8")

    def calistir(self, ag, ayar_, veri=None, dry=False, tum=None, simdi=SIMDI):
        return sy.calistir(ayar_, veri if veri is not None else [haber()], kayit_yolu=self.kayit, manifest_yolu=self.manifest,
                           tum=SIRLAR if tum is None else tum, ag=ag, dry_run=dry, bugun=BUGUN, simdi=simdi, cikti=lambda *_: None)

    def kayitlar(self):
        return json.loads(self.kayit.read_text(encoding="utf-8")) if self.kayit.exists() else {}


class AnahtarVeGoc(Temel):
    def test_anahtar_konu_yoksa_id(self):
        self.assertEqual(sy.anahtar(haber("a", "konu-1"), "tr", "instagram", "reel"), "konu-1|tr|instagram|reel")
        x = haber("b")
        del x["otomasyon"]
        self.assertEqual(sy.anahtar(x, "en", "x", "gorsel"), "b|en|x|gorsel")

    def test_eski_kayit_goc_eder_ve_tamam_olur(self):
        yeni, goc = sy.kayit_goc({"oyun-yama-1|tr|instagram": {"zaman": "2026-11-14T10:00:00+00:00", "kimlik": "9", "url": "u"}},
                                 [haber("oyun-yama-1", "konu-z")])
        self.assertTrue(goc)
        rec = yeni["konu-z|tr|instagram|gorsel"]
        self.assertEqual((rec["durum"], rec["kimlik"], rec["bicim"]), ("tamam", "9", "gorsel"))
        again, goc2 = sy.kayit_goc(yeni, [haber("oyun-yama-1", "konu-z")])
        self.assertFalse(goc2)
        self.assertEqual(again, yeni)

    def test_eski_kayitli_haber_yeniden_paylasilmaz(self):
        self.kayit.write_text(json.dumps({"oyun-yama-1|tr|instagram": {"zaman": "2026-11-14T10:00:00+00:00", "kimlik": "9"}}), encoding="utf-8")
        ag = SahteAg()
        g, hata, _ = self.calistir(ag, ayar(instagram=True))
        self.assertEqual((g, hata), (0, []))
        self.assertEqual(ag.cagrilar, [])
        self.assertIn("oyun-yama-1|tr|instagram|gorsel", self.kayitlar())  # göç yazıldı

    def test_konu_ayni_ama_id_farkliysa_cift_paylasim_yok(self):
        ag = SahteAg()
        self.calistir(ag, ayar(instagram=True), [haber("id-1", "ortak-konu")])
        n = len(ag.cagrilar)
        self.calistir(ag, ayar(instagram=True), [haber("id-2", "ortak-konu")])
        self.assertEqual(len(ag.cagrilar), n)


class Gorsel(Temel):
    def test_niyet_tamam_ve_ikinci_calisma_cagri_yapmaz(self):
        ag = SahteAg()
        g, hata, _ = self.calistir(ag, ayar(instagram=True))
        self.assertEqual((g, hata), (1, []))
        rec = self.kayitlar()["oyun-yama-1|tr|instagram|gorsel"]
        self.assertEqual((rec["durum"], rec["kimlik"], rec["kapsayici"]), ("tamam", "MED1", "KAP1"))
        n = len(ag.cagrilar)
        g2, _, _ = self.calistir(ag, ayar(instagram=True))
        self.assertEqual(g2, 0)
        self.assertEqual(len(ag.cagrilar), n)

    def test_finished_olmadan_yayimlanmaz(self):
        ag = SahteAg(durumlar=["IN_PROGRESS"])
        g, hata, _ = self.calistir(ag, ayar(instagram=True))
        self.assertEqual(g, 0)
        self.assertFalse(any("media_publish" in u for _, u in ag.cagrilar))
        self.assertEqual(len(hata), 1)
        rec = self.kayitlar()["oyun-yama-1|tr|instagram|gorsel"]
        self.assertEqual((rec["durum"], rec["kapsayici"]), ("niyet", "KAP1"))  # kapsayıcı kaydedildi, sonra devam edilir

    def test_in_progress_sonra_finished_yayimlar(self):
        ag = SahteAg(durumlar=["IN_PROGRESS", "IN_PROGRESS", "FINISHED"])
        g, _, _ = self.calistir(ag, ayar(instagram=True))
        self.assertEqual(g, 1)
        yollar = [u for _, u in ag.cagrilar]
        self.assertLess(max(i for i, u in enumerate(yollar) if "KAP1" in u), yollar.index([u for u in yollar if "media_publish" in u][0]))

    def test_error_durumu_kesin_hata_ve_kayit_silinir(self):
        ag = SahteAg(durumlar=["ERROR"])
        g, hata, _ = self.calistir(ag, ayar(instagram=True))
        self.assertEqual(g, 0)
        self.assertEqual(len(hata), 1)
        self.assertNotIn("oyun-yama-1|tr|instagram|gorsel", self.kayitlar())

    def test_hesap_sirri_yoksa_atlanir(self):
        ag = SahteAg()
        g, hata, atlanan = self.calistir(ag, ayar(instagram=True), tum={})
        self.assertEqual((g, hata), (0, []))
        self.assertIn("instagram/tr", atlanan)
        self.assertEqual(ag.cagrilar, [])

    def test_gunluk_sinir(self):
        a = ayar(instagram=True)
        a["gunluk_en_fazla"]["instagram"] = 1
        ag = SahteAg()
        self.calistir(ag, a, [haber("a1"), haber("a2")])
        n = len(ag.cagrilar)
        g, _, _ = self.calistir(ag, a, [haber("a1"), haber("a2")])
        self.assertEqual(g, 0)
        self.assertEqual(len(ag.cagrilar), n)


class KayipYanit(Temel):
    def test_x_zaman_asimi_sonrasi_elle_bak_ve_tekrar_denenmez(self):
        ag = SahteAg(mutasyon_hatasi={"api.x.com": sy.PaylasimHatasi("zaman aşımı")})
        g, hata, _ = self.calistir(ag, ayar(x=True))
        self.assertEqual(g, 0)
        self.assertEqual(self.kayitlar()["oyun-yama-1|tr|x|gorsel"]["durum"], "niyet")
        self.assertIn("belirsiz", hata[0])
        ag2 = SahteAg()
        g2, hata2, _ = self.calistir(ag2, ayar(x=True))
        self.assertEqual(g2, 0)
        self.assertEqual(self.kayitlar()["oyun-yama-1|tr|x|gorsel"]["durum"], "elle_bak")
        self.assertTrue(any("ELLE BAK" in h for h in hata2))
        self.assertEqual(ag2.cagrilar, [])  # X'e ikinci kez gönderi atılmadı
        ag3 = SahteAg()
        self.calistir(ag3, ayar(x=True))
        self.assertEqual(ag3.cagrilar, [])

    def test_instagram_yayimla_yaniti_kayboldu_sonra_published_tamamlar(self):
        ag = SahteAg(mutasyon_hatasi={"media_publish": sy.PaylasimHatasi("zaman aşımı")})
        self.calistir(ag, ayar(instagram=True))
        self.assertEqual(self.kayitlar()["oyun-yama-1|tr|instagram|gorsel"]["durum"], "niyet")
        ag2 = SahteAg(durumlar=["PUBLISHED"])
        self.calistir(ag2, ayar(instagram=True))
        self.assertEqual(self.kayitlar()["oyun-yama-1|tr|instagram|gorsel"]["durum"], "tamam")
        self.assertFalse(any("media_publish" in u or u.endswith("/media") for _, u in ag2.cagrilar))

    def test_instagram_kapsayici_finished_kalmissa_yayimlar_ama_yeni_kapsayici_acmaz(self):
        ag = SahteAg(mutasyon_hatasi={"media_publish": sy.PaylasimHatasi("zaman aşımı")})
        self.calistir(ag, ayar(instagram=True))
        ag2 = SahteAg(durumlar=["FINISHED"])
        self.calistir(ag2, ayar(instagram=True))
        yollar = [u for _, u in ag2.cagrilar]
        self.assertEqual(sum("media_publish" in u for u in yollar), 1)
        self.assertFalse(any(u.endswith("/media") for u in yollar))
        self.assertEqual(self.kayitlar()["oyun-yama-1|tr|instagram|gorsel"]["durum"], "tamam")

    def test_instagram_expired_elle_bak(self):
        ag = SahteAg(mutasyon_hatasi={"media_publish": sy.PaylasimHatasi("zaman aşımı")})
        self.calistir(ag, ayar(instagram=True))
        ag2 = SahteAg(durumlar=["EXPIRED"])
        _, hata, _ = self.calistir(ag2, ayar(instagram=True))
        self.assertEqual(self.kayitlar()["oyun-yama-1|tr|instagram|gorsel"]["durum"], "elle_bak")
        self.assertTrue(any("ELLE BAK" in h for h in hata))

    def test_kesin_4xx_reddinde_kayit_silinir_ve_sonra_denenir(self):
        ag = SahteAg(mutasyon_hatasi={"api.x.com": sy.PaylasimHatasi("HTTP 403", kesin=True)})
        self.calistir(ag, ayar(x=True))
        self.assertNotIn("oyun-yama-1|tr|x|gorsel", self.kayitlar())
        g, _, _ = self.calistir(SahteAg(), ayar(x=True))
        self.assertEqual(g, 1)


ENGEL_METNI = ('POST https://graph.facebook.com/v27.0/17841/media_publish → HTTP 403: {"error":{"message":"Application request '
               'limit reached","code":4,"type":"OAuthException","error_subcode":2207051,"is_transient":false}}')


class PlatformEngeli(Temel):
    """Instagram 'eylem engellendi' derse tur kırmızıya düşmez, mola verilir, gönderi kuyrukta kalır."""

    def engel(self):
        yol = self.kok / "engel.json"
        return json.loads(yol.read_text(encoding="utf-8")) if yol.exists() else {}

    def engelli_ag(self):
        return SahteAg(mutasyon_hatasi={"media_publish": sy.PaylasimHatasi(ENGEL_METNI, kesin=True)})

    def test_engel_hata_sayilmaz_mola_yazilir_kayit_niyet_kalir(self):
        g, hata, _ = self.calistir(self.engelli_ag(), ayar(instagram=True))
        self.assertEqual((g, hata), (0, []))
        # Instagram "engellendi" dese de gönderi yayımlanmış olabilir: kayıt silinmez, kapsayıcıyla bekler
        rec = self.kayitlar()["oyun-yama-1|tr|instagram|gorsel"]
        self.assertEqual((rec["durum"], rec["kapsayici"], rec["engel"]), ("niyet", "KAP1", True))
        e = self.engel()["instagram|tr"]
        self.assertEqual(e["sayi"], 1)
        self.assertEqual(datetime.fromisoformat(e["bitis"]), SIMDI + sy.timedelta(hours=6))

    def test_molada_instagram_hic_cagrilmaz(self):
        self.calistir(self.engelli_ag(), ayar(instagram=True))
        ag = SahteAg()
        g, hata, _ = self.calistir(ag, ayar(instagram=True), simdi=SIMDI + sy.timedelta(hours=5))
        self.assertEqual((g, hata, ag.cagrilar), (0, [], []))

    def test_mola_bitince_paylasir_ve_engel_silinir(self):
        self.calistir(self.engelli_ag(), ayar(instagram=True))
        ag = SahteAg()
        g, hata, _ = self.calistir(ag, ayar(instagram=True), simdi=SIMDI + sy.timedelta(hours=7))
        self.assertEqual(hata, [])
        rec = self.kayitlar()["oyun-yama-1|tr|instagram|gorsel"]
        self.assertEqual((rec["durum"], rec["kimlik"]), ("tamam", "MED1"))
        self.assertNotIn("engel", rec)
        self.assertEqual(self.engel(), {})
        # aynı kapsayıcı yayımlanır; yeni kapsayıcı (yeni gönderi) AÇILMAZ
        self.assertFalse(any(m == "POST" and u.endswith("/media") for m, u in ag.cagrilar))

    def test_engele_ragmen_yayimlanmis_gonderi_yeniden_atilmaz(self):
        # 2026-11-23: media_publish 403 (2207051) döndü ama gönderi profilde çıktı
        self.calistir(self.engelli_ag(), ayar(instagram=True))
        ag = SahteAg(durumlar=["PUBLISHED"])
        g, hata, _ = self.calistir(ag, ayar(instagram=True), simdi=SIMDI + sy.timedelta(hours=7))
        self.assertEqual((g, hata), (0, []))
        self.assertEqual(self.kayitlar()["oyun-yama-1|tr|instagram|gorsel"]["durum"], "tamam")
        self.assertFalse(any(m == "POST" for m, u in ag.cagrilar))
        self.assertEqual(self.engel(), {})

    def test_engelde_dusen_kapsayici_yeniden_paylasilmaz(self):
        # 2026-11-24 (MOUSE): Instagram 2207051 sonrası gönderiyi yayımlayıp kapsayıcıyı EXPIRED/ERROR gösterebiliyor.
        # Kayıt silinmez ve ikinci kez gönderi açılmaz; tekrar önlemek için tamam olarak kapatılır.
        self.calistir(self.engelli_ag(), ayar(instagram=True))
        ag = SahteAg(durumlar=["EXPIRED"])
        g, hata, _ = self.calistir(ag, ayar(instagram=True), simdi=SIMDI + sy.timedelta(hours=7))
        self.assertEqual((g, hata), (0, []))
        rec = self.kayitlar()["oyun-yama-1|tr|instagram|gorsel"]
        self.assertEqual(rec["durum"], "tamam")
        self.assertNotIn("engel", rec)
        self.assertIn("EXPIRED", rec["not"])
        self.assertFalse(any(m == "POST" for m, u in ag.cagrilar))

    def test_instagram_tek_gonderi_ayni_haberi_iki_bicimde_atmaz(self):
        self.manifest_yaz()
        a = ayar(instagram=True, instagram_reel=True)
        a["instagram_tek_gonderi"] = True
        g1, hata1, _ = self.calistir(SahteAg(), a, simdi=SIMDI)
        self.assertEqual((g1, hata1), (1, []))
        self.assertEqual(set(self.kayitlar()), {"oyun-yama-1|tr|instagram|reel"})
        # Ertesi tur aynı haber görsel kart olarak ikinci kez atılmaz
        ag2 = SahteAg()
        g2, hata2, _ = self.calistir(ag2, a, simdi=SIMDI + sy.timedelta(hours=3))
        self.assertEqual((g2, hata2, ag2.cagrilar), (0, [], []))

    def test_instagram_haber_yalniz_reel_statik_kart_atmaz(self):
        # Videosu henüz hazır olmayan haber (hype yeterli) statik görsel kart olarak atılmaz; Reels beklenir.
        a = ayar(instagram=True, instagram_reel=True)
        a["instagram_tek_gonderi"] = True
        a["instagram_haber_yalniz_reel"] = True
        a["video"] = {"hype_esigi": 3}
        h = haber()
        h["otomasyon"]["hype"] = 5
        ag = SahteAg()
        g, hata, _ = self.calistir(ag, a, veri=[h], simdi=SIMDI)
        self.assertEqual((g, hata, ag.cagrilar), (0, [], []))
        # Video hazır olunca tek bir Reels olarak paylaşılır
        self.manifest_yaz()
        g2, hata2, _ = self.calistir(SahteAg(), a, veri=[h], simdi=SIMDI + sy.timedelta(hours=1))
        self.assertEqual((g2, hata2), (1, []))
        self.assertEqual(set(self.kayitlar()), {"oyun-yama-1|tr|instagram|reel"})

    def reel_ayari(self, baslangic=None):
        a = ayar(instagram=True, instagram_reel=True)
        a.update(instagram_tek_gonderi=True, instagram_haber_yalniz_reel=True, video={"hype_esigi": 3})
        if baslangic:
            a["video"]["gemini"] = {"diller": ["tr"], "baslangic": baslangic.isoformat()}
        return a

    @staticmethod
    def eklenen(zaman, oid="oyun-yama-1", hype=5):
        h = haber(oid)
        h["otomasyon"].update(hype=hype, eklenme=zaman.isoformat())
        return h

    def test_yeni_haberin_videosu_24_saatte_gelmezse_gorseli_bir_kez_cikar(self):
        """Cio, 2026-12-25: videosu gecikirse görsel kart; sonra gelen video ikinci gönderi olmaz."""
        saat = sy.timedelta(hours=1)
        a, h = self.reel_ayari(SIMDI - 2 * saat), self.eklenen(SIMDI - saat)
        ag = SahteAg()
        self.assertEqual(self.calistir(ag, a, veri=[h], simdi=SIMDI + 22.9 * saat)[:2], (0, []))
        self.assertEqual((ag.cagrilar, self.kayitlar()), ([], {}))
        self.assertEqual(self.calistir(SahteAg(), a, veri=[h], simdi=SIMDI + 23.1 * saat)[:2], (1, []))
        self.assertEqual(set(self.kayitlar()), {"oyun-yama-1|tr|instagram|gorsel"})
        self.manifest_yaz()
        ag = SahteAg()
        self.assertEqual(self.calistir(ag, a, veri=[h], simdi=SIMDI + 26 * saat)[:2], (0, []))
        self.assertEqual((ag.cagrilar, set(self.kayitlar())), ([], {"oyun-yama-1|tr|instagram|gorsel"}))

    def test_videosu_hazir_yeni_haber_24_saatten_sonra_da_reels_bekler(self):
        saat = sy.timedelta(hours=1)
        a, h = self.reel_ayari(SIMDI - 2 * saat), self.eklenen(SIMDI - saat)
        self.manifest_yaz()
        a["tercih_saat"] = {"instagram_reel": [19, 20]}  # pencere kapalı: Reels bu turda çıkamaz
        ag = SahteAg()
        self.assertEqual(self.calistir(ag, a, veri=[h], simdi=SIMDI + 24 * saat)[:2], (0, []))
        self.assertEqual(ag.cagrilar, [])

    def test_baslangictan_once_eklenen_videosuz_haber_instagrama_hic_cikmaz(self):
        saat = sy.timedelta(hours=1)
        a = self.reel_ayari(SIMDI)
        for ad, ek in (("sırada", {}), ("aynı oyunun videosu yeni çıktı", {"ayni_oyun_ara_saat": 72})):
            with self.subTest(ad):
                eski = self.eklenen(SIMDI - saat)
                veri, kayitlar = [eski], {}
                if ek:
                    es = self.eklenen(SIMDI - saat, "oyun-baska-2")
                    veri.append(es)
                    kayitlar = {"oyun-baska-2|tr|instagram|reel": {
                        "id": "oyun-baska-2", "dil": "tr", "platform": "instagram", "bicim": "reel", "durum": "tamam",
                        "zaman": (SIMDI + 20 * saat).isoformat()}}
                self.kayit.write_text(json.dumps(kayitlar), encoding="utf-8")
                ag = SahteAg()
                self.assertEqual(self.calistir(ag, {**a, **ek}, veri=veri, simdi=SIMDI + 30 * saat)[:2], (0, []))
                self.assertEqual((ag.cagrilar, self.kayitlar()), ([], kayitlar))

    def test_elle_girilen_haber_gununun_sonundan_24_saat_bekler(self):
        """Eklenme saati olmayan haber: başlangıçtan sonraki günün haberi yeni, aynı günün haberi eski sayılır."""
        saat = sy.timedelta(hours=1)
        h = haber()
        h["tarih"] = "2026-11-16"  # gün sonu 16 Kasım 21:00 UTC, 24 saat sonrası 17 Kasım 21:00 UTC
        a = self.reel_ayari(SIMDI)
        for son, beklenen in ((56.9, 0), (57.1, 1)):
            an = SIMDI + son * saat
            sonuc = sy.calistir(a, [h], kayit_yolu=self.kayit, manifest_yolu=self.manifest, tum=SIRLAR, ag=SahteAg(),
                                dry_run=False, bugun=an.date(), simdi=an, cikti=lambda *_: None)
            self.assertEqual(sonuc[:2], (beklenen, []), son)

    def test_dusuk_puanli_eski_haber_gorselini_almayi_surdurur(self):
        a, h = self.reel_ayari(SIMDI), self.eklenen(SIMDI - sy.timedelta(hours=1), hype=2)
        self.assertEqual(self.calistir(SahteAg(), a, veri=[h], simdi=SIMDI)[:2], (1, []))
        self.assertEqual(set(self.kayitlar()), {"oyun-yama-1|tr|instagram|gorsel"})

    def test_bekletilen_eski_haber_arsivden_de_cikmaz_oteki_arsiv_degismez(self):
        gun = sy.timedelta(days=1)
        a = self.reel_ayari(SIMDI)
        bekletilen = self.eklenen(SIMDI - gun / 24, "bekletilen")
        eskiler = [self.eklenen(SIMDI - 9 * gun, "eski-arsiv"), haber("puansiz-arsiv"), self.eklenen(SIMDI - gun / 24, "dusuk", hype=2)]
        for x in eskiler[:2]:
            x["tarih"] = (SIMDI - 9 * gun).date().isoformat()
        cikan = set()
        for x in (bekletilen, *eskiler):  # art arda iki arşiv çıkmadığı için her biri boş kayıtla ayrı denenir
            self.kayit.write_text("{}", encoding="utf-8")
            sy.calistir(a, [x], kayit_yolu=self.kayit, manifest_yolu=self.manifest, tum=SIRLAR, ag=SahteAg(), dry_run=False,
                        bugun=BUGUN, simdi=SIMDI + 7 * gun, cikti=lambda *_: None, kuyruk=[{**x, "sosyal_tur": "arsiv"}])
            cikan |= {k.split("|")[0] for k in self.kayitlar()}
        self.assertEqual(cikan, {"eski-arsiv", "puansiz-arsiv", "dusuk"})

    def test_instagram_en_az_ara_saat_pes_pese_atmaz(self):
        self.manifest_yaz("h1")
        a = ayar(instagram=True, instagram_reel=True)
        a["instagram_en_az_ara_saat"] = 2.0
        h1, h2 = haber("h1"), haber("h2")
        g1, hata1, _ = self.calistir(SahteAg(), a, veri=[h1, h2], simdi=SIMDI)
        self.assertEqual((g1, hata1), (1, []))
        # 15 dk sonra ikinci tur: ne görsel ne Reel atılır
        ag2 = SahteAg()
        g2, hata2, _ = self.calistir(ag2, a, veri=[h1, h2], simdi=SIMDI + sy.timedelta(minutes=15))
        self.assertEqual((g2, hata2, ag2.cagrilar), (0, [], []))
        # 2 saat sonra normal paylaşır
        g3, hata3, _ = self.calistir(SahteAg(), a, veri=[h1, h2], simdi=SIMDI + sy.timedelta(hours=2, minutes=1))
        self.assertEqual((g3, hata3), (1, []))

    def test_art_arda_engelde_mola_uzar(self):
        self.calistir(self.engelli_ag(), ayar(instagram=True))
        self.calistir(self.engelli_ag(), ayar(instagram=True), simdi=SIMDI + sy.timedelta(hours=7))
        e = self.engel()["instagram|tr"]
        self.assertEqual(e["sayi"], 2)
        self.assertEqual(datetime.fromisoformat(e["bitis"]), SIMDI + sy.timedelta(hours=7 + 12))

    def test_baska_4xx_hata_olarak_kalir(self):
        ag = SahteAg(mutasyon_hatasi={"media_publish": sy.PaylasimHatasi("HTTP 400: gecersiz medya", kesin=True)})
        g, hata, _ = self.calistir(ag, ayar(instagram=True))
        self.assertEqual((g, len(hata)), (0, 1))
        self.assertEqual(self.engel(), {})

    def test_deneme_molayi_okumaz(self):
        self.calistir(self.engelli_ag(), ayar(instagram=True))
        metinler = []
        sy.calistir(ayar(instagram=True), [haber()], kayit_yolu=self.kayit, manifest_yolu=self.manifest, tum=SIRLAR, ag=YasakAg(),
                    dry_run=True, bugun=BUGUN, simdi=SIMDI, cikti=metinler.append)
        self.assertFalse(any("molası" in m for m in metinler))


class Reel(Temel):
    def test_reel_manifest_yoksa_atlanir(self):
        ag = SahteAg()
        g, _, _ = self.calistir(ag, ayar(instagram_reel=True))
        self.assertEqual((g, ag.cagrilar), (0, []))

    def test_reel_paylasilir_baglanti_manifeste_yazilir_diger_alanlar_korunur(self):
        self.manifest_yaz()
        ag = SahteAg()
        g, hata, _ = self.calistir(ag, ayar(instagram_reel=True))
        self.assertEqual((g, hata), (1, []))
        self.assertIn("oyun-yama-1|tr|instagram|reel", self.kayitlar())
        v = json.loads(self.manifest.read_text(encoding="utf-8"))["videolar"]["oyun-yama-1"]["tr"]
        self.assertEqual(v["instagram"], "https://www.instagram.com/reel/ABC/")
        self.assertEqual((v["ozel"], v["mp4_540"], v["sure"]), ("kalsin", "a540.mp4", 30.0))

    def test_gorsel_ve_reel_ayri_anahtar_ayri_gonderi(self):
        self.manifest_yaz()
        ag = SahteAg()
        a = ayar(instagram=True, instagram_reel=True)
        self.calistir(ag, a)
        self.calistir(ag, a)
        self.assertEqual({"oyun-yama-1|tr|instagram|gorsel", "oyun-yama-1|tr|instagram|reel"}, set(self.kayitlar()))

    def test_reel_finished_beklemeden_yayimlanmaz(self):
        self.manifest_yaz()
        ag = SahteAg(durumlar=["IN_PROGRESS"])
        g, _, _ = self.calistir(ag, ayar(instagram_reel=True))
        self.assertEqual(g, 0)
        self.assertFalse(any("media_publish" in u for _, u in ag.cagrilar))


class Short(Temel):
    def test_short_yuklenir_oturum_ve_kimlik_kaydedilir(self):
        self.manifest_yaz()
        ag = SahteAg()
        g, hata, _ = self.calistir(ag, ayar(youtube=True))
        self.assertEqual((g, hata), (1, []))
        rec = self.kayitlar()["oyun-yama-1|tr|youtube|short"]
        self.assertEqual((rec["durum"], rec["kimlik"], rec["oturum"]), ("tamam", "YT1", "https://upload.example/oturum1"))
        v = json.loads(self.manifest.read_text(encoding="utf-8"))["videolar"]["oyun-yama-1"]["tr"]
        self.assertEqual(v["youtube"], "https://www.youtube.com/shorts/YT1")
        self.assertTrue(any("thumbnails/set" in u for _, u in ag.cagrilar), ag.cagrilar)

    def test_short_govdesi(self):
        x = haber()
        x["diller"]["tr"]["baslik"] = "A" * 150
        g = sy.yt_govde("tr", x, "https://ctrl-agame.com/x", {})
        self.assertLessEqual(len(g["snippet"]["title"]), 100)
        self.assertEqual(g["status"], {"privacyStatus": "private", "selfDeclaredMadeForKids": False, "containsSyntheticMedia": True})
        self.assertEqual(g["snippet"]["defaultLanguage"], "tr")
        self.assertIn("https://ctrl-agame.com/x", g["snippet"]["description"])
        self.assertEqual(sy.yt_govde("tr", x, "u", {"youtube": {"gizlilik": "public"}})["status"]["privacyStatus"], "public")
        self.assertEqual(sy.yt_govde("tr", x, "u", {"youtube": {"gizlilik": "bozuk"}})["status"]["privacyStatus"], "private")

    def test_yukleme_yaniti_kayboldu_oturum_sorgulanip_devam_eder(self):
        self.manifest_yaz()
        ag = SahteAg(mutasyon_hatasi={})

        orijinal = ag.ham

        def ham(method, url, *, govde=None, basliklar=None, zaman=300):
            if url == "https://upload.example/oturum1" and govde not in (b"", None):
                ag.cagrilar.append((method, url))
                raise sy.PaylasimHatasi("zaman aşımı")
            return orijinal(method, url, govde=govde, basliklar=basliklar, zaman=zaman)
        ag.ham = ham
        self.calistir(ag, ayar(youtube=True))
        rec = self.kayitlar()["oyun-yama-1|tr|youtube|short"]
        self.assertEqual((rec["durum"], rec["oturum"]), ("niyet", "https://upload.example/oturum1"))
        ag2 = SahteAg()
        self.calistir(ag2, ayar(youtube=True))
        self.assertEqual(self.kayitlar()["oyun-yama-1|tr|youtube|short"]["durum"], "tamam")
        self.assertFalse(any("uploadType=resumable" in u for _, u in ag2.cagrilar))  # yeni oturum açılmadı

    def test_oturumsuz_niyet_elle_bak(self):
        self.kayit.write_text(json.dumps({"oyun-yama-1|tr|youtube|short": {
            "id": "oyun-yama-1", "dil": "tr", "platform": "youtube", "bicim": "short", "durum": "niyet",
            "niyet_zamani": "2026-11-15T09:00:00+00:00"}}), encoding="utf-8")
        self.manifest_yaz()
        ag = SahteAg()
        self.calistir(ag, ayar(youtube=True))
        self.assertEqual(self.kayitlar()["oyun-yama-1|tr|youtube|short"]["durum"], "elle_bak")
        self.assertEqual(ag.cagrilar, [])


class HypeKurali(Temel):
    def hypeli(self, puan):
        x = haber()
        x["otomasyon"]["hype"] = puan
        return [x]

    def test_hype_esigin_altinda_reels_ve_shorts_gitmez_gorsel_gider(self):
        self.manifest_yaz()
        ag = SahteAg()
        a = ayar(instagram=True, instagram_reel=True, youtube=True)
        a["video"] = {"hype_esigi": 7}
        g, hata, _ = self.calistir(ag, a, veri=self.hypeli(6))
        self.assertEqual((g, hata), (1, []))
        self.assertEqual(set(self.kayitlar()), {"oyun-yama-1|tr|instagram|gorsel"})
        self.assertFalse(any("googleapis" in u for _, u in ag.cagrilar), "Shorts yüklenmez")

    def test_hype_esikte_reels_ve_shorts_gider(self):
        self.manifest_yaz()
        a = ayar(instagram_reel=True, youtube=True)
        a["video"] = {"hype_esigi": 7}
        a["calisma_basina_en_fazla"] = 2
        g, hata, _ = self.calistir(SahteAg(), a, veri=self.hypeli(7))
        self.assertEqual(hata, [])
        self.assertEqual(set(self.kayitlar()), {"oyun-yama-1|tr|instagram|reel", "oyun-yama-1|tr|youtube|short"})

    def test_puansiz_eski_haberde_manifestte_video_varsa_gider(self):
        self.manifest_yaz()
        a = ayar(instagram_reel=True)
        a["video"] = {"hype_esigi": 7}
        g, _, _ = self.calistir(SahteAg(), a)  # haber() hype içermez
        self.assertEqual(g, 1)

    def test_video_hakki_birim(self):
        a = {"video": {"hype_esigi": 8}}
        for hype, beklenen in ((None, True), (7, False), (8, True), (10, True), ("9", False), (True, False)):
            x = {"otomasyon": {"hype": hype}} if hype is not None else {"otomasyon": {}}
            self.assertEqual(sy.video_hakki(x, a), beklenen, hype)
        self.assertTrue(sy.video_hakki({"otomasyon": {"hype": 7}}, {}), "ayar yoksa eşik 7")
        self.assertFalse(sy.video_hakki({"otomasyon": {"hype": 6}}, {}))

    def test_esik_bicime_gore_ayrilir(self):
        # 2026-12-05 (Cio): Reels eşiği 4, YouTube Shorts eşiği 6; hype_esigi ikisinden biri yoksa yedek.
        a = {"video": {"hype_esigi": 8, "hype_esigi_reel": 4, "hype_esigi_short": 6}}
        for bicim, hype, beklenen in (("reel", 3, False), ("reel", 4, True), ("reel", 7, True),
                                      ("short", 5, False), ("short", 6, True), ("short", 9, True),
                                      (None, 7, False), (None, 8, True), ("gorsel", 8, True)):
            x = {"otomasyon": {"hype": hype}}
            self.assertEqual(sy.video_hakki(x, a, bicim), beklenen, (bicim, hype))

    def test_video_esigi_eksik_veya_bozuk_ayarda_genel_esik(self):
        self.assertEqual(sy.video_esigi({"video": {"hype_esigi": 5}}, "reel"), 5)
        self.assertEqual(sy.video_esigi({"video": {"hype_esigi": 5}}, "short"), 5)
        self.assertEqual(sy.video_esigi({}, "reel"), 7)
        self.assertEqual(sy.video_esigi({"video": {}}, "short"), 7)
        for bozuk in ("4", None, True, [4]):
            self.assertEqual(sy.video_esigi({"video": {"hype_esigi": 6, "hype_esigi_reel": bozuk}}, "reel"), 6, bozuk)
        self.assertEqual(sy.video_esigi({"video": {"hype_esigi": 2.9, "hype_esigi_reel": 4}}, "reel"), 4)

    def test_reel_esigi_dusukken_hype_5_reel_alir_short_almaz(self):
        self.manifest_yaz()
        a = ayar(instagram_reel=True, youtube=True)
        a["video"] = {"hype_esigi": 6, "hype_esigi_reel": 4, "hype_esigi_short": 6}
        g, hata, _ = self.calistir(SahteAg(), a, veri=self.hypeli(5))
        self.assertEqual((g, hata), (1, []))
        self.assertEqual(set(self.kayitlar()), {"oyun-yama-1|tr|instagram|reel"})

    def test_hype_6_ikisine_de_yeter(self):
        self.manifest_yaz()
        a = ayar(instagram_reel=True, youtube=True)
        a["video"] = {"hype_esigi": 6, "hype_esigi_reel": 4, "hype_esigi_short": 6}
        g, hata, _ = self.calistir(SahteAg(), a, veri=self.hypeli(6))
        self.assertEqual((g, hata), (2, []))
        self.assertEqual(set(self.kayitlar()), {"oyun-yama-1|tr|instagram|reel", "oyun-yama-1|tr|youtube|short"})


class OyunAraligi(Temel):
    def setUp(self):
        super().setUp()
        self.kayit = self.kok / "sosyal" / self.kayit.name

    def sec(self, a, haberler, kayit=None, simdi=SIMDI, sirlar=SIRLAR):
        kayit = {} if kayit is None else kayit
        manifest = {"surum": 1, "taban": "https://medya.test/v/", "videolar": {}}
        for x in haberler:
            self.manifest_yaz(x["id"])
            video = json.loads(self.manifest.read_text(encoding="utf-8"))["videolar"][x["id"]]["tr"]
            manifest["videolar"][x["id"]] = dict.fromkeys(x["diller"], video)
        self.manifest.write_text(json.dumps(manifest), encoding="utf-8")
        secilen = []
        sy.calistir(a, haberler, kayit_yolu=self.kayit, manifest_yolu=self.manifest, tum=sirlar, ag=YasakAg(),
                    dry_run=True, bugun=simdi.date(), simdi=simdi, cikti=lambda *_: None, bellek=kayit,
                    secildi=lambda k, r: secilen.append((r["id"], r["dil"], r["bicim"])))
        return secilen

    def test_uc_warframe_haberinden_iki_gunde_yalniz_biri_video_olur_gorseller_gider(self):
        a = ayar(youtube=True, instagram_reel=True, instagram=True)
        a.update(ayni_oyun_ara_saat=72, video={"hype_esigi": 6})
        x, y, z = [haber(f"warframe-{i}") for i in range(3)]
        for h, oyun, hype, tarih in zip((x, y, z), ("Warframe", " warframe ", "WARFRAME"), (9, 7, 8),
                                        ("2026-11-14", "2026-11-15", "2026-11-15")):
            h.update(oyun=oyun, tarih=tarih)
            h["otomasyon"]["hype"] = hype
        kayit = {}
        self.assertEqual(self.sec(a, [x], kayit), [(x["id"], "tr", "reel"), (x["id"], "tr", "short")])
        self.assertEqual(self.sec(a, [x, y, z], kayit, SIMDI + timedelta(hours=22)), [(z["id"], "tr", "gorsel")])
        self.assertEqual(self.sec(a, [x, y, z], kayit, SIMDI + timedelta(hours=46)), [(y["id"], "tr", "gorsel")])
        a["en_eski_gun"] = 5
        self.assertIn((z["id"], "tr", "short"), self.sec(a, [x, y, z], kayit, SIMDI + timedelta(hours=72)))

    def test_ortak_hesapta_diger_dil_ayni_konu_araligina_tabi(self):
        a = ayar(youtube=True)
        a.update(ayni_oyun_ara_saat=72, ayni_konu_ara_saat=4, hesap_esleme={"youtube": {"en": "tr"}})
        x, y = haber("warframe-ilk", "ilk-konu"), haber("warframe-ikinci")
        x.update(oyun="Warframe", diller={d: x["diller"][d] for d in ("tr", "en")})
        y.update(oyun="warframe", diller={"tr": y["diller"]["tr"]})
        kayit = {}
        self.assertEqual(self.sec(a, [x], kayit), [(x["id"], "tr", "short")])
        self.assertEqual(self.sec(a, [x, y], kayit, SIMDI + timedelta(hours=3)), [])
        self.assertEqual(self.sec(a, [x, y], kayit, SIMDI + timedelta(hours=4)), [(x["id"], "en", "short")])
        self.assertEqual(self.sec(a, [x, y], kayit, SIMDI + timedelta(hours=5)), [])

    def test_gta_takma_adlari_icin_kisa_aralik(self):
        a = ayar(youtube=True)
        a.update(ayni_oyun_ara_saat=72, ayni_oyun_ara_saat_ana_konu=20)
        x, y = dict(haber("eski"), oyun="GTA VI"), dict(haber("yeni"), oyun="Grand Theft Auto VI")
        x["tarih"] = y["tarih"] = "2026-11-14"
        kayit = {}
        self.sec(a, [x], kayit, SIMDI - timedelta(hours=20))
        self.assertEqual(self.sec(a, [x, y], kayit, SIMDI - timedelta(minutes=1)), [])
        self.assertEqual(self.sec(a, [x, y], kayit), [(y["id"], "tr", "short")])

    def test_gta_aralik_sekiz_saatte_dolar(self):
        # 2026-12-05 (Cio): ayni_oyun_ara_saat_ana_konu 20 -> 8 saat; ara dolmadan ikinci GTA videosu çıkmaz.
        a = ayar(youtube=True)
        a.update(ayni_oyun_ara_saat=72, ayni_oyun_ara_saat_ana_konu=8)
        x, y = dict(haber("eski"), oyun="GTA VI"), dict(haber("yeni"), oyun="Grand Theft Auto VI")
        x["tarih"] = y["tarih"] = "2026-11-14"
        kayit = {}
        self.sec(a, [x], kayit, SIMDI - timedelta(hours=9))
        self.assertEqual(self.sec(a, [x, y], kayit, SIMDI - timedelta(hours=2)), [], "7 saat: ara dolmadı")
        self.assertEqual(self.sec(a, [x, y], kayit, SIMDI), [(y["id"], "tr", "short")], "9 saat: ara doldu")

    def test_yalniz_ayni_hesap_platform_gecerli_haber_video_kaydi_sayilir(self):
        a = ayar(youtube=True)
        a["ayni_oyun_ara_saat"] = 72
        x, y = haber("ilk", "ilk-konu"), haber("ikinci")
        y["otomasyon"]["hype"] = 8
        rec = {"id": x["id"], "durum": "tamam", "zaman": (SIMDI - timedelta(hours=1)).isoformat()}
        for etiket, onceki, anahtar, kayit, engel in (
            ("farklı dil, ortak hesap", x, "ilk-konu|en|youtube|short", dict(rec, hesap="tr"), True),
            ("farklı hesap", x, "ilk-konu|en|youtube|short", rec, False),
            ("farklı platform", x, "ilk-konu|tr|instagram|reel", rec, False),
            ("görsel", x, "ilk-konu|tr|youtube|gorsel", rec, False),
            ("arşiv haberi", x, "ilk-konu|tr|youtube|short", dict(rec, sosyal_tur="arsiv"), True),
            ("haber değil", x, "ilk-konu|tr|youtube|short", dict(rec, sosyal_tur="klip"), False),
            ("oyun yok", dict(x, oyun="  "), "ilk-konu|tr|youtube|short", rec, False),
            ("haber bulunamadı", x, "silinmis|tr|youtube|short", dict(rec, id="silinmis"), False),
            ("eski kayıt, konu anahtarı", x, "ilk-konu|tr|youtube|short", {k: v for k, v in rec.items() if k != "id"}, True),
            ("eksik zaman", x, "ilk-konu|tr|youtube|short", dict(rec, zaman=None), False),
            ("geçersiz zaman", x, "ilk-konu|tr|youtube|short", dict(rec, zaman="bozuk"), False),
            ("geçersiz zaman türü", x, "ilk-konu|tr|youtube|short", dict(rec, zaman=1234), False),
            ("elle bak", x, "ilk-konu|tr|youtube|short", dict(rec, durum="elle_bak"), True),
            ("niyet zamanı", x, "ilk-konu|tr|youtube|short", dict(rec, durum="niyet", zaman=None, niyet_zamani=rec["zaman"]), True),
            ("başarısız", x, "ilk-konu|tr|youtube|short", dict(rec, durum="hata"), False),
        ):
            with self.subTest(etiket=etiket):
                secilen = self.sec(a, [onceki, y], {anahtar: kayit})
                self.assertEqual((y["id"], "tr", "short") in secilen, not engel)

    def test_oyun_katalogundaki_takma_adlar_eslesir_oyunsuz_haber_engellenmez(self):
        (self.kok / "data").mkdir()
        (self.kok / "data" / "oyunlar.json").write_text(
            json.dumps([{"id": "cs2", "ad": "Counter-Strike 2", "eslesme": ["CS2"]}]), encoding="utf-8")
        a = ayar(youtube=True)
        a["ayni_oyun_ara_saat"] = 72
        x, y = dict(haber("ilk"), oyun="CS2"), dict(haber("yeni"), oyun="Counter-Strike 2")
        oyun_yok = dict(haber("oyunsuz"), oyun="")
        kayit = {}
        self.sec(a, [x], kayit)
        self.assertEqual(self.sec(a, [x, y, oyun_yok], kayit, SIMDI + timedelta(hours=1)),
                         [(oyun_yok["id"], "tr", "short")])

    def test_ayar_yoksa_veya_sifirsa_oyun_araligi_kapali(self):
        x, y = haber("ilk"), haber("ikinci")
        for ek in ({}, {"ayni_oyun_ara_saat": 0}):
            with self.subTest(ayar=ek):
                a = ayar(youtube=True)
                a.update(ek)
                kayit = {}
                self.sec(a, [x], kayit)
                self.assertEqual(self.sec(a, [x, y], kayit, SIMDI + timedelta(hours=1)), [(y["id"], "tr", "short")])

    def test_video_hype_sonra_tarihe_gore_siralanir_esik_ve_gta_onceligi_korunur(self):
        a = ayar(youtube=True)
        a.update(video={"hype_esigi": 6}, gunluk_en_fazla={"youtube": 8})
        x, y, z, w = [haber(oid) for oid in ("eski-yuksek", "yeni-yuksek", "puansiz", "esikte")]
        x["tarih"] = "2026-11-13"
        w["tarih"] = "2026-11-14"
        for h, puan in ((x, 8), (y, 8), (w, 6)):
            h["otomasyon"]["hype"] = puan
        kayit = {}
        for i, beklenen in enumerate((y, x, z, w)):
            self.assertEqual(self.sec(a, [x, w, z, y], kayit, SIMDI + timedelta(hours=i)),
                             [(beklenen["id"], "tr", "short")])
        gta = dict(w, id="gta-vi-yama", gta_oncelik=True, otomasyon={"hype": 6})
        self.assertEqual(self.sec(a, [y, gta]), [(gta["id"], "tr", "short")])


class AnahtarsizDil(Temel):
    def test_anahtari_olmayan_dil_atlanir_ve_dort_dil_icin_ayar_acik(self):
        self.manifest_yaz()
        a = ayar(instagram=True)  # dört dilde de açık; yalnız tr anahtarı var
        ag = SahteAg()
        g, hata, atlanan = self.calistir(ag, a)
        self.assertEqual((g, hata), (1, []))
        self.assertEqual(set(self.kayitlar()), {"oyun-yama-1|tr|instagram|gorsel"})
        self.assertEqual(sorted(atlanan), [f"instagram/{d}" for d in sorted(sy.DILLER) if d != "tr"])

    def test_anahtar_eklenince_kod_degismeden_paylasilir(self):
        a = ayar(instagram=True)
        a["calisma_basina_en_fazla"] = 1
        tum = dict(SIRLAR, IG_EN_USER_ID="999", IG_EN_TOKEN="tok2")
        g, hata, atlanan = self.calistir(SahteAg(), a, tum=tum)
        self.assertEqual(hata, [])
        self.assertEqual(g, 2)
        self.assertEqual(set(self.kayitlar()), {"oyun-yama-1|tr|instagram|gorsel", "oyun-yama-1|en|instagram|gorsel"})
        self.assertEqual(sorted(atlanan), [f"instagram/{d}" for d in sorted(sy.DILLER) if d not in ("tr", "en")])

    def test_dry_run_anahtarsiz_hesabi_atlandi_diye_yazar_tr_planlanir(self):
        self.manifest_yaz()
        satirlar = []
        a = ayar(instagram=True, instagram_reel=True, youtube=True)
        g, hata, atlanan = sy.calistir(a, [haber()], kayit_yolu=self.kayit, manifest_yolu=self.manifest, tum=SIRLAR,
                                       ag=YasakAg(), dry_run=True, bugun=BUGUN, simdi=SIMDI, cikti=satirlar.append)
        self.assertEqual(hata, [])
        metin = "\n".join(map(str, satirlar))
        for dil in ("en", "es", "fr"):
            self.assertIn(f"instagram/{dil}: anahtar yok, atlandı", metin)
            self.assertIn(f"youtube/{dil}: anahtar yok, atlandı", metin)
            self.assertIn(f"IG_{dil.upper()}_TOKEN", metin, "eksik değişkenin yalnız adı yazılır")
        self.assertNotIn("instagram/tr: anahtar yok", metin)
        self.assertIn("oyun-yama-1", metin, "tr planlanmış görünür")
        self.assertIn('yerelleştirme gövdesi:', metin)
        self.assertIn('"localizations":', metin)
        self.assertIn('"defaultLanguage": "tr"', metin)
        self.assertNotIn("tok", metin.replace("TOKEN", ""), "değer yazılmaz")

    def test_anahtarsiz_goster_eski_onizlemeyi_korur(self):
        satirlar = []
        a = ayar(instagram=True)
        sy.calistir(a, [haber()], kayit_yolu=self.kayit, manifest_yolu=self.manifest, tum={}, ag=YasakAg(), dry_run=True,
                    bugun=BUGUN, simdi=SIMDI, cikti=satirlar.append, anahtarsiz_goster=True)
        self.assertFalse(any("anahtar yok" in str(x) for x in satirlar))
        self.assertTrue(any("oyun-yama-1" in str(x) for x in satirlar))

    def test_paylasilacak_diller_yalniz_anahtari_olan_acik_hesaplar(self):
        a = ayar(instagram=True)
        self.assertEqual(sy.paylasilacak_diller(a, SIRLAR), ["tr"])
        self.assertEqual(sy.paylasilacak_diller(a, dict(SIRLAR, IG_FR_USER_ID="1", IG_FR_TOKEN="t")), ["tr", "fr"])
        self.assertEqual(sy.paylasilacak_diller(a, {}), [])
        self.assertEqual(sy.paylasilacak_diller(ayar(), SIRLAR), [], "ayarda kapalıysa beklenmez")
        self.assertEqual(sy.paylasilacak_diller(a), list(sy.DILLER), "anahtar verilmezse yalnız ayara bakılır")


class DryRun(Temel):
    def test_dry_run_hic_ag_cagrisi_ve_yazma_yapmaz(self):
        self.manifest_yaz()
        a = ayar(x=True, instagram=True, instagram_reel=True, youtube=True)
        g, hata, _ = self.calistir(YasakAg(), a, dry=True, tum={})
        self.assertEqual((g, hata), (0, []))
        self.assertFalse(self.kayit.exists())
        self.assertEqual(json.loads(self.manifest.read_text(encoding="utf-8"))["videolar"]["oyun-yama-1"]["tr"].get("youtube"), None)

    def test_dry_run_eski_kaydi_dosyaya_gocurmez(self):
        eski = {"oyun-yama-1|tr|instagram": {"zaman": "2026-11-14T10:00:00+00:00"}}
        self.kayit.write_text(json.dumps(eski), encoding="utf-8")
        self.calistir(YasakAg(), ayar(instagram=True), dry=True)
        self.assertEqual(json.loads(self.kayit.read_text(encoding="utf-8")), eski)


class Metin(unittest.TestCase):
    def test_x_metni_sinirda(self):
        x = haber()
        x["diller"]["tr"]["baslik"] = "B" * 300
        for mod in ("gonderide", "profilde"):
            m = sy.x_metin("tr", x, "https://ctrl-agame.com/tr/a.html?utm_source=x", mod)
            n = len(m) - (len("https://ctrl-agame.com/tr/a.html?utm_source=x") - 23 if mod == "gonderide" else 0)
            self.assertLessEqual(n, 280)

    def test_sayfa_bekle_hazirsa_uyumaz(self):
        ag = SahteAg()
        self.assertEqual(sy.sayfa_bekle(ag, [haber()]), 0)

    def test_sayfa_bekle_her_paylasilacak_dilin_sayfasini_sorar(self):
        sorulan = []

        class Ag(SahteAg):
            def yayinda_mi(self, url):
                sorulan.append(url)
                return True

        self.assertEqual(sy.sayfa_bekle(Ag(), [haber()], diller=["tr", "en", "fr"]), 0)
        self.assertEqual(len(sorulan), 3)
        self.assertTrue(any("/en/game-news/" in u for u in sorulan))
        self.assertTrue(any("/fr/" in u for u in sorulan))
        self.assertFalse(any("/es/" in u for u in sorulan), "paylaşılmayacak dil beklenmez")

    def test_sayfa_bekle_bir_dil_gec_acilirsa_onu_bekler(self):
        sayac = {"en": 0}

        class Ag(SahteAg):
            def yayinda_mi(self, url):
                if "/en/" in url:
                    sayac["en"] += 1
                    return sayac["en"] >= 3
                return True

        self.assertEqual(sy.sayfa_bekle(Ag(), [haber()], deneme=5, aralik=0, diller=["tr", "en"]), 0)
        self.assertEqual(sayac["en"], 3)

    def test_sayfa_bekle_bos_dil_listesi_beklemez(self):
        ag = SahteAg()
        ag.yayinda = False
        self.assertEqual(sy.sayfa_bekle(ag, [haber()], diller=[]), 0)

    def test_sayfa_bekle_sure_dolunca_yine_de_devam_eder(self):
        ag = SahteAg()
        ag.yayinda = False
        self.assertEqual(sy.sayfa_bekle(ag, [haber()], deneme=3, aralik=0), 0)


class IgSunucuTests(unittest.TestCase):
    def test_anahtar_turune_gore_sunucu(self):
        self.assertEqual(sy.ig_sunucu("EAAYabc"), "graph.facebook.com")
        self.assertEqual(sy.ig_sunucu("IGAAabc"), "graph.instagram.com")


class SessizSaat(Temel):
    """video_sessiz_saat_utc: bu aralıkta Reels/Shorts gitmez, görsel gider, niyet kaydı yazılmaz."""

    def ayari(self, sessiz=None):
        a = ayar(instagram=True, instagram_reel=True, youtube=True)
        a["calisma_basina_en_fazla"] = 1
        if sessiz is not None:
            a["video_sessiz_saat_utc"] = sessiz
        return a

    def saat(self, h):
        return datetime(2026, 11, 15, h, 17, tzinfo=timezone.utc)

    def test_sessiz_saatte_video_gitmez_kayit_yazilmaz_gorsel_gider(self):
        for h in (23, 21, 0, 3):
            self.tearDown()
            self.setUp()
            self.manifest_yaz()
            ag = SahteAg()
            g, hata, _ = self.calistir(ag, self.ayari({"bas": 21, "son": 4}), simdi=self.saat(h))
            self.assertEqual((g, hata), (1, []), h)
            self.assertEqual(set(self.kayitlar()), {"oyun-yama-1|tr|instagram|gorsel"}, h)
            self.assertTrue(all(r["durum"] == "tamam" for r in self.kayitlar().values()))
            self.assertFalse(any("googleapis" in u for _, u in ag.cagrilar), "Shorts yüklenmez")

    def test_sessiz_saat_cikti_nedeni_yazar(self):
        self.manifest_yaz()
        satirlar = []
        sy.calistir(self.ayari({"bas": 21, "son": 4}), [haber()], kayit_yolu=self.kayit, manifest_yolu=self.manifest,
                    tum=SIRLAR, ag=SahteAg(), dry_run=False, bugun=BUGUN, simdi=self.saat(23), cikti=satirlar.append)
        self.assertTrue(any("sessiz saat" in s and "instagram_reel" in s for s in satirlar))
        self.assertTrue(any("sessiz saat" in s and "youtube" in s for s in satirlar))

    def test_saat_disinda_ve_sonraki_calismada_video_gider(self):
        for h in (4, 12, 20):
            self.tearDown()
            self.setUp()
            self.manifest_yaz()
            g, hata, _ = self.calistir(SahteAg(), self.ayari({"bas": 21, "son": 4}), simdi=self.saat(h))
            self.assertEqual(hata, [], h)
            self.assertIn("oyun-yama-1|tr|instagram|reel", self.kayitlar(), h)
            self.assertIn("oyun-yama-1|tr|youtube|short", self.kayitlar(), h)
        # sessiz saatte atlanan video, sıradaki çalışmada normal yayınlanır
        self.tearDown()
        self.setUp()
        self.manifest_yaz()
        a = self.ayari({"bas": 21, "son": 4})
        self.calistir(SahteAg(), a, simdi=self.saat(23))
        self.calistir(SahteAg(), a, simdi=self.saat(5))
        self.assertIn("oyun-yama-1|tr|instagram|reel", self.kayitlar())
        self.assertIn("oyun-yama-1|tr|youtube|short", self.kayitlar())

    def test_ayar_yoksa_ya_da_gecersizse_kisit_yok(self):
        for sessiz in (None, {}, "gece", {"bas": 21}, {"bas": 5, "son": 5}, {"bas": "21", "son": 4},
                       {"bas": 25, "son": 4}, {"bas": True, "son": 4}, [21, 4]):
            self.tearDown()
            self.setUp()
            self.manifest_yaz()
            g, hata, _ = self.calistir(SahteAg(), self.ayari(sessiz), simdi=self.saat(23))
            self.assertEqual(hata, [], sessiz)
            self.assertIn("oyun-yama-1|tr|instagram|reel", self.kayitlar(), sessiz)
            self.assertIn("oyun-yama-1|tr|youtube|short", self.kayitlar(), sessiz)

    def test_gece_yarisini_asmayan_aralik(self):
        self.assertTrue(sy.sessiz_saat_mi({"video_sessiz_saat_utc": {"bas": 1, "son": 5}}, 1))
        self.assertTrue(sy.sessiz_saat_mi({"video_sessiz_saat_utc": {"bas": 1, "son": 5}}, 4))
        self.assertFalse(sy.sessiz_saat_mi({"video_sessiz_saat_utc": {"bas": 1, "son": 5}}, 5))
        self.assertFalse(sy.sessiz_saat_mi({"video_sessiz_saat_utc": {"bas": 1, "son": 5}}, 0))
        self.assertFalse(sy.sessiz_saat_mi({"video_sessiz_saat_utc": {"bas": 1, "son": 5}}, 23))

    def test_gece_yarisini_asan_aralik_sinirlari(self):
        a = {"video_sessiz_saat_utc": {"bas": 21, "son": 4}}
        icinde = [h for h in range(24) if sy.sessiz_saat_mi(a, h)]
        self.assertEqual(icinde, [0, 1, 2, 3, 21, 22, 23])
        self.assertFalse(sy.sessiz_saat_mi({}, 23))

    def test_dry_run_ve_benzet_ayni_kurali_gorur(self):
        self.manifest_yaz()
        secilen = []
        sy.calistir(self.ayari({"bas": 21, "son": 4}), [haber()], kayit_yolu=self.kayit, manifest_yolu=self.manifest,
                    tum=SIRLAR, ag=YasakAg(), dry_run=True, bugun=BUGUN, simdi=self.saat(23),
                    cikti=lambda *_: None, secildi=lambda k, r: secilen.append(r))
        self.assertEqual({r["bicim"] for r in secilen}, {"gorsel"})
        r = sy.benzet(self.ayari({"bas": 21, "son": 4}), [haber()], {}, self.manifest, self.saat(22), 8,
                      kok=self.kok, cikti=lambda *_: None)
        for x in r:
            if x["bicim"] in ("reel", "short"):
                self.assertNotIn((x["saat"] + 22) % 24, (21, 22, 23, 0, 1, 2, 3), x)

    def test_klip_sessiz_saat_ayari_ve_geri_dususu(self):
        # klip.sessiz_saat_utc tanımlıysa onu kullanır; null/boşsa kapatır; yoksa video_sessiz_saat_utc'ye düşer
        a = {"video_sessiz_saat_utc": {"bas": 21, "son": 4}, "klip": {"sessiz_saat_utc": {"bas": 19, "son": 10}}}
        acik = [h for h in range(24) if not sy.klip_sessiz_saat_mi(a, h)]
        self.assertEqual(acik, [10, 11, 12, 13, 14, 15, 16, 17, 18])  # TR 13:00-21:59
        self.assertFalse(sy.klip_sessiz_saat_mi({**a, "klip": {"sessiz_saat_utc": None}}, 23))
        self.assertTrue(sy.klip_sessiz_saat_mi({"video_sessiz_saat_utc": {"bas": 21, "son": 4}, "klip": {}}, 23))
        self.assertFalse(sy.klip_sessiz_saat_mi({"video_sessiz_saat_utc": {"bas": 21, "son": 4}, "klip": {}}, 12))

    def test_video_en_az_ara_saat_haber_serisini_frenler_gorseli_etkilemez(self):
        a = self.ayari()
        a["video_en_az_ara_saat"] = 1.5
        a["gunluk_en_fazla"] = {"x": 2, "reddit": 2, "instagram": 4, "instagram_reel": 6, "youtube": 8}
        h1, h2 = haber("h1"), haber("h2")
        self.manifest.write_text(json.dumps({
            "surum": 1, "taban": "https://medya.test/v/",
            "videolar": {hid: {"tr": {"anahtar": hid, "mp4_1080": f"{hid}.mp4", "mp4_720": f"{hid}.mp4",
                                      "mp4_540": f"{hid}.mp4", "kapak": f"{hid}.jpg", "vtt": f"{hid}.vtt",
                                      "sure": 30.0, "onay": True}} for hid in ("h1", "h2")},
        }), encoding="utf-8")
        # 10:17 UTC: ilk Short + Reel gider (Instagram çalışma başına tek gönderi: görsel bu turda gitmez)
        g1, hata1, _ = self.calistir(SahteAg(), a, veri=[h1, h2], simdi=self.saat(10))
        self.assertEqual((g1, hata1), (2, []))
        self.assertEqual(len([k for k in self.kayitlar() if k.endswith("|short")]), 1)
        self.assertEqual(len([k for k in self.kayitlar() if k.endswith("|reel")]), 1)
        # 11:17 UTC (1 saat sonra < 1.5 sa): ikinci Short/Reel gitmez, yalnız görsel gider
        g2, hata2, _ = self.calistir(SahteAg(), a, veri=[h1, h2], simdi=self.saat(11))
        self.assertEqual((g2, hata2), (1, []))
        self.assertEqual(len([k for k in self.kayitlar() if k.endswith("|short")]), 1)
        self.assertEqual(len([k for k in self.kayitlar() if k.endswith("|reel")]), 1)
        self.assertEqual(len([k for k in self.kayitlar() if k.endswith("|gorsel")]), 1)
        # 12:17 UTC (2 saat sonra >= 1.5 sa): ikinci Short + Reel gider
        g3, hata3, _ = self.calistir(SahteAg(), a, veri=[h1, h2], simdi=self.saat(12))
        self.assertEqual((g3, hata3), (2, []))
        self.assertEqual(len([k for k in self.kayitlar() if k.endswith("|short")]), 2)
        self.assertEqual(len([k for k in self.kayitlar() if k.endswith("|reel")]), 2)

    def test_ayarlar_json_klip_ve_video_zamanlama_kurallari(self):
        gercek = json.loads((pathlib.Path(__file__).resolve().parents[1] / "sosyal" / "ayarlar.json").read_text(encoding="utf-8"))
        self.assertEqual(gercek["klip"]["sessiz_saat_utc"], {"bas": 19, "son": 10})
        self.assertGreaterEqual(gercek["klip"]["en_az_ara_saat"], 5)
        self.assertGreaterEqual(gercek["video_en_az_ara_saat"], 1.5)


class YtKapakGuncelle(Temel):
    def _hazirla(self):
        self.manifest.write_text(json.dumps({
            "surum": 1,
            "taban": "https://medya.test/v/",
            "videolar": {
                "oyun-a": {"tr": {"kapak": "oyun-a-tr-kapak.jpg", "mp4_540": "a540.mp4", "mp4_720": "a720.mp4", "sure": 30.0}},
                "oyun-beklet": {"tr": {"kapak": "oyun-beklet-tr-kapak.jpg", "mp4_540": "b540.mp4", "mp4_720": "b720.mp4", "sure": 30.0, "beklet": True}},
            },
        }), encoding="utf-8")
        self.kayit.write_text(json.dumps({
            "konu-a|tr|youtube|short": {"id": "oyun-a", "dil": "tr", "platform": "youtube", "bicim": "short", "durum": "tamam", "kimlik": "VID_A"},
            "konu-b|tr|youtube|short": {"id": "oyun-beklet", "dil": "tr", "platform": "youtube", "bicim": "short", "durum": "tamam", "kimlik": "VID_B"},
            "klip-1|klip|youtube|short": {"id": "klip-1", "dil": "klip", "hesap": "klip", "platform": "youtube", "bicim": "short", "sosyal_tur": "klip", "durum": "tamam", "kimlik": "VID_K"},
            "konu-a|tr|instagram|reel": {"id": "oyun-a", "dil": "tr", "platform": "instagram", "bicim": "reel", "durum": "tamam", "kimlik": "IG_A"},
            "konu-c|tr|youtube|short": {"id": "oyun-yok", "dil": "tr", "platform": "youtube", "bicim": "short", "durum": "tamam", "kimlik": "VID_C"},
        }), encoding="utf-8")

    def test_yayinlanmis_haber_shortlari_guncellenir_beklet_dahil_klip_atlanir(self):
        self._hazirla()
        ag = SahteAg()
        ozet = sy.yt_kapaklari_guncelle(kayit_yolu=self.kayit, manifest_yolu=self.manifest, tum=SIRLAR, ag=ag, cikti=lambda *_: None)
        self.assertEqual((ozet["guncellenen"], ozet["hatali"], ozet["atlanan"]), (2, 0, 1))
        thumb_cagrilar = [u for _, u in ag.cagrilar if "thumbnails/set" in u]
        self.assertEqual(len(thumb_cagrilar), 2)
        self.assertEqual(sum("oauth2.googleapis.com" in u for _, u in ag.cagrilar), 1)
        self.assertFalse(any("uploadType=resumable" in u for _, u in ag.cagrilar))

    def test_dry_run_ag_cagrisi_yapmaz(self):
        self._hazirla()
        ozet = sy.yt_kapaklari_guncelle(kayit_yolu=self.kayit, manifest_yolu=self.manifest, tum={}, ag=YasakAg(), dry_run=True, cikti=lambda *_: None)
        self.assertEqual((ozet["guncellenen"], ozet["hatali"], ozet["atlanan"]), (2, 0, 1))

    def test_yalniz_id_suzgeci(self):
        self._hazirla()
        ag = SahteAg()
        ozet = sy.yt_kapaklari_guncelle(kayit_yolu=self.kayit, manifest_yolu=self.manifest, tum=SIRLAR, ag=ag, yalniz_id={"VID_A"}, cikti=lambda *_: None)
        self.assertEqual((ozet["guncellenen"], ozet["hatali"], ozet["atlanan"]), (1, 0, 0))

    def test_yalniz_eksik_dikey_kapagi_olan_videoyu_gecer(self):
        self._hazirla()

        class Ag(SahteAg):
            def yayinda_mi(self, url):
                # VID_A'nın dikey kapağı YouTube'da var; VID_B'ninki yok. Kapak dosyaları yayında.
                return "sardefault" not in url or "/VID_A/" in url

        ag = Ag()
        ozet = sy.yt_kapaklari_guncelle(kayit_yolu=self.kayit, manifest_yolu=self.manifest, tum=SIRLAR, ag=ag,
                                        yalniz_eksik=True, cikti=lambda *_: None)
        self.assertEqual((ozet["guncellenen"], ozet["hatali"], ozet["atlanan"]), (1, 0, 0))
        thumb = [u for _, u in ag.cagrilar if "thumbnails/set" in u]
        self.assertEqual(len(thumb), 1)

    def test_yalniz_eksik_azami_sinirina_uyar(self):
        self._hazirla()

        class Ag(SahteAg):
            def yayinda_mi(self, url):
                return "sardefault" not in url

        ag = Ag()
        ozet = sy.yt_kapaklari_guncelle(kayit_yolu=self.kayit, manifest_yolu=self.manifest, tum=SIRLAR, ag=ag,
                                        yalniz_eksik=True, azami=1, cikti=lambda *_: None)
        self.assertEqual(ozet["guncellenen"], 1)
        self.assertEqual(len([u for _, u in ag.cagrilar if "thumbnails/set" in u]), 1)


class GunlukHak(Temel):
    """2026-12-05 (Cio): günde 3 Reels / 4 Shorts, Instagram statik görsel kapalı (ölçü: 71 görselde medyan 5 izlenme)."""

    SINIRLAR = {"x": 2, "reddit": 2, "instagram": 0, "instagram_reel": 3, "youtube": 4}

    def haberler(self, adet):
        x = [haber(f"h{i}") for i in range(adet)]
        for h in x:
            h["otomasyon"]["hype"] = 8
        return x

    def manifest_tumu(self, haberler):
        tum = {"surum": 1, "taban": "https://medya.test/v/", "videolar": {}}
        for h in haberler:
            self.manifest_yaz(h["id"])
            video = json.loads(self.manifest.read_text(encoding="utf-8"))["videolar"][h["id"]]["tr"]
            tum["videolar"][h["id"]] = dict.fromkeys(h["diller"], video)
        self.manifest.write_text(json.dumps(tum), encoding="utf-8")

    def test_gunluk_reel_siniri_uc(self):
        haberler = self.haberler(4)
        self.manifest_tumu(haberler)
        a = ayar(instagram_reel=True)
        a["gunluk_en_fazla"] = dict(self.SINIRLAR)
        ag = SahteAg()
        for _ in haberler:  # tur başına en çok 1 Reels: dört turda sınırı doldur
            g, hata, _ = self.calistir(ag, a, veri=haberler)
            self.assertEqual(hata, [])
            self.assertLessEqual(g, 1)
        self.assertEqual(len([k for k in self.kayitlar() if k.endswith("|tr|instagram|reel")]), 3)

    def test_gunluk_short_siniri_dort(self):
        haberler = self.haberler(5)
        self.manifest_tumu(haberler)
        a = ayar(youtube=True)
        a["gunluk_en_fazla"] = dict(self.SINIRLAR)
        ag = SahteAg()
        for _ in haberler:
            g, hata, _ = self.calistir(ag, a, veri=haberler)
            self.assertEqual(hata, [])
            self.assertLessEqual(g, 1)
        self.assertEqual(len([k for k in self.kayitlar() if k.endswith("|tr|youtube|short")]), 4)

    def test_instagram_gorsel_kapali_reel_etkilenmez(self):
        # gunluk_en_fazla.instagram = 0: statik görsel hiç çıkmaz, aynı haber Reels olarak çıkar.
        self.manifest_yaz()
        a = ayar(instagram=True, instagram_reel=True)
        a["gunluk_en_fazla"] = dict(self.SINIRLAR)
        x = haber()
        x["otomasyon"]["hype"] = 8
        g, hata, _ = self.calistir(SahteAg(), a, veri=[x])
        self.assertEqual((g, hata), (1, []))
        self.assertEqual(set(self.kayitlar()), {"oyun-yama-1|tr|instagram|reel"})


class TercihSaat(Temel):
    """2026-12-05 (Cio): tercih_saat (Türkiye saati) dışında aday bekler; GTA VI ve hype >= 9 çıkar."""

    PENCERE = {"tercih_saat": {"instagram_reel": [19, 23], "youtube": [13, 16]}}

    def pencere_ayar(self, **hesap):
        a = ayar(**hesap)
        a["video"] = {"hype_esigi": 6, "hype_esigi_reel": 4, "hype_esigi_short": 6}
        a["tercih_saat"] = {"instagram_reel": [19, 23], "youtube": [13, 16]}
        return a

    def hypeli(self, puan, oid="oyun-yama-1", oyun="Oyun"):
        x = haber(oid)
        x["oyun"] = oyun
        x["otomasyon"]["hype"] = puan
        return x

    def test_pencere_saati_dahil_kenar_dahil_gece_asar(self):
        p = self.PENCERE
        for ad, saat, beklenen in (("instagram_reel", 19, True), ("instagram_reel", 23, True), ("instagram_reel", 18, False),
                                   ("instagram_reel", 0, False), ("youtube", 13, True), ("youtube", 16, True),
                                   ("youtube", 12, False), ("youtube", 17, False)):
            self.assertEqual(sy.tercih_saat_icinde_mi(p, ad, saat), beklenen, (ad, saat))
        for saat, beklenen in ((22, True), (23, True), (0, True), (1, True), (2, True), (3, False), (12, False)):
            self.assertEqual(sy.tercih_saat_icinde_mi({"tercih_saat": {"youtube": [22, 2]}}, "youtube", saat), beklenen, saat)

    def test_pencere_ayari_yok_veya_bozuksa_kapali(self):
        for p in ({}, {"tercih_saat": None}, {"tercih_saat": {"youtube": [13]}}, {"tercih_saat": {"youtube": ["13", 16]}},
                  {"tercih_saat": {"youtube": [13, 24]}}, {"tercih_saat": {"youtube": [13, 13]}}):
            self.assertTrue(sy.tercih_saat_icinde_mi(p, "youtube", 3), p)
        self.assertFalse(sy.tercih_saat_icinde_mi(self.PENCERE, "instagram_reel", 15), "başka biçimin penceresi bakılmaz")

    def test_istanbul_saati_utc_arti_uc(self):
        self.assertEqual(sy.istanbul_saati(datetime(2026, 12, 5, 12, 0, tzinfo=timezone.utc)), 15)
        self.assertEqual(sy.istanbul_saati(datetime(2026, 12, 5, 21, 30, tzinfo=timezone.utc)), 0)
        self.assertEqual(sy.istanbul_saati(datetime(2026, 12, 5, 12, 0)), 15, "saat dilimi yoksa UTC sayılır")
        self.assertEqual(sy.istanbul_saati("2026-12-05T19:00:00+00:00"), 22)

    def test_reel_pencere_disinda_bekler_icinde_cikar(self):
        self.manifest_yaz()
        a = self.pencere_ayar(instagram_reel=True)
        g, hata, _ = self.calistir(SahteAg(), a, veri=[self.hypeli(8)], simdi=SIMDI)  # 15:00 TR: dışarıda
        self.assertEqual((g, hata, self.kayitlar()), (0, [], {}))
        g2, hata2, _ = self.calistir(SahteAg(), a, veri=[self.hypeli(8)], simdi=SIMDI + sy.timedelta(hours=5))  # 20:00 TR
        self.assertEqual((g2, hata2), (1, []))
        self.assertIn("oyun-yama-1|tr|instagram|reel", self.kayitlar())

    def test_short_pencere_disinda_bekler_icinde_cikar(self):
        self.manifest_yaz()
        a = self.pencere_ayar(youtube=True)
        g, hata, _ = self.calistir(SahteAg(), a, veri=[self.hypeli(8)], simdi=SIMDI + sy.timedelta(hours=2))  # 17:00 TR
        self.assertEqual((g, hata, self.kayitlar()), (0, [], {}))
        g2, hata2, _ = self.calistir(SahteAg(), a, veri=[self.hypeli(8)], simdi=SIMDI)  # 15:00 TR
        self.assertEqual((g2, hata2), (1, []))
        self.assertIn("oyun-yama-1|tr|youtube|short", self.kayitlar())

    def test_son_dakika_hype_9_pencere_disinda_da_cikar(self):
        self.manifest_yaz()
        a = self.pencere_ayar(instagram_reel=True, youtube=True)
        g, hata, _ = self.calistir(SahteAg(), a, veri=[self.hypeli(9)], simdi=SIMDI)
        self.assertEqual((g, hata), (2, []))
        self.assertEqual(set(self.kayitlar()), {"oyun-yama-1|tr|instagram|reel", "oyun-yama-1|tr|youtube|short"})

    def test_gta_haberi_pencere_disinda_da_cikar(self):
        self.manifest_yaz("gta-vi-yama")
        a = self.pencere_ayar(instagram_reel=True)
        g, hata, _ = self.calistir(SahteAg(), a, veri=[self.hypeli(5, "gta-vi-yama", "GTA VI")], simdi=SIMDI)
        self.assertEqual((g, hata), (1, []))
        self.assertIn("gta-vi-yama|tr|instagram|reel", self.kayitlar())

    def test_pencere_ayari_yoksa_saat_kurali_calismaz(self):
        self.manifest_yaz()
        g, hata, _ = self.calistir(SahteAg(), ayar(instagram_reel=True), veri=[self.hypeli(8)], simdi=SIMDI)
        self.assertEqual((g, hata), (1, []))

    def test_gorsel_gonderi_pencereye_tabi_degil(self):
        # Pencere yalnız video biçimlerinde uygulanır (sessiz saat kapısı gibi); görsel gönderi beklenmez.
        a = ayar(instagram=True)
        a["tercih_saat"] = {"instagram": [19, 23]}
        g, hata, _ = self.calistir(SahteAg(), a, veri=[haber()], simdi=SIMDI)
        self.assertEqual((g, hata), (1, []))
        self.assertIn("oyun-yama-1|tr|instagram|gorsel", self.kayitlar())


class AyarlarKilidi(unittest.TestCase):
    """Gerçek sosyal/ayarlar.json: 2026-12-05 (Cio) kararları (ölçüme dayalı hacim, eşik, saat penceresi)."""

    def ayar(self):
        yol = pathlib.Path(__file__).resolve().parents[1] / "sosyal" / "ayarlar.json"
        return json.loads(yol.read_text(encoding="utf-8"))

    def test_instagram_gorsel_gunde_dort_reel_ve_short_kucuk(self):
        g = self.ayar()["gunluk_en_fazla"]
        self.assertEqual(g["instagram"], 4, "Instagram görsel gönderisi günde 4 (Cio, 2026-12-06)")
        self.assertEqual((g["instagram_reel"], g["youtube"]), (3, 4), "günde 3 Reels / 4 Shorts")

    def test_video_esikleri_bicime_gore(self):
        v = self.ayar()["video"]
        self.assertEqual((v["hype_esigi"], v["hype_esigi_reel"], v["hype_esigi_short"]), (6, 4, 6))

    def test_tercih_saat_pencereleri(self):
        self.assertEqual(self.ayar()["tercih_saat"], {"instagram_reel": [19, 23], "youtube": [13, 16]})

    def test_gta_oyun_araligi_sekiz_saat(self):
        a = self.ayar()
        self.assertEqual(a["ayni_oyun_ara_saat_ana_konu"], 8)
        self.assertEqual(a["ayni_oyun_ara_saat"], 72)


if __name__ == "__main__":
    unittest.main()
