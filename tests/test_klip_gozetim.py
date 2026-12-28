"""Daily stall alarms use only temporary state and a fake Telegram boundary."""
import datetime as dt
import json
import pathlib
import sys
import types
from concurrent.futures import ThreadPoolExecutor

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "tools"))
import klip_gozetim as kg
import klip_yayin as ky

QUOTA, FAILING, BLOCKED, UNREADABLE = ("hakem hakkı dolduğu için bekleyen klip", "incelemesi üst üste hata veren klip (yeniden denenecek)",
                                       "4 denemede incelenemeyen klip (kendiliğinden düzelmez)", "okunamayan kayıt dosyası")


@pytest.fixture
def alarm(tmp_path, monkeypatch):
    messages, lines = [], []
    # Kept as the owner reads it: Telegram drops the backslash of an escaped character.
    monkeypatch.setattr(ky, "telegram_gonder", lambda text: messages.append(text.replace("\\", "")) or True)
    now = dt.datetime(2026, 12, 21, 12, tzinfo=dt.timezone.utc).timestamp()

    def run(**kw):
        args = dict(calisma=tmp_path, cikti=lines.append, simdi=now, bekliyor=3,
                    kayit={}, nedenler={"BEKLIYOR_KOTA": 2, "ONAY_GEREK": 1},
                    sifirlama=now + 10800)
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
    for part in ("24", "bekleyen: 3", f"{QUOTA}: 2", "onay bekleyen klip: 1", "Kota sıfırlanması: 21.12 18:00"):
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
    assert f"{kg.SINIF_ADI[reason]}: 1" in messages[0]


def test_owner_reads_no_class_name_and_no_machine_time(alarm):
    """Every class the line can write, one this file does not know yet, and the time a quota ends."""
    import re
    run, messages, *_ = alarm
    known = {"PAKET_BOZUK", "BEKLIYOR_DEPO", "MEDYA_YOK", "SESSIZ", "REDDEDILDI", "HAZIR", "ONAY_GEREK", "YAYINDA", "SURESI_DOLDU",
             "SAHIP_GERI_CEKTI", "DEGERLENDIR", "BEKLIYOR_KOTA", "BEKLIYOR_TEKRAR", "TIKANDI", *kg.ARIZA_SINIFLARI}
    run(nedenler={n: 1 for n in known | {"YENI_SINIF", "BILINMIYOR"}})
    text = messages[0]
    assert not re.search(r"[A-ZÇĞİÖŞÜ]{3,}|\w_\w|engelli|Okunamadi|T\d\d:|[+]03", text), text
    assert text.count(": 1\n") == len(known) and "durumu belirlenemeyen klip: 2\n" in text   # each class has its own name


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
    for part in ("bekleyen: 0", f"{QUOTA}: 2", "onay bekleyen klip: 1", "ertelenen iş: 1", "Kota sıfırlanması: 21.12 16:00"):
        assert part in messages[0]


def test_bad_queue_and_blocker_evidence_still_alerts(alarm, monkeypatch):
    import buyuk_model as bm
    run, messages, lines, work, now = alarm
    (work / "bekleyenler.json").write_text("broken")
    (work / "engelli.json").write_text("broken")
    monkeypatch.setattr(bm, "veri_dizini", lambda: work)
    kg.tur_sonu(calisma=work, cikti=lines.append, satirlar=[], bekliyor=0, simdi=now, kayit={})
    assert f"{UNREADABLE}: 2" in messages[0]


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
    assert "hata veren adım: 1" in messages[0]

