"""neon-astra v4 adım 9 (dilim F2-F5): §3.9 giriş noktalarının erken dalları tek hatta (`klip_buyuk_hat`) varır.

Büyük modda eski yol (yerel görünürlük + küçük jüri + Neon'un eski incelemesi + scp) hiç çağrılmaz: sahteleri hata
fırlatır. Model `calistirici` sahtesidir; ffmpeg, ssh ve scp çalıştırılmaz. Depolar ve çalışma dizini geçicidir.
"""
from __future__ import annotations

import ast
import contextlib
import copy
import dataclasses
import hashlib
import io
import json
import os
import pathlib
import subprocess
import sys
import time
import types
import unittest
from unittest import mock

KOK = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(KOK / "tools"))
sys.path.insert(0, str(KOK / "tests"))

import buyuk_model as bm  # noqa: E402
import klip_buyuk_hat as kbh  # noqa: E402
import klip_gorunurluk as kg  # noqa: E402
import klip_juri as kj  # noqa: E402
import klip_kanit_oku as ko  # noqa: E402
import klip_manifest as km  # noqa: E402
import klip_oyun  # noqa: E402
import klip_sosyal as ks  # noqa: E402
import klip_yayin as ky  # noqa: E402
import yayin_klip as yk  # noqa: E402
import test_klip_yayin as tky  # noqa: E402
import test_komixi_buyuk_model as tkb  # noqa: E402
import test_v4_h as h  # noqa: E402
import v4_fikstur as fx  # noqa: E402

T0, GUN = h.T0, h.GUN
SOSYAL = {"klip": {"otomatik_gizli": True, "gizli_gunluk_en_fazla": 4}}
KLASOR = "2026-12-18-eray"
RET = {**h.IKINCI, "onay": False, "puan": 1}


def _sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def _eski(*a, **k):
    raise AssertionError("eski yol çağrıldı")


class _Erken(h._Uretim):
    """Gerçek `klip_yayin` girişleri + gerçek hat; yalnız model, kanıt üreticileri ve uzak sunucu sahtedir."""

    def setUp(self):
        super().setUp()
        self.dizin = self.tmp / "calisma"
        (self.dizin / "cikti").mkdir(parents=True)
        yamalar = [mock.patch.dict(os.environ, {"YAYIN_KLIP_DIZIN": str(self.dizin), "KLIP_MANIFEST": str(self.myol)}),
                   mock.patch.object(bm, "komixi_etkin_mi", lambda *a, **k: True),
                   mock.patch.object(kbh, "ortam", lambda simdi=None, **ek: self.ort()),
                   mock.patch.object(ks, "buyuk_ayar", lambda: self.b_ayar),
                   mock.patch.object(ky, "ESKI_SAYFA_SALT_OKUNUR", False),
                   mock.patch.object(ky, "OTOMATIK_GIZLI_EMEKLI", False),
                   mock.patch.object(kg, "denetle", _eski), mock.patch.object(kj, "denetle", _eski),
                   mock.patch.object(klip_oyun, "neon_klip_incele", _eski), mock.patch.object(ky, "scp_yukle", _eski),
                   mock.patch.object(ky, "kirp_ve_denetle", _eski)]
        for y in yamalar:
            y.start()
            self.addCleanup(y.stop)
        self.kayar = ky.ayar_oku()

    def klip(self, ad, **ek):
        k = self.dizin / "cikti" / KLASOR
        k.mkdir(parents=True, exist_ok=True)
        ek.setdefault("konusma_kaynak_denetimi", {"onay": True, "neden": "Test kaynağı doğrulandı."})
        ek.setdefault("sosyal_kaynak_denetimi", {"onay": True, "neden": "Test sosyal metni doğrulandı."})
        ek.setdefault("yayin_tarihi", f"2026-11-{12 + len(list(k.glob('*.json'))):02d}")   # ayrı gün: "aynı anın başka sürümü" değil
        p = tky.paket(ad, vod=f"https://kick.com/eray/videos/{ad}", konusma_puani=8, sohbet_puani=80,
                      dokum_cumleleri=copy.deepcopy(fx.PAKET["dokum_cumleleri"]), dokum_metni=f"{fx.C1} {fx.C2}")
        p.update(ek)
        (k / f"{ad}.json").write_text(json.dumps(p, ensure_ascii=False), encoding="utf-8")
        (k / f"{ad}.mp4").write_bytes(f"mp4-{ad}-".encode() * 300)
        return f"{KLASOR}-{ad}"

    def yol(self, ad):
        return self.dizin / "cikti" / KLASOR / f"{ad}.mp4"

    def ogeler(self):
        return ky.tara(self.dizin, self.kayar)

    def oge(self, oge_id):
        return next(o for o in self.ogeler() if o["id"] == oge_id)

    def manifest(self, **ogeler):
        """İşlenmiş manifesti (önce verilen kayıtları yazarak) `klip_yayin` komutlarının okuduğu gibi okur."""
        if ogeler:
            m = ks.yukle(self.myol)
            m["ogeler"].update({f"{KLASOR}-{ad}": e for ad, e in ogeler.items()})
            ks.kaydet(m, self.myol)
        return ks.yukle(self.myol)

    def d(self, oge_id):
        return km.oku(self.myol)["ogeler"].get(oge_id)

    def sn(self, oge_id):
        return kbh.uygunluk(self.oge(oge_id), self.d(oge_id), ort=self.ort()).sinif

    def satirlar(self):
        return {i: s["sinif"] for i, s in kbh.bekleyenler(self.ort()).items()}

    def sec(self, m=None, en_cok=None, en_eski=None):
        m = m if m is not None else self.manifest()
        secilen, notlar = ky.otomatik_sec(self.ogeler(), m, SOSYAL, {}, "2026-12-19", self.kayar, en_cok, en_eski)
        ks.kaydet(m, self.myol)                              # komutun yaptığı son yazım: bayat `rev` burada patlar
        return [o["id"] for o in secilen], notlar

    def onayla_k(self, oge_id, **ek):
        m = self.manifest()
        ileti = ky.onayla_bir(self.oge(oge_id), self.ogeler(), m, None, self.kayar, **ek)
        ks.kaydet(m, self.myol)
        return ileti


