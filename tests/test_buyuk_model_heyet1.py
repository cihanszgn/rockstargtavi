"""Regression tests for review-panel findings HEYET-1 on tools/buyuk_model.py (F2, F3, F8, F9, F12, F14, F17).

Offline: fake provider hook / mocked subprocess, temp ledger + temp quota board only.
"""
from __future__ import annotations

import contextlib
import datetime
import json
import os
import pathlib
import subprocess
import sys
import time
from unittest import mock

import pytest

KOK = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(KOK / "tools"))
import buyuk_model as bm  # noqa: E402

UTC = datetime.timezone.utc
IST = datetime.timezone(datetime.timedelta(hours=3))
SCHEMA_SIMPLE = {
    "type": "object",
    "required": ["ok", "puan"],
    "properties": {"ok": {"type": "boolean"}, "puan": {"type": "number", "minimum": 0, "maximum": 10}},
    "additionalProperties": False,
}
TS = datetime.datetime(2026, 12, 15, 9, 0, tzinfo=UTC).timestamp()  # 12:00 IST
SIFIR_TABAN = {"voice": 0.0, "news": 0.0, "komixi": 0.0, "backfill": 0.0}


def _tamam(**kw):
    return '{"ok": true, "puan": 7}', {}


@pytest.fixture
def izole(tmp_path, monkeypatch):
    """Temp ledger, empty temp quota board and a temp kota.py: the real shared board is never touched."""
    monkeypatch.delenv("BUYUK_MODEL_KOMIXI", raising=False)
    monkeypatch.setenv("BUYUK_MODEL_VERI_DIZINI", str(tmp_path))
    monkeypatch.setenv("KOTA_DURUMU_YOLU", str(tmp_path / "bos-pano.json"))
    sahte_kota_py = tmp_path / "kota.py"
    sahte_kota_py.write_text("# mock\n", encoding="utf-8")
    monkeypatch.setenv("KOTA_PY_YOLU", str(sahte_kota_py))
    return tmp_path


# ---------------------------------------------------------------------------------------------------------------
# F2 — naive "YYYY-MM-DD HH:MM" reset strings are IST (+03:00) on every host
# ---------------------------------------------------------------------------------------------------------------
def test_f2_naif_dizge_host_saat_diliminden_bagimsiz_ist_olarak_cozulur():
    beklenen = datetime.datetime(2026, 12, 15, 9, 0, tzinfo=UTC).timestamp()
    assert bm._tarih_epoch("2026-12-15 12:00") == beklenen
    assert bm._tarih_epoch("2026-12-15 12:00:30") == beklenen + 30
    assert bm._tarih_epoch("2026-12-15T12:00:00") == beklenen
    assert bm._tarih_epoch("2026-12-15T09:00:00Z") == beklenen
    assert bm._tarih_epoch("2026-12-15T10:00:00+01:00") == beklenen
    assert bm._tarih_epoch("") is None and bm._tarih_epoch("yarin") is None


def _tz_altsurec(tz: str, tmp_path: pathlib.Path) -> dict:
    env = {**os.environ, "TZ": tz, "PYTHONUTF8": "1"}
    env.pop("BUYUK_MODEL_KOMIXI", None)
    r = subprocess.run(
        [sys.executable, str(KOK / "tests" / "tz_altsurec_f2.py"), str(tmp_path / "tz")],
        env=env, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180,
    )
    assert r.returncode == 0, (r.stdout[-800:], r.stderr[-2500:])
    return json.loads(r.stdout.strip().splitlines()[-1])


