"""Item 10: the private-upload step runs several times in one round. Daily, per-run and per-streamer limits must hold
across those calls. Real selector + real big-model line; model, server, git and GitHub are fakes; no network."""
from __future__ import annotations

import contextlib
import copy
import datetime
import io
import json
import pathlib
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

KOK = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(KOK / "tools"))
sys.path.insert(0, str(KOK / "tests"))

import klip_kilit as kk  # noqa: E402
import klip_manifest as km  # noqa: E402
import klip_yayin as ky  # noqa: E402
import test_v4_e as te  # noqa: E402


class AraYukleme(te._Erken):
    def setUp(self):
        super().setUp()
        self.b_ayar = copy.deepcopy(self.b_ayar)
        self.sinir(gizli_gunluk_en_fazla=4, gizli_calisma_basina_en_fazla=3, komixi_gunluk_toplam=8,
                   otomatik_yayinci_basina=6)
        self.kayit, self.turlar, self.tur_sonucu, self.sonuc = {}, [], "success", {}
        asil = ky.komut_yukle

        def yukle(args):
            def kos(ff, *arg):
                pathlib.Path(arg[-1]).write_bytes(b"turev:" + pathlib.Path(arg[-1]).name.encode())
            with mock.patch.object(km, "SshUzak", lambda hedef: self.uzak), mock.patch.object(ky, "ffmpeg_kos", kos), \
                    mock.patch.object(ky.yk, "ffmpeg_bul", lambda: "ffmpeg"), \
                    mock.patch.object(ky, "sure_olc", lambda ff, y: 40.0):
                return asil(args)

        for ad, yeni in {"komut_yukle": yukle, "gonderilenler_oku": lambda: copy.deepcopy(self.kayit),
                         "manifesti_gonder": lambda yol, mesaj: False, "paylasim_turu_baslat": self.github,
                         "paylasim_turu_bekle": lambda tid, dk: self.tur_sonucu, "paylasim_turu_satirlari": lambda tid: [],
                         "telegram_gonder": lambda metin: True}.items():
            y = mock.patch.object(ky, ad, yeni)
            y.start()
            self.addCleanup(y.stop)

    def sinir(self, **ek):
        self.b_ayar.setdefault("klip", {}).update(ek)

    def github(self):
        """Like Actions: takes the waiting clips up to its own per-run and daily limit and writes only the REMOTE record
        (the local manifest learns the link later)."""
        k = self.b_ayar["klip"]
        yuklu = {v["id"] for v in self.kayit.values()}
        hak = min(k["gizli_calisma_basina_en_fazla"], k["gizli_gunluk_en_fazla"] - len(yuklu))
        bekleyen = [i for i in ky.otomatik_bekleyenler(ky.ks.yukle(self.myol)) if i not in yuklu][:max(0, hak)]
        self.turlar.append(bekleyen)
        simdi = datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")
        for i in bekleyen if self.tur_sonucu == "success" else ():
            self.kayit[f"{i}|klip|youtube|short"] = {
                "id": i, "sosyal_tur": "klip", "hesap": "klip", "platform": "youtube", "bicim": "short", "durum": "tamam",
                "zaman": simdi, "gizli": True, "kimlik": f"K{len(self.kayit):010d}"}
        return 77

    def adim(self, *arg):
        cikti = io.StringIO()
        with contextlib.redirect_stdout(cikti):
            kod = ky.ana(["otomatik-gizli", *arg], sonuc=self.sonuc)
        self.cikti = cikti.getvalue()
        self.assertEqual(kod, int(self.sonuc.get("tur_sonucu") == "timed_out"), self.cikti)
        return self.sonuc.get("gizli_yuklenen")

    def test_gunluk_ve_calisma_basina_sinir_cagrilar_arasinda_tutar(self):
        self.klip("a"), self.klip("b")
        self.assertEqual((self.adim("--ara"), [len(t) for t in self.turlar]), (2, [2]))
        iki = [self.klip("c"), self.klip("d")]
        self.assertEqual((self.adim("--ara"), [len(t) for t in self.turlar]), (3, [2, 1]))      # one slot left of three
        self.assertEqual(sorted(map(self.sn, iki)), ["ONAY_GEREK", "YAYINDA"])                  # both judged, one uploaded
        self.assertEqual((self.adim("--ara"), len(self.turlar)), (3, 2))
        self.assertEqual((self.adim(), len(self.turlar)), (3, 2))                               # last step: the limit still holds
        self.assertEqual(len(ky.otomatik_bekleyenler(ky.ks.yukle(self.myol))) - 3, 1)           # only the daily fourth approved
        self.sonuc = {}                                                                         # next round
        self.assertEqual((self.adim("--ara"), len(self.kayit)), (1, 4))
        self.sonuc = {}
        self.adim()
        self.assertEqual((len(self.kayit), [len(t) for t in self.turlar]), (4, [2, 1, 1]))      # daily four; no empty run

    def test_yuklenen_klip_yerel_kayitta_baglantisiz_olsa_da_yeniden_beklemez(self):
        self.klip("a")
        self.adim("--ara")
        self.adim("--ara")
        self.adim()
        self.assertEqual((len(self.turlar), self.sonuc["gizli_yuklenen"], self.sonuc["uygun"]), (1, 1, 0))

    def test_yayinci_siniri_turun_butun_cagrilarinda_ortaktir(self):
        self.sinir(otomatik_yayinci_basina=1)
        self.klip("a")
        self.adim("--ara")
        b = self.klip("b")
        self.adim("--ara")
        self.adim()
        self.assertEqual((len(self.kayit), self.sn(b)), (1, "ONAY_GEREK"))

    def test_eski_klip_yeniden_incelemesi_yalniz_son_cagrida_ve_uc_tane(self):
        eski = {"tur": "klip", "otomatik": True, "kalite": {"surum": 3, "onay": True, "puan": 6}}
        for ad in "abcde":
            self.klip(ad)
        self.manifest(**{ad: {**eski, "paket": f"cikti/{te.KLASOR}/{ad}.json"} for ad in "abcde"})
        self.adim("--ara")
        self.adim("--ara")
        self.assertEqual((self.cagrilar, self.turlar), ([], []))
        self.adim()
        self.assertEqual(self.cagrilar.count("gemini"), 3)

    def test_sonucu_bilinmeyen_github_turunun_hakki_harcanmis_sayilir(self):
        self.tur_sonucu = None                                                                  # wait timed out: still running
        for ad in "abc":
            self.klip(ad)
        self.adim("--ara")
        self.klip("d")
        self.adim("--ara")
        self.adim()
        self.assertEqual([len(t) for t in self.turlar], [3])

    def test_sirada_yenisiyle_degisen_github_turu_hata_sayilmaz(self):
        """GitHub keeps one waiting run per group: a newer one cancels ours before it starts and uploads the same clips."""
        for isler, kod, sonuc in (([], 0, None), ([{"name": "paylas", "steps": []}], 0, None),
                                  ([{"name": "paylas", "steps": [{"name": "Set up job"}]}], 1, "cancelled"),
                                  (None, 1, "cancelled")):
            with self.subTest(isler=isler):
                self.tur_sonucu, self.sonuc, self.turlar[:] = "cancelled", {}, []
                self.klip("a")
                cevap = "" if isler is None else json.dumps({"jobs": isler})
                with mock.patch.object(ky, "_gh", lambda *a, **k: mock.Mock(returncode=0, stdout=cevap)), \
                        contextlib.redirect_stdout(io.StringIO()):
                    self.assertEqual(ky.ana(["otomatik-gizli", "--ara"], sonuc=self.sonuc), kod)
                self.assertEqual((len(self.turlar), self.sonuc["tur_sonucu"]), (1, sonuc))
                self.assertEqual(self.sonuc["belirsiz"], 0 if kod else 1)       # the newer run may still use our share

    def test_kilit_doluysa_sonuc_calismadi_der(self):
        self.klip("a")
        with kk.Kilit(self.dizin, "başka iş"):
            self.adim("--ara")
        self.assertNotIn("tur_sonucu", self.sonuc)
        self.adim("--ara")
        self.assertEqual((self.sonuc["tur_sonucu"], self.sonuc["gizli_yuklenen"]), ("success", 1))
        with kk.Kilit(self.dizin, "başka iş"):
            self.adim()
        self.assertNotIn("tur_sonucu", self.sonuc)                                              # stale success must not stay


