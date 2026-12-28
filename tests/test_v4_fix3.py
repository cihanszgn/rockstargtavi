"""Round-three regressions (HEYET-3): CI-shaped git transport, panel transport, deadline evidence, switch snapshot."""
import json
import subprocess as _sp
from unittest import mock

import test_v4_duz as z
import test_v4_h as h
import test_v4_xm as x

dg, km, ko, fx = z.dg, x.km, z.ko, z.fx_
ON = '{"buyuk_model":{"komixi_etkin":true}}\n'


def _disable_inherited(cls, base):
    for name in dir(base):
        if name.startswith("test_") and name not in cls.__dict__:
            setattr(cls, name, None)


class Reconcile(z.AE10DefterNesil):
    """`uzlas` must not depend on history the CI checkout does not have, and must not rewrite what main already knows."""

    def clone(self, origin, name, depth=0):
        d = self.tmp / name
        _sp.run(["git", "-c", "core.autocrlf=false", "clone", "-q", *(["--depth", str(depth)] if depth else []),
                 origin.as_uri(), str(d)], check=True, capture_output=True)
        for k, v in (("core.autocrlf", "false"), ("user.name", "c"), ("user.email", "c@x"), ("commit.gpgsign", "false")):
            self.g(d, "config", k, v)
        return d

    def backup(self, ci, name="r1"):
        self.g(ci, "push", "-q", "origin", "HEAD:refs/heads/" + dg.YEDEK_ON + name)   # what gonder() does on failure

    def test_mismatched_backup_tag_is_retained_only_as_an_orphan(self):
        o, pc, ci = self.kur(ON)
        m = km.oku(ci / dg.KLIP)
        m["ogeler"]["k4"]["buyuk"]["baglanti_nesil"] = 7
        km.tam_yaz(m, ci / dg.KLIP)
        self.g(ci, "commit", "-qam", "wrong generation")
        self.backup(ci)
        self.assertEqual(dg.uzlas(pc), 0, self.notlar)
        e = self.ana(o)["ogeler"]["k4"]
        self.assertFalse(e.get("youtube"))
        self.assertEqual(e["buyuk"]["sahipsiz_video"][0]["url"], self.URL)
        self.assertEqual(e["buyuk"]["sahipsiz_video"][0]["onay_nesil"], 7)

    def test_deleted_clip_does_not_block_immutable_backup_replay(self):
        o, pc, ci = self.kur(ON)
        self.g(ci, "push", "-q", "origin", "main")
        self.backup(ci)
        self.g(pc, "pull", "-q", "origin", "main")
        m = km.oku(pc / dg.KLIP)
        del m["ogeler"]["k4"]
        km.tam_yaz(m, pc / dg.KLIP)
        self.g(pc, "commit", "-qam", "remove")
        self.g(pc, "push", "-q", "origin", "main")
        head = self.g(o, "rev-parse", "main")
        for i in range(2):
            self.assertEqual(dg.uzlas(self.clone(o, f"run{i}", 1)), 0, self.notlar)
            self.assertEqual(self.g(o, "rev-parse", "main"), head)
            self.assertNotIn("k4", self.ana(o)["ogeler"])
            self.assertIn(self.URL, self.g(o, "show", "main:" + dg.DEFTER))

    def _shallow(self, ayar):
        o, pc, ci = self.kur(ayar)
        self.backup(ci)
        self.pc_degis(pc, "diger", lambda e: ({**e, "sure": 41.0}, True))
        runs = [dg.uzlas(self.clone(o, f"run{i}", depth=1)) for i in range(3)]
        self.assertEqual(runs, [0, 0, 0], self.notlar)
        self.assertEqual(self.ana(o)["ogeler"]["k4"].get("youtube"), self.URL)
        self.assertEqual(self.ana(o)["ogeler"]["diger"].get("sure"), 41.0)
        self.assertEqual(self.notlar, [])

    def test_depth_one_checkout_reconciles_after_main_advanced(self):  # F3-01
        self._shallow(ON)

    def test_depth_one_checkout_reconciles_with_unreadable_switch(self):  # F3-01 (switch unreadable -> big transport)
        self._shallow('{"buyuk_model":')

    def test_reconcile_is_idempotent_after_reapproval(self):  # F3-04
        o, pc, ci = self.kur(ON)
        self.backup(ci)
        self.assertEqual(dg.uzlas(self.clone(o, "run1")), 0)
        self.assertEqual(self.ana(o)["ogeler"]["k4"].get("youtube"), self.URL)
        self.g(pc, "pull", "-q", "origin", "main")
        self.pc_degis(pc, "k4", self.yeniden_onay)
        commits = self.g(o, "rev-list", "--count", "main")
        for i in range(2, 5):
            self.assertEqual(dg.uzlas(self.clone(o, f"run{i}")), 0)
        k4 = self.ana(o)["ogeler"]["k4"]
        self.assertEqual(self.notlar, [])
        self.assertEqual((k4.get("buyuk") or {}).get("sahipsiz_video") or [], [])
        self.assertEqual(self.g(o, "rev-list", "--count", "main"), commits)

    def test_off_era_backup_never_replaces_newer_intent_bound_link(self):  # HEYET-3 Opus F2
        o, pc, ci = self.kur(ON)
        old = "https://www.youtube.com/shorts/YT-offera"
        new = "https://www.youtube.com/shorts/YT-gen2"
        b = self.clone(o, "offera")
        km.guncelle("k4", lambda e: ({**e, "youtube": old}, True), yol=b / dg.KLIP)
        self.g(b, "commit", "-qam", "off-era"); self.backup(b, "offera")
        self.g(pc, "pull", "-q", "origin", "main")
        k4 = json.loads((pc / dg.KLIP).read_text(encoding="utf-8"))["ogeler"]["k4"]
        self.assertIs(km._bagla(pc / dg.KLIP, "k4", "youtube", new, ko.niyet_kimligi(k4)), True)
        self.g(pc, "commit", "-qam", "gen2 link"); self.g(pc, "push", "-q", "origin", "main")
        for i in range(2):
            self.assertEqual(dg.uzlas(self.clone(o, f"ci-run{i}")), 0)
        k4 = self.ana(o)["ogeler"]["k4"]
        self.assertEqual(k4.get("youtube"), new)
        self.assertEqual([s.get("url") for s in k4["buyuk"].get("sahipsiz_video") or []], [old])
        self.assertEqual(len(self.notlar), 1)
        self.assertIn(old, self.notlar[0])

    def test_off_era_backup_binds_when_main_has_no_link_under_same_approval(self):
        o, pc, ci = self.kur(ON)
        old = "https://www.youtube.com/shorts/YT-offera"
        b = self.clone(o, "offera")
        km.guncelle("k4", lambda e: ({**e, "youtube": old}, True), yol=b / dg.KLIP)
        self.g(b, "commit", "-qam", "off-era"); self.backup(b, "offera")
        self.assertEqual(dg.uzlas(self.clone(o, "ci-run")), 0)
        self.assertEqual(self.ana(o)["ogeler"]["k4"].get("youtube"), old)
        self.assertEqual(self.notlar, [])

    def test_link_already_in_history_is_not_reported_as_orphan(self):  # Opus open note
        o, pc, ci = self.kur(ON)
        self.backup(ci)
        self.assertEqual(dg.uzlas(self.clone(o, "run1")), 0)
        self.g(pc, "pull", "-q", "origin", "main")

        def relink(e):
            e = dict(e)
            b = dict(e.get("buyuk") or {})
            b["eski_baglanti"] = [{"alan": "youtube", "url": e.pop("youtube"), "nesil": b.get("baglanti_nesil")}]
            e["buyuk"], e["onay"] = b, {**e["onay"], "nesil": 2}
            return e, True
        self.pc_degis(pc, "k4", relink)
        self.assertEqual(dg.uzlas(self.clone(o, "run2")), 0)
        k4 = self.ana(o)["ogeler"]["k4"]
        self.assertIsNone(k4.get("youtube"))
        self.assertEqual((k4.get("buyuk") or {}).get("sahipsiz_video") or [], [])
        self.assertEqual(self.notlar, [])