@pytest.mark.parametrize("tz, host_ofset_sn", [("UTC", 0), ("JST-9", 9 * 3600), ("EST5", -5 * 3600)])
def test_f2_arti_uc_olmayan_hostta_sifirlama_saati_kaymaz(tz, host_ofset_sn, tmp_path):
    """Host in UTC / UTC+9 / UTC-5: every reset string round-trips to the intended moment (old code: +3 h in UTC)."""
    o = _tz_altsurec(tz, tmp_path)
    assert o["host_ofset_sn"] == host_ofset_sn  # the child really ran in a non-+3 zone
    now = o["now"]

    # 5-minute lock-busy reset parses back to ~5 min ahead (rounded up to the minute), not 3 h 5 min.
    assert 300 <= o["bes_dk_fark_sn"] <= 360, o["bes_dk_fark_sn"]

    ist = datetime.datetime.fromtimestamp(now, tz=IST)
    gece = (ist + datetime.timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    assert o["gece_yarisi_str"] == gece.strftime("%Y-%m-%d %H:%M")
    assert o["gece_yarisi_epoch"] == gece.timestamp()

    sabit = datetime.datetime(2026, 12, 15, 9, 0, tzinfo=UTC).timestamp()
    assert o["sabit_dk"] == sabit and o["sabit_sn"] == sabit + 30
    assert o["iso_naif"] == sabit and o["iso_z"] == sabit and o["iso_ofsetli"] == sabit

    # yayin_klip: a VOD blocked by a 5-minute lock-busy error is retried after 10 minutes.
    assert 300 <= o["vod_sifirlama_epoch_fark_sn"] <= 360
    assert o["vod_bekliyor_1dk_sonra"] is True
    assert o["vod_bekliyor_10dk_sonra"] is False
    assert o["vod_eski_kayit_bekliyor_10dk_sonra"] is False

    # Shared board entry ("until" in kota.py's host-local format) -> reported as the same moment in IST.
    assert o["pano_engel_epoch"] == o["pano_until_host_yerel_epoch"]
    assert o["pano_engel"] == datetime.datetime.fromtimestamp(o["pano_until_host_yerel_epoch"], tz=IST).strftime(
        "%Y-%m-%d %H:%M")

    # Real usage-limit error "resets in 2h": reported reset = now + 2 h; the board still gets HOST-LOCAL time.
    assert abs(o["kota_engel_epoch"] - o["kota_beklenen_epoch"]) <= 60
    assert o["kota_soguma_epoch"] == o["kota_beklenen_epoch"]
    host_yerel = datetime.datetime(2026, 12, 15, 12, 0) + datetime.timedelta(seconds=host_ofset_sn)
    assert o["kota_py_argv_bitis"] == host_yerel.strftime("%Y-%m-%d %H:%M")


# ---------------------------------------------------------------------------------------------------------------
# F3 — ledger lock correctness (Windows handle semantics, stale/steal rules, crash cleanup)
# ---------------------------------------------------------------------------------------------------------------
def test_f3_acik_okuyucu_tutamaci_kilidi_oksuz_birakmaz(tmp_path):
    """A foreign read handle on the lock file while the owner releases must not leave the lock stuck."""
    kilit = tmp_path / "butce.lock"
    with bm._dosya_kilidi(kilit, bekle_sn=1.0):
        okuyucu = open(kilit, "rb")  # e.g. another waiter inspecting the lock, an indexer or AV scanner
    try:
        t0 = time.monotonic()
        with bm._dosya_kilidi(kilit, bekle_sn=0.5):
            pass
        sure = time.monotonic() - t0
    finally:
        okuyucu.close()
    assert sure < 0.3, sure


def test_f3_canli_sahibin_kilidi_yasi_buyuk_olsa_da_calinmaz(tmp_path):
    """(a) a live owner keeps the lock even when the lock file looks very old."""
    kilit = tmp_path / "butce.lock"
    with bm._dosya_kilidi(kilit, bekle_sn=1.0):
        eski = time.time() - 3600
        os.utime(kilit, (eski, eski))
        with pytest.raises(TimeoutError):
            with bm._dosya_kilidi(kilit, bekle_sn=0.3):
                pass
    with bm._dosya_kilidi(kilit, bekle_sn=0.3):  # free again after the owner leaves
        pass


def _cokmus_sahip(kilit: pathlib.Path, makine_adi: str) -> None:
    """Run a child that takes the lock and dies while holding it (os._exit skips every cleanup handler)."""
    kod = (
        "import os, sys, socket, pathlib\n"
        f"socket.gethostname = lambda: {makine_adi!a}\n"
        f"sys.path.insert(0, {str(KOK / 'tools')!r})\n"
        "import buyuk_model as bm\n"
        f"with bm._dosya_kilidi(pathlib.Path({str(kilit)!r}), bekle_sn=5.0):\n"
        "    os._exit(0)\n"
    )
    p = subprocess.run([sys.executable, "-c", kod], env={**os.environ, "PYTHONUTF8": "1"},
                       capture_output=True, text=True, timeout=60)
    assert p.returncode == 0, p.stderr[-1500:]


@pytest.mark.parametrize("makine_adi", ["DUZ-PC", "CİHAN-PC ÖZEL"])
def test_f3_cokmus_sahibin_kilidi_hemen_alinir(tmp_path, monkeypatch, makine_adi):
    """(c) a holder that crashed leaves no lock behind, also when the hostname is not ASCII."""
    kilit = tmp_path / "butce.lock"
    monkeypatch.setattr(bm.socket, "gethostname", lambda: makine_adi)
    _cokmus_sahip(kilit, makine_adi)
    t0 = time.monotonic()
    with bm._dosya_kilidi(kilit, bekle_sn=0.5):
        pass
    assert time.monotonic() - t0 < 0.3


def test_f3_eski_surumden_kalan_kilit_dosyasi_kilit_sayilmaz(tmp_path):
    """A leftover lock FILE (old "<pid> <host>" format, any age) is not a held lock."""
    kilit = tmp_path / "butce.lock"
    kilit.write_text(f"{os.getpid()} baska-makine\n", encoding="ascii")
    t0 = time.monotonic()
    with bm._dosya_kilidi(kilit, bekle_sn=0.5):
        pass
    assert time.monotonic() - t0 < 0.3


def test_f3_kilit_acilirken_gecici_permission_error_yeniden_denenir(tmp_path, monkeypatch):
    """(d) PermissionError while opening the lock file (delete-pending / sharing violation) = busy, retry."""
    kilit = tmp_path / "butce.lock"
    gercek_open = os.open
    sayac = {"n": 0}

    def sahte_open(yol, *a, **k):
        if str(yol).endswith("butce.lock") and sayac["n"] < 3:
            sayac["n"] += 1
            raise PermissionError(13, "Access is denied")
        return gercek_open(yol, *a, **k)

    monkeypatch.setattr(bm.os, "open", sahte_open)
    with bm._dosya_kilidi(kilit, bekle_sn=2.0):
        pass
    assert sayac["n"] == 3


def test_f3_kilit_hic_acilamazsa_ham_hata_degil_kilit_mesgul(izole, monkeypatch):
    gercek_open = os.open

    def sahte_open(yol, *a, **k):
        if str(yol).endswith("butce.lock"):
            raise PermissionError(13, "Access is denied")
        return gercek_open(yol, *a, **k)

    monkeypatch.setattr(bm.os, "open", sahte_open)
    monkeypatch.setattr(bm, "KILIT_BEKLE_SN", 0.15)
    with pytest.raises(bm.BuyukModelKilitMesgul):
        bm._butce_kontrol_ve_ayir("neon", "voice", veri_dizin=izole, simdi=TS, tuket=True)
    assert not (izole / "butce.json").exists()  # nothing was reserved


def _defter(vd: pathlib.Path) -> dict:
    return json.loads((vd / "butce.json").read_text(encoding="utf-8"))


def _tmp_dosyalari(vd: pathlib.Path) -> list[str]:
    return sorted(p.name for p in vd.glob("*.tmp"))


@pytest.mark.skipif(os.name != "nt", reason="open readers block os.replace only on Windows")
def test_f3_okuyucu_defteri_acik_tutarken_ayirma_ham_permission_error_vermez(izole, monkeypatch):
    """An unlocked reader holding butce.json open makes os.replace fail on Windows: fail closed, typed, no leak."""
    monkeypatch.setattr(bm, "YAZMA_TEKRAR_SN", 0.2, raising=False)
    assert bm._butce_kontrol_ve_ayir("neon", "voice", veri_dizin=izole, simdi=TS, tuket=True)[0]
    okuyucu = open(izole / "butce.json", "rb")
    try:
        with pytest.raises(bm.BuyukModelKilitMesgul) as hata:
            bm._butce_kontrol_ve_ayir("neon", "voice", veri_dizin=izole, simdi=TS, tuket=True)
    finally:
        okuyucu.close()
    assert _defter(izole)["toplam"]["neon"] == 1  # the failed reservation was not recorded
    assert _tmp_dosyalari(izole) == []
    fark = bm._tarih_epoch(hata.value.en_erken_sifirlama) - TS
    assert 300 <= fark <= 360  # transient: retry in ~5 min, never midnight
    assert bm._butce_kontrol_ve_ayir("neon", "voice", veri_dizin=izole, simdi=TS, tuket=True)[0]
    assert _defter(izole)["toplam"]["neon"] == 2


def test_f3_defter_yazimi_gecici_permission_error_sonrasi_basarir(izole, monkeypatch):
    gercek = os.replace
    sayac = {"n": 0}

    def sahte_replace(kaynak, hedef):
        if str(hedef).endswith("butce.json") and sayac["n"] < 2:
            sayac["n"] += 1
            raise PermissionError(13, "Access is denied")
        return gercek(kaynak, hedef)

    monkeypatch.setattr(bm.os, "replace", sahte_replace)
    assert bm._butce_kontrol_ve_ayir("neon", "voice", veri_dizin=izole, simdi=TS, tuket=True)[0]
    assert sayac["n"] == 2
    assert _defter(izole)["toplam"]["neon"] == 1
    assert _tmp_dosyalari(izole) == []


def test_f3_defter_yazimi_hic_basarmazsa_kilit_mesgul_ve_tmp_kalmaz(izole, monkeypatch):
    def sahte_replace(kaynak, hedef):
        raise PermissionError(13, "Access is denied")

    monkeypatch.setattr(bm.os, "replace", sahte_replace)
    monkeypatch.setattr(bm, "YAZMA_TEKRAR_SN", 0.1, raising=False)
    with pytest.raises(bm.BuyukModelKilitMesgul):
        bm._butce_kontrol_ve_ayir("neon", "voice", veri_dizin=izole, simdi=TS, tuket=True)
    assert _tmp_dosyalari(izole) == []
    assert not (izole / "butce.json").exists()


def test_f3_okuma_gecici_permission_error_bozuk_defter_sayilmaz(izole, monkeypatch):
    """The unlocked summary reader must not report a healthy ledger as corrupt during a concurrent replace."""
    assert bm._butce_kontrol_ve_ayir("neon", "voice", veri_dizin=izole, simdi=TS, tuket=True)[0]
    gercek = pathlib.Path.read_text
    sayac = {"n": 0}

    def sahte_read_text(self, *a, **k):
        if self.name == "butce.json" and sayac["n"] < 2:
            sayac["n"] += 1
            raise PermissionError(13, "Permission denied")
        return gercek(self, *a, **k)

    monkeypatch.setattr(pathlib.Path, "read_text", sahte_read_text)
    oz = bm.butce_ozeti(veri_dizin=izole, simdi=TS)
    assert sayac["n"] == 2
    assert oz["bozuk"] is False and oz["toplam"]["neon"] == 1


def test_f3_okuma_surekli_permission_error_kapali_guvenli_kalir(izole, monkeypatch):
    assert bm._butce_kontrol_ve_ayir("neon", "voice", veri_dizin=izole, simdi=TS, tuket=True)[0]
    gercek = pathlib.Path.read_text

    def sahte_read_text(self, *a, **k):
        if self.name == "butce.json":
            raise PermissionError(13, "Permission denied")
        return gercek(self, *a, **k)

    monkeypatch.setattr(pathlib.Path, "read_text", sahte_read_text)
    monkeypatch.setattr(bm, "OKUMA_TEKRAR_SN", 0.1, raising=False)
    assert bm.butce_ozeti(veri_dizin=izole, simdi=TS)["bozuk"] is True
    with pytest.raises(bm.BuyukModelButceDoldu):
        bm._butce_kontrol_ve_ayir("neon", "voice", veri_dizin=izole, simdi=TS, tuket=True)


def test_f3_cok_surecli_stres_tavani_tam_tutar(tmp_path):
    """8 processes x 30 reservations + an unlocked reader: cap held exactly, no orphan, no raw error."""
    r = subprocess.run(
        [sys.executable, str(KOK / "tests" / "kilit_stres.py"), "--surec", "8", "--adet", "30", "--tavan", "90",
         "--veri", str(tmp_path / "stres")],
        env={**os.environ, "PYTHONUTF8": "1"}, capture_output=True, text=True, encoding="utf-8", errors="replace",
        timeout=300,
    )
    ozet = json.loads(r.stdout.strip().splitlines()[-1])
    assert ozet["oksuz_kilit"] == 0, ozet
    assert ozet["ham_permission_error"] == 0 and ozet["ham_diger_hata"] == 0, ozet
    assert ozet["kilit_zaman_asimi"] == 0 and ozet["bozuk_defter"] == 0, ozet
    assert ozet["verilen"] == 90 and ozet["defter_toplam_neon"] == 90, ozet
    assert ozet["verilen"] + ozet["reddedilen"] == 240, ozet
    assert ozet["okuyucu"]["bozuk"] == 0 and ozet["okuyucu"]["ham_hata"] == 0, ozet
    assert ozet["kalan_tmp_dosya"] == 0, ozet
    assert r.returncode == 0 and ozet["gecti"] is True, ozet


# ---------------------------------------------------------------------------------------------------------------
# F9 — lock-busy surfaces as BuyukModelKilitMesgul after ONE wait
# ---------------------------------------------------------------------------------------------------------------
def test_f9_kilit_mesgul_kendi_tipiyle_ve_tek_beklemeyle_doner(izole, monkeypatch):
    monkeypatch.setattr(bm, "KILIT_BEKLE_SN", 0.1)
    gercek = bm._butce_kontrol_ve_ayir
    denemeler = []

    def sayan(model_kisa, *a, **k):
        denemeler.append(model_kisa)
        return gercek(model_kisa, *a, **k)

    monkeypatch.setattr(bm, "_butce_kontrol_ve_ayir", sayan)
    cagrilar = []

    def sahte(**kw):
        cagrilar.append(kw["saglayici"])
        return _tamam()

    with bm._dosya_kilidi(izole / "butce.lock"):  # another holder owns the ledger lock
        with pytest.raises(bm.BuyukModelButceDoldu) as hata:
            bm.neon_metin("kilitli", SCHEMA_SIMPLE, yedek_izin=True, onbellek=False,
                          veri_dizin=izole, simdi=TS, calistirici=sahte, retry_bekle_sn=0)
    assert type(hata.value) is bm.BuyukModelKilitMesgul
    assert denemeler == ["neon"]  # single wait: the fallback provider is not made to wait for the same lock
    assert cagrilar == []
    fark = bm._tarih_epoch(hata.value.en_erken_sifirlama) - TS
    assert 300 <= fark <= 360


# ---------------------------------------------------------------------------------------------------------------
# F8 — quota detection only on the CLI's own error text
# ---------------------------------------------------------------------------------------------------------------
def _kota_yazildi_mi(vd: pathlib.Path, sahte_run: mock.Mock) -> bool:
    pano_cagrisi = any("yaz" in [str(x) for x in (c.args[0] if c.args else [])] for c in sahte_run.call_args_list)
    return (vd / "kota-soguma.json").exists() or pano_cagrisi


def test_f8_zaman_asimi_komut_satirindaki_prompt_yuzunden_kota_sayilmaz(izole):
    prompt = "Rate this clip. The streamer says: we need 429.5 points, quota of kills, rate limit joke."
    denemeler = []

    def zaman_asimi(**kw):
        denemeler.append(kw["saglayici"])
        raise subprocess.TimeoutExpired(cmd=["gemini", "-m", kw["model"], "-p", kw["prompt"]], timeout=1)

    with mock.patch.object(bm.subprocess, "run") as sahte_run:
        with pytest.raises(bm.BuyukModelEngelli) as hata:
            bm.neon_metin(prompt, SCHEMA_SIMPLE, yedek_izin=False, onbellek=False,
                          veri_dizin=izole, simdi=TS, calistirici=zaman_asimi, retry_bekle_sn=0)
    assert denemeler == ["gemini", "gemini"]  # one transient retry
    assert not _kota_yazildi_mi(izole, sahte_run)
    durum = hata.value.saglayicilar[f"gemini/{bm.NEON_MODEL}"]
    assert durum["durum"] == "hata"
    assert "429.5" not in str(hata.value) and "Rate this clip" not in str(hata.value)  # prompt is not echoed
    assert bm.saglayici_musait("gemini", bm.NEON_MODEL, veri_dizin=izole, simdi=TS + 1)


def test_f8_model_yaniti_icindeki_429_kota_sayilmaz(izole):
    denemeler = []

    def bozuk_yanit(**kw):
        denemeler.append(kw["prompt"])
        return "we hit 429 kills and the usage limit of fun, quota exceeded lol", {}

    with mock.patch.object(bm.subprocess, "run") as sahte_run:
        with pytest.raises(bm.BuyukModelEngelli) as hata:
            bm.neon_metin("deneme", SCHEMA_SIMPLE, yedek_izin=False, onbellek=False,
                          veri_dizin=izole, simdi=TS, calistirici=bozuk_yanit, retry_bekle_sn=0)
    assert len(denemeler) == 2 and "PREVIOUS OUTPUT FAILED VALIDATION" in denemeler[1]  # schema retry
    assert not _kota_yazildi_mi(izole, sahte_run)
    assert hata.value.saglayicilar[f"gemini/{bm.NEON_MODEL}"]["durum"] == "hata"
    assert bm.saglayici_musait("gemini", bm.NEON_MODEL, veri_dizin=izole, simdi=TS + 1)


def test_f8_gercek_kota_hatasi_hala_kaydedilir(izole):
    def kota(**kw):
        raise bm.BuyukModelHatasi("Gemini CLI çıkış 1: 429 RESOURCE_EXHAUSTED quota exceeded, resets in 2h")

    with mock.patch.object(bm.subprocess, "run") as sahte_run:
        with pytest.raises(bm.BuyukModelEngelli) as hata:
            bm.neon_metin("deneme", SCHEMA_SIMPLE, yedek_izin=False, onbellek=False,
                          veri_dizin=izole, simdi=TS, calistirici=kota, retry_bekle_sn=0)
    assert _kota_yazildi_mi(izole, sahte_run)
    assert hata.value.saglayicilar[f"gemini/{bm.NEON_MODEL}"]["durum"] == "kota_hatasi"
    env = sahte_run.call_args[1]["env"]
    assert env["KOTA_YAZAN"] == "buyuk-model-hat"
    ep, _ = bm.saglayici_soguma_bitisi("gemini", bm.NEON_MODEL, veri_dizin=izole, simdi=TS + 1)
    assert ep == TS + 7200


@contextlib.contextmanager
def _gercek_gemini_kosucusu(tmp_path, cli_sonucu):
    """Real _gemini_cli_calistir with the CLI process replaced; `kota.py yaz` calls are recorded, not run."""
    ev, calisma = tmp_path / "iso-home", tmp_path / "iso-work"
    ev.mkdir()
    calisma.mkdir()

    @contextlib.contextmanager
    def sahte_home(*a, **k):
        yield ev, calisma

    kota_cagrilari = []

    def sahte_run(cmd, **kw):
        if "yaz" in [str(x) for x in cmd[:4]]:
            kota_cagrilari.append(cmd)
            return mock.Mock(returncode=0, stdout="", stderr="")
        return cli_sonucu(cmd, **kw)

    with mock.patch.object(bm, "gemini_komutu", return_value=["gemini"]), \
            mock.patch.object(bm, "_izole_gemini_home", sahte_home), \
            mock.patch.object(bm.subprocess, "run", side_effect=sahte_run):
        yield kota_cagrilari


def test_f8_gemini_cli_zaman_asimi_prompt_yankisi_kota_yazmaz(izole):
    prompt = "Score the moment where chat spams 429.5 and 'rate limit' memes"
    cli = []

    def cli_sonucu(cmd, **kw):
        cli.append(cmd)
        raise subprocess.TimeoutExpired(cmd=cmd, timeout=kw.get("timeout"))

    with _gercek_gemini_kosucusu(izole, cli_sonucu) as kota_cagrilari:
        with pytest.raises(bm.BuyukModelEngelli) as hata:
            bm.neon_metin(prompt, SCHEMA_SIMPLE, yedek_izin=False, onbellek=False,
                          veri_dizin=izole, simdi=TS, retry_bekle_sn=0)
    assert len(cli) == 2 and prompt in cli[0][-1]  # the command line really carried the prompt; retried once
    assert kota_cagrilari == [] and not (izole / "kota-soguma.json").exists()
    assert hata.value.saglayicilar[f"gemini/{bm.NEON_MODEL}"]["durum"] == "hata"


def test_f8_gemini_cli_hatali_cikista_stdout_yaniti_kota_sayilmaz(izole):
    def cli_sonucu(cmd, **kw):
        return mock.Mock(returncode=1, stderr="fatal: stream closed unexpectedly",
                         stdout='{"response": "chat: we hit 429 kills, quota of clips, usage limit"}')

    with _gercek_gemini_kosucusu(izole, cli_sonucu) as kota_cagrilari:
        with pytest.raises(bm.BuyukModelEngelli) as hata:
            bm.neon_metin("deneme", SCHEMA_SIMPLE, yedek_izin=False, onbellek=False,
                          veri_dizin=izole, simdi=TS, retry_bekle_sn=0)
    assert kota_cagrilari == [] and not (izole / "kota-soguma.json").exists()
    assert hata.value.saglayicilar[f"gemini/{bm.NEON_MODEL}"]["durum"] == "hata"


def test_f8_gemini_cli_kendi_stderr_kota_hatasi_kaydedilir(izole):
    def cli_sonucu(cmd, **kw):
        return mock.Mock(returncode=1, stdout="",
                         stderr="Error: 429 RESOURCE_EXHAUSTED: You have exhausted your capacity. Resets in 3h")

    with _gercek_gemini_kosucusu(izole, cli_sonucu) as kota_cagrilari:
        with pytest.raises(bm.BuyukModelEngelli) as hata:
            bm.neon_metin("deneme", SCHEMA_SIMPLE, yedek_izin=False, onbellek=False,
                          veri_dizin=izole, simdi=TS, retry_bekle_sn=0)
    assert len(kota_cagrilari) == 1
    assert hata.value.saglayicilar[f"gemini/{bm.NEON_MODEL}"]["durum"] == "kota_hatasi"
    ep, _ = bm.saglayici_soguma_bitisi("gemini", bm.NEON_MODEL, veri_dizin=izole, simdi=TS + 1)
    assert ep == TS + 3 * 3600


def test_f8_gemini_cli_cozulemeyen_stdout_kota_sayilmaz(izole):
    def cli_sonucu(cmd, **kw):
        return mock.Mock(returncode=0, stderr="", stdout="429 quota quota usage limit - not json at all")

    with _gercek_gemini_kosucusu(izole, cli_sonucu) as kota_cagrilari:
        with pytest.raises(bm.BuyukModelEngelli) as hata:
            bm.neon_metin("deneme", SCHEMA_SIMPLE, yedek_izin=False, onbellek=False,
                          veri_dizin=izole, simdi=TS, retry_bekle_sn=0)
    assert kota_cagrilari == [] and not (izole / "kota-soguma.json").exists()
    assert hata.value.saglayicilar[f"gemini/{bm.NEON_MODEL}"]["durum"] == "hata"


def test_f8_codex_cli_hatali_cikista_ajan_mesaji_kota_sayilmaz(izole):
    olaylar = "\n".join([
        json.dumps({"type": "item.completed", "item": {"type": "agent_message",
                                                        "text": "the streamer hit 429 kills, rate limit joke"}}),
    ])
    kota_cagrilari = []

    def sahte_run(cmd, **kw):
        if "yaz" in [str(x) for x in cmd[:4]]:
            kota_cagrilari.append(cmd)
            return mock.Mock(returncode=0, stdout="", stderr="")
        return mock.Mock(returncode=1, stdout=olaylar, stderr="")

    with mock.patch.object(bm, "codex_komutu", return_value=["codex"]), \
            mock.patch.object(bm.subprocess, "run", side_effect=sahte_run):
        with pytest.raises(bm.BuyukModelEngelli) as hata:
            bm.astra_yaz("deneme", schema=SCHEMA_SIMPLE, yedek_izin=False, onbellek=False,
                         veri_dizin=izole, simdi=TS, retry_bekle_sn=0)
    assert kota_cagrilari == [] and not (izole / "kota-soguma.json").exists()
    assert hata.value.saglayicilar[f"codex/{bm.ASTRA_MODEL}"]["durum"] == "hata"


# ---------------------------------------------------------------------------------------------------------------
# F12 — corrupt inner ledger values fail closed
# ---------------------------------------------------------------------------------------------------------------
def _defter_yaz(vd: pathlib.Path, **ust) -> None:
    veri = {
        "surum": 1, "tarih": "2026-12-15", "toplam": {"neon": 4, "astra": 0},
        "oncelikler": {p: {"neon": 1, "astra": 0} for p in ("voice", "news", "komixi", "backfill")},
        "makineler": {},
    }
    veri.update(ust)
    (vd / "butce.json").write_text(json.dumps(veri), encoding="utf-8")


BOZUK_IC_DEGERLER = [
    {"neon": "abc"}, [1, 2], None, "5", 7, {"neon": -5}, {"neon": True}, {"neon": 1.5}, {"neon": None},
    {"neon": 1, "astra": "x"},
]


@pytest.mark.parametrize("katman", ["voice", "komixi"])
@pytest.mark.parametrize("deger", BOZUK_IC_DEGERLER, ids=lambda d: json.dumps(d))
def test_f12_bozuk_katman_degeri_butce_doldu_verir(izole, katman, deger):
    onc = {p: {"neon": 1, "astra": 0} for p in ("voice", "news", "komixi", "backfill")}
    onc[katman] = deger
    _defter_yaz(izole, oncelikler=onc)
    once = (izole / "butce.json").read_text(encoding="utf-8")
    with pytest.raises(bm.BuyukModelButceDoldu) as hata:
        bm._butce_kontrol_ve_ayir("neon", "voice", veri_dizin=izole, simdi=TS, tuket=True)
    assert type(hata.value) is bm.BuyukModelButceDoldu  # corruption is not a transient lock-busy
    assert hata.value.en_erken_sifirlama == "2026-12-16 00:00"  # IST midnight
    assert (izole / "butce.json").read_text(encoding="utf-8") == once  # corrupt ledger is never rewritten
    assert bm.butce_ozeti(veri_dizin=izole, simdi=TS)["bozuk"] is True


@pytest.mark.parametrize("deger", BOZUK_IC_DEGERLER, ids=lambda d: json.dumps(d))
def test_f12_bozuk_makine_degeri_butce_doldu_verir(izole, deger):
    _defter_yaz(izole, makineler={bm.socket.gethostname() or "bilinmeyen": deger})
    with pytest.raises(bm.BuyukModelButceDoldu) as hata:
        bm._butce_kontrol_ve_ayir("neon", "voice", veri_dizin=izole, simdi=TS, tuket=True)
    assert hata.value.en_erken_sifirlama == "2026-12-16 00:00"


def test_f12_negatif_katman_degeri_ek_pay_acmaz_cagri_yapilmaz(izole):
    """Old code: voice=-5 gave 5 extra calls of headroom. Now the call is refused before any CLI run."""
    onc = {p: {"neon": 0, "astra": 0} for p in ("voice", "news", "komixi", "backfill")}
    onc["voice"] = {"neon": -5, "astra": 0}
    _defter_yaz(izole, oncelikler=onc, toplam={"neon": 0, "astra": 0})
    cagrilar = []

    def sahte(**kw):
        cagrilar.append(1)
        return _tamam()

    with pytest.raises(bm.BuyukModelButceDoldu):
        bm.neon_metin("x", SCHEMA_SIMPLE, oncelik="voice", yedek_izin=False, onbellek=False,
                      veri_dizin=izole, simdi=TS, calistirici=sahte, retry_bekle_sn=0)
    assert cagrilar == []


def test_f12_eksik_katman_anahtari_gecerli_defterdir(izole):
    """Guard: a ledger without some tier keys (older file) is valid and counts those tiers as 0."""
    _defter_yaz(izole, oncelikler={"voice": {"neon": 1}}, toplam={"neon": 1, "astra": 0})
    assert bm._butce_kontrol_ve_ayir("neon", "komixi", veri_dizin=izole, simdi=TS, tuket=True)[0]
    veri = _defter(izole)
    assert veri["toplam"]["neon"] == 2 and veri["oncelikler"]["komixi"]["neon"] == 1


# ---------------------------------------------------------------------------------------------------------------
# F14 — pre-send refund goes to the tier that made the reservation
# ---------------------------------------------------------------------------------------------------------------
def _on_gonderim_hatasi(**kw):
    raise bm._GonderimOncesiHata("medya hazırlanamadı")


def _cagir(izole, oncelik, calistirici):
    return bm.neon_metin("x", SCHEMA_SIMPLE, oncelik=oncelik, yedek_izin=False, onbellek=False,
                         ayar={"oncelik_tabanlari": SIFIR_TABAN}, veri_dizin=izole, simdi=TS,
                         calistirici=calistirici, retry_bekle_sn=0)


@pytest.mark.parametrize("katman", ["voice", "news", "backfill"])
def test_f14_iade_ayiran_bilinen_katmana_yapilir(izole, katman):
    _cagir(izole, "komixi", _tamam)
    _cagir(izole, katman, _tamam)
    with pytest.raises(bm.BuyukModelEngelli):
        _cagir(izole, katman, _on_gonderim_hatasi)
    veri = _defter(izole)
    assert veri["toplam"]["neon"] == 2
    assert veri["oncelikler"][katman]["neon"] == 1  # reserved +1, refunded -1 on the SAME tier
    assert veri["oncelikler"]["komixi"]["neon"] == 1  # another tier's usage is untouched


def test_f14_bilinmeyen_katman_iadesi_komixiye_yapilir(izole):
    _cagir(izole, "komixi", _tamam)
    _cagir(izole, "voice", _tamam)
    with pytest.raises(bm.BuyukModelEngelli):
        _cagir(izole, "bilinmeyen_katman", _on_gonderim_hatasi)
    veri = _defter(izole)
    assert veri["toplam"]["neon"] == 2
    assert veri["oncelikler"]["komixi"]["neon"] == 1  # unknown tier reserves on komixi and refunds komixi
    assert veri["oncelikler"]["voice"]["neon"] == 1
    assert "bilinmeyen_katman" not in veri["oncelikler"]


# ---------------------------------------------------------------------------------------------------------------
# F17 — komixi switch default is OFF; only a real JSON `true` turns it on
# ---------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("ayar", [
    {},  # section missing
    {"buyuk_model": {}},  # key missing
    {"buyuk_model": None},
    {"buyuk_model": "true"},
    {"buyuk_model": {"komixi_etkin": "true"}},
    {"buyuk_model": {"komixi_etkin": "True"}},
    {"buyuk_model": {"komixi_etkin": 1}},
    {"buyuk_model": {"komixi_etkin": "1"}},
    {"buyuk_model": {"komixi_etkin": None}},
    {"buyuk_model": {"komixi_etkin": [True]}},
    {"buyuk_model": {"komixi_etkin": {"etkin": True}}},
], ids=lambda a: json.dumps(a))
def test_f17_komixi_anahtari_varsayilan_kapali(monkeypatch, ayar):
    monkeypatch.delenv("BUYUK_MODEL_KOMIXI", raising=False)
    assert bm.komixi_etkin_mi(ayar) is False


@pytest.mark.parametrize("ortam", ["", "  ", "belki", "2"])
def test_f17_anlamsiz_ortam_degeri_ayara_duser_ve_varsayilan_kapali(monkeypatch, ortam):
    monkeypatch.setenv("BUYUK_MODEL_KOMIXI", ortam)
    assert bm.komixi_etkin_mi({"buyuk_model": {}}) is False
    assert bm.komixi_etkin_mi({"buyuk_model": {"komixi_etkin": True}}) is True


def test_f17_depodaki_ayar_dosyasinda_komixi_bool(monkeypatch):
    """Shipped sosyal/ayarlar.json parses cleanly and buyuk_model.komixi_etkin is a bool."""
    monkeypatch.delenv("BUYUK_MODEL_KOMIXI", raising=False)
    ayar = json.loads((KOK / "sosyal" / "ayarlar.json").read_text(encoding="utf-8"))
    assert isinstance(ayar, dict)
    assert isinstance(ayar.get("buyuk_model"), dict)
    assert isinstance(ayar["buyuk_model"].get("komixi_etkin"), bool)
    assert bm.komixi_etkin_mi(ayar) is ayar["buyuk_model"]["komixi_etkin"]
