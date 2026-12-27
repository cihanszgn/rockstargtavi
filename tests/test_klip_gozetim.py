"""Daily stall alarms use only temporary state and a fake Telegram boundary."""
import datetime as dt
import json
import pathlib
import sys
from concurrent.futures import ThreadPoolExecutor

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "tools"))
import klip_gozetim as kg
import klip_yayin as ky


@pytest.fixture
def alarm(tmp_path, monkeypatch):
    messages, lines = [], []
    # Kept as the owner reads it: Telegram drops the backslash of an escaped character.
    monkeypatch.setattr(ky, "telegram_gonder", lambda text: messages.append(text.replace("\\", "")) or True)
    now = dt.datetime(2026, 12, 21, 12, tzinfo=dt.timezone.utc).timestamp()

    def run(**kw):
        args = dict(calisma=tmp_path, cikti=lines.append, simdi=now, bekliyor=3,
                    kayit={}, nedenler={"BEKLIYOR_KOTA": 2, "ONAY_GEREK": 1},
                    sifirlama="2026-12-21 18:00 Europe/Istanbul")
        args.update(kw)
        kg.sessiz_alarm(**args)

    return run, messages, lines, tmp_path, now


def record(when, **kw):
    return dict(gizli=True, sosyal_tur="klip", platform="youtube", durum="tamam", kimlik="video",
                zaman=dt.datetime.fromtimestamp(when, dt.timezone.utc).isoformat(), **kw)


def test_alarm_daily_guard_survives_new_invocation_and_next_day(alarm):
    run, messages, lines, work, now = alarm
    run()
    run()
    assert len(messages) == 1
    assert json.loads((work / "klip-sessiz-alarm.json").read_text()) == {"gun": "2026-12-21"}
    run(simdi=now + 86400)
    assert len(messages) == 2
    assert not list(work.glob("*.tmp"))


def test_alarm_lists_counts_reset_and_no_secrets(alarm):
    run, messages, *_ = alarm
    run()
    assert len(messages) == 1
    for part in ("24", "bekleyen: 3", "BEKLIYOR_KOTA: 2", "ONAY_GEREK: 1", "18:00"):
        assert part in messages[0]


@pytest.mark.parametrize("age,expected", [(86399, 0), (86400, 1), (86401, 1)])
def test_only_successful_private_clip_upload_suppresses_alarm(alarm, age, expected):
    run, messages, _, _, now = alarm
    run(kayit={"a": record(now - age)}, nedenler={})
    assert len(messages) == expected


def test_public_or_failed_upload_does_not_suppress_stall(alarm):
    run, messages, _, _, now = alarm
    failed, public = record(now), record(now)
    failed["durum"], public["gizli"] = "hata", False
    run(kayit={"failed": failed, "public": public})
    assert len(messages) == 1


@pytest.mark.parametrize("reason", ["BEKLIYOR_KOTA", "engelli", "KanitOkunamadi", "HATA"])
def test_failure_class_alerts_even_without_waiting_count(alarm, reason):
    run, messages, *_ = alarm
    run(bekliyor=0, nedenler={reason: 1})
    assert f"{reason}: 1" in messages[0]


def test_no_waiting_and_no_failure_does_not_alert(alarm):
    run, messages, *_ = alarm
    run(bekliyor=0, nedenler={})
    assert messages == []


def test_send_failure_is_reserved_and_never_crashes(alarm, monkeypatch):
    run, messages, *_ = alarm
    def fail(text):
        messages.append(text)
        raise OSError("offline")
    monkeypatch.setattr(ky, "telegram_gonder", fail)
    run()
    run()
    assert len(messages) == 1


def test_concurrent_alarm_attempts_send_once(alarm):
    run, messages, *_ = alarm
    with ThreadPoolExecutor(max_workers=6) as pool:
        list(pool.map(lambda _: run(), range(12)))
    assert len(messages) == 1


