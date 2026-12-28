"""Scheduled big-model tail: no network, uploads, or live working files."""
import contextlib
import json
import pathlib
import subprocess
import sys

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "tools"))
import klip_otomatik as ko
import klip_sosyal as ks
import klip_yayin as ky
import klip_kanit_oku as kko
import buyuk_model as bm

NEWEST_FIRST = ko.en_yeni_once                       # conftest replaces it in every test; the real one is used below


@pytest.fixture
def tail(tmp_path, monkeypatch):
    events = []

    @contextlib.contextmanager
    def awake(*args, **kwargs):
        events.append("awake+")
        try:
            yield
        finally:
            events.append("awake-")

    @contextlib.contextmanager
    def queue(*args, **kwargs):
        events.append("queue+")
        try:
            yield
        finally:
            events.append("queue-")

    monkeypatch.setattr(ko, "GUNLUK", tmp_path / "logs")
    monkeypatch.setattr(ko, "CALISMA", tmp_path / "work")
    monkeypatch.setattr(ko, "yayincilar", lambda: [])
    monkeypatch.setattr(ko, "panel_hazir_adimi", lambda *args: None)
    monkeypatch.setattr(ko.uyanik_tut, "uyanik", awake)
    monkeypatch.setattr(ko.kk, "GunlukSirasi", queue)
    monkeypatch.setattr(ks, "buyuk_ayar", lambda: {"buyuk_model": {"komixi_etkin": True}})
    monkeypatch.delenv("BUYUK_MODEL_KOMIXI", raising=False)
    monkeypatch.setattr(bm, "veri_dizini", lambda *a, **kw: tmp_path / "budget")
    monkeypatch.setattr(ky, "gonderilenler_oku", lambda: {})
    monkeypatch.setattr(ky, "telegram_gonder", lambda text: True)

    def run(phase, uploaded=0):
        def upload(argv, *, sonuc=None):
            assert argv in (["otomatik-gizli"], ["otomatik-gizli", "--ara"])
            events.append("upload" if len(argv) == 1 else "upload-mid")
            if sonuc is not None:
                sonuc["gizli_yuklenen"] = uploaded
            return phase()

        monkeypatch.setattr(ky, "ana", upload)
        return ko.main([])

    def log():
        return next((tmp_path / "logs").glob("*.log")).read_text(encoding="utf-8")

    return run, log, events


@pytest.mark.parametrize("result", [0, 1])
def test_private_phase_keeps_awake_but_releases_daily_queue(tail, result):
    run, log, events = tail
    assert run(lambda: result) == result
    assert events == ["awake+", "queue+", "queue-", "upload", "awake-"]


def test_seat_changes_are_told_at_the_start_after_each_publisher_and_at_the_end(tail, monkeypatch):
    run, log, events = tail
    import klip_gozetim
    monkeypatch.setattr(klip_gozetim, "nobet_bildir", lambda **kw: events.append("seat"))
    monkeypatch.setattr(ko, "yayincilar", lambda: ["A", "B"])
    monkeypatch.setattr(ko, "yayinci_calistir", lambda ad, daily, **kw: events.append(ad) or 0)
    run(lambda: 0)
    assert events == ["awake+", "seat", "queue+", "A", "seat", "B", "seat", "queue-", "upload", "seat", "awake-"]


@pytest.mark.parametrize("big,order", [(True, ["C", "A", "B"]), (False, ["A", "B", "C"])])
def test_big_model_round_starts_with_the_publisher_of_the_newest_stream(tail, monkeypatch, big, order):
    """The daily scan allowance is small, so the round itself must ask for the newest stream before it starts."""
    run, log, events = tail
    monkeypatch.setattr(ko, "en_yeni_once", NEWEST_FIRST)
    if not big:
        monkeypatch.setattr(ks, "buyuk_ayar", lambda: {"buyuk_model": {"komixi_etkin": False}})
    scans, produced = [], []

    def command(cmd, **kw):
        if cmd[-1] == "tara":
            scans.append(cmd)
            return subprocess.CompletedProcess(cmd, 0, json.dumps({"yeni": [{"yayinci": "C"}, {"yayinci": "A"}]}), "")
        return subprocess.CompletedProcess(cmd, 0, "abc123\n", "")

    monkeypatch.setattr(ko.subprocess, "run", command)
    monkeypatch.setattr(ko, "yayincilar", lambda: ["A", "B", "C"])
    monkeypatch.setattr(ko, "yayinci_calistir", lambda ad, daily, **kw: produced.append(ad) or 0)
    assert run(lambda: 0) == 0
    assert (produced, len(scans)) == (order, int(big))
    assert f"(bu tur sırası): {', '.join(order)}" in log()