class TurKimligi(unittest.TestCase):
    """`gh workflow run` gives no run id here, so it is looked up; every caller must find its own run."""

    def setUp(self):
        self.turlar, self.kilit, self.liste_bozuk, self.gecikme, self.liste_asili = [], threading.Lock(), 0, 0, 0
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        for ad, yeni in {"_gh": self.gh, "_uyu": lambda sn: time.sleep(.05), "KOK": pathlib.Path(self.tmp.name)}.items():
            y = mock.patch.object(ky, ad, yeni)
            y.start()
            self.addCleanup(y.stop)

    def gh(self, *arg, **kw):
        with self.kilit:
            if arg[:2] == ("workflow", "run"):
                self.turlar.insert(0, {"databaseId": 100 + len(self.turlar), "createdAt":
                                       datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                                       "acan": threading.get_ident(), "gizli_kalan": self.gecikme})
                return mock.Mock(returncode=0, stdout="")
            if self.liste_asili:
                self.liste_asili -= 1
                self.sureler.append(kw.get("zaman_asimi", ky.GITHUB_ISLEM_ZAMAN_ASIMI))
                raise subprocess.TimeoutExpired("gh", 1)
            if self.liste_bozuk:
                self.liste_bozuk -= 1
                return mock.Mock(returncode=1, stdout="")
            gorunen = [t for t in self.turlar if not t["gizli_kalan"]]
            for t in self.turlar:
                t["gizli_kalan"] = max(0, t["gizli_kalan"] - 1)
            return mock.Mock(returncode=0, stdout=json.dumps(gorunen[:5]))

    def test_az_once_baslatilan_baskasinin_turu_alinmaz(self):
        self.gh("workflow", "run")
        self.gecikme = 2                                                                        # GitHub lists a new run late
        self.assertEqual(ky.paylasim_turu_baslat(), 101)
        self.gecikme, self.liste_bozuk = 0, 1                                                   # unknown list: time rule as before
        self.assertEqual(ky.paylasim_turu_baslat(), 102)

    def test_liste_asili_kalirsa_tur_yine_baslar(self):
        self.sureler, self.liste_asili = [], 2                                                  # before the dispatch and once after
        self.assertEqual(ky.paylasim_turu_baslat(), 100)
        self.liste_asili = 99
        self.assertIsNone(ky.paylasim_turu_baslat())                                            # only the run id is lost
        self.assertEqual(len(self.turlar), 2)
        self.assertLess(sum(self.sureler[2:]) + 60, ky.GONDERIM_BEKLE_SN)                       # the next in the queue still waits

    def test_ayni_anda_baslatan_iki_tur_kendi_turunu_bulur(self):
        bulunan, bas = {}, threading.Barrier(2)

        def baslat():
            bas.wait()
            bulunan[threading.get_ident()] = ky.paylasim_turu_baslat()
        isler = [threading.Thread(target=baslat) for _ in range(2)]
        [i.start() for i in isler], [i.join() for i in isler]
        self.assertEqual(bulunan, {t["acan"]: t["databaseId"] for t in self.turlar})


if __name__ == "__main__":
    unittest.main()