class KaliteVeOnay(_Erken):
    def test_kalite_denetle_tek_hatti_kosar(self):
        o = self.oge(self.klip("a"))
        k = ky.kalite_denetle(o, self.kayar, esik=9.9)       # çağıranın eşiği değil, işlenmiş eşik (4.0)
        self.assertEqual((k["onay"], k["neden"], k["kural"], self.cagrilar),
                         (True, "kanitli_juri", kbh.KURAL, ["gemini", "codex"]))
        self.assertEqual(k["medya_sha256"], _sha(self.yol("a").read_bytes()))
        self.assertIs(o["_kalite"], k)

    def test_juri_surumu_dorttur(self):
        self.assertEqual((kj.BUYUK_SURUM, ky.gecerli_juri_surumu(), ko.KURAL_SURUM), (4, 4, 4))

    def test_onayla_bir_muhurlu_onay_yazar(self):
        i = self.klip("a")
        self.assertEqual(self.onayla_k(i), f"{i}: onaylandı")
        e = self.d(i)
        self.assertEqual((e["onay"]["muhur"], e["onay"]["gizli"], e["onay"]["medya_sha256"]),
                         (ko.onay_muhru(e), True, _sha(self.yol("a").read_bytes())))
        self.assertEqual((e["kaynak"]["vod_url"], e["paket"], e["yayinci"], e["sure"]),
                         ("https://kick.com/eray/videos/a", f"cikti/{KLASOR}/a.json", "Eraycan", 40.0))
        self.assertEqual(self.sn(i), "HAZIR")
        self.assertEqual((self.onayla_k(i), self.d(i)), (f"{i}: zaten onaylı", e))

    def test_olumsuz_karar_onaylanmaz_ret_kanitla_yazilir(self):
        i = self.klip("a")
        self.yanit["astra"] = self.yanit["kopru"] = RET
        m = self.manifest()
        with self.assertRaisesRegex(ky.Hata, f"{i}: .*onaylanmadı"):
            ky.onayla_bir(self.oge(i), self.ogeler(), m, None, self.kayar)
        e = self.d(i)
        self.assertEqual((e["otomatik_red"]["medya_sha256"], "onay" in e, m["ogeler"][i]["otomatik_red"]),
                         (_sha(self.yol("a").read_bytes()), False, e["otomatik_red"]))
        ks.kaydet(m, self.myol)

    def test_kanitsiz_ret_yazilmaz(self):
        i = self.klip("a")
        m = self.manifest()
        ky.kalite_reddi(self.oge(i), m, {"surum": 1, "onay": False, "neden": "degraded_no_audio"}, otomatik=True)
        self.assertNotIn("otomatik_red", self.d(i) or {})
        self.assertNotIn("otomatik_red", m["ogeler"].get(i) or {})

    def test_elle_kurtarma_buyuk_modda_reddedilir(self):                          # T-Y4
        i = self.klip("a")
        self.yanit["astra"] = self.yanit["kopru"] = RET
        with self.assertRaisesRegex(ky.Hata, "büyük modda kurtarma yok"):
            self.onayla_k(i, elle_kurtar=True)
        self.assertEqual((self.cagrilar, "onay" in (self.d(i) or {}), "kalite" in (self.d(i) or {})), ([], False, False))

    def test_eski_kurtarma_kaydi_yayinlanmaz(self):                               # T-Y4 (P3: kural-4 alanları eklenmiş)
        i = self.klip("a")
        self.yanit["astra"] = self.yanit["kopru"] = RET
        o = self.oge(i)
        d = _sha(self.yol("a").read_bytes())
        eski = {"tur": "klip", "paket": o["goreli"], "metin": o["metin"], "hesap": "klip",
                "kalite": {"surum": 4, "onay": False, "neden": "komedi_puani_dusuk", "kural": dict(kbh.KURAL),
                           "medya_sha256": d, "elle_kurtarma": {"zaman": "2026-12-01T10:00:00Z", "neden": "elle"}},
                "onay": {"zaman": "2026-12-01T10:00:00Z", "ozet": ky.ozet_onay(o), "metin_ozeti": ks.metin_ozeti(o["metin"]),
                         "medya_sha256": d, "video_sha256": d, "nesil": 1, "gizli": True}}
        eski["onay"]["muhur"] = ko.onay_muhru(eski)
        self.manifest(a=eski)
        self.assertEqual(self.yukle_komutu(), 1)
        self.assertEqual((self.uzak.d, "yayinda" in self.d(i)), ({}, False))

    def yukle_komutu(self, kuru=False, idler=()):
        cikti = io.StringIO()

        def kos(ff, *arg):
            pathlib.Path(arg[-1]).write_bytes(b"turev:" + pathlib.Path(arg[-1]).name.encode())
        with mock.patch.object(km, "SshUzak", lambda hedef: self.uzak), mock.patch.object(ky, "ffmpeg_kos", kos), \
                mock.patch.object(ky.yk, "ffmpeg_bul", lambda: "ffmpeg"), mock.patch.object(ky, "sure_olc", lambda ff, y: 40.0), \
                contextlib.redirect_stdout(cikti):
            kod = ky.komut_yukle(types.SimpleNamespace(manifest=None, hedef="medya:/srv/klip/", idler=list(idler), kuru=kuru))
        self.cikti = cikti.getvalue()
        return kod

    def test_yukle_komutu_hattin_uzak_yayinini_kullanir(self):                    # T-M6..T-M8 girişi
        i = self.klip("a")
        self.onayla_k(i)
        self.assertEqual((self.yukle_komutu(kuru=True), self.uzak.d, "yayinda" in self.d(i)), (0, {}, False))
        self.assertEqual(self.yukle_komutu(), 0)
        d = _sha(self.yol("a").read_bytes())
        e = self.d(i)
        self.assertEqual((e["yayinda"]["mp4_1080"], e["yayinda"]["medya_sha256"], e["yayinda"]["sure"]),
                         (km.uzak_ad(i, "mp4_1080", d), d, 40.0))
        self.assertEqual(self.uzak.son_adlar(), sorted(e["yayinda"][r] for r in ko.DOSYA_ROLLERI))   # her dosya kendi içerik adıyla
        self.assertEqual((self.sn(i), self.uzak.ozet(km.uzak_ad(i, "mp4_1080", d))), ("YAYINDA", d))
        self.assertEqual(self.yukle_komutu(), 0)                                 # yayında olan yeniden gönderilmez

    def test_yukle_komutu_muhursuz_eski_onayi_gondermez(self):
        i = self.klip("a")
        o = self.oge(i)
        self.manifest(a={"tur": "klip", "paket": o["goreli"], "metin": o["metin"],
                         "kalite": tky.sahte_kalite(),
                         "onay": {"zaman": "2026-12-01T10:00:00Z", "ozet": ky.ozet_onay(o),
                                  "metin_ozeti": ks.metin_ozeti(o["metin"])}})
        self.assertEqual((self.yukle_komutu(), self.uzak.d, "yayinda" in self.d(i)), (1, {}, False))
        self.assertIn(f"YÜKLENMEDİ {i}", self.cikti)

    def test_baska_manifest_yolu_buyuk_modda_reddedilir(self):
        baska = str(self.tmp / "baska.json")
        for ad, komut, args in (("onayla", ky.komut_onayla, {"hedefler": [], "kucuk_resim": None}),
                                ("yukle", ky.komut_yukle, {"hedef": "medya:/srv/klip/", "idler": [], "kuru": True}),
                                ("otomatik", ky.komut_otomatik_gizli, {"buyuk_model": False, "en_cok": None, "kuru": False,
                                                                       "hedef": None})):
            with self.subTest(ad), self.assertRaisesRegex(ky.Hata, "büyük modda"):
                komut(types.SimpleNamespace(manifest=baska, **args))

    def test_kuru_otomatik_secim_buyuk_modda_calismaz(self):
        self.klip("a")
        cikti = io.StringIO()
        with contextlib.redirect_stdout(cikti):
            kod = ky.komut_otomatik_gizli(types.SimpleNamespace(buyuk_model=False, en_cok=None, manifest=None, kuru=True,
                                                                hedef=None))
        self.assertEqual((kod, self.satirlar(), self.cagrilar, self.myol.exists()), (0, {}, [], False))
        self.assertIn("büyük modda kuru", cikti.getvalue())