@pytest.fixture
def stuck(alarm, monkeypatch):
    """The end of a round over a real attempt store: `fails` runs that many failed reviews, `end` returns the message."""
    import bm_sonuc as bs
    import buyuk_model as bm
    _, messages, lines, work, now = alarm
    vd = work / "bm"
    vd.mkdir()
    monkeypatch.setattr(bm, "veri_dizini", lambda: vd)

    def attempt(clip, when, result, stage="inceleme"):
        who = bs.Kimlik(clip, "a" * 64, stage, "kural")
        turn = bs.deneme_al(who, veri_dizin=vd, simdi=when)
        assert turn.var, turn
        assert bs.deneme_bitir(who, turn.talep_id, result, veri_dizin=vd, simdi=when)

    def fails(clip, count, last=now - 60, why="HTTP 500", **kw):
        waits = [sum(w + 1 for w in bs.BEKLEMELER_SN[i:count - 1]) for i in range(count)]
        for w in waits:
            attempt(clip, last - w, bs.Sonuc.gecici(why), **kw)

    def end(rows=None, items=None, when=now):
        messages.clear()
        rows = {c: {"son_epoch": when, **({"sinif": r} if isinstance(r, str) else r)} for c, r in (rows or {}).items()}
        (vd / "bekleyenler.json").write_text(json.dumps({"surum": 2, "kayitlar": rows}))
        monkeypatch.setattr(kg, "_manifest_oku", lambda: {"ogeler": items or {}})
        kg.tur_sonu(calisma=work, cikti=lines.append, satirlar=[], bekliyor=0, simdi=when, kayit={})
        assert not any("UYARI" in s for s in lines), lines
        return messages[0] if messages else None
    return attempt, fails, end, vd, now


def test_review_that_fails_twice_in_a_row_alerts_and_one_failure_does_not(stuck):
    """Neon out and Opus answering HTTP 500: no clip was judged and nobody was told (the owner's complaint)."""
    import bm_sonuc as bs
    attempt, fails, end, vd, now = stuck
    fails("a", 1)
    assert end({"a": "BEKLIYOR_TEKRAR"}) is None                     # the next round may well succeed
    attempt("a", now + 900, bs.Sonuc.tamam({}))
    assert end({"a": "DEGERLENDIR"}, when=now + 901) is None
    fails("b", 2)
    assert f"{FAILING}: 1" in end({"a": "DEGERLENDIR", "b": "DEGERLENDIR"})   # the row is written before the review
    assert end({"b": "BEKLIYOR_TEKRAR"}) is None                     # once a day


@pytest.mark.parametrize("count,text", [(2, f"{FAILING}: 1"), (3, f"{FAILING}: 1"), (4, f"{BLOCKED}: 1")])
def test_a_failing_raw_cut_has_no_row_yet_and_still_alerts(stuck, count, text):
    attempt, fails, end, vd, now = stuck
    fails("a", count)
    assert text in end()


def test_a_blocked_clip_alerts_every_day_until_it_moves(stuck):
    attempt, fails, end, vd, now = stuck
    fails("a", 4)
    for day in range(3):
        assert f"{BLOCKED}: 1" in end({"a": "TIKANDI"}, when=now + 86400 * day)
    assert end(when=now + 86400 * 3) is None


@pytest.mark.parametrize("row,item", [("REDDEDILDI", {}), ("ONAY_GEREK", {}), (None, {"onay": {"nesil": 1}}), (None, {"youtube": "u"})])
def test_a_clip_that_moved_on_does_not_alert_for_its_old_failures(stuck, row, item):
    attempt, fails, end, vd, now = stuck
    fails("a", 3)
    assert end({"a": row} if row else {}, {"a": item}) is None


def test_old_or_quota_failures_are_not_a_failing_review(stuck):
    attempt, fails, end, vd, now = stuck
    fails("old", 3, last=now - 86401)
    assert end() is None
    fails("quota", 3, why="saglayici_engelli")
    text = end({"quota": "BEKLIYOR_KOTA"})
    assert f"{QUOTA}: 1" in text and FAILING not in text


def test_only_a_clip_that_ran_out_of_time_today_without_a_decision_alerts(stuck):
    attempt, fails, end, vd, now = stuck
    late = {"sinif": "SURESI_DOLDU", "bitis_epoch": now - 60}
    quiet = {"old": {**late, "bitis_epoch": now - 86401}, "unknown": {**late, "bitis_epoch": None}, "none": "SURESI_DOLDU",
             "refused": late, "uploaded": late, "r": "REDDEDILDI", "w": "SAHIP_GERI_CEKTI"}
    items = {"refused": {"otomatik_red": {"neden": "x"}}, "uploaded": {"youtube": "u"}}
    assert end(quiet, items) is None
    assert "yüklenemeden süresi dolan klip: 1" in end({**quiet, "a": late}, items)