def test_run_end_reads_queue_classes_and_known_reset(alarm, monkeypatch):
    import buyuk_model as bm
    import bm_engel
    run, messages, lines, work, now = alarm
    vd = work / "bm"
    vd.mkdir()
    (vd / "bekleyenler.json").write_text(json.dumps({"surum": 2, "kayitlar": {
        "a": {"sinif": "BEKLIYOR_KOTA", "son_epoch": now}, "b": {"sinif": "BEKLIYOR_KOTA", "son_epoch": now}, "c": {"sinif": "ONAY_GEREK", "son_epoch": now}}}))
    monkeypatch.setattr(bm, "veri_dizini", lambda: vd)
    monkeypatch.setattr(bm_engel, "kanal_durumu", lambda *a, **kw: {"engelli": True, "bitis_epoch": now + 3600})
    kg.tur_sonu(calisma=work, cikti=lines.append, satirlar=[], bekliyor=0, simdi=now, kayit={})
    for part in ("bekleyen: 0", "BEKLIYOR_KOTA: 2", "ONAY_GEREK: 1", "engelli: 1", "16:00:00+03:00"):
        assert part in messages[0]


def test_bad_queue_and_blocker_evidence_still_alerts(alarm, monkeypatch):
    import buyuk_model as bm
    run, messages, lines, work, now = alarm
    (work / "bekleyenler.json").write_text("broken")
    (work / "engelli.json").write_text("broken")
    monkeypatch.setattr(bm, "veri_dizini", lambda: work)
    kg.tur_sonu(calisma=work, cikti=lines.append, satirlar=[], bekliyor=0, simdi=now, kayit={})
    assert "KanitOkunamadi: 2" in messages[0]


def test_corrupt_state_or_atomic_write_failure_never_sends(alarm, monkeypatch):
    import bm_depo
    run, messages, _, work, _ = alarm
    (work / "klip-sessiz-alarm.json").write_text("broken")
    run()
    assert messages == []
    (work / "klip-sessiz-alarm.json").unlink()
    monkeypatch.setattr(bm_depo, "yaz_atomik", lambda *a: (_ for _ in ()).throw(OSError("disk")))
    run()
    assert messages == []


def test_budget_logs_komixi_spent_and_remaining_read_only(tmp_path, monkeypatch):
    import buyuk_model as bm
    lines = []
    ledger = tmp_path / "butce.json"
    state = bm._bos_butce(bm._ist_gun(None), {"neon": 120, "astra": 120})
    state["oncelikler"]["komixi"] = {"neon": 3, "astra": 2}
    state["toplam"] = {"neon": 3, "astra": 2}
    ledger.write_text(json.dumps(state), encoding="utf-8")
    before = ledger.read_bytes()
    expected = bm.butce_ozeti(veri_dizin=tmp_path)
    kg.butce_gunlugu(lines.append, veri_dizin=tmp_path)
    assert ledger.read_bytes() == before
    text = "\n".join(lines)
    kalan = expected['oncelik_kalan']
    for model, spent in (("neon", 3), ("astra", 2)):
        assert (f"{model}: harcanan {spent} (komixi {spent}, geri dolgu 0), "
                f"kalan komixi {kalan['komixi'][model]} / geri dolgu {kalan['backfill'][model]}") in text


def test_missing_or_unreadable_budget_never_breaks_run(tmp_path):
    lines = []
    kg.butce_gunlugu(lines.append, veri_dizin=tmp_path)
    assert "defter yok" in lines[0]
    (tmp_path / "butce.json").write_text("broken")
    kg.butce_gunlugu(lines.append, veri_dizin=tmp_path)
    assert "okunamadı" in lines[-1]

