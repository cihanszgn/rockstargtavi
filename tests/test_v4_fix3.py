"""Round-three regressions (HEYET-3): CI-shaped git transport, panel transport, deadline evidence, switch snapshot."""
import json
import subprocess as _sp
from unittest import mock

import test_v4_duz as z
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