class Secici(_Erken):
    """T-E1: seçici her klip için önce `uygunluk`a sorar; kendi süzgeçleri ondan sonra gelir."""

    def test_secici_sinif_tablosu(self):                                          # T-E1, M-37
        ids = {ad: self.klip(ad, **ek) for ad, ek in (("a", {}), ("b", {"konusma_puani": 2}), ("c", {}), ("d", {}),
                                                     ("e", {}))}
        geri = {"tur": "klip", "paket": f"cikti/{KLASOR}/c.json", "otomatik": True, "otomatik_red": True}
        dolmus = {"tur": "klip", "paket": f"cikti/{KLASOR}/d.json", "otomatik": True, "buyuk": {"oto_son_epoch": T0 - 1}}
        elle = {"tur": "klip", "paket": f"cikti/{KLASOR}/e.json"}                 # sahibin dokunduğu kayıt: otomatik akış almaz
        secilen, _ = self.sec(self.manifest(c=geri, d=dolmus, e=elle))
        self.assertEqual((secilen, self.cagrilar), ([ids["a"]], ["gemini", "codex"]))
        s = self.satirlar()
        self.assertEqual({ad: s.get(i) for ad, i in ids.items() if ad != "a"},
                         {"b": "DEGERLENDIR", "c": "SAHIP_GERI_CEKTI", "d": "SURESI_DOLDU", "e": "DEGERLENDIR"})
        e = self.d(ids["a"])
        self.assertEqual((e["onay"]["otomatik"], e["otomatik"], e["onay"]["muhur"], self.sn(ids["a"])),
                         (True, True, ko.onay_muhru(e), "HAZIR"))
        self.assertEqual((self.d(ids["c"]), "onay" in self.d(ids["d"]), "onay" in self.d(ids["e"])), (geri, False, False))

    def test_secim_basinda_depo_temizlenir(self):                                 # §3.6: her hat turunun başında
        def eski(ad):
            return h.ba.al(self.dosya(ad + ".mp4", ad.encode() * 300), kok=self.depo, simdi=T0 - 15 * GUN).deger.sha256
        x = eski("x")
        self.klip("a")
        self.sec()                                                                # kayıtsız manifest: kanıt yok, silme yok
        self.assertTrue(h.ba._girdi_yolu(self.depo, x).exists())
        self.assertEqual((kbh.son_temizlik(self.ort()) or {}).get("neden"), "manifest_bos")
        self.sec()                                                                # ilk tur kayıt açtı: artık kanıt var
        self.assertFalse(h.ba._girdi_yolu(self.depo, x).exists())
        self.assertEqual([kbh.son_temizlik(self.ort())[k] for k in ("atlandi", "silinen")], [False, 1])

    def test_reddedilen_medya_yeniden_sorulmaz_degisen_medya_sorulur(self):
        i = self.klip("a")
        self.yanit["astra"] = self.yanit["kopru"] = RET
        self.assertEqual(self.sec()[0], [])
        n = len(self.cagrilar)
        self.assertEqual((self.d(i)["otomatik_red"]["neden"], self.sn(i), n > 0), ("komedi_puani_dusuk", "REDDEDILDI", True))
        self.assertEqual((self.sec()[0], len(self.cagrilar)), ([], n))
        self.yanit["astra"] = self.yanit["kopru"] = dict(h.IKINCI)
        self.yol("a").write_bytes(b"yeni-kesim" * 300)
        self.assertEqual(self.sec()[0], [i])
        self.assertEqual((len(self.cagrilar) > n, self.sn(i), "otomatik_red" in self.d(i)), (True, "HAZIR", False))

    def test_eski_kararli_klipler_tur_basina_uc_kez_yeniden_incelenir(self):
        eski = {"tur": "klip", "otomatik": True, "kalite": {"surum": 3, "onay": True, "puan": 6}}
        for ad in "abcde":
            self.klip(ad)
        secilen, _ = self.sec(self.manifest(**{ad: {**eski, "paket": f"cikti/{KLASOR}/{ad}.json"} for ad in "abcde"}))
        self.assertEqual((len(secilen), self.cagrilar.count("gemini")), (3, 3))
        self.assertEqual(sorted(self.satirlar().values()), ["DEGERLENDIR", "DEGERLENDIR"])

    def test_gunluk_tavana_takilan_klip_tazelik_sinirina_takilmadan_bekler(self):
        i = self.klip("a")
        self.assertEqual(self.sec(en_cok=0)[0], [])                              # karar verildi, hak yok
        n = len(self.cagrilar)
        self.assertEqual((self.sn(i), "kuyruk" in (self.d(i) or {}), n), ("ONAY_GEREK", False, 2))
        eski = time.time() - 3 * GUN
        os.utime(self.yol("a"), (eski, eski))
        self.assertEqual((self.sec(en_eski=time.time() - 3600)[0], len(self.cagrilar)), ([i], n))

    def test_eski_klip_otomatik_secilmez_ama_listede_gorunur(self):
        i = self.klip("a")
        eski = time.time() - 3 * GUN
        os.utime(self.yol("a"), (eski, eski))
        secilen, notlar = self.sec(en_eski=time.time() - 3600)
        self.assertEqual((secilen, self.cagrilar, self.satirlar()), ([], [], {i: "DEGERLENDIR"}))
        self.assertTrue(any("eski klip" in n for n in notlar), notlar)

    def test_youtube_kapali_klip_secilmez(self):
        self.klip("a")
        o = self.oge(f"{KLASOR}-a")
        o["platformlar"] = {"youtube": False}
        m = self.manifest()
        secilen, _ = ky.otomatik_sec([o], m, SOSYAL, {}, "2026-12-19", self.kayar)
        self.assertEqual((secilen, self.cagrilar), ([], []))


