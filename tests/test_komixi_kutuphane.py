"""Komixi kütüphanesi (panel klip listesi) ve panelden elle kurtarma. Geçici klasör; ağ ve model yok."""
import json
import pathlib
import sys
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "tools"))
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import klip_duzenle as kd  # noqa: E402
import klip_sosyal as ks  # noqa: E402
import klip_yayin as ky  # noqa: E402
import komixi_kutuphane as kk  # noqa: E402
from test_klip_yayin import KlipYayinTemel, sahte_kalite  # noqa: E402


def kamera_reddi(*args, **kwargs):
    k = sahte_kalite(*args, **kwargs)
    return {**k, 'onay': False, 'neden': 'kamera_yok'}


class Kutuphane(KlipYayinTemel):
    def kur(self, manifest=None):
        if manifest is not None:
            ks.kaydet(manifest, self.manifest)
        return kk.kur(self.dizin, self.manifest)

    def tek(self, belge, ad):
        return next(x for x in belge["ogeler"] if x["kimlik"].endswith(ad))

    def test_durumlar_ve_sayim_paket_sayisina_esit(self):
        self.paket_yaz(klasor="eray-20261112-aaa", ad="klip-01")
        self.paket_yaz(klasor="eray-20261112-bbb", ad="klip-02", vod="https://kick.com/eray/videos/bbb",
                       video={"genislik": 1080, "yukseklik": 1920, "sure_sn": 240.0})
        self.paket_yaz(klasor="eray-20261112-ccc", ad="klip-03", vod="https://kick.com/eray/videos/ccc",
                       video={"genislik": 1920, "yukseklik": 1080, "sure_sn": 40.0})
        self.paket_yaz(klasor="eray-20261112-ddd", ad="klip-04", vod="https://kick.com/eray/videos/ddd")
        self.paket_yaz(klasor="eray-20261112-eee", ad="klip-05", vod="https://kick.com/eray/videos/eee")
        ogeler = {o["id"]: o for o in ky.tara()}
        k04 = next(i for i in ogeler if i.endswith("klip-04"))
        k05 = next(i for i in ogeler if i.endswith("klip-05"))
        m = ks.bos_manifest()
        m["ogeler"][k04] = {"tur": "klip", "paket": ogeler[k04]["goreli"],
                            "otomatik_red": {"zaman": "2026-12-15T10:00:00Z", "neden": "kamera_yok"}}
        m["ogeler"][k05] = {"tur": "klip", "paket": ogeler[k05]["goreli"], "otomatik_red": True}
        belge = self.kur(m)
        self.assertEqual(belge["paket_sayisi"], 5)
        self.assertEqual(len(belge["ogeler"]), 5)
        self.assertEqual(sum(belge["sayim"].values()), 5)
        self.assertEqual(self.tek(belge, "klip-01")["durum"], "bekliyor")
        uzun = self.tek(belge, "klip-02")
        self.assertEqual((uzun["durum"], uzun["durum_ad"]), ("elendi", "Elendi"))
        self.assertIn("en çok 180 sn", uzun["neden"])
        yatay = self.tek(belge, "klip-03")
        self.assertEqual(yatay["durum"], "elendi")
        self.assertIn("dikey değil", yatay["neden"])
        self.assertEqual(self.tek(belge, "klip-04")["neden"], kk.RED_NEDENI["kamera_yok"])
        self.assertIn("geri çekti", self.tek(belge, "klip-05")["neden"])
        # Temiz kesim yoksa nedeni yazılır (sahte mp4: üretilemez ya da eski klip).
        self.assertFalse(self.tek(belge, "klip-01")["temiz"])
        self.assertTrue(self.tek(belge, "klip-01")["temiz_neden"])

    def test_hakem_bekleyen_klip_onay_bekliyor_demez(self):
        import buyuk_model as bm
        for i in range(1, 6):
            self.paket_yaz(klasor=f"eray-20261112-{'abcde'[i - 1] * 3}", ad=f"klip-0{i}",
                           vod=f"https://kick.com/eray/videos/{i}")
        kimlik = {o["id"][-7:]: o["id"] for o in ky.tara()}
        vd = self.dizin / "bm"
        vd.mkdir()
        (vd / "bekleyenler.json").write_text(json.dumps({"surum": 2, "kayitlar": {
            kimlik["klip-01"]: {"sinif": "BEKLIYOR_KOTA", "neden": "kota bekleniyor 14:00 (juri_astra, saglayici_engelli)"},
            kimlik["klip-02"]: {"sinif": "BEKLIYOR_TEKRAR", "neden": "tekrar denenecek 14:00 (inceleme, bozuk_yanit)"},
            kimlik["klip-03"]: {"sinif": "ONAY_GEREK", "neden": None},
            kimlik["klip-04"]: {"sinif": "BEKLIYOR_KOTA", "neden": "kota bekleniyor 14:00 (juri_astra, saglayici_engelli)"}}}))
        m = ks.bos_manifest()
        m["ogeler"][kimlik["klip-04"]] = {"tur": "klip", "otomatik_red": {"zaman": "2026-12-15T10:00:00Z", "neden": "kamera_yok"}}

        def adlar():
            belge = self.kur(m)
            return [(x["durum_ad"], x["onay_durumu"]) for x in (self.tek(belge, f"klip-0{i}") for i in range(1, 6))]
        with mock.patch.object(bm, "veri_dizini", lambda: vd), mock.patch.object(bm, "komixi_etkin_mi", lambda *a: True):
            bir, iki, uc, dort, bes = adlar()
            self.assertEqual((bir, iki), (("İkinci hakemi bekliyor",) * 2, ("Hakem bekliyor",) * 2))
            self.assertEqual((uc, bes), (("Panelde bekliyor", "Henüz onaylanmadı"),) * 2)
            self.assertEqual(dort[0], "Elendi")
            (vd / "bekleyenler.json").write_text("{")               # okunamazsa eski yazı
            self.assertEqual(adlar()[0], ("Panelde bekliyor", "Henüz onaylanmadı"))

    def test_kaldir_ve_kurtar_yan_dosyadan_okunur_silinmez(self):
        j = self.paket_yaz(klasor="eray-20261112-aaa", ad="klip-01")
        o = ky.tara()[0]
        m = ks.bos_manifest()
        m["ogeler"][o["id"]] = {"tur": "klip", "paket": o["goreli"],
                                "otomatik_red": {"zaman": "2026-12-15T10:00:00Z", "neden": "komedi_puani_dusuk"}}
        kd.yaz(j, {**kd.oku(j), "panel_kurtar": True})
        x = self.tek(self.kur(m), "klip-01")
        self.assertEqual(x["durum"], "bekliyor")
        self.assertTrue(x["kurtarildi"])
        self.assertIn("geri aldı", x["neden"])
        kd.yaz(j, {**kd.oku(j), "panel_kaldir": True})
        x = self.tek(self.kur(m), "klip-01")
        self.assertEqual(x["durum"], "kaldirildi")
        self.assertTrue(j.exists() and j.with_suffix(".mp4").exists())

    def test_youtube_baglantisi_yayinda_ve_saklama_30_gun(self):
        self.paket_yaz(klasor="eray-20261112-aaa", ad="klip-01")
        o = ky.tara()[0]
        m = ks.bos_manifest()
        m["ogeler"][o["id"]] = {"tur": "klip", "paket": o["goreli"], "youtube": "https://youtube.com/shorts/abc"}
        x = self.tek(self.kur(m), "klip-01")
        self.assertEqual(x["durum"], "yayinda")
        self.assertEqual(x["youtube_url"], "https://youtube.com/shorts/abc")
        self.assertFalse(x["silme_onerisi"])
        ileri = kk.oge_ozeti(o, m, simdi=pathlib.Path(o["mp4"]).stat().st_mtime + 31 * 86400)
        self.assertTrue(ileri["silme_onerisi"])
        bekleyen = kk.oge_ozeti(o, ks.bos_manifest(), simdi=pathlib.Path(o["mp4"]).stat().st_mtime + 15 * 86400)
        self.assertTrue(bekleyen["silme_onerisi"])

    def test_yazi_formu_son_basilan_yaziyi_gosterir(self):
        self.paket_yaz(klasor="eray-20261112-aaa", ad="klip-01")
        o = ky.tara()[0]
        ilk = {"aciklama": {"metin": "İlk yazı", "stil": "B", "bas_sn": 0.0, "bit_sn": 3.0}}
        with mock.patch.object(kk.kyn, "yan_kayit_oku", return_value=ilk):
            self.assertEqual(kk.oge_ozeti(o, ks.bos_manifest())["yazi"]["metin"], "İlk yazı")
        son = {**ilk, "duzenleme": {"metin": "Çok iyi ĞÜŞİÖÇ", "stil": "C", "bas_sn": 0.0, "bit_sn": 21.5}}
        with mock.patch.object(kk.kyn, "yan_kayit_oku", return_value=son):
            y = kk.oge_ozeti(o, ks.bos_manifest())["yazi"]
        self.assertEqual((y["metin"], y["stil"], y["bit_sn"]), ("Çok iyi ĞÜŞİÖÇ", "C", 21.5))
        geri = {**ilk, "duzenleme": {"geri_alinan": "ea4a09c278fe"}}
        with mock.patch.object(kk.kyn, "yan_kayit_oku", return_value=geri):
            self.assertEqual(kk.oge_ozeti(o, ks.bos_manifest())["yazi"]["metin"], "İlk yazı")

    def test_altyazi_satirlari_duzeltme_ve_kesim_panele_gider(self):
        self.paket_yaz(klasor="eray-20261112-aaa", ad="klip-01")
        o = ky.tara()[0]
        olay = {"bas": 0.2, "bit": 1.4, "satirlar": ["endört", "dedi"],
                "kelimeler": [{"bas": 0.2, "bit": 0.7, "metin": "endört", "satir": 0},
                              {"bas": 0.8, "bit": 1.4, "metin": "dedi", "satir": 1}]}
        yan = {"sure_sn": 20.0, "aciklama": {"metin": "İlk", "stil": "B"},
               "altyazi": {"olaylar": [olay], "alt_pay": 955}}
        with mock.patch.object(kk.kyn, "yan_kayit_oku", return_value=yan):
            oz = kk.oge_ozeti(o, ks.bos_manifest())
        self.assertEqual(oz["altyazi"], [{"i": 0, "metin": "endört dedi", "bas": 0.2, "bit": 1.4}])
        self.assertEqual((oz["yazi"]["altyazi"], oz["yazi"]["altyazi_pay"], oz["yazi"]["kes_bas"], oz["yazi"]["kes_son"]),
                         ([], None, 0, 0))
        self.assertEqual(oz["yazi"]["alt_pay_ozgun"], 955)
        duz = {"metin": "İlk", "stil": "A", "bas_sn": 0, "bit_sn": 20, "boyut_carpan": 1.1, "dikey_kayma": 30,
               "kes_bas": 1.0, "kes_son": 2.5, "altyazi": [{"i": 0, "metin": "on dört dedi"}], "altyazi_pay": 800}
        with mock.patch.object(kk.kyn, "yan_kayit_oku", return_value={**yan, "duzenleme": duz}):
            oz = kk.oge_ozeti(o, ks.bos_manifest())
        y = oz["yazi"]
        self.assertEqual((y["kes_bas"], y["kes_son"], y["altyazi_pay"], y["boyut_carpan"], y["dikey_kayma"]),
                         (1.0, 2.5, 800, 1.1, 30))
        self.assertEqual(y["altyazi"], [{"i": 0, "metin": "on dört dedi"}])
        self.assertEqual(oz["sure_sn"], 16.5)   # kısaltılmış klibin süresi
        self.assertEqual(oz["sure_ozgun"], 20.0)

    def test_imza_duzenleme_ile_degisir(self):
        j = self.paket_yaz(klasor="eray-20261112-aaa", ad="klip-01")
        o = ky.tara()[0]
        once = kk.imza(o)
        kd.yaz(j, {**kd.oku(j), "panel_kaldir": True})
        self.assertNotEqual(once, kk.imza(o))

    def test_yaz_atomik_ve_panel_dizini_ortamdan(self):
        hedef = self.kok / "panel"
        with mock.patch.dict("os.environ", {"KOMIXI_PANEL_DIZIN": str(hedef)}):
            yol = kk.yaz({"surum": 1, "ogeler": []})
        self.assertEqual(yol, hedef / "kutuphane.json")
        self.assertFalse((hedef / "kutuphane.json.tmp").exists())


