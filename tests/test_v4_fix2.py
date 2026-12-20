"""Round-two regressions: exercise durable boundaries, not source spelling."""
from unittest import mock

import test_v4_duz as z
import test_v4_h as h
import test_v4_xm as x
import json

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