class UzakVeOrtam(unittest.TestCase):
    def test_ssh_uzak_dort_yetenegi_komuta_cevirir(self):
        komutlar, yanit = [], {}

        def calistir(komut, **kw):
            komutlar.append(komut)
            kod, cikti = yanit.get(komut[0], {}).get(komut[-1], (0, ""))
            return subprocess.CompletedProcess(komut, kod, cikti, "")
        u = km.SshUzak("medya:/srv/klip dizini/", calistir=calistir)
        yol = "'/srv/klip dizini/"
        yanit["ssh"] = {f"sha256sum -- {yol}a.mp4'": (0, "ab12  /srv/klip dizini/a.mp4\n"), f"sha256sum -- {yol}yok.mp4'": (1, ""),
                        f"ln -- {yol}g.mp4' {yol}var.mp4'": (1, "")}
        self.assertEqual((u.ozet("a.mp4"), u.ozet("yok.mp4")), ("ab12", None))
        self.assertEqual((u.bagla("g.mp4", "a.mp4"), u.bagla("g.mp4", "var.mp4")), (True, False))
        u.sil("g.mp4")
        u.gonder(pathlib.Path("yerel.mp4"), "g.mp4")
        ssh = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=15", "medya"]
        self.assertEqual(komutlar[2:], [[*ssh, f"ln -- {yol}g.mp4' {yol}a.mp4'"], [*ssh, f"ln -- {yol}g.mp4' {yol}var.mp4'"],
                                        [*ssh, f"rm -f -- {yol}g.mp4'"],
                                        ["scp", "-q", "-B", "--", "yerel.mp4", "medya:/srv/klip dizini/g.mp4"]])
        yanit["scp"] = {"medya:/srv/klip dizini/g.mp4": (1, "")}
        with self.assertRaises(OSError):
            u.gonder(pathlib.Path("yerel.mp4"), "g.mp4")
        for kotu in ("a b.mp4", "../a.mp4", "-a.mp4", "a;b"):
            with self.subTest(kotu), self.assertRaises(ValueError):
                u.ozet(kotu)

    def test_ortam_manifest_yolu_komutlarla_aynidir(self):
        with mock.patch.dict(os.environ, {"KLIP_MANIFEST": "x/ozel.json"}):
            self.assertEqual((kbh.ortam(simdi=1.0).manifest_yol, ky.manifest_yolu()),
                             (pathlib.Path("x/ozel.json"), pathlib.Path("x/ozel.json")))
        with mock.patch.dict(os.environ):
            os.environ.pop("KLIP_MANIFEST", None)
            self.assertEqual(kbh.ortam(simdi=1.0).manifest_yol, pathlib.Path(ks.MANIFEST_YOLU))