def test_an_expired_clip_is_told_once_and_leaves_the_day_to_a_failed_upload(stuck, alarm, monkeypatch):
    """Uploads worked, one clip ran out undecided, then the upload round failed: only the clip was ever announced."""
    import klip_yayin as ky_
    _, _, _, vd, now = stuck
    _, messages, lines, work, _ = alarm
    expired = "yüklenemeden süresi dolan klip"
    rows, sent = {}, [True]
    monkeypatch.setattr(kg, "_manifest_oku", lambda: {"ogeler": {}})
    monkeypatch.setattr(ky_, "telegram_gonder", lambda text: sent[0] and (messages.append(text) or True))

    def turn(hours, *log):
        when = now + hours * 3600
        messages.clear()
        (vd / "bekleyenler.json").write_text(json.dumps({"surum": 2, "kayitlar": {
            c: {"sinif": "SURESI_DOLDU", "son_epoch": when, "bitis_epoch": end} for c, end in rows.items()}}))
        kg.tur_sonu(calisma=work, cikti=lines.append, satirlar=list(log), bekliyor=0, simdi=when,
                    kayit={"ok": record(now - 4800)})
        return list(messages)

    failed = "GitHub turu sonucu: failure"
    rows["a"] = now - 60
    sent[0] = False
    assert turn(0) == []                             # Telegram was down: the next round tells it
    sent[0] = True
    assert turn(1) == [f"Komixi: {expired}: 1."]
    first = turn(3, failed)
    assert len(first) == 1 and "gizli YouTube yükleme hatası" in first[0] and expired not in first[0]
    assert turn(6, failed) == []                     # one failure alarm a day
    rows["b"] = now + 6.5 * 3600
    assert turn(7) == [f"Komixi: {expired}: 1."]     # only the new one
    assert turn(13) == []                            # after midnight nothing is new
    rows["c"] = now + 13.5 * 3600
    both = turn(14, failed)
    assert len(both) == 2 and both[0] == f"Komixi: {expired}: 1." and expired not in both[1]
    assert not [s for s in lines if "UYARI" in s]


def test_unreadable_manifest_calls_no_clip_expired(stuck, alarm, monkeypatch):
    """Without the manifest a refused or uploaded clip looks the same as a lost one."""
    _, _, _, vd, now = stuck
    _, messages, lines, work, _ = alarm
    monkeypatch.setattr(kg, "_manifest_oku", lambda: (_ for _ in ()).throw(OSError("x")))
    (vd / "bekleyenler.json").write_text(json.dumps({"surum": 2, "kayitlar": {
        "a": {"sinif": "SURESI_DOLDU", "son_epoch": now, "bitis_epoch": now - 60}}}))
    kg.tur_sonu(calisma=work, cikti=lines.append, satirlar=[], bekliyor=0, simdi=now, kayit={"ok": record(now - 60)})
    assert len(messages) == 1 and f"{UNREADABLE}: 1" in messages[0] and "süresi dolan" not in messages[0]


def test_closed_attempt_store_alerts_and_a_busy_one_does_not(stuck, monkeypatch):
    import bm_sonuc as bs
    attempt, fails, end, vd, now = stuck
    with monkeypatch.context() as m:
        m.setattr(bs, "oku", lambda *a, **kw: (_ for _ in ()).throw(bs.DepoKapali("kilit_mesgul")))
        assert end() is None
    fails("a", 1)
    (vd / "denemeler.json").write_text("{", encoding="utf-8")
    assert f"{UNREADABLE}: 1" in end()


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
    assert "ertelenen iş: 1" in messages[0]


def test_alarm_text_is_escaped_for_telegram(alarm, monkeypatch):
    """The n8n node sends old Markdown: one bare underscore (a reason without a name) makes Telegram drop the whole message."""
    import re
    run, *_ = alarm
    raw = []
    monkeypatch.setattr(ky, "telegram_gonder", lambda text: raw.append(text) or True)
    run(red={"adet": 1, "nedenler": [("başka neden: yeni_neden", 1)], "puanli": 0})
    assert "yeni\\_neden" in raw[0] and not re.search(r"(?<!\\)_", raw[0])