_disable_inherited(Reconcile, z.AE10DefterNesil)


class PanelTransport(z.AE10DefterNesil):
    """Big-mode panel push: a same-leaf conflict is resolved once (safety fields win, otherwise main wins and the
    local edit is reported and kept on a ref), never retried, never left in the branch; an unrelated dirty tracked
    file in the owner's checkout neither blocks the push nor gets touched."""

    def setUp(self):
        super().setUp()
        self.slept = []
        p = mock.patch.object(dg, "BEKLEMELER", (5, 10, 20, 30, 45)); p.start(); self.addCleanup(p.stop)
        p = mock.patch.object(dg.time, "sleep", self.slept.append); p.start(); self.addCleanup(p.stop)

    def local(self, pc, oid, fn, msg="panel"):
        km.guncelle(oid, fn, yol=pc / dg.KLIP)
        self.g(pc, "add", dg.KLIP); self.g(pc, "commit", "-qm", msg)

    def remote(self, o, oid, fn):
        d = self.tmp / f"r{len(list(self.tmp.iterdir()))}"
        _sp.run(["git", "-c", "core.autocrlf=false", "clone", "-q", o.as_uri(), str(d)], check=True, capture_output=True)
        for k, v in (("core.autocrlf", "false"), ("user.name", "c"), ("user.email", "c@x"), ("commit.gpgsign", "false")):
            self.g(d, "config", k, v)
        km.guncelle(oid, fn, yol=d / dg.KLIP)
        self.g(d, "add", dg.KLIP); self.g(d, "commit", "-qm", "remote"); self.g(d, "push", "-q", "origin", "main")

    @staticmethod
    def title(t):
        return lambda e: ({**e, "metin": {**(e.get("metin") or {}), "baslik": t}}, True)

    def ahead(self, pc):
        self.g(pc, "fetch", "-q", "origin", "main")
        return int(self.g(pc, "rev-list", "--count", "FETCH_HEAD..HEAD"))

    def test_same_leaf_conflict_keeps_main_value_without_retry_and_keeps_local_edit_recoverable(self):
        o, pc, _ = self.kur(ON)
        self.local(pc, "k4", self.title("PC title"))
        original = self.g(pc, "rev-parse", "HEAD")
        self.remote(o, "k4", self.title("Other title"))
        found = []
        self.assertEqual(dg._ana_dala_gonder_buyuk(pc, panel=True, cakisan=found), "")
        self.assertEqual(self.slept, [])
        self.assertEqual(self.ana(o)["ogeler"]["k4"]["metin"]["baslik"], "Other title")
        self.assertEqual([c[0] for c in found], [("ogeler", "k4", "metin", "baslik")])
        self.assertEqual(self.ahead(pc), 0)                       # nothing conflicting is left in the branch
        kept = self.g(pc, "for-each-ref", "--format=%(objectname)", "refs/klip-cakisma/")
        self.assertEqual(kept.split(), [original])                # the owner's edit stays recoverable
        self.assertIn("PC title", self.g(pc, "show", original + ":" + dg.KLIP))

    def test_later_unrelated_hold_reaches_main_after_a_conflict(self):
        o, pc, _ = self.kur(ON)
        self.local(pc, "k4", self.title("PC title"))
        self.remote(o, "k4", self.title("Other title"))
        dg._ana_dala_gonder_buyuk(pc, panel=True)
        self.local(pc, "diger", lambda e: ({**e, "beklet": True}, True))
        self.assertEqual(dg._ana_dala_gonder_buyuk(pc, panel=True), "")
        self.assertIs(self.ana(o)["ogeler"]["diger"].get("beklet"), True)
        self.assertEqual(self.slept, [])

    def test_approval_withdrawal_and_hold_win_over_a_concurrent_remote_edit(self):
        o, pc, _ = self.kur(ON)
        def drop(e):
            e = dict(e); e.pop("onay"); return e, True            # klip_yayin.onayi_dusur
        self.local(pc, "k4", drop)
        self.local(pc, "diger", lambda e: ({**e, "beklet": True}, True))
        self.remote(o, "k4", lambda e: ({**e, "onay": {**e["onay"], "ozet": "remote"}}, True))
        self.remote(o, "diger", lambda e: ({**e, "beklet": False}, True))
        found = []
        self.assertEqual(dg._ana_dala_gonder_buyuk(pc, panel=True, cakisan=found), "")
        main = self.ana(o)["ogeler"]
        self.assertNotIn("onay", main["k4"])
        self.assertIs(main["diger"]["beklet"], True)
        self.assertEqual(found, [])                               # the local safety edit was not dropped

    def test_withdrawal_after_an_earlier_conflict_reaches_main(self):
        o, pc, _ = self.kur(ON)
        self.local(pc, "diger", self.title("PC title"))
        self.remote(o, "diger", self.title("Other title"))
        dg._ana_dala_gonder_buyuk(pc, panel=True)
        def drop(e):
            e = dict(e); e.pop("onay"); return e, True
        self.local(pc, "k4", drop)
        self.assertEqual(dg._ana_dala_gonder_buyuk(pc, panel=True), "")
        self.assertNotIn("onay", self.ana(o)["ogeler"]["k4"])

    def test_remote_removed_item_is_not_recreated_by_a_local_leaf_edit(self):
        o, pc, _ = self.kur(ON)
        self.local(pc, "diger", lambda e: ({**e, "sure": 55.0}, True))
        d = self.tmp / "rm"
        _sp.run(["git", "-c", "core.autocrlf=false", "clone", "-q", o.as_uri(), str(d)], check=True, capture_output=True)
        for k, v in (("core.autocrlf", "false"), ("user.name", "c"), ("user.email", "c@x"), ("commit.gpgsign", "false")):
            self.g(d, "config", k, v)
        m = km.oku(d / dg.KLIP); del m["ogeler"]["diger"]; m["rev"] += 1; km._yaz(d / dg.KLIP, m)
        self.g(d, "commit", "-qam", "remove"); self.g(d, "push", "-q", "origin", "main")
        found = []
        self.assertEqual(dg._ana_dala_gonder_buyuk(pc, panel=True, cakisan=found), "")
        self.assertNotIn("diger", self.ana(o)["ogeler"])
        self.assertEqual([c[0] for c in found], [("ogeler", "diger", "sure")])

    def test_catchup_preserves_separate_index_and_disk_versions(self):
        o, pc, _ = self.kur(ON)
        self.local(pc, "k4", self.title("owner"))
        self.remote(o, "diger", lambda e: ({**e, "sure": 44}, True))
        p = pc / dg.DEFTER
        p.write_bytes(b'{"staged":1}')
        self.g(pc, "add", dg.DEFTER)
        staged = self.g(pc, "show", ":" + dg.DEFTER)
        p.write_bytes(b'{"unstaged":2}')
        self.assertEqual(dg._ana_dala_gonder_buyuk(pc, panel=True), "")
        self.assertEqual(self.g(pc, "show", ":" + dg.DEFTER), staged)
        self.assertEqual(p.read_bytes(), b'{"unstaged":2}')
        self.assertEqual(self.ana(o)["ogeler"]["k4"]["metin"]["baslik"], "owner")

    def test_unrelated_dirty_tracked_file_neither_blocks_nor_changes(self):
        o, pc, _ = self.kur(ON)
        self.local(pc, "k4", lambda e: ({**e, "beklet": True}, True))
        self.remote(o, "diger", lambda e: ({**e, "sure": 44.0}, True))
        dirty = pc / "sosyal/gonderilenler.json"
        dirty.write_bytes(b'{"x": 1}\n')
        self.assertEqual(dg._ana_dala_gonder_buyuk(pc, panel=True), "")
        main = self.ana(o)["ogeler"]
        self.assertIs(main["k4"]["beklet"], True)
        self.assertEqual(main["diger"]["sure"], 44.0)
        self.assertEqual(dirty.read_bytes(), b'{"x": 1}\n')     # the owner's uncommitted edit is untouched
        self.assertEqual(self.ahead(pc), 0)
        self.assertEqual(km.oku(pc / dg.KLIP)["ogeler"]["diger"]["sure"], 44.0)   # checkout caught up with main
        self.assertEqual(self.g(pc, "worktree", "list", "--porcelain").count("worktree "), 1)

    def test_manifesti_gonder_reports_a_dropped_owner_edit(self):
        import klip_yayin as ky
        o, pc, _ = self.kur(ON)
        km.guncelle("k4", self.title("PC title"), yol=pc / dg.KLIP)
        self.remote(o, "k4", self.title("Other title"))
        with mock.patch.object(ky, "KOK", pc), self.assertRaises(ky.ManifestCakismasi) as ctx:
            ky.manifesti_gonder(pc / dg.KLIP, "owner title")
        self.assertIn("baslik", str(ctx.exception))
        self.assertTrue(ctx.exception.degisti)
        self.assertEqual(self.ana(o)["ogeler"]["k4"]["metin"]["baslik"], "Other title")

    def test_two_rounds_sending_from_one_checkout_take_turns(self):
        """The live round and the three-hour round send after they released the clip lock, so both can be here at once."""
        import threading
        import klip_yayin as ky
        o, pc, _ = self.kur(ON)
        failed, start = [], threading.Barrier(2)

        def send(oid):
            km.guncelle(oid, self.title(f"{oid} new"), yol=pc / dg.KLIP)
            start.wait()
            try:
                ky.manifesti_gonder(pc / dg.KLIP, oid)
            except Exception as e:                                # noqa: BLE001 - the test reports it
                failed.append(str(e))
        with mock.patch.object(ky, "KOK", pc):
            rounds = [threading.Thread(target=send, args=(x,)) for x in ("k4", "diger")]
            [t.start() for t in rounds], [t.join() for t in rounds]
        self.assertEqual(failed, [])
        self.assertEqual([self.ana(o)["ogeler"][x]["metin"]["baslik"] for x in ("k4", "diger")], ["k4 new", "diger new"])
        self.assertEqual(self.ahead(pc), 0)

    def test_a_send_that_never_gets_its_turn_is_named_and_commits_nothing(self):
        import klip_yayin as ky
        o, pc, _ = self.kur(ON)
        km.guncelle("k4", self.title("late"), yol=pc / dg.KLIP)
        head = self.g(pc, "rev-parse", "HEAD")
        with mock.patch.object(ky, "KOK", pc), mock.patch.object(ky, "GONDERIM_BEKLE_SN", 0.2), \
                ky.gonderim_sirasi(pc / dg.KLIP), self.assertRaises(ky.TeslimEdilemedi):
            ky.manifesti_gonder(pc / dg.KLIP, "late")
        self.assertEqual((self.g(pc, "rev-parse", "HEAD"), self.g(pc, "diff", "--cached", "--name-only")), (head, ""))

    def test_failed_big_mode_delivery_is_named_and_readable(self):
        import klip_yayin as ky
        o, pc, _ = self.kur(ON)
        km.guncelle("k4", lambda e: ({**e, "beklet": True}, True), yol=pc / dg.KLIP)
        with mock.patch.object(ky, "KOK", pc), mock.patch.object(dg, "_ana_dala_gonder_buyuk", lambda *a, **k: "net down"), \
                self.assertRaises(ky.TeslimEdilemedi) as ctx:
            ky.manifesti_gonder(pc / dg.KLIP, "hold")
        self.assertIn("manifest gönderilemedi", str(ctx.exception))
        self.assertNotIn("?", str(ctx.exception).split(":")[0])

    def test_undelivered_withdrawal_is_reported_to_the_panel(self):
        import klip_yayin as ky
        import panel_ajan as pa
        o, pc, _ = self.kur(ON)
        def fail(*a, **k):
            raise ky.TeslimEdilemedi("manifest gönderilemedi, commit yerelde duruyor: net down")
        with mock.patch.object(ky, "manifest_yolu", lambda _y: pc / dg.KLIP), mock.patch.object(ky, "manifesti_gonder", fail), \
                mock.patch.object(pa, "gunluk", lambda m: None), self.assertRaises(pa.Kalici) as ctx:
            pa.Ajan._onay_dusur(None, "k4", "metin değişti")
        self.assertIn("GitHub", str(ctx.exception))
        self.assertNotIn("onay", km.oku(pc / dg.KLIP)["ogeler"]["k4"])   # the local withdrawal itself is kept