def test_upload_runs_after_each_producing_publisher_with_the_queue_released(tail, monkeypatch):
    """Item 10: clips do not wait for the end of a round that can take hours."""
    run, log, events = tail
    rounds, seen = [], []
    monkeypatch.setattr(ko, "yayincilar", lambda: ["A", "B", "C", "D"])
    monkeypatch.setattr(ko, "yayinci_calistir",
                        lambda ad, daily, **kw: events.append(ad) or {"A": 2, "B": 0, "C": -1001, "D": 1}[ad])
    real_queue = ko.kk.GunlukSirasi
    monkeypatch.setattr(ko.kk, "GunlukSirasi", lambda d, tur: rounds.append(tur) or real_queue(d, tur))

    def phase():
        seen.append((ko.CALISMA / ko.kk.KILIT_ADI).exists())
        return 0

    run(phase, uploaded=3)
    assert events == ["awake+", "queue+", "A", "queue-", "upload-mid", "queue+", "B", "C", "queue-", "upload-mid",
                      "queue+", "D", "queue-", "upload", "awake-"]       # D is the last one: the final step takes it
    assert seen == [False] * 3 and len(set(rounds)) == 1                 # no clip lock held; one round identity
    assert log().splitlines()[-1].endswith("4 yeni klip, 3 gizli yüklendi")


def test_live_clips_made_inside_the_round_are_uploaded_without_waiting_for_its_end(tail, monkeypatch):
    """The live round cannot upload while this round owns the queue (item 4), so this round does it."""
    run, log, events = tail
    monkeypatch.setattr(ko, "yayincilar", lambda: ["A", "B", "C"])

    def publisher(ad, daily, **kw):
        events.append(ad)
        if ad == "A":
            clip = ko.CALISMA / "cikti" / "x-20261227-1" / "canli-01.mp4"
            clip.parent.mkdir(parents=True)
            clip.write_bytes(b"live")
        return 0

    monkeypatch.setattr(ko, "yayinci_calistir", publisher)
    run(lambda: 0)
    assert events == ["awake+", "queue+", "A", "queue-", "upload-mid", "queue+", "B", "C", "queue-", "upload", "awake-"]


def test_failed_mid_round_upload_counts_and_the_final_step_still_runs(tail, monkeypatch):
    import klip_gozetim
    run, log, events = tail
    ends, results = [], []
    monkeypatch.setattr(klip_gozetim, "tur_sonu", lambda **kw: ends.append(kw))
    monkeypatch.setattr(ko, "yayincilar", lambda: ["A", "B"])
    monkeypatch.setattr(ko, "yayinci_calistir", lambda ad, daily, **kw: 1)

    def upload(argv, *, sonuc):
        results.append(sonuc)
        print('otomatik onay: x  A / Oyun  "  A: engelli_bekliyor (en erken sıfırlanma: ?): kota"')
        if "--ara" in argv:
            raise OSError("disk full")
        sonuc["tur_sonucu"] = "success"
        return 0

    monkeypatch.setattr(ky, "ana", upload)
    assert ko.main([]) == 1
    assert len(results) == 2 and results[0] is results[1]                # one dictionary: limits hold across the calls
    assert ends[0]["hata_sayisi"] == 1
    assert log().count("HATA: büyük model gizli yükleme turu tamamlanamadı: OSError: disk full") == 1
    assert not any("otomatik onay" in s for s in ends[0]["satirlar"][-1:])


