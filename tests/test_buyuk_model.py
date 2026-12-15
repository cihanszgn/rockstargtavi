"""Unit tests for tools/buyuk_model.py (offline, zero external quota spent)."""
from __future__ import annotations

import datetime
import json
import os
import pathlib
import sys
from unittest import mock

import pytest

KOK = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(KOK / "tools"))
import buyuk_model as bm  # noqa: E402


SCHEMA_SIMPLE = {
    "type": "object",
    "required": ["ok", "puan"],
    "properties": {
        "ok": {"type": "boolean"},
        "puan": {"type": "number", "minimum": 0, "maximum": 10},
    },
    "additionalProperties": False,
}


def test_yasak_modeller_reddedilir():
    for m in ("gpt-6.2-astra", "gpt-6.2-sol", "codex/gpt-6.2-astra"):
        with pytest.raises(ValueError, match="Yasak model"):
            bm._model_yasak_kontrol(m)
    bm._model_yasak_kontrol("gpt-6.3-astra")
    bm._model_yasak_kontrol("gemini-4-neon")


def test_izole_gemini_home_kanca_ve_gemini_md_yuklemez(tmp_path):
    sahte_home = tmp_path / "sahip"
    g = sahte_home / ".gemini"
    g.mkdir(parents=True)
    (g / "GEMINI.md").write_text("Tamam, is bitti. Kullanilan: test", encoding="utf-8")
    (g / "settings.json").write_text(
        json.dumps({
            "hooks": {"BeforeAgent": [{"name": "skill-oner"}]},
            "mcpServers": {"cio_librarian": {"command": "py"}},
            "security": {"auth": {"selectedType": "gemini-api-key"}},
        }),
        encoding="utf-8",
    )
    (g / "google_accounts.json").write_text('{"active": "x"}', encoding="utf-8")
    once_md = (g / "GEMINI.md").read_text(encoding="utf-8")

    with mock.patch.dict(os.environ, {}, clear=False):
        os.environ.pop("GEMINI_API_KEY", None)
        with bm._izole_gemini_home(sahip_home=sahte_home) as (iso_home, work_dir):
            iso_g = iso_home / ".gemini"
            assert not (iso_g / "GEMINI.md").exists()
            s = json.loads((iso_g / "settings.json").read_text(encoding="utf-8"))
            assert "hooks" not in s
            assert "mcpServers" not in s
            assert "google_web_search" in s["tools"]["exclude"]
            assert s["security"]["auth"]["selectedType"] == "gemini-api-key"
            assert (iso_g / "google_accounts.json").exists()
            assert work_dir.is_dir()
        # Ephemeral dir cleaned up immediately; owner files untouched
        assert not iso_home.exists()
    assert (g / "GEMINI.md").read_text(encoding="utf-8") == once_md


def test_cross_platform_cli_resolution(tmp_path, monkeypatch):
    fake_gemini = tmp_path / "gemini"
    fake_gemini.write_text("#!/bin/sh\n", encoding="utf-8")
    fake_codex = tmp_path / "codex"
    fake_codex.write_text("#!/bin/sh\n", encoding="utf-8")
    assert bm.gemini_komutu({"BUYUK_MODEL_GEMINI_BIN": str(fake_gemini)}) == [str(fake_gemini)]
    assert bm.codex_komutu({"BUYUK_MODEL_CODEX_BIN": str(fake_codex)}) == [str(fake_codex)]

    fake_js = tmp_path / "gemini.js"
    fake_js.write_text("// js\n", encoding="utf-8")
    with mock.patch.object(bm.shutil, "which", return_value="/usr/bin/node"):
        assert bm.gemini_komutu({"BUYUK_MODEL_GEMINI_BIN": str(fake_js)}) == ["/usr/bin/node", str(fake_js)]