_disable_inherited(PanelTransport, z.AE10DefterNesil)


class DeadlineEvidence(h._Uretim):
    """E3/O1/O5: a deadline is never invented for a clip whose provenance is lost or unreadable (R3C07-09, F3-05, F3-08)."""
    W = h.SON - h.T0

    def witness(self):
        return self.ort().veri_dizin / "son-gunler.json"

    def queue(self):
        return h.kbh._liste_yol(self.ort())

    def expire(self):
        self.olumlu()
        self.assertEqual(self.dsinif(), "ONAY_GEREK")
        t = h.SON + 60
        self.assertEqual(self.dsinif(t), "SURESI_DOLDU")
        return t

    def drop_block_and_queue(self):
        h.km.guncelle("klip-1", lambda e: ({k: v for k, v in e.items() if k != "buyuk"}, None), yol=self.myol)
        self.queue().unlink()

    def deadline(self):
        return ((self.disk() or {}).get("buyuk") or {}).get("oto_son_epoch")

    def test_wrong_type_witness_holds_and_preserves_bytes(self):
        self.olumlu()
        for bad in ("oops", None, True, [], {}):
            with self.subTest(bad=bad):
                raw = json.dumps({"klip-1": bad}).encode()
                self.witness().write_bytes(raw)
                u = self.u(self.disk(), h.T0)
                self.assertEqual(u.sinif, "SURESI_DOLDU")
                self.assertIn("son-gunler.json", u.neden)
                self.assertIsNone(self.deadline())
                self.assertEqual(self.witness().read_bytes(), raw)

    def test_corrupt_witness_holds_first_sight_and_keeps_its_bytes(self):
        self.olumlu()
        self.witness().write_bytes(b"{")
        u = self.u(self.disk(), h.T0)
        self.assertEqual(u.sinif, "SURESI_DOLDU")
        self.assertIn("son-gunler.json", u.neden)
        self.assertIsNone(u.bitis_epoch)
        self.assertEqual(self.witness().read_bytes(), b"{")
        self.assertIsNone(self.deadline())
        self.assertIsNot(self.onayla(False).durum, h.bs.Durum.TAMAM)
        self.assertEqual(self.witness().read_bytes(), b"{")
        row = json.loads(self.queue().read_text(encoding="utf8"))["kayitlar"]["klip-1"]
        self.assertIsNone(row["bitis_epoch"])                        # never a permanent 0.0 for an unknown deadline

    def test_repaired_witness_restores_the_original_window_not_a_new_one(self):
        self.olumlu()
        self.witness().write_bytes(b"{")
        self.dsinif(h.T0 + 3600)
        self.witness().write_text("{}", encoding="utf8")
        self.assertEqual(self.dsinif(h.T0 + 7200), "ONAY_GEREK")
        self.assertEqual(self.deadline(), h.SON)

    def test_owner_reset_with_corrupt_witness_writes_manifest_and_keeps_witness(self):
        t = self.expire()
        self.witness().write_bytes(b"{")
        self.assertEqual(h.kbh.sureyi_ac("klip-1", ort=self.ort(t)), t + self.W)
        self.assertEqual(self.deadline(), t + self.W)
        self.assertEqual(self.witness().read_bytes(), b"{")
        self.assertEqual(self.dsinif(t), "ONAY_GEREK")

    def test_total_evidence_loss_after_expiry_never_reopens(self):
        for mode in ("missing", "empty", "bad"):
            with self.subTest(mode=mode):
                self.tearDown()
                self.setUp()
                t = self.expire()
                self.drop_block_and_queue()
                if mode == "missing":
                    self.witness().unlink()
                elif mode == "empty":
                    self.witness().write_text("{}", encoding="utf8")
                else:
                    self.witness().write_bytes(b"{")
                self.assertEqual(self.dsinif(t), "SURESI_DOLDU")
                self.assertIsNot(self.onayla(False, t).durum, h.bs.Durum.TAMAM)
                self.assertFalse(self.disk().get("onay"))
                self.assertEqual(self.deadline(), h.SON)              # readable history already proves expiry

    def test_unreadable_attempt_store_without_other_evidence_holds_before_expiry(self):
        self.olumlu()
        self.dsinif()
        self.drop_block_and_queue()
        self.witness().unlink()
        (self.ort().veri_dizin / "denemeler.json").write_bytes(b"{")
        u = self.u(self.disk(), h.T0 + 60)
        self.assertEqual(u.sinif, "SURESI_DOLDU")
        self.assertIn("denemeler", u.neden)
        self.assertIsNone(self.deadline())

    def test_witness_only_survivor_gives_exact_deadline_and_no_renewal(self):
        self.olumlu()
        self.dsinif()
        self.assertTrue(h.bs.yeni_tur("klip-1", "owner", veri_dizin=self.ort().veri_dizin, simdi=h.T0 + 7200))
        self.drop_block_and_queue()
        self.assertEqual(self.dsinif(h.SON), "DEGERLENDIR")
        self.assertEqual(self.deadline(), h.SON)
        self.assertEqual(self.dsinif(h.SON + 60), "SURESI_DOLDU")
        self.assertEqual(self.deadline(), h.SON)

    def test_genuine_first_evaluation_still_gets_a_full_window(self):
        self.assertEqual(self.dsinif(h.T0 + 600), "DEGERLENDIR")
        self.assertEqual(self.deadline(), h.SON + 600)
        self.assertEqual(json.loads(self.witness().read_text(encoding="utf8"))["klip-1"], h.SON + 600)

    def test_lost_deadline_field_manual_approval_restores_the_recovered_deadline(self):
        self.olumlu()
        self.dsinif()
        h.km.guncelle("klip-1", lambda e: ({**e, "buyuk": {}}, None), yol=self.myol)
        s = self.onayla(True)
        self.assertIs(s.durum, h.bs.Durum.TAMAM, s.neden)
        self.assertEqual(self.deadline(), h.SON)
        self.assertEqual(self.dsinif(), "HAZIR")

    def test_lost_deadline_field_after_expiry_only_the_owner_carries_it(self):
        t = self.expire()
        h.km.guncelle("klip-1", lambda e: ({**e, "buyuk": {}}, None), yol=self.myol)
        self.assertIsNot(self.onayla(False, t).durum, h.bs.Durum.TAMAM)
        s = self.onayla(True, t)
        self.assertIs(s.durum, h.bs.Durum.TAMAM, s.neden)
        self.assertEqual((self.deadline(), self.dsinif(t)), (h.SON, "HAZIR"))