def test_queue_taken_by_another_round_after_a_mid_upload_ends_the_publisher_loop(tail, monkeypatch):
    run, log, events = tail
    real_queue, entries = ko.kk.GunlukSirasi, []

    def queue(d, tur):
        entries.append(tur)
        if len(entries) > 1:
            raise ko.kk.KilitDolu("günlük klip üretiminin sırası")
        return real_queue(d, tur)

    monkeypatch.setattr(ko.kk, "GunlukSirasi", queue)
    monkeypatch.setattr(ko, "BEKLEME_SN", 0)
    monkeypatch.setattr(ko, "yayincilar", lambda: ["A", "B"])
    monkeypatch.setattr(ko, "yayinci_calistir", lambda ad, daily, **kw: events.append(ad) or 1)
    assert run(lambda: 0) == 0
    assert events == ["awake+", "queue+", "A", "queue-", "upload-mid", "upload", "awake-"]
    assert "kalan yayıncılar bu turda atlandı" in log()


def test_round_log_names_the_seat_really_in_use(tail, monkeypatch):
    import klip_gozetim
    run, log, events = tail
    seat = ["claude"]
    monkeypatch.setattr(klip_gozetim, "degerlendiren", lambda bm, vd, simdi=None: (seat[0], None))
    monkeypatch.setenv("BUYUK_MODEL_KOMIXI", "1")
    monkeypatch.setattr(ko, "yayincilar", lambda: ["A", "B", "C"])

    def produce(ad, daily, **kw):
        seat[0] = {"A": "claude", "B": "yok", "C": "neon"}[ad]
        return 0

    monkeypatch.setattr(ko, "yayinci_calistir", produce)
    run(lambda: 0)
    lines = [s.split("Değerlendirme: ", 1)[1] for s in log().splitlines() if "Değerlendirme: " in s]
    assert len(lines) == 3                                          # once at the start, then only when it changes
    assert lines[0].startswith("Claude") and "sesi duymaz" in lines[0] and "Gemini izle" not in lines[0]
    assert "bekler" in lines[1] and "izle+dinle" not in lines[1]
    assert lines[2].startswith("Gemini izle+dinle")
    assert "belli değil" in ko.koltuk_metni("belirsiz", {})          # every answer of `degerlendiren` has a line


def test_big_run_logs_checkout_commit_before_production(tail, monkeypatch):
    run, log, events = tail
    cp = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ko.KOK, capture_output=True, text=True, check=True)

    def produce(ad, daily, **kw):
        assert cp.stdout.strip() in log()
        return 0

    monkeypatch.setattr(ko, "yayincilar", lambda: ["A"])
    monkeypatch.setattr(ko, "yayinci_calistir", produce)
    assert run(lambda: 0) == 0
    assert f"Çalışan commit: {cp.stdout.strip()}" in log()


@pytest.mark.parametrize("error", [kko.ManifestBozuk("manifest invalid"), OSError("disk full")])
def test_private_phase_exception_is_logged_and_summary_survives(tail, error):
    run, log, events = tail

    def fail():
        raise error

    assert run(fail) == 1
    text = log()
    assert f"HATA: büyük model gizli yükleme turu tamamlanamadı: {type(error).__name__}: {error}" in text
    assert "Uyarı: 1 adımda hata oldu (ayrıntı yukarıda)" in text
    assert text.splitlines()[-1].endswith("0 yeni klip, 0 gizli yüklendi")
    assert events[-1] == "awake-"


def test_private_phase_stdout_stderr_reasons_reach_daily_log(tail):
    run, log, events = tail

    def fail():
        print("approval reason: missing evidence")
        print("HATA: gh workflow run failed", file=sys.stderr)
        return 1

    assert run(fail) == 1
    text = log()
    assert "approval reason: missing evidence" in text
    assert "HATA: gh workflow run failed" in text
    assert text.index("gh workflow run failed") < text.index("ayrıntı yukarıda")


def test_private_phase_inherited_child_stderr_reaches_daily_log(tail):
    run, log, events = tail

    def phase():
        subprocess.run([sys.executable, "-c", "import sys; print('child error token=SECRET', file=sys.stderr)"], check=True)
        return 0

    assert run(phase) == 0
    assert "child error token=***" in log()
    assert "SECRET" not in log()