class Yedek(_Erken):
    """§3.9 yedek (backfill) döngüsü: önce sınıf (E1), inceleme tek girişten, tur başına tavan, manifest yazımı yok."""

    def yedek(self):
        m = self.manifest()
        sonuc = ky.eksik_kaynak_denetimi_tamamla(self.ogeler(), m, SOSYAL, {"ayar": {"konusma_kaynak_denetimi": True}})
        ks.kaydet(m, self.myol)
        return sonuc

    def paket(self, ad):
        return json.loads((self.dizin / "cikti" / KLASOR / f"{ad}.json").read_text(encoding="utf-8"))

    def test_eksik_incelemeyi_tek_giristen_tamamlar_ve_pakete_yazar(self):
        i = self.klip("a")
        bilgiler, notlar = self.yedek()
        p = self.paket("a")
        self.assertEqual((bilgiler, notlar, self.cagrilar), ([f"Gemini incelemesi onaylandı: {i}"], [], ["gemini"]))
        self.assertEqual((p["neon_inceleme"]["juri_oyu"]["puan"], p["konusma_kaynak_denetimi"]["onay"]), (8.0, True))
        self.assertEqual((self.sec()[0], self.cagrilar.count("gemini")), ([i], 1))        # seçici aynı incelemeyi kullanır

    def test_sirada_olmayan_klibe_dokunmaz(self):
        self.klip("a")
        self.sec(en_cok=0)                                    # karar verildi: ONAY_GEREK, kendi süzgeçleri hâlâ geçirir
        n = list(self.cagrilar)
        self.assertEqual((self.yedek(), self.cagrilar, "neon_inceleme" in self.paket("a")), (([], []), n, False))

    def test_tur_basina_en_cok_uc_klip_incelenir(self):
        for ad in "abcde":
            self.klip(ad)
        bilgiler, _ = self.yedek()
        self.assertEqual((len(bilgiler), self.cagrilar), (3, ["gemini"] * 3))

    def test_veto_pakete_yazilir_manifeste_red_yazilmaz(self):
        i = self.klip("a")
        self.yanit["inceleme"] = {**h.INCELEME, "anlasilir": False}
        bilgiler, notlar = self.yedek()
        self.assertEqual((bilgiler, notlar), ([], [f"{i}: kaynak_vetosu (anlaşılır bulunmadı)"]))
        self.assertEqual((self.paket("a")["konusma_kaynak_denetimi"]["onay"], "otomatik_red" in (self.d(i) or {})),
                         (False, False))

    def test_inceleme_tamamlanamazsa_not_duser_paket_degismez(self):
        i = self.klip("a")
        self.yanit["inceleme"] = h._hata()
        bilgiler, notlar = self.yedek()
        self.assertEqual((bilgiler, len(notlar), "neon_inceleme" in self.paket("a")), ([], 1, False))
        self.assertIn(f"{i}: inceleme tamamlanamadı", notlar[0])

    def test_gunluk_incelemeyi_yapan_hakemi_adiyla_yazar(self):
        for model, ad in (("gemini-4-neon", "Gemini"), ("gpt-6.3-astra", "Astra"), ("claude-opus-5-6", "Claude"),
                          ("claude/claude-sonnet-5-6", "Claude"), ("", "Hakem")):
            self.assertEqual(ky.hakem_adi(model), ad)
        i = self.klip("a")
        gercek = kbh.ham_incele

        def claude(*a, **kw):
            s = gercek(*a, **kw)
            return dataclasses.replace(s, deger={**s.deger, "model": "claude-opus-5-6"})
        with mock.patch.object(kbh, "ham_incele", claude):
            self.assertEqual(self.yedek(), ([f"Claude incelemesi onaylandı: {i}"], []))


