"""Round-two regressions: exercise durable boundaries, not source spelling."""
from unittest import mock

import test_v4_duz as z
import test_v4_h as h
import test_v4_xm as x
import json
import contextlib
import os
import tempfile
from pathlib import Path

bs, bh = z.bs_, z.kbh_


class StageCompletion(z.AE06AsamaDiskDolu):
    def restart(self, calls):
        k = bh._Kos({"id": "c"}, self.A, self.ort, {}, {}, bh._depo_oku(self.ort, "c"), False)

        def work(*_):
            calls.append(self.saat.t)
            return bs.Sonuc.tamam(({"video": True}, None, [self.A.sha256]))
        return bh._asama(k, "asama", work)

    def test_crash_before_attempt_completion_never_reuses_provisional_result(self):
        calls = []
        with mock.patch.object(bs, "deneme_bitir", side_effect=SystemExit("interrupted")):
            with self.assertRaises(SystemExit):
                self.kos(calls)
        self.saat.t += 1000
        result = self.restart(calls)
        self.assertIsNot(result.durum, bs.Durum.TAMAM)
        self.assertEqual(len(calls), 1)
        self.assertNotIn("asama", bh._depo_oku(self.ort, "c"))

    def test_expiry_and_failed_rollback_never_reuses_provisional_result(self):
        calls = []
        original = bh._depo_yaz

        def delayed(*args):
            original(*args)
            self.saat.t += 901
        with mock.patch.object(bh, "_depo_yaz", delayed), mock.patch.object(
                bh, "_depo_geri", side_effect=PermissionError("reader busy")):
            self.assertIsNot(self.kos(calls).durum, bs.Durum.TAMAM)
        self.assertIsNot(self.restart(calls).durum, bs.Durum.TAMAM)
        self.assertNotIn("asama", bh._depo_oku(self.ort, "c"))

    def test_unverifiable_success_is_counted_and_backed_off(self):
        calls = []
        with mock.patch.object(bs, "talep_canli", return_value=False):
            for _ in range(10):
                self.assertIsNot(self.kos(calls).durum, bs.Durum.TAMAM)
        self.assertEqual(len(calls), 1)
        self.assertEqual(self.kayit()["sayi"], 1)
        self.assertEqual(self.kayit()["sonraki_epoch"], self.T + 900)

    def test_completed_attempt_is_reused_without_new_work(self):
        calls = []
        self.assertIs(self.kos(calls).durum, bs.Durum.TAMAM)
        self.assertIs(self.restart(calls).durum, bs.Durum.TAMAM)
        self.assertEqual(len(calls), 1)


# The fixture's existing tests belong to its own module.
for _name in z.AE06AsamaDiskDolu.__dict__:
    if _name.startswith("test_") and _name not in StageCompletion.__dict__:
        setattr(StageCompletion, _name, None)


class Deadline(h._Uretim):
    def test_whole_tracking_block_loss_never_reopens_expired_clip(self):
        self.olumlu()
        self.dsinif()
        self.assertEqual(self.dsinif(h.SON + 60), "SURESI_DOLDU")
        h.km.guncelle("klip-1", lambda e: (dict((k, v) for k, v in e.items() if k != "buyuk"), None), yol=self.myol)
        self.assertEqual(self.dsinif(h.SON + 60), "SURESI_DOLDU")
        self.assertIsNot(self.onayla(False, h.SON + 60).durum, bs.Durum.TAMAM)

    def test_deadline_change_under_approval_lock_prevents_automatic_approval(self):
        self.olumlu()
        self.dsinif()
        original = h.km.guncelle

        def changed(*args, **kwargs):
            original("klip-1", lambda e: ({**e, "buyuk": {**e["buyuk"], "oto_son_epoch": 1}}, None), yol=self.myol)
            return original(*args, **kwargs)
        with mock.patch.object(h.km, "guncelle", changed):
            self.assertIsNot(self.onayla(False).durum, bs.Durum.TAMAM)

    def test_missing_deadline_recovers_exact_original_future_window(self):
        self.olumlu()
        self.dsinif()
        h.km.guncelle("klip-1", lambda e: ({**e, "buyuk": {}}, None), yol=self.myol)
        o = self.o
        self.assertEqual(bh._kayip_son_gun(o, self.ort()), h.SON)