def test_big_run_alerts_once_for_stall_and_records_reason_counts(tail, monkeypatch):
    run, log, events = tail
    messages = []
    monkeypatch.setattr(ky, "telegram_gonder", lambda text: messages.append(text) or True)
    monkeypatch.setattr(ko, "panel_hazir_adimi", lambda *a: {"bekliyor": 4})
    def phase():
        print("a: BEKLIYOR_KOTA")
        print("b: KanitOkunamadi")
        return 1
    assert run(phase) == 1
    assert run(phase) == 1
    assert len(messages) == 1
    assert "bekleyen: 0" in messages[0]
    assert "hakem hakkı dolduğu için bekleyen klip: 1" in messages[0]
    assert "okunamayan kayıt dosyası: 1" in messages[0]
    assert "hata veren adım: 1" in messages[0]


def test_big_summary_counts_successful_private_uploads_from_phase_result(tail, monkeypatch):
    run, log, events = tail
    monkeypatch.setattr(ko, "yayincilar", lambda: ["A"])
    monkeypatch.setattr(ko, "yayinci_calistir", lambda *a, **kw: 3)
    assert run(lambda: 0, uploaded=2) == 0
    assert log().splitlines()[-1].endswith("3 yeni klip, 2 gizli yüklendi")


@pytest.mark.parametrize("error", [KeyboardInterrupt(), SystemExit(7)])
def test_process_control_exception_propagates_and_restores_streams(tail, error):
    run, log, events = tail
    stdout, stderr = sys.stdout, sys.stderr

    def stop():
        print("last partial reason", end="")
        raise error

    with pytest.raises(type(error)):
        run(stop)
    assert events == ["awake+", "queue+", "queue-", "upload", "awake-"]
    assert sys.stdout is stdout and sys.stderr is stderr
    assert log().splitlines()[-1].endswith("last partial reason")


def test_partial_private_phase_output_is_masked_before_exception_summary(tail):
    run, log, events = tail

    def fail():
        sys.stdout.write("reason token=SUP")
        sys.stdout.write("ERSECRET")
        raise OSError("phase failed")

    assert run(fail) == 1
    text = log()
    assert "reason token=***" in text
    assert "SUPERSECRET" not in text
    assert text.index("reason token=***") < text.index("HATA: büyük model")


@pytest.mark.parametrize("dry", [False, True])
def test_switch_off_or_dry_run_never_enters_private_phase(tail, monkeypatch, dry):
    run, log, events = tail
    if not dry:
        monkeypatch.setattr(ks, "buyuk_ayar", lambda: {"buyuk_model": {"komixi_etkin": False}})
    monkeypatch.setattr(ky, "ana", lambda *args: pytest.fail("private phase must stay disabled"))
    monkeypatch.setattr(ky, "telegram_gonder", lambda *a: pytest.fail("alarm must stay disabled"))
    monkeypatch.setattr(bm, "butce_ozeti", lambda *a, **kw: pytest.fail("budget must stay disabled"))
    assert ko.main(["--kuru"] if dry else []) == 0
    assert events == ([] if dry else ["awake+", "queue+", "queue-", "awake-"])
    lines = [line[9:] for line in log().splitlines()]
    assert lines == [
        "Klip çıkarma turu başladı",
        "Etkin yayıncı (bu tur sırası): (yok)",
        "Klip hattı panelde durdu: paylaşım yalnız içerik panelinden 'Paylaş' komutuyla (bu tur yükleme yok)",
        "0 yeni klip onay bekliyor",
    ]

def test_switch_off_during_production_uses_base_tail(tail, monkeypatch):
    run, log, events = tail
    def panel(*a):
        monkeypatch.setattr(ks, "buyuk_ayar", lambda: {"buyuk_model": {"komixi_etkin": False}})
        return {"bekliyor": 321}
    monkeypatch.setattr(ko, "panel_hazir_adimi", panel)
    assert run(lambda: pytest.fail("private phase after switch off")) == 0
    text = log()
    assert "Komixi bütçesi" not in text
    assert "Sessiz durma" not in text
    assert text.splitlines()[-1].endswith("0 yeni klip onay bekliyor")

def test_inherited_child_output_is_marked_as_deferred_command_block(tail):
    run, log, events = tail
    def phase():
        subprocess.run([sys.executable, "-c", "print('child token=HIDDEN')"], check=True)
        print("later Python line")
        return 0
    assert run(phase) == 0
    text = log()
    assert "[otomatik-gizli: alt süreç çıktısı BAŞLANGIÇ (gecikmeli blok)]" in text
    assert "[otomatik-gizli: alt süreç çıktısı BİTİŞ]" in text
    assert text.index("BAŞLANGIÇ") < text.index("child token=***") < text.index("BİTİŞ")
    assert "HIDDEN" not in text