class ElleKurtarma(KlipYayinTemel):
    def test_jüri_reddi_kurtarmasiz_reddedilir_kurtarmayla_onaylanir(self):
        self.paket_yaz()
        o = ky.tara()[0]
        m = ks.bos_manifest()
        with mock.patch.object(ky, "kalite_denetle", side_effect=kamera_reddi):
            with self.assertRaisesRegex(ky.Hata, "kamera_yok"):
                ky.onayla_bir(o, [o], m, None, ky.ayar_oku())
            self.assertEqual(m["ogeler"][o["id"]]["otomatik_red"]["neden"], "kamera_yok")
            ky.onayla_bir(o, [o], m, None, ky.ayar_oku(), elle_kurtar=True)
        kayit = m["ogeler"][o["id"]]
        self.assertNotIn("otomatik_red", kayit)
        self.assertEqual(kayit["kalite"]["elle_kurtarma"]["red_nedeni"], "kamera_yok")
        self.assertIs(kayit["kalite"]["onay"], False)
        self.assertTrue(ks.onay_gecerli(kayit))
        self.assertTrue(ks.kalite_gecerli(kayit))
        # Özet tutmazsa (klip sonradan değişti) kurtarma da geçmez.
        bozuk = {**kayit, "onay": {**kayit["onay"], "ozet": "f" * 64}}
        self.assertFalse(ks.kalite_gecerli(bozuk))

    def test_otomatik_onay_kurtarmayi_kullanamaz(self):
        self.paket_yaz()
        o = ky.tara()[0]
        m = ks.bos_manifest()
        with mock.patch.object(ky, "kalite_denetle", side_effect=kamera_reddi):
            with self.assertRaises(ky.Hata):
                ky.onayla_bir(o, [o], m, None, ky.ayar_oku(), otomatik=True, elle_kurtar=True)
        kayit = m["ogeler"][o["id"]]
        self.assertIn("otomatik_red", kayit)
        sahte = {**kayit, "onay": {"ozet": "a" * 64, "otomatik": True},
                 "kalite": {**kayit["kalite"], "onay_ozeti": "a" * 64,
                            "elle_kurtarma": {"zaman": "2026-12-15T10:00:00Z", "red_nedeni": "kamera_yok"}}}
        self.assertFalse(ks.kalite_gecerli(sahte))

    def test_kufur_kurtarmayla_da_gecmez(self):
        self.paket_yaz()
        o = ky.tara()[0]
        o["metin"]["baslik"] = "bu amk çok iyi"
        with mock.patch.object(ky, "kalite_denetle", side_effect=kamera_reddi):
            with self.assertRaisesRegex(ky.Hata, "küfür"):
                ky.onayla_bir(o, [o], ks.bos_manifest(), None, ky.ayar_oku(), elle_kurtar=True)


def test_medya_surumu_yalniz_onay_ozetinden():
    assert ks.medya_surumu({"onay": {"ozet": "0123456789abcdef" * 4}}) == "0123456789ab"
    assert ks.medya_surumu({"onay": {"ozet": "kisa"}}) is None
    assert ks.medya_surumu({}) is None
    eski = ks.dosya_adlari("klip-x", "klip")
    yeni = ks.dosya_adlari("klip-x", "klip", "0123456789ab")
    assert set(eski) == set(yeni)
    assert all("0123456789ab" in v for v in yeni.values())
    assert all("0123456789ab" not in v for v in eski.values())
