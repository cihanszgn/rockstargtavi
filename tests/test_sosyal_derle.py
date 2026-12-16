import copy
import io
import json
import pathlib
import re
import sys
import tempfile
import unittest
from datetime import date
from unittest.mock import patch

KOK = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(KOK / "tools"))
import sosyal_derle as sd  # noqa: E402

try:
    import PIL  # noqa: F401
    PIL_VAR = True
except ImportError:
    PIL_VAR = False


@unittest.skipUnless(PIL_VAR, "Pillow yok")
class KartTests(unittest.TestCase):
    def test_yeni_turler_ve_indirilemeyen_gorsel_derlemeyi_dusurmez(self):
        import sosyal_kuyruk as sk
        from PIL import Image
        haber = copy.deepcopy(json.loads((KOK / "data/icerik.json").read_text(encoding="utf-8"))[0])
        veri = []
        for tur in sk.TURLER[1:]:
            x = copy.deepcopy(haber)
            x.update(id=tur, sosyal_tur=tur, oyun="ÇokUzunBirOyunAdı" * 15,
                     gorsel={"url": "https://example.com/resim.jpg", "kaynak": "Studio"})
            for t in x['diller'].values():
                t['baslik'] = "UzunOyunAdı" * 70
                t['ozet'] = "Uzun özet cümlesi. " * 50
            veri.append(x)
        with tempfile.TemporaryDirectory() as t, patch.object(sd.urllib.request, "urlopen", side_effect=OSError("çevrimdışı")) as ag:
            sd.kartlar([], veri, cikti=pathlib.Path(t))
            self.assertEqual(ag.call_count, 1, "Aynı başarısız görsel dört dil ve tür için tekrar indirilmez")
            for x in veri:
                for d in sd.DILLER:
                    p = pathlib.Path(t) / pathlib.Path(sd.kart_ad(x['id'], d, 'ig')).name
                    with Image.open(p) as img:
                        self.assertEqual(img.size, (1080, 1350))

    def test_resmi_gorsel_onbellek_ve_bozuk_yanit(self):
        from PIL import Image
        ham = io.BytesIO()
        Image.new('RGB', (30, 20), 'red').save(ham, 'PNG')
        class Yanit(io.BytesIO):
            pass
        with patch.object(sd.urllib.request, 'urlopen', return_value=Yanit(ham.getvalue())) as ag:
            cache = {}
            g = {'url': 'https://example.com/test.png', 'kaynak': 'Studio'}
            self.assertEqual(sd.resmi_gorsel(g, cache).size, (30, 20))
            self.assertEqual(sd.resmi_gorsel(g, cache).getpixel((1, 1)), (255, 0, 0))
            self.assertEqual(ag.call_count, 1)
        with patch.object(sd.urllib.request, 'urlopen', return_value=Yanit(b'bozuk')):
            self.assertIsNone(sd.resmi_gorsel(g, {}))

    def test_ig_karti_dort_dil_icin_hesap_ayarindan_bagimsiz_uretilir(self):
        haber = copy.deepcopy(json.loads((KOK / "data" / "icerik.json").read_text(encoding="utf-8"))[0])
        haber["tarih"] = date.today().isoformat()
        with tempfile.TemporaryDirectory() as t:
            kok = pathlib.Path(t)
            with patch.object(sd, "KOK", kok), \
                    patch.object(sd, "ayarlar", side_effect=AssertionError("kart üretimi hesap ayarına bakmamalı")):
                sd.kartlar([haber])
            for dil in sd.DILLER:
                self.assertTrue((kok / sd.kart_ad(haber["id"], dil, "ig")).exists(), f"{dil} IG kartı yok")
                self.assertTrue((kok / sd.kart_ad(haber["id"], dil, "og")).exists(), f"{dil} OG kartı yok")

    # ---- değişmeyen kart yeniden çizilmez (2026-12-16: tam derleme ~214 sn CPU, 240 sn sınırında zaman aşımı)
    def _haber(self):
        haber = copy.deepcopy(json.loads((KOK / "data" / "icerik.json").read_text(encoding="utf-8"))[0])
        haber["tarih"] = date.today().isoformat()
        haber["gorsel"] = {"url": "https://example.com/kapak.png", "kaynak": "Studio"}
        return haber

    def _derle(self, veri, hedef, foto=True, sosyal=None):
        """kartlar() çalıştırır; çizilen tuval sayısını (ImageDraw.Draw çağrısı) döndürür."""
        from PIL import Image, ImageDraw
        gercek = ImageDraw.Draw
        sayac = []

        def say(*a, **k):
            sayac.append(1)
            return gercek(*a, **k)
        resim = Image.new("RGB", (640, 360), (200, 40, 40)) if foto else None
        with patch.object(sd, "DILLER", ["tr", "en"]), patch.object(sd, "resmi_gorsel", lambda *a: resim), \
                patch.object(ImageDraw, "Draw", say):
            sd.kartlar(veri, sosyal, cikti=hedef)
        return len(sayac)

    def test_degismeyen_kart_ikinci_derlemede_yeniden_cizilmez(self):
        haber = self._haber()
        with tempfile.TemporaryDirectory() as t:
            hedef = pathlib.Path(t)
            self.assertGreater(self._derle([haber], hedef), 0)
            once = {p.name: p.read_bytes() for p in hedef.iterdir()}
            self.assertEqual(len(once), 4, "tr/en için og + ig kartı")
            self.assertEqual(self._derle([haber], hedef), 0, "girdisi aynı kart yeniden çizilmemeli")
            self.assertEqual(once, {p.name: p.read_bytes() for p in hedef.iterdir()})

    def test_girdisi_degisen_haberin_kartlari_yeniden_cizilir(self):
        haber, diger = self._haber(), self._haber()
        diger["id"] = haber["id"] + "-iki"
        with tempfile.TemporaryDirectory() as t:
            hedef = pathlib.Path(t)
            self._derle([haber, diger], hedef)
            once = {p.name: p.read_bytes() for p in hedef.iterdir()}
            haber["diller"]["tr"]["baslik"] = "Tamamen yeni bir başlık 2026"
            self.assertGreater(self._derle([haber, diger], hedef), 0)
            sonra = {p.name: p.read_bytes() for p in hedef.iterdir()}
            tr_og = pathlib.Path(sd.kart_ad(haber["id"], "tr", "og")).name
            self.assertNotEqual(once[tr_og], sonra[tr_og], "başlığı değişen kart güncellenmeli")
            for ad in once:
                if ad.startswith(diger["id"]):
                    self.assertEqual(once[ad], sonra[ad], f"değişmeyen haberin kartı ({ad}) yeniden yazılmamalı")

    def test_gorseli_inmeyen_kart_sonraki_derlemede_yeniden_denenir(self):
        haber = self._haber()
        with tempfile.TemporaryDirectory() as t:
            hedef = pathlib.Path(t)
            self._derle([haber], hedef, foto=False)
            ig = hedef / pathlib.Path(sd.kart_ad(haber["id"], "tr", "ig")).name
            fotosuz = ig.read_bytes()
            self.assertGreater(self._derle([haber], hedef, foto=True), 0, "görselsiz kalan kart yeniden denenmeli")
            self.assertNotEqual(fotosuz, ig.read_bytes())
            self.assertEqual(self._derle([haber], hedef, foto=True), 0)

    def test_arsiv_adayi_ile_ayni_ig_karti_her_derlemede_iki_kez_cizilmez(self):
        from datetime import timedelta
        haber = self._haber()
        haber["tarih"] = (date.today() - timedelta(days=6)).isoformat()   # IG_GUN < yaş <= IG_SAKLA
        arsiv = copy.deepcopy(haber)
        arsiv["sosyal_tur"] = "arsiv"
        with tempfile.TemporaryDirectory() as t:
            hedef = pathlib.Path(t)
            self._derle([haber], hedef, sosyal=[arsiv])
            ig = hedef / pathlib.Path(sd.kart_ad(haber["id"], "tr", "ig")).name
            ilk = ig.read_bytes()
            self.assertEqual(self._derle([haber], hedef, sosyal=[arsiv]), 0, "aynı dosyayı iki döngü sırayla ezmemeli")
            self.assertEqual(ilk, ig.read_bytes(), "son sözü yine sosyal (arşiv) kartı söyler")

    def test_stil_degisince_kartlar_yeniden_cizilir(self):
        import klip_stil
        haber = self._haber()
        belge = klip_stil.yukle(yol=klip_stil.STILLER)
        with tempfile.TemporaryDirectory() as t:
            hedef = pathlib.Path(t)
            self._derle([haber], hedef)
            degisik = copy.deepcopy(belge)
            degisik["instagram"] = {"genis": "anton"}
            with patch.object(klip_stil, "yukle", lambda **kw: degisik):
                self.assertGreater(self._derle([haber], hedef), 0, "stil değişince kartlar yeniden çizilmeli")

    def _indir(self, hedef, haber, yanit):
        """Gerçek resmi_gorsel ile derler; urlopen bayt (ya da hata) döndürür. Çizilen tuval sayısını verir."""
        from PIL import ImageDraw
        gercek, sayac = ImageDraw.Draw, []

        class Yanit(io.BytesIO):
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        def ac(*a, **k):
            if isinstance(yanit, Exception):
                raise yanit
            return Yanit(yanit)

        def say(*a, **k):
            sayac.append(1)
            return gercek(*a, **k)
        with patch.object(sd, "DILLER", ["tr", "en"]), patch.object(sd.urllib.request, "urlopen", ac), \
                patch.object(ImageDraw, "Draw", say):
            sd.kartlar([haber], None, cikti=hedef)
        return len(sayac)

    @staticmethod
    def _png(renk):
        from PIL import Image
        b = io.BytesIO()
        Image.new("RGB", (640, 360), renk).save(b, "PNG")
        return b.getvalue()

    def test_ayni_adreste_gorsel_baytlari_degisince_ig_karti_yeniden_cizilir(self):
        haber = self._haber()
        with tempfile.TemporaryDirectory() as t:
            hedef = pathlib.Path(t)
            self._indir(hedef, haber, self._png((200, 40, 40)))
            once = {p.name: p.read_bytes() for p in hedef.iterdir()}
            self.assertEqual(self._indir(hedef, haber, self._png((200, 40, 40))), 0, "aynı görsel: çizim yok")
            self.assertGreater(self._indir(hedef, haber, self._png((40, 40, 200))), 0, "aynı adreste yeni görsel")
            sonra = {p.name: p.read_bytes() for p in hedef.iterdir()}
            ig = pathlib.Path(sd.kart_ad(haber["id"], "tr", "ig")).name
            og = pathlib.Path(sd.kart_ad(haber["id"], "tr", "og")).name
            self.assertNotEqual(once[ig], sonra[ig], "IG kartı yeni görseli taşımalı")
            self.assertEqual(once[og], sonra[og], "görsel kullanmayan og kartı yeniden yazılmamalı")

    def test_gecici_indirme_hatasi_gorselli_karti_bozmaz(self):
        haber = self._haber()
        with tempfile.TemporaryDirectory() as t:
            hedef = pathlib.Path(t)
            self._indir(hedef, haber, self._png((200, 40, 40)))
            once = {p.name: p.read_bytes() for p in hedef.iterdir()}
            self.assertEqual(self._indir(hedef, haber, OSError("ağ yok")), 0, "inmeyen görsel eski kartı ezmemeli")
            self.assertEqual(once, {p.name: p.read_bytes() for p in hedef.iterdir()})

    def test_secilen_dis_yazi_tipinin_icerigi_degisince_kartlar_yeniden_cizilir(self):
        import klip_stil
        haber = self._haber()
        belge = copy.deepcopy(klip_stil.yukle(yol=klip_stil.STILLER))
        belge["instagram"] = {"genis": "dis"}
        yazi = KOK / "tools" / "yazi"
        with tempfile.TemporaryDirectory() as t, tempfile.TemporaryDirectory() as d:
            hedef, dis = pathlib.Path(t), pathlib.Path(d) / "panel-yazi.ttf"
            dis.write_bytes((yazi / sd.YAZI_DOSYA["genis"]).read_bytes())
            with patch.object(klip_stil, "yukle", lambda **kw: belge), \
                    patch.object(klip_stil, "yazi_tipi_yolu", lambda *a, **k: str(dis)):
                self._derle([haber], hedef)
                self.assertEqual(self._derle([haber], hedef), 0)
                dis.write_bytes((yazi / sd.YAZI_DOSYA["duz"]).read_bytes())   # aynı adda başka yazı tipi
                self.assertGreater(self._derle([haber], hedef), 0, "değişen dış yazı tipi kartları geçersiz kılmalı")

    def test_kod_izi_yalniz_kart_ciziminin_kullandigi_kodu_kapsar(self):
        kaynak = (KOK / "tools" / "sosyal_derle.py").read_text(encoding="utf-8")
        iz = sd.kod_izi(kaynak)
        self.assertEqual(iz, sd.kod_izi(kaynak.replace("\n", "\r\n")), "satır sonu farkı izi değiştirmemeli")
        self.assertEqual(iz, sd.kod_izi(kaynak + "\n\ndef baska_is():\n    return 1\n"), "kartlara değmeyen kod")
        ana = kaynak.replace("def main(argv=None) -> None:\n", "def main(argv=None) -> None:\n    pass\n", 1)
        self.assertNotEqual(ana, kaynak)
        self.assertEqual(iz, sd.kod_izi(ana), "site/ana akış değişikliği kartları yeniden çizdirmemeli")
        sar = kaynak.replace("def metni_sar(", "def metni_sar(*_, **__):\n    pass\n\n\ndef _eski_metni_sar(", 1)
        self.assertNotEqual(sar, kaynak)
        self.assertNotEqual(iz, sd.kod_izi(sar), "kartlar() içinden çağrılan yardımcı değişince iz değişmeli")
        zemin = re.sub(r"^ZEMIN, YUZEY, CIZGI = \(11, 19, 34\)", "ZEMIN, YUZEY, CIZGI = (1, 2, 3)", kaynak, count=1, flags=re.M)
        self.assertNotEqual(zemin, kaynak)
        self.assertNotEqual(iz, sd.kod_izi(zemin), "kartların kullandığı sabit değişince iz değişmeli")

    def test_eski_haber_ig_karti_uretilmez(self):
        haber = copy.deepcopy(json.loads((KOK / "data" / "icerik.json").read_text(encoding="utf-8"))[0])
        haber["tarih"] = "2020-01-01"
        with tempfile.TemporaryDirectory() as t:
            kok = pathlib.Path(t)
            with patch.object(sd, "KOK", kok):
                sd.kartlar([haber])
            self.assertFalse((kok / sd.kart_ad(haber["id"], "en", "ig")).exists())


if __name__ == "__main__":
    unittest.main()