for _name in dir(h._Uretim):
    if _name.startswith("test_") and _name not in Deadline.__dict__:
        setattr(Deadline, _name, None)


class Sender(x._Gonderici):
    def test_durable_claim_precedes_return_to_sender(self):
        record = {"id": "k4", "durum": "niyet", "onay_nesil": 1}
        self.assertTrue(x.sy._sahiplen(self.kayit, {}, [x.K], record))
        self.assertEqual(self.kayitlar().get(x.K), record)

    def test_durable_claim_precedes_first_network_byte(self):
        self.klip_yaz({"k4": self.oge()})
        ag = x.OturumAg()
        seen = []
        ag.acilis_kancasi = lambda: seen.append(self.kayitlar().get(x.K, {}))
        self.assertEqual(self.kos(ag)[0], 1)
        self.assertEqual(len(seen), 1)
        self.assertEqual(seen[0].get("durum"), "niyet")
        self.assertTrue(seen[0].get("onay_nesil"))

    def test_legacy_download_switch_flip_cannot_open_public_session(self):
        self.anahtar(x.KAPALI)
        self.klip_yaz({"k4": x.f.kucuk_oge(kimlik="k4", hesap="klip")})
        ag = x.OturumAg()
        def download(*_):
            self.anahtar(x.ACIK)
            return x.BAYT
        ag.indir = download
        self.assertEqual(self.kos(ag)[0], 0)
        self.assertEqual(ag.govdeler, [])
        self.assertEqual(sum(ag.oturumlar.values()), 0)

    def test_legacy_query_switch_flip_cannot_resume_bytes(self):
        self.anahtar(x.KAPALI)
        self.klip_yaz({"k4": x.f.kucuk_oge(kimlik="k4", hesap="klip")})
        self.niyet_yaz(self.oge(), gizli=False, onay_nesil=None)
        ag, original = x.OturumAg(), x.sy.yt_oturum_sorgu
        def query(*args):
            value = original(*args)
            self.anahtar(x.ACIK)
            return value
        with mock.patch.object(x.sy, "yt_oturum_sorgu", query):
            self.kos(ag, klip_yalniz=set())
        self.assertEqual(sum(ag.oturumlar.values()), 0)
        self.assertEqual(ag.govdeler, [])
        # OFF = origin/main (5f1590a48d): the half-open record is scrubbed to manual review, never queried or resumed
        self.assertEqual(self.kayitlar()[x.K]["durum"], "elle_bak")

    def test_disabled_instagram_recovery_never_publishes(self):
        self.klip_yaz({"k4": self.oge()})
        self.geri_cek()
        x.sy.kayit_yaz(self.kayit, {"k4|klip|instagram|reel": {
            "id": "k4", "dil": "klip", "hesap": "klip", "sosyal_tur": "klip", "durum": "niyet",
            "platform": "instagram", "bicim": "reel", "kapsayici": "old"}})
        with mock.patch.object(x.sy, "ig_durum", return_value="FINISHED") as status, mock.patch.object(
                x.sy, "ig_yayimla", return_value={"url": "https://example.invalid/ig"}) as publish:
            self.kos(x.OturumAg())
        self.assertEqual((status.call_count, publish.call_count), (0, 0))

    def test_target_disabled_at_link_lock_never_attaches_old_upload(self):
        self.klip_yaz({"k4": self.oge()})
        original = x.km.baglanti_yaz
        def link(*args, **kwargs):
            x.km.guncelle("k4", lambda e: ({**e, "platformlar": {"youtube": False, "instagram": False}}, None), yol=self.klip)
            return original(*args, **kwargs)
        with mock.patch.object(x.km, "baglanti_yaz", link):
            self.assertEqual(self.kos(x.OturumAg())[0], 0)
        self.assertNotIn("youtube", self.k4())

    def test_unknown_switch_at_completion_holds_known_url_without_duplicate(self):
        self.klip_yaz({"k4": self.oge()})
        ag = x.OturumAg()
        ag.yukleme_kancasi = lambda: self.ayar_yolu.write_bytes(b"{")
        self.kos(ag)
        rec = self.kayitlar()[x.K]
        self.assertEqual(rec["durum"], "niyet")
        self.assertIn("YT-yeni1", rec.get("bekleyen_url", ""))
        self.anahtar(x.ACIK)
        ag.yukleme_kancasi = None
        self.kos(ag)
        self.assertEqual(len(ag.govdeler), 1)
        self.assertIn("YT-yeni1", self.k4().get("youtube", ""))

    def test_active_owner_cannot_be_recovered_by_another_sender(self):
        self.klip_yaz({"k4": self.oge()})
        outer, inner = x.OturumAg(), x.OturumAg()
        outer.acilis_kancasi = lambda: self.kos(inner)
        self.assertEqual(self.kos(outer)[0], 1)
        self.assertEqual((inner.govdeler, inner.sorgular, inner.oturumlar), ([], [], {}))

    def test_unrelated_ledger_write_during_download_survives_completion(self):
        self.klip_yaz({"k4": self.oge()})
        ag = x.OturumAg()
        def download(*_):
            x.sy.kayit_yaz(self.kayit, {"other|klip|youtube|short": {"durum": "tamam", "id": "other"}})
            return x.BAYT
        ag.indir = download
        self.assertEqual(self.kos(ag)[0], 1)
        self.assertIn("other|klip|youtube|short", self.kayitlar())

    def test_failed_orphan_receipt_blocks_replacement_by_next_generation(self):
        self.niyet_yaz(self.oge())
        second = x.yeniden_onay(self.oge())
        second["yayinda"]["onay_nesil"] = 2
        self.klip_yaz({"k4": second})
        ag = x.OturumAg()
        ag.sorgu_yaniti[x.ESKI] = (200, {}, json.dumps({"id": "YT9"}))
        with mock.patch.object(x.ks, "sahipsiz_yaz", return_value=False):
            self.assertEqual(self.kos(ag)[0], 0)
        self.assertEqual(self.kayitlar()[x.K]["sahipsiz_kaydi"]["url"], "https://www.youtube.com/shorts/YT9")
        self.kos(ag)
        self.assertIn("YT9", json.dumps(self.k4()["buyuk"]["sahipsiz_video"]))