for _name in dir(h._Uretim):
    if _name.startswith("test_") and _name not in DeadlineEvidence.__dict__:
        setattr(DeadlineEvidence, _name, None)


class ScheduledPublisher(x._Gonderici):
    def test_scheduled_windows_job_reaches_selector_only_when_on(self):
        import klip_otomatik as job
        import klip_yayin as ky
        work = self.kok / "work"
        work.mkdir()
        with (mock.patch.multiple(job, CALISMA=work, GUNLUK=self.kok / "logs", yayincilar=lambda: [],
                                  panel_hazir_adimi=lambda *a: None),
              mock.patch.object(ky.yk, "calisma_dizini", return_value=work),
              mock.patch.object(ky, "_buyuk_manifest"),
              mock.patch.object(ky, "ayar_oku", return_value={}),
              mock.patch.object(ky, "tara", side_effect=ky.Hata("offline stop")) as selector,
              mock.patch.object(ky, "manifesti_gonder", side_effect=AssertionError),
              mock.patch.object(ky, "telegram_gonder", return_value=True) as telegram):  # the failed round raises the alarm:
            self.anahtar(x.KAPALI)                                                       # it used to reach the owner's phone
            self.assertEqual(job.main([]), 0)
            self.assertEqual(ky.ana(["otomatik-gizli", "--buyuk-model"]), 0)
            self.anahtar(x.ACIK)
            self.assertEqual(job.main(["--kuru"]), 0)
            selector.assert_not_called()
            self.assertEqual(job.main([]), 1)
            selector.assert_called_once_with(work, {})
            telegram.assert_called_once()

    def test_scheduled_private_upload_once_and_off_preserves_stores(self):
        sy, ag = x.sy, x.OturumAg()
        (self.kok / "sosyal").mkdir()
        self.kayit = self.kok / "sosyal" / "gonderilenler.json"
        self.kayit.write_bytes(b"{}\n")
        self.klip_yaz({"k4": self.oge(otomatik=True)})
        content = self.kok / "icerik.json"
        content.write_text("[]")
        cfg = self.ayarlar()
        cfg["klip"]["otomatik_gizli"] = False  # retired legacy switch in production
        paths = [self.kayit, self.klip]
        before = [p.read_bytes() for p in paths]
        with (mock.patch.multiple(sy, KOK=self.kok, AYAR=self.ayar_yolu, KAYIT=self.kayit, ICERIK=content,
                                  Ag=lambda: ag, sirlari_oku=lambda: x.tky.KLIP_SIRLARI,
                                  klip_bildirimi_gonder=lambda _: None),
              mock.patch.object(sy.vs, "MANIFEST_YOLU", self.manifest)):
            self.anahtar({**cfg, **x.KAPALI})
            self.assertEqual(sy.main([]), 0)
            self.assertEqual(ag.gizlilikler(), [])
            self.assertEqual([p.read_bytes() for p in paths], before)
            self.anahtar({**cfg, **x.ACIK})
            for _ in range(2):
                self.assertEqual(sy.main([]), 0)
            self.assertEqual(ag.gizlilikler(), ["private"])
            self.assertEqual(self.k4()["youtube"], self.kayitlar()[x.K]["url"])