def test_switch_off_during_private_phase_uses_base_tail(tail, monkeypatch):
    run, log, events = tail
    def phase():
        monkeypatch.setattr(ks, "buyuk_ayar", lambda: {"buyuk_model": {"komixi_etkin": False}})
        return 0
    assert run(phase) == 0
    assert "Klip hattı panelde durdu:" in log()
    assert "Komixi bütçesi" not in log()
    assert log().splitlines()[-1].endswith("0 yeni klip onay bekliyor")

@pytest.mark.parametrize("field", ["access_token", "client_secret", "refresh_token", "api_key", "token", "password",
                                   "key", "secret", "belirteç", "belirtec"])
@pytest.mark.parametrize("source", ["stdout", "stderr", "child", "exception"])
def test_structured_credentials_never_reach_log_or_cache(tail, monkeypatch, field, source):
    import json
    run, log, events = tail
    marker = "DUMMY_CREDENTIAL_723"
    payload = json.dumps({field: marker}) + " Authorization: Bearer " + marker
    cached = []
    original = ko.Gunluk.kapat
    def close(daily):
        cached.extend(daily.satirlar)
        original(daily)
    monkeypatch.setattr(ko.Gunluk, "kapat", close)
    def phase():
        if source == "exception":
            raise OSError(payload)
        if source == "child":
            subprocess.run([sys.executable, "-c", "print(" + repr(payload) + ")"], check=True)
        else:
            print(payload, file=sys.stderr if source == "stderr" else sys.stdout)
        return 0
    assert run(phase) == (1 if source == "exception" else 0)
    assert marker not in log()
    assert all(marker not in line for line in cached)

@pytest.mark.parametrize("boundary", ["enter", "exit"])
@pytest.mark.parametrize("error", [ko.kk.KilitDolu("fixture"), OSError("fixture")])
def test_daily_queue_failure_is_logged_with_final_summary(tail, monkeypatch, boundary, error):
    run, log, events = tail
    @contextlib.contextmanager
    def queue(*a, **kw):
        if boundary == "enter":
            raise error
        yield
        raise error
    monkeypatch.setattr(ko.kk, "GunlukSirasi", queue)
    assert run(lambda: 0) == 1
    assert type(error).__name__ in log()
    assert log().splitlines()[-1].endswith("0 yeni klip, 0 gizli yüklendi")
    assert events[-1] == "awake-"

@pytest.mark.parametrize("boundary", ["enter", "exit"])
@pytest.mark.parametrize("error", [KeyboardInterrupt(), SystemExit(7)])
def test_daily_queue_process_control_propagates_and_releases_awake(tail, monkeypatch, boundary, error):
    run, log, events = tail
    @contextlib.contextmanager
    def queue(*a, **kw):
        if boundary == "enter":
            raise error
        yield
        raise error
    monkeypatch.setattr(ko.kk, "GunlukSirasi", queue)
    with pytest.raises(type(error)):
        run(lambda: 0)
    assert events[-1] == "awake-"


def test_repeated_queue_failure_alerts_once_before_private_phase(tail, monkeypatch):
    run, log, events = tail
    messages = []
    monkeypatch.setattr(ky, "telegram_gonder", lambda text: messages.append(text) or True)
    monkeypatch.setattr(ko.time, "time", lambda: 1797854400)

    def broken(*args):
        raise OSError("queue")

    monkeypatch.setattr(ko.kk, "GunlukSirasi", broken)
    assert [run(lambda: 0) for _ in range(2)] == [1, 1]
    assert "upload" not in events
    assert len(messages) == 1
    assert "hata veren adım: 1" in messages[0]


@pytest.mark.parametrize("title", ["Ring Bearer Boss'u TEK ATTIM", "Bearer of Bad News"])
def test_bearer_in_title_is_preserved(title):
    assert ko.temizle(title) == title