class Cleanup(h.Temizlik):
    def test_cleanup_fences_all_reference_writers_through_deletion(self):
        sha = self.girdi("old")
        self.yaz({"id1": {"tur": "klip"}})
        original = h.ba.temizle
        observed = []
        def inspect(*args, **kwargs):
            for path in (h.kbh._liste_yol(self.ort(h.GEC)), h.bs._yol(self.vd)):
                try:
                    with h.kbh.bm_depo.kilit(h.kbh.bm_depo.kilit_yolu(path), 0.01):
                        observed.append(False)
                except h.kbh.bm_depo.KilitAlinamadi:
                    observed.append(True)
            return original(*args, **kwargs)
        with mock.patch.object(h.ba, "temizle", inspect):
            self.temizle()
        self.assertEqual(observed, [True, True])

    def test_old_generation_link_does_not_hide_current_generation_reference(self):
        sha = self.girdi("old")
        self.yaz({"id1": {"tur": "klip", "youtube": "https://youtu.be/old",
                          "buyuk": {"baglanti_nesil": 1}, "onay": {"nesil": 2, "medya_sha256": sha}}})
        self.temizle()
        self.assertTrue(self.var(sha))

for _name in dir(h.Temizlik):
    if _name.startswith("test_") and _name not in Cleanup.__dict__:
        setattr(Cleanup, _name, None)