class Render(_Erken):
    """`yayin_klip` erken dalları: ham kesim R hattın tek girişinden incelenir, son dosya R → F kenarıyla yerleşir (M8)."""

    VOD = {"platform": "kick", "kaynak": "sahte.m3u8", "sure_sn": 1800, "kanal": "deneme", "yayinci": "Deneme",
           "oyun": "Counter-Strike 2"}
    R_AYAR = {"duzen": "serit", "klip_oyun_dogrula": False, "klip_ses_yargisi": False, "juri_min_puan": 4}

    def setUp(self):
        super().setUp()
        self.yanit["inceleme"] = tkb._ornek_neon_ham()
        self.hedef = self.dizin / "cikti" / KLASOR / "r.mp4"
        self.uretilen = {}

    def kes(self, klip):
        def ffmpeg(komut, cwd=None, **_):
            if cwd is not None:
                self.uretilen[komut[-1]] = f"ffmpeg-{komut[-1]}-".encode() * 200
                pathlib.Path(cwd, komut[-1]).write_bytes(self.uretilen[komut[-1]])
            return mock.Mock(returncode=0, stderr="")
        with mock.patch.object(yk.subprocess, "run", side_effect=ffmpeg), \
             mock.patch.object(yk, "klip_dogrula", lambda _ff, yol: {"sure_sn": 30.0, "genislik": 1080, "yukseklik": 1920,
                                                                     "ses": True}):
            return yk.klip_kes(dict(self.VOD), klip, self.hedef, "ff", "font", dict(self.R_AYAR))

    def test_ham_kesim_hattan_incelenir_son_dosya_kenarla_yerlesir(self):
        klip = tkb._ornek_paket()
        self.kes(klip)
        son = self.hedef.read_bytes()
        self.assertEqual((self.cagrilar, klip["neon_inceleme"]["juri_oyu"]["puan"], son), (["gemini"], 7.5, self.uretilen["cikti.mp4"]))
        self.assertEqual(kbh._depo_oku(self.ort(), kbh.kimlik(self.hedef))["baglanti"],
                         {"ham_sha256": _sha(self.uretilen["ham_klip.mp4"]), "mp4_sha256": _sha(son), "kanitli": True,
                          "neden": "kanitli"})
        self.assertIs(klip["neon_inceleme"]["son_dosya_dogrulama"]["kanitli"], True)

    def test_inceleme_tamamlanamazsa_klip_ertelenir(self):
        self.yanit["inceleme"] = h._hata()
        with self.assertRaises(bm.BuyukModelEngelli):
            self.kes(tkb._ornek_paket())
        self.assertFalse(self.hedef.exists())

    def test_dokum_cumlesi_olmayan_klip_buyuk_modda_kesilmez(self):
        klip = {**tkb._ornek_paket(), "dokum_cumleleri": None}
        with self.assertRaisesRegex(yk.KlipHatasi, "paket_bozuk"):
            self.kes(klip)
        self.assertEqual((self.cagrilar, self.hedef.exists()), ([], False))


class Onarim(_Erken):
    """`aciklama_doldur` onarım döngüsü: önce sınıf (E1), inceleme tek girişten, tur başına tavan."""

    def eksik(self, ad):
        i = self.klip(ad)
        yol = self.dizin / "cikti" / KLASOR / f"{ad}.json"
        p = json.loads(yol.read_text(encoding="utf-8"))
        p.pop("kisa_aciklama")
        yol.write_text(json.dumps(p, ensure_ascii=False), encoding="utf-8")
        return i

    def paket(self, ad):
        return json.loads((self.dizin / "cikti" / KLASOR / f"{ad}.json").read_text(encoding="utf-8"))

    def doldur(self):
        return yk.aciklama_doldur(self.kayar, self.dizin)

    def test_eksik_aciklama_hattin_incelemesinden_yazilir(self):
        self.eksik("a")
        rapor = self.doldur()
        self.assertEqual((rapor["model_cagrisi"], self.cagrilar, self.paket("a")["kisa_aciklama"]),
                         (1, ["gemini"], "Eray patates yerine bıçağı soyuyor"))
        self.assertEqual((self.sec()[0], self.cagrilar.count("gemini")), ([f"{KLASOR}-a"], 1))

    def test_sirada_olmayan_klibe_dokunmaz(self):
        self.eksik("a")
        self.sec(en_cok=0)                                    # ONAY_GEREK: karar verildi
        n = list(self.cagrilar)
        self.assertEqual((self.doldur()["model_cagrisi"], self.cagrilar, "kisa_aciklama" in self.paket("a")), (0, n, False))

    def test_tur_basina_en_cok_uc_klip_ve_tamamlanamayan_atlanir(self):
        for ad in "abcde":
            self.eksik(ad)
        self.assertEqual((self.doldur()["model_cagrisi"], self.cagrilar), (3, ["gemini"] * 3))
        self.yanit["inceleme"] = h._hata()
        rapor = self.doldur()
        self.assertEqual((rapor["model_cagrisi"], [k for k in "de" if "kisa_aciklama" in self.paket(k)]), (0, []))