def rejected(when, first=None, second=None, limit=7.0, approved=False, why=None):
    """A record as the line writes it. Without a score it fell at the camera check, before any seat."""
    seats = {ad: {"puan": p} for ad, p in (("neon", first), ("astra", second)) if p is not None}
    stamp = dt.datetime.fromtimestamp(when, dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    why = why or ("komedi_puani_dusuk" if seats else "kamera_yok")
    median = (first + second) / 2 if second is not None else 0
    k = {"zaman": stamp, "onay": approved, "neden": why, "puan": median, "esikler": {"juri_min_puan": limit},
         "juri": {"onay": approved, "neden": why, "koltuklar": seats} if seats else None}
    return {"tur": "klip", "kalite": k, **({} if approved else {"otomatik_red": {"zaman": stamp, "neden": why}})}


@pytest.fixture
def day(alarm, monkeypatch):
    """One round's end without an upload for 25 hours: the message it sends, or None."""
    import buyuk_model as bm
    _, messages, lines, work, now = alarm
    monkeypatch.setattr(bm, "veri_dizini", lambda: work / "empty")

    def end(items, waiting=0):
        messages.clear()
        (work / "klip-sessiz-alarm.json").unlink(missing_ok=True)
        monkeypatch.setattr(kg, "_manifest_oku", lambda: {"ogeler": items})
        kg.tur_sonu(calisma=work, cikti=lines.append, satirlar=[], bekliyor=waiting, simdi=now, kayit={"ok": record(now - 90000)})
        assert (work / "klip-sessiz-alarm.json").exists() == bool(messages)
        return messages[0] if messages else None
    return end, now


def test_day_of_rejections_before_any_seat_alerts_and_names_the_reason(day):
    end, now = day
    text = end({str(i): rejected(now - 3600 * i) for i in range(1, 9)})
    assert "Son 24 saatte 8 klip elendi, geçen yok. Nedeni: yayıncının kamerası yeterince görünmüyor (8)." in text
    assert "puan" not in text and "sınır" not in text                 # nothing was scored


def test_reasons_are_counted_in_plain_turkish_and_scores_only_where_the_score_failed(day):
    end, now = day
    items = {f"cam{i}": rejected(now - i) for i in range(3)}
    items |= {"low": rejected(now - 10, 4.5), "second": rejected(now - 11, 8, 6),
              "late": rejected(now - 12, 6.8, why="kurulum_ilk_uc_saniyede_degil"),   # its score is not why it fell
              "bridge": rejected(now - 13, 7.5, 5, why="kopru_ikinci_gecis_onaylamadi"),
              "new": rejected(now - 14, why="yeni_bir_neden")}
    text = end(items)
    assert ("8 klip elendi, geçen yok. Nedeni: yayıncının kamerası yeterince görünmüyor (3), yeterince komik bulunmadı (2), "
            "ikinci hakem onaylamadı (1), şaka ilk üç saniyede kurulmuyor (1), başka neden: yeni_bir_neden (1).") in text
    # 8 + 6 has the median 7: "best 7, mark 7" would contradict itself. The score that failed is the 6.
    assert "Puanı yetmeyen 3 klipte en yüksek puan 6, sınır 7." in text


def test_waiting_or_passed_clips_do_not_make_a_day_of_rejections(day):
    end, now = day
    waiting = rejected(now - 60)
    waiting["otomatik_red"]["gecici"] = True
    unheard = rejected(now - 60, 5)
    unheard["kalite"]["juri"]["gecici"] = True
    withdrawn = {"tur": "klip", "otomatik_red": True}                  # the owner's own withdrawal
    assert end({"w": waiting, "u": unheard, "o": withdrawn, "n": {"tur": "klip"}, "old": rejected(now - 90000)}) is None
    assert "1 klip elendi" in end({"w": waiting, "u": unheard, "o": withdrawn, "r": rejected(now - 60)})
    assert end({"r": rejected(now - 60), "p": rejected(now - 50, 8, 8, approved=True)}) is None
    by_hand = {"tur": "klip", "onay": {"zaman": dt.datetime.fromtimestamp(now - 50, dt.timezone.utc).isoformat()}}
    assert end({"r": rejected(now - 60), "p": by_hand}) is None
    assert "1 klip elendi" in end({"r": rejected(now - 60)}, waiting=2)


def test_reviewed_but_all_rejected_for_a_day_alerts(alarm, monkeypatch):
    import buyuk_model as bm
    _, messages, lines, work, now = alarm
    monkeypatch.setattr(bm, "veri_dizini", lambda: work / "empty")
    items = {"a": rejected(now - 60, 4.5), "b": rejected(now - 3600, 8, 6.5), "c": rejected(now - 86000, 5),
             "old": rejected(now - 90000, 9), "x": {"tur": "klip", "kalite": None}}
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
    items["raised"]["otomatik_red"]["claude_min_puan"] = 6.0
    monkeypatch.setattr(kg, "_manifest_oku", lambda: {"ogeler": items})
    kg.tur_sonu(calisma=work, cikti=lines.append, satirlar=[], bekliyor=0, simdi=now, kayit={"ok": record(now - 90000)})
    assert "3 klip elendi, geçen yok. Nedeni: yeterince komik bulunmadı (3).\n" in messages[0]
    assert "Puanı yetmeyen 3 klipte en yüksek puan 6.5, sınır 7, Claude için 6 (her hakem" in messages[0]


def test_unreadable_manifest_never_breaks_the_alarm(alarm, monkeypatch):
    import buyuk_model as bm
    _, messages, lines, work, now = alarm
    monkeypatch.setattr(bm, "veri_dizini", lambda: work / "empty")
    for bad in (lambda: (_ for _ in ()).throw(OSError("disk")), lambda: {"ogeler": {"a": 3, "b": {"kalite": {"zaman": 5}}}}):
        monkeypatch.setattr(kg, "_manifest_oku", bad)
        kg.tur_sonu(calisma=work, cikti=lines.append, satirlar=[], bekliyor=0, simdi=now, kayit={})
    assert messages == ["Komixi: son 24 saatte gizli YouTube yüklemesi yok; bekleyen: 0.\nokunamayan kayıt dosyası: 1"]


@pytest.fixture
def seat(alarm, monkeypatch):
    """Who judges is read from the call log: `answers`/`blocked` write the lines a real call leaves there."""
    import buyuk_model as bm
    _, messages, lines, work, now = alarm
    vd, flags = work / "bm", {"claude_yedek": True}
    vd.mkdir()
    monkeypatch.setattr(bm, "veri_dizini", lambda *a: vd)
    monkeypatch.setattr(bm, "buyuk_model_ayari", lambda *a: dict(flags))
    monkeypatch.setattr(bm, "saglayici_soguma_bitisi", lambda s, m, **kw: (now + 7200, "limit"))

    def log(when, rol="komixi_klip_incele", **kw):
        bm._gunluk_yaz(vd, {"zaman_utc": bm._utc_iso(now + when), "rol": rol, **kw})

    def answers(provider, when, ok=True, **kw):
        log(when, saglayici=provider, model="x", ok=ok, **kw)

    def tell(when=0):
        kg.nobet_bildir(calisma=work, cikti=lines.append, simdi=now + when)
        return len(messages)

    return tell, answers, lambda when, **kw: log(when, olay="engelli", ok=False, **kw), flags, messages, vd, now


def test_each_change_of_the_judging_seat_is_told_once(seat):
    tell, answers, blocked, flags, messages, vd, now = seat
    assert tell() == 0                                               # nobody has answered yet
    answers("antigravity", -60)
    assert [tell(), tell()] == [0, 0]                                # Neon works: nothing to tell
    answers("claude", 10)
    assert [tell(20), tell(21)] == [1, 1] and "Claude" in messages[0] and "17:00" in messages[0]
    blocked(30)
    assert [tell(40), tell(41)] == [2, 2] and "Claude da" in messages[1]
    answers("gemini", 50, ok=False)
    assert tell(60) == 2                                             # the pause ran out, but no Neon call has worked yet
    answers("gemini", 70)
    assert [tell(80), tell(81)] == [3, 3] and "yeniden Gemini" in messages[2] and "bekleme sonu" not in messages[2]
    flags["claude_yedek"] = False
    blocked(90)
    assert tell(100) == 3                                            # stand-in switched off: nothing to report


def test_only_the_first_seat_and_the_scans_show_who_judges(seat):
    """Astra's second vote, another pipeline's call and a repeated cached reply say nothing about it; a scan or a
    second seat that finds nobody does not mean that clips cannot be reviewed."""
    import buyuk_model as bm
    tell, answers, blocked, flags, messages, vd, now = seat
    answers("claude", 1)
    assert tell(2) == 1
    answers("gemini", 3, rol="haber_ozet"), answers("codex", 4, rol="komixi_vod_tara"), answers("gemini", 5, onbellek=True)
    answers("antigravity", 6, rol="komixi_juri_ikinci_neon")
    blocked(7, rol="komixi_vod_tara"), blocked(8, rol="komixi_juri_ikinci_neon"), blocked(9, rol="haber_ozet")
    assert tell(10) == 1 and kg.degerlendiren(bm, vd, now + 10)[0] == "claude"
    answers("gemini", 11, rol="komixi_vod_tara")
    assert tell(12) == 2 and "yeniden Gemini" in messages[1]


def test_no_judge_is_named_when_nobody_answered_lately_or_neon_is_out(seat, monkeypatch):
    import bm_claude as bc
    import buyuk_model as bm
    tell, answers, blocked, flags, messages, vd, now = seat
    who = lambda when=0: kg.degerlendiren(bm, vd, now + when)
    out = now + 7200
    assert who() == ("belirsiz", out)                                # Neon is out and every Claude review failed
    answers("claude", 1, ok=False)
    assert who(2) == ("belirsiz", out)
    answers("gemini", 3)
    assert who(4) == ("belirsiz", out)                               # that was Neon's last answer before its quota ended
    answers("claude", 5)
    assert who(6) == ("claude", out)
    assert who(86406)[0] == "belirsiz"                               # a day later it says nothing about today
    bc.ucretli_kapat(vd, "test", now + 6)
    assert who(7) == who(86406) == ("yok", out)
    bc.ucretli_ac(vd, now + 7)
    monkeypatch.setattr(bm, "saglayici_soguma_bitisi", lambda s, m, **kw: (None, None))
    assert who(86406) == ("belirsiz", None)
    answers("gemini", 8)
    assert who(9) == ("neon", None)


def test_owner_is_told_that_clips_wait_for_the_second_judge_and_until_when(seat, monkeypatch):
    """Neon and Astra out: Claude scores the clips, but none can pass before one of the two is back."""
    import buyuk_model as bm
    tell, answers, blocked, flags, messages, vd, now = seat
    hour = 3600
    back = {"gemini": 6 * hour, "antigravity": 25 * hour, "codex": 90 * hour}      # the API's credit is used up: only a guess
    monkeypatch.setattr(bm, "saglayici_soguma_bitisi", lambda s, m, **kw: (now + back[s], "limit") if back.get(s) else (None, None))
    monkeypatch.setattr(bm, "odeme_tukendi_aktif", lambda *a, **kw: True)

    def both(when=2):
        """The line for a changed seat and the daily alarm of the same round."""
        messages.clear()
        for name in ("klip-nobet.json", "klip-sessiz-alarm.json"):
            (vd.parent / name).unlink(missing_ok=True)
        tell(when)
        kg.tur_sonu(calisma=vd.parent, cikti=lambda s: None, satirlar=["a: BEKLIYOR_KOTA"], bekliyor=0, simdi=now + when, kayit={})
        assert len(messages) == 2 and "Neon" not in "".join(messages), messages       # the panel calls it Gemini
        return messages

    def waits(until):
        return f"Puanı yeten klipler ikinci hakemi bekliyor: Astra'nın da Gemini'nin de hakkı dolu (en erken dönüş: {until})."
    answers("claude", 1)
    assert all(waits("22.12 16:00") in m for m in both())
    assert "bekleme sonu: 22.12 16:00" in messages[0]                # not the guess for a credit that does not come back
    back["codex"] = 8 * hour
    assert all(waits("21.12 23:00") in m for m in both())
    flags.update(claude_tek_oy=True, claude_min_puan=6)              # one vote is enough while the nearer one is far away
    assert not any("ikinci hakem" in m for m in both())
    back["codex"] = 5 * hour
    assert all(waits("21.12 20:00") in m for m in both())
    flags["claude_tek_oy"] = False
    back["codex"] = None                                             # Astra can be asked: nothing waits for a second judge
    assert not any("ikinci hakem" in m for m in both())
    back["codex"] = 5 * hour
    blocked(10)                                                      # no first judge either
    assert not any("ikinci hakem" in m for m in both(11))


# ------------------------------------------------------------------------------ Astra'nın kendi arızası, tek dönüş saati, başlık
@pytest.fixture
def fault(seat, monkeypatch):
    """Neon out until 16:00 tomorrow, Astra not on any quota pause; `ends(...)` gives the texts of one round's end."""
    import buyuk_model as bm
    tell, answers, blocked, flags, messages, vd, now = seat
    monkeypatch.setattr(bm, "saglayici_soguma_bitisi",
                        lambda s, m, **kw: (now + 25 * 3600, "limit") if s in ("gemini", "antigravity") else (None, None))

    def ends(when, rows=("a: BEKLIYOR_KOTA",), kayit=None):
        messages.clear()
        (vd.parent / "klip-sessiz-alarm.json").unlink(missing_ok=True)
        kg.tur_sonu(calisma=vd.parent, cikti=lambda s: None, satirlar=list(rows), bekliyor=0, simdi=now + when, kayit=kayit or {})
        return "".join(messages)

    return ends, lambda kind, when: bm._astra_ariza_yaz(vd, kind, now + when)


def test_astra_login_fault_is_named_once_and_its_end_too(seat, fault):
    import buyuk_model as bm
    tell, answers, blocked, flags, messages, vd, now = seat
    ends, breaks = fault
    answers("claude", 1)
    assert tell(2) == 1 and "ikinci hakem" not in messages[0]
    breaks("giris", 3)
    assert [tell(4), tell(5)] == [2, 2]                              # the judge is the same; the fault is the news
    for part in ("Astra", "Codex", "yeniden giriş", "ikinci hakemi bekliyor"):
        assert part in messages[1]
    assert "Gemini'nin hakkı dolu, Astra da" not in messages[1]
    breaks("giris", 3 * 3600)
    assert tell(3 * 3600 + 1) == 2                                   # the next round met the same fault
    breaks("hata", 6 * 3600)
    assert tell(6 * 3600 + 1) == 2                                   # nothing the owner could do; the daily alarm has it
    (vd / bm.ASTRA_ARIZA_AD).unlink()                                # Astra answered
    assert [tell(7 * 3600), tell(7 * 3600 + 1)] == [3, 3] and "Astra yeniden cevap veriyor" in messages[2]
    breaks("model", 8 * 3600)
    assert tell(8 * 3600 + 1) == 4 and "Codex" in messages[3] and "güncel" in messages[3] and "giriş" not in messages[3]
    flags["claude_yedek"] = False
    breaks("kurulum", 9 * 3600)
    assert tell(9 * 3600 + 1) == 4


@pytest.mark.parametrize("kind,word", [("giris", "yeniden giriş"), ("model", "güncel"), ("kurulum", "açılmıyor"),
                                       ("hata", "üst üste hata")])
def test_daily_alarm_names_astras_fault_with_only_geminis_return_time(seat, fault, kind, word):
    ends, breaks = fault
    seat[1]("claude", 1)
    breaks(kind, 2)
    text = ends(3)
    assert "Astra" in text and word in text
    assert "ikinci hakemi bekliyor: Gemini'nin hakkı dolu (dönüş: 22.12 16:00), Astra cevap veremiyor." in text
    assert text.count(":00)") == 1 and "Kota sıfırlanması" not in text
    assert "Astra" not in ends(2 + 86400)                            # not asked for a day: an old fault is no news


def test_astras_fault_does_not_count_as_the_single_vote_case(seat, fault):
    ends, breaks = fault
    seat[3].update(claude_tek_oy=True, claude_min_puan=6)
    seat[1]("claude", 1)
    breaks("giris", 2)
    assert "ikinci hakemi bekliyor" in ends(3)


def test_the_alarm_gives_one_return_time(seat, fault, monkeypatch):
    """The blocked-channel record is older than the sentence about the second judge and named another hour beside it."""
    import bm_claude as bc
    import buyuk_model as bm
    import bm_engel
    ends, _ = fault
    now = seat[-1]
    seat[1]("claude", 1)
    event = dict(kanal="komixi", saglayicilar={}, bitis_epoch=now + 7200)
    monkeypatch.setattr(bm_engel, "aktif", lambda *a, **kw: [types.SimpleNamespace(**event)])
    assert "Kota sıfırlanması: 21.12 17:00" in ends(3)
    monkeypatch.setattr(bm, "saglayici_soguma_bitisi", lambda s, m, **kw: (now + 25 * 3600, "limit"))
    text = ends(4)
    assert "(en erken dönüş: 22.12 16:00)" in text and "Kota sıfırlanması" not in text
    bc.ucretli_kapat(seat[-2], "test", now)                          # Astra scores, Claude is closed without an end
    seat[1]("codex", 5)
    text = ends(6)
    assert "Claude'u bekliyor: Claude şu an kullanılamıyor; Gemini'nin dönüşü: 22.12 16:00." in text
    assert "Kota sıfırlanması" not in text


def test_the_end_of_astras_pause_is_not_called_a_quota_reset(seat, fault, monkeypatch):
    import buyuk_model as bm
    import bm_engel
    ends, breaks = fault
    now = seat[-1]
    rows = {"codex/a": {"durum": "ariza", "sifirlama": bm._ist_sonra_str(0, now + 7200)},
            "gemini/n": {"durum": "kota_soguma", "sifirlama": bm._ist_sonra_str(0, now + 90000)}}
    event = types.SimpleNamespace(kanal="komixi", saglayicilar=rows, bitis_epoch=now + 7200)
    monkeypatch.setattr(bm_engel, "aktif", lambda *a, **kw: [event])
    breaks("giris", 2)
    assert "Kota sıfırlanması: 22.12 16:00" in ends(3)
    del rows["gemini/n"]
    assert "Kota sıfırlanması" not in ends(4) and "yeniden giriş" in ends(5)


def test_headline_says_what_happened(alarm):
    run, messages, _, work, now = alarm

    def head(age, **reasons):
        (work / "klip-sessiz-alarm.json").unlink(missing_ok=True)
        run(kayit={"a": record(now - age)}, nedenler=reasons)
        return messages[-1].split(";")[0]
    failed = "Komixi: otomatik gizli YouTube yükleme hatası"
    for name in ("BEKLIYOR_KOTA", "BEKLIYOR_TEKRAR", "TIKANDI", "engelli", "engelli_bekliyor"):
        assert head(3600, **{name: 1}) == "Komixi: klipler bekliyor, yükleme hatası yok"
        assert head(3600, **{name: 1, "HATA": 1}) == failed
    assert head(3600, HATA=1) == failed
    assert head(3600, KanitOkunamadi=1) == "Komixi: klip hattında okunamayan kayıt var"
    assert head(90000, BEKLIYOR_KOTA=1, HATA=1) == "Komixi: son 24 saatte gizli YouTube yüklemesi yok"


def test_paid_use_is_told_once_until_the_owner_reopens(seat):
    import bm_claude as bc
    tell, answers, blocked, flags, messages, vd, now = seat
    answers("claude", 1)
    tell(2)
    bc.ucretli_kapat(vd, "test", now + 3)                            # by the very answer that was logged last
    assert [tell(4), tell(5)] == [2, 2]
    assert "ücretli" in messages[1] and "ucretli-ac" in messages[1] and "Claude da" in messages[1]
    bc.ucretli_ac(vd, now + 6)
    assert tell(7) == 2                                              # open again, but it has not judged anything yet
    answers("claude", 8)
    assert tell(9) == 3 and "ücretli" not in messages[2] and "Claude değerlendiriyor" in messages[2]
    bc.ucretli_kapat(vd, "yine", now + 60)
    assert tell(61) == 4 and "ücretli" in messages[3]


def test_unreadable_paid_record_is_not_told_as_paid_use(seat):
    import bm_claude as bc
    tell, answers, blocked, flags, messages, vd, now = seat
    (vd / bc.UCRETLI_AD).write_text("{", encoding="utf-8")
    assert [tell(1), tell(2)] == [1, 1]
    assert "okunamadı" in messages[0] and "geçti" not in messages[0] and "ucretli-ac" in messages[0]
    bc.ucretli_kapat(vd, "test", now + 3)                            # the real thing is news again
    assert tell(4) == 2 and "ücretli ek kullanıma geçti" in messages[1]


def test_undelivered_change_is_told_by_the_next_round(seat, monkeypatch):
    tell, answers, blocked, flags, messages, vd, now = seat
    answers("claude", -1)
    with monkeypatch.context() as m:
        m.setattr(ky, "telegram_gonder", lambda text: False)
        assert tell() == 0
        m.setattr(ky, "telegram_gonder", lambda text: (_ for _ in ()).throw(OSError("net")))
        assert tell() == 0
    assert [tell(), tell()] == [1, 1]


def test_seat_messages_from_parallel_rounds_are_sent_once(seat):
    tell, answers, blocked, flags, messages, vd, now = seat
    answers("claude", -1)
    with ThreadPoolExecutor(4) as pool:
        list(pool.map(lambda _: tell(), range(4)))
    assert len(messages) == 1