class Transport(z.AE10DefterNesil):
    def test_manifest_read_failure_never_pushes_terminal_ledger(self):
        o, pc, ci = self.kur('{"buyuk_model":{"komixi_etkin":true}}\n')
        self.pc_degis(pc, "diger", lambda e: ({**e, "sure": 41.0}, True))
        original = z.dg._git
        def fail(repo, *args):
            if args[0] == "show" and args[1].endswith(":" + z.dg.KLIP):
                raise z.dg.GitHatasi("read denied")
            return original(repo, *args)
        with mock.patch.object(z.dg, "_git", fail):
            self.assertEqual(z.dg.gonder(ci, "read"), 1)
        self.assertNotIn("yt|k4", json.loads(self.g(o, "show", "main:" + z.dg.DEFTER)))

    def test_semantic_write_failure_preserves_original_backup(self):
        o, pc, ci = self.kur('{"buyuk_model":{"komixi_etkin":true}}\n')
        self.pc_degis(pc, "diger", lambda e: ({**e, "sure": 41.0}, True))
        original = self.g(ci, "rev-parse", "HEAD")
        with mock.patch.object(x.km, "_bagla", return_value=False):
            self.assertEqual(z.dg.gonder(ci, "write"), 1)
        self.assertNotIn("yt|k4", json.loads(self.g(o, "show", "main:" + z.dg.DEFTER)))
        self.assertEqual(self.g(o, "rev-parse", "sosyal-defter-bekleyen/write"), original)

    def test_amend_failure_reconstructs_original_before_retry(self):
        o, pc, ci = self.kur('{"buyuk_model":{"komixi_etkin":true}}\n')
        self.pc_degis(pc, "diger", lambda e: ({**e, "sure": 41.0}, True))
        original, hit = z.dg._git, []
        def fail(repo, *args):
            if args[0] == "commit" and "--amend" in args and not hit:
                hit.append(True)
                raise z.dg.GitHatasi("amend failure")
            return original(repo, *args)
        with mock.patch.object(z.dg, "_git", fail):
            self.assertEqual(z.dg.gonder(ci, "amend"), 0)
        self.assertEqual(self.ana(o)["ogeler"]["k4"].get("youtube"), self.URL)

    def test_backup_recovery_restores_link_and_newer_generation(self):
        o, pc, ci = self.kur('{"buyuk_model":{"komixi_etkin":true}}\n')
        (pc / z.dg.DEFTER).write_text('{"other":{"durum":"tamam"}}\n', encoding="utf-8")
        self.g(pc, "commit", "-qam", "other ledger"); self.g(pc, "push", "-q", "origin", "main")
        self.assertEqual(z.dg.gonder(ci, "recover"), 1)
        self.assertEqual(z.dg.uzlas(pc), 0)
        self.assertEqual(self.ana(o)["ogeler"]["k4"].get("youtube"), self.URL)
        main = {"k": {"durum": "tamam", "onay_nesil": 1}}
        self.assertTrue(z.dg.defter_birlestir(main, {"k": {"durum": "tamam", "onay_nesil": 2}}, buyuk=True))
        self.assertEqual(main["k"]["onay_nesil"], 2)

    def test_orphan_write_is_mandatory(self):
        o, pc, ci = self.kur('{"buyuk_model":{"komixi_etkin":true}}\n')
        note = {"url": self.URL, "onay_nesil": 1}
        with mock.patch.object(x.km, "sahipsiz_yaz", return_value=False):
            with self.assertRaises(z.dg.GitHatasi):
                z.dg._yeniden_uygula(ci / z.dg.KLIP, [("sahipsiz", "k4", note)])

for _name in dir(z.AE10DefterNesil):
    if _name.startswith("test_") and _name not in Transport.__dict__:
        setattr(Transport, _name, None)

class PanelTransport(Transport):
    def test_panel_retry_preserves_owner_edit_and_concurrent_remote_edit(self):
        import klip_yayin as ky
        origin, pc, ci = self.kur('{"buyuk_model":{"komixi_etkin":true}}\n')
        x.km.guncelle("k4", lambda e: ({**e, "etiket": "owner edit"}, True), yol=ci / z.dg.KLIP)
        original, pushes = ky._git, []
        def race(*args, **kwargs):
            if args[0] == "push" and not pushes:
                pushes.append(1)
                self.pc_degis(pc, "diger", lambda e: ({**e, "sure": 43.0}, True))
            return original(*args, **kwargs)
        dg_original = z.dg._git
        def dg_race(repo, *args):
            if args[0] == "push" and not pushes:
                pushes.append(1)
                self.pc_degis(pc, "diger", lambda e: ({**e, "sure": 43.0}, True))
            return dg_original(repo, *args)
        with mock.patch.object(ky, "KOK", ci), mock.patch.object(ky, "_git", race), mock.patch.object(z.dg, "_git", dg_race):
            self.assertTrue(ky.manifesti_gonder(ci / z.dg.KLIP, "owner edit"))
        m = self.ana(origin)["ogeler"]
        self.assertEqual(m["k4"]["etiket"], "owner edit")
        self.assertEqual(m["diger"]["sure"], 43.0)
        self.assertEqual(m["k4"]["youtube"], self.URL)

for _name in dir(Transport):
    if _name.startswith("test_") and _name not in PanelTransport.__dict__:
        setattr(PanelTransport, _name, None)