@pytest.mark.parametrize("template", ["Authorization: token {}", "authorization: Basic {}",
                                      "https://api.telegram.org/bot12345:{}/sendMessage",
                                      "https://api.telegram.org/bot{}:AA/sendMessage",
                                      '"Authorization": "Bearer {}"', "'Authorization': 'Bearer {}'"])
def test_header_and_bot_path_are_masked(template):
    assert "DUMMY" not in ko.temizle(template.format("DUMMY"))


@pytest.mark.parametrize("argv", [[], ["--kuru"]])
def test_off_panel_exception_propagates(tail, monkeypatch, argv):
    monkeypatch.setattr(ks, "buyuk_ayar", lambda: {})

    def broken(*args):
        raise OSError("panel")

    monkeypatch.setattr(ko, "panel_hazir_adimi", broken)
    with pytest.raises(OSError, match="panel"):
        ko.main(argv)


def test_private_phase_diagnostic_without_failure_exit_alerts(tail, monkeypatch):
    run, _, _ = tail
    messages = []
    monkeypatch.setattr(ky, "telegram_gonder", lambda text: messages.append(text) or True)

    def phase():
        print("GitHub turu sonucu: failure")
        return 0

    assert run(phase) == 0
    assert len(messages) == 1


def test_structured_success_overrides_workflow_text_in_title(tail, monkeypatch):
    messages = []
    monkeypatch.setattr(ky, "telegram_gonder", lambda text: messages.append(text) or True)

    def upload(argv, *, sonuc):
        sonuc.update(tur_sonucu="success")
        print('otomatik onay: x  A / Oyun  "başlık')
        print("GitHub turu sonucu: failure")
        print("  A: engelli_bekliyor (en erken sıfırlanma: ?): kota")
        print('son"')
        return 0

    monkeypatch.setattr(ky, "ana", upload)
    assert ko.main([]) == 0
    assert messages == []


def test_producer_failure_does_not_alert_or_burn_daily_slot(tail, monkeypatch):
    """A non-zero producer exit is not a private-upload stall; the day's alarm stays free."""
    import datetime as dt
    import time as _time
    messages = []
    monkeypatch.setattr(ky, "telegram_gonder", lambda text: messages.append(text) or True)

    class Lock:
        elde = True

        def __init__(self, *args, **kwargs):
            pass

        def al(self):
            pass

        def birak(self):
            pass

    monkeypatch.setattr(ko, "yayincilar", lambda: ["A", "B"])
    monkeypatch.setattr(ko.kk, "Kilit", Lock)
    monkeypatch.setattr(ko.kk, "oncelige_yol_ver", lambda *args: None)
    monkeypatch.setattr(ko, "sira_yaz", lambda *args, **kwargs: None)
    monkeypatch.setattr(ko, "panel_hazir_adimi", lambda *args: {"bekliyor": 3})
    monkeypatch.setattr(ko, "yayinci_calistir", lambda ad, log, **kw: -1000 if ad == "A" else 1)
    fresh = dt.datetime.fromtimestamp(_time.time() - 60, dt.timezone.utc).isoformat(timespec="seconds")
    receipt = {"k": {"gizli": True, "sosyal_tur": "klip", "platform": "youtube", "durum": "tamam",
                     "kimlik": "x", "zaman": fresh}}

    def phase(result, code, uploaded):
        def upload(argv, *, sonuc):
            sonuc.update(uygun=1, tur_sonucu=result, kayit=receipt, gizli_yuklenen=uploaded)
            return code
        return upload

    monkeypatch.setattr(ky, "ana", phase("success", 0, 1))
    assert ko.main([]) == 1
    assert messages == []
    monkeypatch.setattr(ko, "yayinci_calistir", lambda ad, log, **kw: 0)
    monkeypatch.setattr(ky, "ana", phase("failure", 1, 0))
    assert ko.main([]) == 1
    assert len(messages) == 1


def test_unreadable_streamer_list_counts_as_private_failure(tail, monkeypatch):
    run, _, _ = tail
    seen = []
    import klip_gozetim
    monkeypatch.setattr(klip_gozetim, "tur_sonu", lambda **kw: seen.append(kw.get("hata_sayisi")))

    def broken():
        raise OSError("list")

    monkeypatch.setattr(ko, "yayincilar", broken)
    assert run(lambda: 0) == 1
    assert seen and seen[-1] >= 1