class JuriGirisi(_Erken):
    """`klip_juri.buyuk_model_denetle` yalnız hattın girişidir: kendi koltuk akışı ve koltuk enjeksiyonu yoktur."""

    def test_juri_hattan_gelir(self):
        sonuc = kj.buyuk_model_denetle(self.o["paket"], mp4_yolu=self.mp4, ayar={"juri_min_puan": 4}, clip_id="klip-1")
        self.assertEqual((sonuc["onay"], self.cagrilar, "inceleme" in kbh._depo_oku(self.ort(), "klip-1")),
                         (True, ["gemini", "codex"], True))

    def test_kimliksiz_cagri_modele_gitmez(self):
        sonuc = kj.buyuk_model_denetle(self.o["paket"], mp4_yolu=self.mp4, ayar={"juri_min_puan": 4})
        self.assertEqual((sonuc["onay"], sonuc["neden"], sonuc["gecici"], self.cagrilar), (False, "klip_kimligi_yok", True, []))

    def test_koltuk_enjeksiyonu_yoktur(self):
        for ad in ("neon_fn", "astra_fn", "neon_ikinci_fn"):
            with self.subTest(ad), self.assertRaises(TypeError):
                kj.buyuk_model_denetle(self.o["paket"], mp4_yolu=self.mp4, clip_id="klip-1", **{ad: lambda *a: {}})
        self.assertEqual(self.cagrilar, [])


class Statik(unittest.TestCase):
    """T-S3: büyük mod başvuruları yalnız erken dallarda; canlı medya yolu hatta yalnız tek girişe (M1) verilir."""

    ARAC = KOK / "tools"

    def _agac(self, ad):
        agac = ast.parse((self.ARAC / ad).read_text(encoding="utf-8"))
        for ust in ast.walk(agac):
            for alt in ast.iter_child_nodes(ust):
                alt._ust = ust
        return agac

    @staticmethod
    def _islev(dugum):
        while dugum is not None and not isinstance(dugum, (ast.FunctionDef, ast.AsyncFunctionDef)):
            dugum = getattr(dugum, "_ust", None)
        return dugum.name if dugum is not None else "<modul>"

    def _gecenler(self, agac, ad):
        """`ad` adının / özniteliğinin / içe aktarmasının geçtiği işlevler."""
        bulunan = set()
        for d in ast.walk(agac):
            if (isinstance(d, ast.Name) and d.id == ad) or (isinstance(d, ast.Attribute) and d.attr == ad) \
                    or (isinstance(d, (ast.Import, ast.ImportFrom)) and any(ad in (a.name, a.asname) for a in d.names)) \
                    or (isinstance(d, ast.ImportFrom) and d.module == ad) \
                    or (isinstance(d, ast.FunctionDef) and d.name == ad and ad != "buyuk_model_denetle"):
                bulunan.add(self._islev(d))
        return bulunan

    def test_buyuk_mod_basvurulari_yalniz_erken_dallarda(self):
        beklenen = {
            "klip_yayin.py": {"komixi_etkin_mi": {"_buyuk_hat"}, "klip_buyuk_hat": {"_buyuk_hat"},
                              "neon_klip_incele": set(), "buyuk_model_denetle": set()},
            "yayin_klip.py": {"komixi_etkin_mi": {"klip_kes", "aciklama_doldur"},
                              "klip_buyuk_hat": {"klip_kes", "_buyuk_aciklama_doldur"},
                              "neon_klip_incele": set(), "buyuk_model_denetle": set()},
            "klip_juri.py": {"komixi_etkin_mi": set(), "klip_buyuk_hat": {"buyuk_model_denetle"},
                             "neon_klip_incele": set()},
        }
        for dosya, adlar in beklenen.items():
            agac = self._agac(dosya)
            for ad, islevler in adlar.items():
                with self.subTest(dosya=dosya, ad=ad):
                    self.assertEqual(self._gecenler(agac, ad), islevler)

    def test_hat_eski_yollari_cagirmaz_ve_modele_tek_kapidan_gider(self):
        agac = self._agac("klip_buyuk_hat.py")
        for ad in ("neon_klip_incele", "buyuk_model_denetle", "klip_gorunurluk", "yedekli_cagir"):
            with self.subTest(ad):
                self.assertEqual(self._gecenler(agac, ad), set())
        self.assertEqual(self._gecenler(agac, "komixi_etkin_mi"), {"mod_tutarli"})   # yalnız mod uyuşmazlığı denetimi
        cagrilar = [d for d in ast.walk(agac) if isinstance(d, ast.Call) and isinstance(d.func, ast.Attribute)
                    and d.func.attr == "cagir" and isinstance(d.func.value, ast.Name) and d.func.value.id == "bm"]
        self.assertEqual([self._islev(c) for c in cagrilar], ["cagir"])
        anahtar = {k.arg: k.value for k in cagrilar[0].keywords}
        for ad, deger in (("tek_gonderim", True), ("yedek_izin", False)):
            self.assertIsInstance(anahtar[ad], ast.Constant)
            self.assertIs(anahtar[ad].value, deger)

    def test_canli_medya_yolu_yalniz_tek_girise_verilir(self):
        """Hiçbir hat işlevi canlı yolu kendisi açmaz: yol yalnız `bm_anlik` girişine (ve yayında ad için
        `klip_manifest.yayinla`ya, anlık görüntüyle birlikte) argüman olur; aşamalar yalnız tutamak görür."""
        agac = self._agac("klip_buyuk_hat.py")
        izinli = {("ba", "al"), ("ba", "canli_esit"), ("km", "yayinla"), ("ba", "cikar")}
        yol_adlari = {"ham_mp4": {"ham_incele"}, "gecici": {"son_dosya_bagla"}, "hedef": {"son_dosya_bagla"}}
        sayi = 0
        for d in ast.walk(agac):
            canli = (isinstance(d, ast.Subscript) and isinstance(d.slice, ast.Constant) and d.slice.value == "mp4"
                     and isinstance(d.ctx, ast.Load)) \
                or (isinstance(d, ast.Name) and isinstance(d.ctx, ast.Load) and self._islev(d) in yol_adlari.get(d.id, ()))
            if not canli:
                continue
            sayi += 1
            ust = d._ust
            self.assertIsInstance(ust, ast.Call, f"{self._islev(d)}: canlı yol çağrı argümanı değil (satır {d.lineno})")
            self.assertIn(d, ust.args, f"satır {d.lineno}")
            self.assertIsInstance(ust.func, ast.Attribute)
            self.assertIn((getattr(ust.func.value, "id", None), ust.func.attr), izinli, f"satır {d.lineno}")
        self.assertGreaterEqual(sayi, 7)
        for d in ast.walk(agac):
            if isinstance(d, ast.Call):
                ad = d.func.attr if isinstance(d.func, ast.Attribute) else getattr(d.func, "id", None)
                self.assertNotIn(ad, {"open", "read_bytes", "read_text", "write_bytes", "write_text"},
                                 f"hat dosyayı kendisi açıyor (satır {d.lineno})")