def test_sema_dogrulama_ve_tek_yeniden_deneme(tmp_path, monkeypatch):
    monkeypatch.setenv("KOTA_DURUMU_YOLU", str(tmp_path / "bos_kota.json"))
    denemeler = []

    def sahte_calistir(**kw):
        denemeler.append(kw["prompt"])
        if len(denemeler) == 1:
            return '{"ok": true, "puan": 99}', {}   # violates maximum: 10
        return '{"ok": true, "puan": 7.5}', {}

    sonuc = bm.neon_metin(
        "Puanla",
        SCHEMA_SIMPLE,
        veri_dizin=tmp_path,
        calistirici=sahte_calistir,
        retry_bekle_sn=0,
    )
    assert sonuc["veri"] == {"ok": True, "puan": 7.5}
    assert len(denemeler) == 2
    assert "FAILED VALIDATION" in denemeler[1]


def test_gecici_5xx_bir_kez_yeniden_denenir(tmp_path, monkeypatch):
    monkeypatch.setenv("KOTA_DURUMU_YOLU", str(tmp_path / "bos_kota.json"))
    n = {"c": 0}

    def sahte_calistir(**kw):
        n["c"] += 1
        if n["c"] == 1:
            raise bm.BuyukModelHatasi("HTTP 503 Service Unavailable")
        return '{"ok": true, "puan": 6}', {}

    res = bm.neon_metin("test", SCHEMA_SIMPLE, veri_dizin=tmp_path, calistirici=sahte_calistir, retry_bekle_sn=0)
    assert res["veri"]["puan"] == 6
    assert n["c"] == 2


def test_sha256_onbellek_butce_tuketmez(tmp_path, monkeypatch):
    monkeypatch.setenv("KOTA_DURUMU_YOLU", str(tmp_path / "bos_kota.json"))
    cagri = {"n": 0}

    def sahte_calistir(**kw):
        cagri["n"] += 1
        return '{"ok": true, "puan": 8}', {}

    r1 = bm.neon_metin("ayni prompt", SCHEMA_SIMPLE, veri_dizin=tmp_path, calistirici=sahte_calistir, retry_bekle_sn=0)
    r2 = bm.neon_metin("ayni prompt", SCHEMA_SIMPLE, veri_dizin=tmp_path, calistirici=sahte_calistir, retry_bekle_sn=0)
    assert r1["onbellek"] is False
    assert r2["onbellek"] is True
    assert cagri["n"] == 1
    assert bm.butce_ozeti(veri_dizin=tmp_path)["toplam"]["neon"] == 1


def test_astra_kota_doluyken_neona_yonlenir_sonra_geri_doner(tmp_path, monkeypatch):
    pano = tmp_path / "kota_durumu.json"
    pano.write_text(
        json.dumps([
            {"provider": "codex", "model": "gpt-6.3-astra", "until": "2026-12-19 07:42", "note": "haftalik limit"}
        ]),
        encoding="utf-8",
    )
    monkeypatch.setenv("KOTA_DURUMU_YOLU", str(pano))
    modeller = []

    def sahte_calistir(**kw):
        modeller.append((kw["saglayici"], kw["model"]))
        return '{"ok": true, "puan": 7}', {}

    ts_15 = datetime.datetime(2026, 12, 15, 10, 0).timestamp()
    r_before = bm.astra_yaz(
        "yaz 1",
        schema=SCHEMA_SIMPLE,
        onbellek=False,
        veri_dizin=tmp_path,
        simdi=ts_15,
        calistirici=sahte_calistir,
        retry_bekle_sn=0,
    )
    assert r_before["model"] == bm.NEON_MODEL
    assert r_before["yonlendirildi"] is True

    ts_19 = datetime.datetime(2026, 12, 19, 7, 45).timestamp()
    r_after = bm.astra_yaz(
        "yaz 2",
        schema=SCHEMA_SIMPLE,
        onbellek=False,
        veri_dizin=tmp_path,
        simdi=ts_19,
        calistirici=sahte_calistir,
        retry_bekle_sn=0,
    )
    assert r_after["model"] == bm.ASTRA_MODEL
    assert r_after["yonlendirildi"] is False
    assert modeller == [("gemini", bm.NEON_MODEL), ("codex", bm.ASTRA_MODEL)]