@pytest.mark.parametrize("history", [{}, {"old": {"gizli": True, "sosyal_tur": "klip", "platform": "youtube", "durum": "tamam", "kimlik": "v", "zaman": "2020-01-01T00:00:00+00:00"}}])
def test_panel_backlog_without_selected_eligible_clips_is_quiet(alarm, monkeypatch, history):
    import buyuk_model as bm
    run, messages, lines, work, now = alarm
    monkeypatch.setattr(bm, "veri_dizini", lambda: work / "empty")
    kg.tur_sonu(calisma=work, cikti=lines.append, satirlar=[], bekliyor=321, simdi=now, kayit=history)
    assert messages == []

def test_eligible_count_without_failures_alerts_once_daily(alarm, monkeypatch):
    import buyuk_model as bm
    run, messages, lines, work, now = alarm
    monkeypatch.setattr(bm, "veri_dizini", lambda: work / "empty")
    for _ in range(2):
        kg.tur_sonu(calisma=work, cikti=lines.append, satirlar=[], bekliyor=321, uygun=2, simdi=now, kayit={})
    assert len(messages) == 1
    assert "bekleyen: 2" in messages[0]

def test_stale_failure_evidence_does_not_alert(alarm, monkeypatch):
    import buyuk_model as bm
    run, messages, lines, work, now = alarm
    (work / "bekleyenler.json").write_text(json.dumps({"surum": 2, "kayitlar": {
        "old": {"sinif": "BEKLIYOR_KOTA", "son_epoch": now - 86401}}}))
    monkeypatch.setattr(bm, "veri_dizini", lambda: work)
    kg.tur_sonu(calisma=work, cikti=lines.append, satirlar=[], bekliyor=321, simdi=now, kayit={})
    assert messages == []

def test_recent_real_failure_alerts_even_after_a_success(alarm):
    run, messages, _, _, now = alarm
    run(bekliyor=0, kayit={"ok": record(now - 60)}, nedenler={"HATA": 1})
    assert len(messages) == 1
    assert "son 24 saatte" not in messages[0]

def test_failed_private_workflow_is_failure_evidence(alarm, monkeypatch):
    import buyuk_model as bm
    _, messages, lines, work, now = alarm
    monkeypatch.setattr(bm, "veri_dizini", lambda: work / "empty")
    kg.tur_sonu(calisma=work, cikti=lines.append,
                satirlar=["GitHub turu sonucu: failure"], bekliyor=0, simdi=now, kayit={})
    assert len(messages) == 1
    assert "HATA: 1" in messages[0]

def test_recent_terminal_only_queue_is_quiet(alarm, monkeypatch):
    import buyuk_model as bm
    _, messages, lines, work, now = alarm
    (work / "bekleyenler.json").write_text(json.dumps({"surum": 2, "kayitlar": {
        "expired": {"sinif": "SURESI_DOLDU", "son_epoch": now}}}))
    monkeypatch.setattr(bm, "veri_dizini", lambda: work)
    kg.tur_sonu(calisma=work, cikti=lines.append, satirlar=[], bekliyor=321, simdi=now, kayit={})
    assert messages == []


@pytest.mark.parametrize("title", ["BÜYÜK HATA YAPTILAR!", "Son engelli parkur"])
def test_title_leaves_daily_alarm_for_later_workflow_failure(alarm, monkeypatch, title):
    import buyuk_model as bm
    _, messages, lines, work, now = alarm
    monkeypatch.setattr(bm, "veri_dizini", lambda: work)
    args = dict(calisma=work, cikti=lines.append, bekliyor=1, uygun=1,
                simdi=now, kayit={"ok": record(now - 60)})
    kg.tur_sonu(**args, satirlar=[f'otomatik onay: x  A / Oyun  "{title}"',
                                  f"  A: A 2026-12-13 {title}", "GitHub turu sonucu: success"])
    assert messages == []
    kg.tur_sonu(**args, satirlar=["GitHub turu sonucu: failure"])
    assert len(messages) == 1


def test_producer_block_is_failure_evidence(alarm, monkeypatch):
    import buyuk_model as bm
    _, messages, lines, work, now = alarm
    monkeypatch.setattr(bm, "veri_dizini", lambda: work)
    kg.tur_sonu(calisma=work, cikti=lines.append, bekliyor=0, simdi=now, kayit={},
                satirlar=["  A: engelli_bekliyor (en erken sıfırlanma: ?): kota"])
    assert "engelli: 1" in messages[0]