class SwitchSnapshot(x._Gonderici):
    """One switch reading per run: an unreadable switch holds clips only (F3-06); a flip cannot yield a big-mode
    sender without the single-sender lock (F3-07)."""

    def tur(self, seq, news=False):
        import test_sosyal_yayinla as tsy
        sy, calls, locks = x.sy, [], []

        def durum(*a, **k):
            calls.append(1)
            return seq[min(len(calls) - 1, len(seq) - 1)]
        orig = sy.bm_depo.kilit

        def kilit(yol, *a, **k):
            locks.append(str(yol))
            return orig(yol, *a, **k)
        with mock.patch.object(sy, "_buyuk_durum", durum), mock.patch.object(sy.bm_depo, "kilit", kilit):
            if news:
                r = sy.calistir(tsy.ayar(instagram=True), [tsy.haber()], kayit_yolu=self.kayit, manifest_yolu=self.manifest,
                                tum=tsy.SIRLAR, ag=tsy.SahteAg(), dry_run=False, bugun=tsy.BUGUN, simdi=tsy.SIMDI,
                                cikti=lambda *_: None)
            else:
                self.klip_yaz({"k4": self.oge()})
                r = self.kos(x.OturumAg())
        return r, len(calls), any(l.endswith(".gonderici.lock") for l in locks)

    def test_unreadable_switch_still_sends_news_and_reports_the_clip_hold(self):
        (sent, errors, _), reads, _ = self.tur([None], news=True)
        self.assertEqual(sent, 1, errors)
        self.assertIn("buyuk model anahtari okunamadi; gonderim bekliyor", errors)
        self.assertEqual(sorted(self.kayitlar()), ["oyun-yama-1|tr|instagram|gorsel"])

    def test_unreadable_switch_sends_no_clip(self):
        (sent, errors, _), _, lock = self.tur([None])
        self.assertEqual((sent, self.kayitlar().get(x.K)), (0, None), errors)
        self.assertTrue(lock)                       # not a stable False: the single-sender lock is held

    def test_switch_flip_during_a_run_never_yields_an_unlocked_big_mode_sender(self):
        (_, errors, _), reads, lock = self.tur([False, True])
        self.assertEqual(reads, 1)
        self.assertEqual((lock, self.kayitlar().get(x.K)), (False, None), errors)

    def test_steady_on_takes_the_lock_and_sends_privately(self):
        (sent, errors, _), reads, lock = self.tur([True])
        self.assertEqual((sent, lock, reads), (1, True, 1), errors)
        self.assertEqual(self.kayitlar()[x.K]["durum"], "tamam")