class SahipKomutlari(_Erken):
    """§3.5 sahip komutları `sureyi-ac`, `yeniden-degerlendir`, `serbest-birak`: yalnız büyük modda, gerçek giriş."""

    ADLAR = ("sureyi-ac", "yeniden-degerlendir", "serbest-birak")

    def komut(self, *argv):
        cikti = io.StringIO()
        with contextlib.redirect_stdout(cikti):
            kod = ky.ana(list(argv))
        return kod, cikti.getvalue()

    def test_sureyi_ac_yeni_son_gun_yazar(self):
        i = self.klip("a")
        self.manifest(a={"tur": "klip", "buyuk": {"oto_son_epoch": 5.0}})
        kod, cikti = self.komut("sureyi-ac", i)
        self.assertEqual((kod, self.d(i)["buyuk"]["oto_son_epoch"]), (0, h.T0 + 3 * h.GUN))
        self.assertIn(i, cikti)

    def test_sureyi_ac_bilinmeyen_klipte_hata_verir_kayit_acmaz(self):
        self.manifest(a={"tur": "klip"})
        kod, cikti = self.komut("sureyi-ac", "yok-1")
        self.assertEqual((kod, self.d("yok-1")), (1, None))
        self.assertIn("HATA yok-1", cikti)

    def test_yeniden_degerlendir_ve_serbest_birak_ayni_islem_kayda_gecer(self):      # T6
        i = self.klip("a")
        for tur, ad in enumerate(self.ADLAR[1:], 1):
            kod, cikti = self.komut(ad, i)
            g = h.bs.oku(self.vd)["gecmis"][-1]
            self.assertEqual((kod, g["clip"], g["tur"], g["neden"]), (0, i, tur, ad))
            self.assertIn(f"{i}: yeni tur {tur}", cikti)

    def test_canli_talep_varken_yeni_tur_reddedilir(self):
        with mock.patch.object(kbh, "yeni_tur", lambda *a, **k: None):
            kod, cikti = self.komut("serbest-birak", "k-1")
        self.assertEqual(kod, 1)
        self.assertIn("HATA k-1: klip şu an işleniyor", cikti)

    def test_kucuk_modda_sahip_komutlari_yoktur(self):
        i = self.klip("a")
        self.manifest(a={"tur": "klip", "buyuk": {"oto_son_epoch": 5.0}})
        with mock.patch.object(bm, "komixi_etkin_mi", lambda *a, **k: False):
            for ad in self.ADLAR:
                kod, cikti = self.komut(ad, i)
                self.assertEqual(kod, 1, ad)
                self.assertIn("yalnız büyük modda", cikti)
        self.assertEqual((self.d(i)["buyuk"], h.bs.oku(self.vd)["gecmis"]), ({"oto_son_epoch": 5.0}, []))

    def test_baska_manifest_yolu_reddedilir(self):
        i = self.klip("a")
        self.manifest(a={"tur": "klip", "buyuk": {"oto_son_epoch": 5.0}})
        for ad in self.ADLAR:
            kod, cikti = self.komut("--manifest", str(self.tmp / "baska.json"), ad, i)
            self.assertEqual(kod, 1, ad)
            self.assertIn("büyük modda --manifest", cikti)
        self.assertEqual((self.d(i)["buyuk"], h.bs.oku(self.vd)["gecmis"]), ({"oto_son_epoch": 5.0}, []))
