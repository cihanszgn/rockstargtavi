"""Scheduled big-model tail: no network, uploads, or live working files."""
import contextlib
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
            assert argv == ["otomatik-gizli"]
            events.append("upload")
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


def test_big_run_logs_checkout_commit_before_production(tail, monkeypatch):
    run, log, events = tail
    cp = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ko.KOK, capture_output=True, text=True, check=True)

    def produce(ad, daily):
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
    assert "bekleyen: 4" in messages[0]
    assert "BEKLIYOR_KOTA: 1" in messages[0]
    assert "KanitOkunamadi: 1" in messages[0]
    assert "HATA: 1" in messages[0]


def test_big_summary_counts_successful_private_uploads_from_phase_result(tail, monkeypatch):
    run, log, events = tail
    monkeypatch.setattr(ko, "yayincilar", lambda: ["A"])
    monkeypatch.setattr(ko, "yayinci_calistir", lambda *a: 3)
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
