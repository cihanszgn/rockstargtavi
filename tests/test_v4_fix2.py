"""Round-two regressions: exercise durable boundaries, not source spelling."""
from unittest import mock

import test_v4_duz as z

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