_disable_inherited(SwitchSnapshot, x._Gonderici)


class SessionOpenFlip(x._Gonderici):
    """HEYET-3 Astra R3C01: the gate after the upload session opens is the last one before any byte leaves."""

    def flip_at_open(self, change):
        self.klip_yaz({"k4": self.oge()})
        ag = x.OturumAg()
        ag.acilis_kancasi = change
        sent, errors, _ = self.kos(ag)
        return ag, sent, errors

    def test_switch_off_while_the_session_opens_sends_no_byte(self):
        ag, sent, errors = self.flip_at_open(lambda: self.anahtar(x.KAPALI))
        self.assertEqual(len(ag.govdeler), 1)                       # the session did open
        self.assertEqual((sent, sum(ag.oturumlar.values())), (0, 0), errors)
        self.assertNotIn("youtube", self.k4())
        self.assertFalse(self.k4()["buyuk"].get("sahipsiz_video"))        # nothing was uploaded, so nothing is orphaned

    def test_approval_withdrawn_while_the_session_opens_sends_no_byte(self):
        ag, sent, errors = self.flip_at_open(self.geri_cek)
        self.assertEqual(len(ag.govdeler), 1)
        self.assertEqual((sent, sum(ag.oturumlar.values())), (0, 0), errors)
        self.assertNotIn("youtube", self.k4())