def test_gercek_kota_hatasi_kota_py_yazar_ve_yedek_modele_gecer(tmp_path, monkeypatch):
    monkeypatch.setenv("KOTA_DURUMU_YOLU", str(tmp_path / "bos.json"))
    sahte_kota_py = tmp_path / "kota.py"
    sahte_kota_py.write_text("# mock\n", encoding="utf-8")
    monkeypatch.setenv("KOTA_PY_YOLU", str(sahte_kota_py))

    ts = datetime.datetime(2026, 12, 15, 10, 0).timestamp()

    def sahte_calistir(**kw):
        if kw["saglayici"] == "codex":
            raise bm.BuyukModelHatasi("usage limit reached, try again at Dec 19th, 2026 7:42 AM")
        return '{"ok": true, "puan": 8}', {}

    with mock.patch.object(bm.subprocess, "run") as mock_run:
        res = bm.astra_yaz(
            "deneme",
            schema=SCHEMA_SIMPLE,
            onbellek=False,
            veri_dizin=tmp_path,
            simdi=ts,
            calistirici=sahte_calistir,
            retry_bekle_sn=0,
        )
    assert res["model"] == bm.NEON_MODEL
    assert mock_run.called
    argv = mock_run.call_args[0][0]
    env = mock_run.call_args[1]["env"]
    assert argv[2:5] == ["yaz", "codex", "gpt-6.3-astra"]
    assert argv[5] == "2026-12-19 07:42"
    assert env["KOTA_YAZAN"] == "buyuk-model-hat"
    soguma = json.loads((tmp_path / "kota-soguma.json").read_text(encoding="utf-8"))
    assert soguma["codex/gpt-6.3-astra"]["bitis_yerel"] == "2026-12-19 07:42"


def test_oncelikli_butce_siniri_kota_py_yazmaz(tmp_path, monkeypatch):
    monkeypatch.setenv("KOTA_DURUMU_YOLU", str(tmp_path / "bos.json"))
    sahte_kota_py = tmp_path / "kota.py"
    sahte_kota_py.write_text("# mock\n", encoding="utf-8")
    monkeypatch.setenv("KOTA_PY_YOLU", str(sahte_kota_py))

    ayar = {"neon_gunluk_tavan": 10, "astra_gunluk_tavan": 10}
    ts = datetime.datetime(2026, 12, 15, 12, 0).timestamp()

    def sahte_calistir(**kw):
        return '{"ok": true, "puan": 6}', {}

    # backfill cap = floor(10 * 0.50) = 5
    for i in range(5):
        bm.neon_metin(f"b{i}", SCHEMA_SIMPLE, oncelik="backfill", yedek_izin=False, onbellek=False,
                      ayar=ayar, veri_dizin=tmp_path, simdi=ts, calistirici=sahte_calistir, retry_bekle_sn=0)

    with mock.patch.object(bm.subprocess, "run") as mock_run:
        with pytest.raises(bm.BuyukModelButceDoldu) as exc:
            bm.neon_metin("b5", SCHEMA_SIMPLE, oncelik="backfill", yedek_izin=False, onbellek=False,
                          ayar=ayar, veri_dizin=tmp_path, simdi=ts, calistirici=sahte_calistir, retry_bekle_sn=0)
        assert exc.value.butce_siniri is True
        mock_run.assert_not_called()  # NEVER writes self-imposed cap to kota.py!

    # Higher priority (voice = 100% -> 10) still succeeds!
    r_voice = bm.neon_metin("v1", SCHEMA_SIMPLE, oncelik="voice", yedek_izin=False, onbellek=False,
                            ayar=ayar, veri_dizin=tmp_path, simdi=ts, calistirici=sahte_calistir, retry_bekle_sn=0)
    assert r_voice["model"] == bm.NEON_MODEL
    assert bm.butce_ozeti(veri_dizin=tmp_path, ayar=ayar, simdi=ts)["toplam"]["neon"] == 6


