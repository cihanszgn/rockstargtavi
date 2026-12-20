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