_disable_inherited(SessionOpenFlip, x._Gonderici)


class ClaimRetention(h.Temizlik):
    """HEYET-3 Astra R3C02: an active attempt claim keeps its input even after the clip is published; once the claim is
    released the old input is collectable again."""

    def test_active_claim_keeps_a_published_clips_input_until_release(self):
        sha = self.girdi("a")
        self.yaz({"klip-a": {"tur": "klip", "youtube": "https://youtu.be/x", "onay": {"medya_sha256": sha}}})
        who = h.bs.Kimlik("klip-a", sha, "inceleme", h.kbh.KURAL_AD)
        claim = h.bs.deneme_al(who, veri_dizin=self.vd, simdi=h.GEC, saglayicilar=())
        self.assertTrue(claim.var, claim)
        r = self.temizle()
        self.assertEqual((r["atlandi"], self.var(sha)), (False, True), r)      # claim active: retained
        self.assertTrue(h.bs.deneme_bitir(who, claim.talep_id, h.bs.Sonuc.gecici("test"), veri_dizin=self.vd,
                                          simdi=h.GEC + 1))
        self.assertIsNone(h.bs.oku(self.vd)["kayitlar"][who.anahtar]["talep"])
        self.temizle(h.GEC + 2)
        self.assertFalse(self.var(sha))                                        # released: collected