def test_iki_saglayici_da_doluysa_fail_closed_engelli(tmp_path, monkeypatch):
    pano = tmp_path / "kota_durumu.json"
    pano.write_text(
        json.dumps([
            {"provider": "codex", "model": "gpt-6.3-astra", "until": "2026-12-19 07:42"},
            {"provider": "gemini", "model": "gemini-4-neon", "until": "2026-12-16 09:00"},
        ]),
        encoding="utf-8",
    )
    monkeypatch.setenv("KOTA_DURUMU_YOLU", str(pano))
    ts = datetime.datetime(2026, 12, 15, 10, 0).timestamp()

    with pytest.raises(bm.BuyukModelEngelli) as exc:
        bm.astra_yaz("test", veri_dizin=tmp_path, simdi=ts, onbellek=False)
    assert exc.value.en_erken_sifirlama == "2026-12-16 09:00"
    engelli = bm.engelli_oku(tmp_path)
    assert engelli is not None and engelli["en_erken_sifirlama"] == "2026-12-16 09:00"


def test_medya_proxy_komutu_480p_mono_aac(tmp_path):
    vid = tmp_path / "buyuk.mp4"
    vid.write_bytes(b"fake")
    out_dir = tmp_path / "out"

    def fake_run(cmd, **kw):
        pathlib.Path(cmd[-1]).write_bytes(b"proxy")
        return mock.Mock(returncode=0, stderr="")

    with mock.patch.object(bm.subprocess, "run", side_effect=fake_run) as m:
        p = bm.medya_proxy_hazirla(vid, out_dir, max_yukseklik=480, fps=1, ff="ffmpeg")
    assert p.name == "medya.mp4" and p.exists()
    cmd = m.call_args[0][0]
    assert "-ac" in cmd and cmd[cmd.index("-ac") + 1] == "1"
    assert "-c:a" in cmd and cmd[cmd.index("-c:a") + 1] == "aac"
    vf = cmd[cmd.index("-vf") + 1]
    assert "480" in vf and "fps=1" in vf


def test_komixi_etkin_anahtari_varsayilan_kapali(monkeypatch):
    monkeypatch.delenv("BUYUK_MODEL_KOMIXI", raising=False)
    assert bm.komixi_etkin_mi({"buyuk_model": {"komixi_etkin": False}}) is False
    assert bm.komixi_etkin_mi({"buyuk_model": {"komixi_etkin": True}}) is True
    monkeypatch.setenv("BUYUK_MODEL_KOMIXI", "1")
    assert bm.komixi_etkin_mi({"buyuk_model": {"komixi_etkin": False}}) is True
    monkeypatch.setenv("BUYUK_MODEL_KOMIXI", "0")
    assert bm.komixi_etkin_mi({"buyuk_model": {"komixi_etkin": True}}) is False


def test_gemini_cli_kisa_prompt_devnull_stdin_ve_uzun_prompt_medya_p_de(tmp_path):
    img = tmp_path / "k.jpg"
    img.write_bytes(b"jpg")
    calls = []

    def fake_run(cmd, **kw):
        calls.append((cmd, kw))
        return mock.Mock(returncode=0, stdout='{"response":"{\\"ok\\":true}"}', stderr="")

    with mock.patch.object(bm, "gemini_komutu", return_value=["gemini"]), mock.patch.object(bm.subprocess, "run", side_effect=fake_run):
        bm._gemini_cli_calistir("kisa prompt", medya_dosyalari=[img], proxy=False)
        bm._gemini_cli_calistir("x" * 7000, medya_dosyalari=[img], proxy=False)

    assert calls[0][1].get("stdin") is bm.subprocess.DEVNULL
    assert "@girdi_0.jpg" in calls[0][0][-1]
    assert "input" in calls[1][1] and len(calls[1][1]["input"]) == 7000
    assert "@girdi_0.jpg" in calls[1][0][-1]