def test_alarm_text_is_escaped_for_telegram(alarm, monkeypatch):
    """The n8n node sends old Markdown: one bare underscore (BEKLIYOR_KOTA) makes Telegram drop the whole message."""
    import re
    run, *_ = alarm
    raw = []
    monkeypatch.setattr(ky, "telegram_gonder", lambda text: raw.append(text) or True)
    run(nedenler={"BEKLIYOR_KOTA": 2})
    assert "BEKLIYOR\\_KOTA: 2" in raw[0] and not re.search(r"(?<!\\)_", raw[0])


def rejected(when, first=None, median=0, limit=7.0, approved=False):
    seats = {"neon": {"puan": first}} if first is not None else {}
    stamp = dt.datetime.fromtimestamp(when, dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return {"tur": "klip", "kalite": {"zaman": stamp, "onay": approved, "puan": median, "esikler": {"juri_min_puan": limit},
                                      "juri": {"onay": approved, "koltuklar": seats} if seats else None}}


def test_reviewed_but_all_rejected_for_a_day_alerts(alarm, monkeypatch):
    import buyuk_model as bm
    _, messages, lines, work, now = alarm
    monkeypatch.setattr(bm, "veri_dizini", lambda: work / "empty")
    items = {"a": rejected(now - 60, 4.5), "b": rejected(now - 3600, 8, median=6.5), "c": rejected(now - 86000, 5),
             "old": rejected(now - 90000, 9), "never-reviewed": rejected(now - 60), "x": {"tur": "klip", "kalite": None}}
    monkeypatch.setattr(kg, "_manifest_oku", lambda: {"ogeler": items})
    args = dict(calisma=work, cikti=lines.append, satirlar=[], bekliyor=0, simdi=now)
    kg.tur_sonu(**args, kayit={"ok": record(now - 80000)})
    assert messages == []                                            # an upload within the day: no stall
    for _ in range(2):
        kg.tur_sonu(**args, kayit={"ok": record(now - 90000)})
    assert len(messages) == 1
    for part in ("gizli YouTube yüklemesi yok", "3 klip", "en yüksek puan 6.5", "sınır 7"):
        assert part in messages[0]


def test_all_rejected_alarm_names_the_mark_the_claude_seats_were_held_to(alarm, monkeypatch):
    import buyuk_model as bm
    _, messages, lines, work, now = alarm
    monkeypatch.setattr(bm, "veri_dizini", lambda: work / "empty")
    items = {"claude": rejected(now - 60, 5), "raised": rejected(now - 30, 5.8), "neon": rejected(now - 90, 6.5)}
    for ad in ("claude", "raised"):
        items[ad]["kalite"]["juri"]["koltuklar"]["neon"]["min_puan"] = 5.5
    items["raised"]["otomatik_red"] = {"claude_min_puan": 6.0}
    monkeypatch.setattr(kg, "_manifest_oku", lambda: {"ogeler": items})
    kg.tur_sonu(calisma=work, cikti=lines.append, satirlar=[], bekliyor=0, simdi=now, kayit={"ok": record(now - 90000)})
    assert "3 klip elendi, geçen yok: en yüksek puan 6.5, sınır 7, Claude için 6 (her hakem" in messages[0]


def test_unreadable_manifest_never_breaks_the_alarm(alarm, monkeypatch):
    import buyuk_model as bm
    _, messages, lines, work, now = alarm
    monkeypatch.setattr(bm, "veri_dizini", lambda: work / "empty")
    for bad in (lambda: (_ for _ in ()).throw(OSError("disk")), lambda: {"ogeler": {"a": 3, "b": {"kalite": {"zaman": 5}}}}):
        monkeypatch.setattr(kg, "_manifest_oku", bad)
        kg.tur_sonu(calisma=work, cikti=lines.append, satirlar=[], bekliyor=0, simdi=now, kayit={})
    assert messages == ["Komixi: son 24 saatte gizli YouTube yüklemesi yok; bekleyen: 0.\nKanitOkunamadi: 1"]


@pytest.fixture
def seat(alarm, monkeypatch):
    """Who can judge right now: `up` holds the providers without a cooldown."""
    import bm_claude as bc
    import buyuk_model as bm
    _, messages, lines, work, now = alarm
    vd, up, flags = work / "bm", {"gemini"}, {"claude_yedek": True}
    vd.mkdir()
    monkeypatch.setattr(bm, "veri_dizini", lambda *a: vd)
    monkeypatch.setattr(bm, "buyuk_model_ayari", lambda *a: dict(flags))
    monkeypatch.setattr(bm, "saglayici_soguma_bitisi",
                        lambda s, m, **kw: (None, None) if s in up else (now + 7200, "limit"))
    monkeypatch.setattr(bm, "claude_devralabilir",
                        lambda rol="", **kw: "claude" in up and not bc.ucretli_kapali(vd))

    def tell(when=now):
        kg.nobet_bildir(calisma=work, cikti=lines.append, simdi=when)
        return len(messages)

    return tell, up, flags, messages, vd, now


def test_each_change_of_the_judging_seat_is_told_once(seat):
    import buyuk_model as bm
    tell, up, flags, messages, vd, now = seat

    def neon_answers(ok, provider="antigravity", when=now + 1):
        bm._gunluk_yaz(vd, {"zaman_utc": bm._utc_iso(when), "saglayici": provider, "model": "x", "ok": ok})

    neon_answers(True, when=now - 60)
    assert [tell(), tell()] == [0, 0]                                # Neon works: nothing to tell
    up.clear(), up.add("claude")
    assert [tell(), tell()] == [1, 1] and "Claude" in messages[0] and "17:00" in messages[0]
    up.clear()
    assert [tell(), tell()] == [2, 2] and "Claude da" in messages[1]
    up.add("antigravity")
    assert tell() == 2                                               # the pause ran out, but no Neon call has worked yet
    neon_answers(False), neon_answers(True, "claude")
    assert tell() == 2
    neon_answers(True)
    assert [tell(), tell()] == [3, 3] and "yeniden Neon" in messages[2]
    flags["claude_yedek"] = False
    up.clear()
    assert tell() == 3                                               # stand-in switched off: nothing to report


def test_paid_use_is_told_once_until_the_owner_reopens(seat):
    import bm_claude as bc
    tell, up, flags, messages, vd, now = seat
    up.clear(), up.add("claude")
    tell()
    bc.ucretli_kapat(vd, "test", now)
    assert [tell(), tell()] == [2, 2]
    assert "ücretli" in messages[1] and "ucretli-ac" in messages[1] and "Claude da" in messages[1]
    bc.ucretli_ac(vd, now)
    assert tell() == 3 and "ücretli" not in messages[2]
    bc.ucretli_kapat(vd, "yine", now + 60)
    assert tell() == 4 and "ücretli" in messages[3]


def test_undelivered_change_is_told_by_the_next_round(seat, monkeypatch):
    tell, up, flags, messages, vd, now = seat
    up.clear(), up.add("claude")
    with monkeypatch.context() as m:
        m.setattr(ky, "telegram_gonder", lambda text: False)
        assert tell() == 0
        m.setattr(ky, "telegram_gonder", lambda text: (_ for _ in ()).throw(OSError("net")))
        assert tell() == 0
    assert [tell(), tell()] == [1, 1]


def test_seat_messages_from_parallel_rounds_are_sent_once(seat):
    tell, up, flags, messages, vd, now = seat
    up.clear(), up.add("claude")
    with ThreadPoolExecutor(4) as pool:
        list(pool.map(lambda _: tell(), range(4)))
    assert len(messages) == 1