_disable_inherited(ClaimRetention, h.Temizlik)


class ReceiptVerification(z.AE10DefterNesil):
    """HEYET-3 Astra R3C03/R3C04: the transport proves the receipt is in what it pushes, and a failed transport backs
    up the original upload commit, not whatever HEAD became meanwhile."""

    def test_writer_reporting_success_without_writing_never_pushes_a_receipt_less_main(self):
        o, pc, ci = self.kur(ON)
        main = self.pc_degis(pc, "diger", lambda e: ({**e, "sure": 41.0}, True))   # main moved: rebase + re-apply path
        original = self.g(ci, "rev-parse", "HEAD")
        with mock.patch.object(km, "_bagla", return_value=True) as fake:             # claims success, writes nothing
            self.assertEqual(dg.gonder(ci, "t1"), 1)
        self.assertTrue(fake.called)
        self.assertEqual(self.g(o, "rev-parse", "main"), main)                      # main never lost the receipt
        self.assertNotIn("youtube", self.ana(o)["ogeler"]["k4"])
        self.assertEqual(self.g(o, "rev-parse", dg.YEDEK_ON + "t1"), original)      # the receipt waits on the backup
        self.assertEqual(dg.uzlas(Reconcile.clone(self, o, "next")), 0)              # and the next run lands it
        self.assertEqual(self.ana(o)["ogeler"]["k4"].get("youtube"), self.URL)

    def test_backup_is_the_original_upload_commit_even_if_head_moved_during_a_failed_transport(self):
        o, pc, ci = self.kur(ON)
        original, base = self.g(ci, "rev-parse", "HEAD"), self.g(ci, "rev-parse", "HEAD~1")
        fired = []

        def failing_transport(*_a, **_k):
            self.g(ci, "reset", "-q", "--hard", base)          # fault 1: the checkout no longer holds the receipt
            fired.append("moved")
            return "forced push failure", None, []                # fault 2: the transport fails
        with mock.patch.object(dg, "_tasi", failing_transport):
            self.assertEqual(dg.gonder(ci, "t1"), 1)
        self.assertEqual(fired, ["moved"])
        self.assertEqual(self.g(ci, "rev-parse", "HEAD"), base)
        self.assertEqual(self.g(o, "rev-parse", dg.YEDEK_ON + "t1"), original)
        self.assertIn(self.URL, self.g(o, "show", dg.YEDEK_ON + "t1:" + dg.KLIP))


_disable_inherited(ReceiptVerification, z.AE10DefterNesil)


class StageDigest(z.AE06AsamaDiskDolu):
    """HEYET-3 Astra R3C06: a stored stage result is reused only if its bytes still match the committed digest; a
    result changed under the same attempt id needs fresh work."""

    def test_changed_result_under_the_same_attempt_id_needs_fresh_work(self):
        bh, bs, calls = z.kbh_, z.bs_, []
        self.assertIs(self.kos(calls).durum, bs.Durum.TAMAM)
        self.assertIn("asama", bh._depo_oku(self.ort, "c"))                        # positive control: reusable

        def tamper(m):
            m["kayitlar"]["asama"]["sonuc"] = {"video": False}                      # same talep id, other result
            return m, m["kayitlar"]["asama"]["talep"]["id"]
        self.assertTrue(bh.bm_depo.kilitli_guncelle(bh._depo_yol(self.ort, "c"), tamper))
        self.assertNotIn("asama", bh._depo_oku(self.ort, "c"))
        k = bh._Kos({"id": "c"}, self.A, self.ort, {}, {}, bh._depo_oku(self.ort, "c"), False)
        self.saat.t += 1000
        result = bh._asama(k, "asama", lambda *_: (calls.append(self.saat.t),
                                                    bs.Sonuc.tamam(({"video": True}, None, [self.A.sha256])))[1])
        self.assertIs(result.durum, bs.Durum.TAMAM)
        self.assertEqual(len(calls), 2)                                              # the work ran again


_disable_inherited(StageDigest, z.AE06AsamaDiskDolu)
