"""Unit tests for tools/buyuk_model.py (offline, zero external quota spent)."""
from __future__ import annotations

import datetime
import json
import os
import pathlib
import sys
import time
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
    # The board's `until` is HOST-LOCAL (kota.py convention); en_erken_sifirlama is always IST (heyet-1 F2).
    # On the owner's +03:00 machine both are "2026-12-16 09:00"; on any other host the same instant is asserted.
    beklenen = datetime.datetime.fromtimestamp(
        datetime.datetime(2026, 12, 16, 9, 0).timestamp(), bm.IST_TZ).strftime("%Y-%m-%d %H:%M")
    assert exc.value.en_erken_sifirlama == beklenen
    engelli = bm.engelli_oku(tmp_path)
    assert engelli is not None and engelli["en_erken_sifirlama"] == beklenen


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


def test_da4_katman_taban_rezervi_komixiyi_ac_birakmaz(tmp_path, monkeypatch):
    """DA item 4: news (0.80 ceiling) cannot consume komixi (0.25 floor=22) or voice (0.10 floor=9)."""
    monkeypatch.setenv("KOTA_DURUMU_YOLU", str(tmp_path / "bos.json"))
    ayar = {"neon_gunluk_tavan": 90, "astra_gunluk_tavan": 60}
    ts = datetime.datetime(2026, 12, 15, 12, 0).timestamp()

    def sahte(**kw):
        return '{"ok": true, "puan": 7}', {}

    news_ok = 0
    for i in range(75):
        try:
            bm.neon_metin(f"n{i}", SCHEMA_SIMPLE, oncelik="news", yedek_izin=False, onbellek=False,
                          ayar=ayar, veri_dizin=tmp_path, simdi=ts, calistirici=sahte, retry_bekle_sn=0)
            news_ok += 1
        except bm.BuyukModelButceDoldu:
            break
    # 90 total - 9 (voice floor) - 22 (komixi floor) = 59 max for news before others spend
    assert news_ok == 59

    komixi_ok = 0
    for i in range(30):
        try:
            bm.neon_metin(f"k{i}", SCHEMA_SIMPLE, oncelik="komixi", yedek_izin=False, onbellek=False,
                          ayar=ayar, veri_dizin=tmp_path, simdi=ts, calistirici=sahte, retry_bekle_sn=0)
            komixi_ok += 1
        except bm.BuyukModelButceDoldu:
            break
    assert komixi_ok == 22

    voice_ok = 0
    for i in range(15):
        try:
            bm.neon_metin(f"v{i}", SCHEMA_SIMPLE, oncelik="voice", yedek_izin=False, onbellek=False,
                          ayar=ayar, veri_dizin=tmp_path, simdi=ts, calistirici=sahte, retry_bekle_sn=0)
            voice_ok += 1
        except bm.BuyukModelButceDoldu:
            break
    assert voice_ok == 9
    assert bm.butce_ozeti(veri_dizin=tmp_path, ayar=ayar, simdi=ts)["toplam"]["neon"] == 90


def test_da7a_dosya_kilidi_zaman_asimi_butce_doldu_verir(tmp_path, monkeypatch):
    """DA item 7(a): lock timeout fails closed with BuyukModelButceDoldu instead of yielding unlocked."""
    monkeypatch.setenv("KOTA_DURUMU_YOLU", str(tmp_path / "bos.json"))
    monkeypatch.setattr(bm, "KILIT_BEKLE_SN", 0.08)
    cagrilar = []

    def sahte(**kw):
        cagrilar.append(kw["saglayici"])
        return '{"ok": true, "puan": 5}', {}

    # heyet-1 F3: the lock is a kernel lock on a persistent file, so "held" means really held (a leftover lock
    # FILE no longer blocks anyone - see test_dab_s2_olu_pid_kilidi_hemen_temizlenir).
    with bm._dosya_kilidi(tmp_path / "butce.lock"):
        with pytest.raises(bm.BuyukModelButceDoldu):
            bm.neon_metin(
                "kilitli", SCHEMA_SIMPLE, yedek_izin=False, onbellek=False,
                veri_dizin=tmp_path, calistirici=sahte, retry_bekle_sn=0,
            )
    assert cagrilar == []  # fail closed: no provider call without a reservation
    assert not (tmp_path / "butce.json").exists()


def test_da7b_bozuk_butce_json_sifir_sayilmaz_kapali_guvenli(tmp_path, monkeypatch):
    """DA item 7(b): corrupt butce.json raises BuyukModelButceDoldu; missing ledger on new day starts at 0."""
    monkeypatch.setenv("KOTA_DURUMU_YOLU", str(tmp_path / "bos.json"))
    (tmp_path / "butce.json").write_text("{bozuk json", encoding="utf-8")

    with pytest.raises(bm.BuyukModelButceDoldu):
        bm.neon_metin(
            "bozuk", SCHEMA_SIMPLE, yedek_izin=False, onbellek=False,
            veri_dizin=tmp_path, calistirici=lambda **kw: ('{"ok": true, "puan": 5}', {}),
            retry_bekle_sn=0,
        )
    oz = bm.butce_ozeti(veri_dizin=tmp_path)
    assert oz["bozuk"] is True


def test_da7c_paralel_cagrilar_tavan_asmaz(tmp_path, monkeypatch):
    """DA item 7(c): concurrent calls reserve budget under lock BEFORE CLI call -> zero overshoot."""
    import concurrent.futures
    import time as _time

    monkeypatch.setenv("KOTA_DURUMU_YOLU", str(tmp_path / "bos.json"))
    ayar = {"neon_gunluk_tavan": 3, "astra_gunluk_tavan": 3,
            "oncelik_tabanlari": {"voice": 0.0, "news": 0.0, "komixi": 0.0, "backfill": 0.0}}
    ts = datetime.datetime(2026, 12, 15, 12, 0).timestamp()

    def yavas_cagir(**kw):
        _time.sleep(0.05)
        return '{"ok": true, "puan": 7}', {}

    def bir_is(i):
        try:
            bm.neon_metin(f"p{i}", SCHEMA_SIMPLE, oncelik="voice", yedek_izin=False, onbellek=False,
                          ayar=ayar, veri_dizin=tmp_path, simdi=ts, calistirici=yavas_cagir, retry_bekle_sn=0)
            return "ok"
        except bm.BuyukModelButceDoldu:
            return "doldu"

    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as ex:
        sonuclar = list(ex.map(bir_is, range(6)))

    assert sonuclar.count("ok") == 3
    assert sonuclar.count("doldu") == 3
    assert bm.butce_ozeti(veri_dizin=tmp_path, ayar=ayar, simdi=ts)["toplam"]["neon"] == 3


def test_da7d_basarisiz_zaman_asimi_ve_tekrar_denemeler_sayilir_on_hata_iade(tmp_path, monkeypatch):
    """DA item 7(d): every subprocess attempt (retries, failures, timeouts) is counted; pre-send failures refund."""
    monkeypatch.setenv("KOTA_DURUMU_YOLU", str(tmp_path / "bos.json"))
    ayar = {"neon_gunluk_tavan": 20, "astra_gunluk_tavan": 10}
    ts = datetime.datetime(2026, 12, 15, 12, 0).timestamp()

    # 1. Transient 503 + retry success = 2 counted calls
    n1 = {"c": 0}
    def flakey(**kw):
        n1["c"] += 1
        if n1["c"] == 1:
            raise bm.BuyukModelHatasi("HTTP 503 Service Unavailable")
        return '{"ok": true, "puan": 6}', {}

    bm.neon_metin("retry1", SCHEMA_SIMPLE, oncelik="voice", yedek_izin=False, onbellek=False,
                  ayar=ayar, veri_dizin=tmp_path, simdi=ts, calistirici=flakey, retry_bekle_sn=0)
    assert bm.butce_ozeti(veri_dizin=tmp_path, ayar=ayar, simdi=ts)["toplam"]["neon"] == 2

    # 2. Timeout twice -> fails and BOTH attempts stay counted (+2 -> 4)
    def timeout_fn(**kw):
        raise bm.subprocess.TimeoutExpired(cmd=["gemini"], timeout=1)

    with pytest.raises(bm.BuyukModelEngelli):
        bm.neon_metin("to1", SCHEMA_SIMPLE, oncelik="voice", yedek_izin=False, onbellek=False,
                      ayar=ayar, veri_dizin=tmp_path, simdi=ts, calistirici=timeout_fn, retry_bekle_sn=0)
    assert bm.butce_ozeti(veri_dizin=tmp_path, ayar=ayar, simdi=ts)["toplam"]["neon"] == 4

    # 3. Pre-send failure (missing media file before subprocess) -> refunded (stays 4)
    with pytest.raises(bm.BuyukModelEngelli):
        bm.neon_izle(
            tmp_path / "olmayan.mp4", "izle", SCHEMA_SIMPLE,
            oncelik="voice", onbellek=False, ayar=ayar, veri_dizin=tmp_path, simdi=ts, retry_bekle_sn=0,
        )
    assert bm.butce_ozeti(veri_dizin=tmp_path, ayar=ayar, simdi=ts)["toplam"]["neon"] == 4



# ---------------------------------------------------------------------------------------------------------------
# DA-b round 2 regressions (S2, C1)
# ---------------------------------------------------------------------------------------------------------------
def _ist_simdi():
    return datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=3)))


def test_dab_s2_kilit_zaman_asimi_gece_yarisi_degil_bes_dakika_sonra_dener(tmp_path, monkeypatch):
    """S2: a lock held by a LIVE owner times out as a transient busy error, reset ~now+5 min (not 00:00)."""
    monkeypatch.setenv("KOTA_DURUMU_YOLU", str(tmp_path / "bos.json"))
    monkeypatch.setattr(bm, "KILIT_BEKLE_SN", 0.08)
    once = _ist_simdi()
    with bm._dosya_kilidi(tmp_path / "butce.lock"):  # the live owner (heyet-1 F3: a real kernel lock)
        with pytest.raises(bm.BuyukModelButceDoldu) as hata:
            bm.neon_metin(
                "kilitli", SCHEMA_SIMPLE, yedek_izin=False, onbellek=False,
                veri_dizin=tmp_path, calistirici=lambda **kw: ('{"ok": true, "puan": 5}', {}),
                retry_bekle_sn=0,
            )
        # a live owner's lock is never stolen: it is still held, so a second attempt times out too
        with pytest.raises(TimeoutError):
            with bm._dosya_kilidi(tmp_path / "butce.lock", bekle_sn=0.05):
                pass
    sifirlama = datetime.datetime.strptime(hata.value.en_erken_sifirlama, "%Y-%m-%d %H:%M").replace(
        tzinfo=once.tzinfo)
    fark = (sifirlama - once).total_seconds()
    assert 240 <= fark <= 370, (hata.value.en_erken_sifirlama, once.isoformat())
    assert not (tmp_path / "butce.json").exists()  # nothing was reserved behind the owner's back


def test_dab_s2_olu_pid_kilidi_hemen_temizlenir(tmp_path, monkeypatch):
    """S2: a fresh lock left by a DEAD process on this host is cleared at once (old code waited 60 s)."""
    import socket
    import subprocess
    monkeypatch.setenv("KOTA_DURUMU_YOLU", str(tmp_path / "bos.json"))
    monkeypatch.setattr(bm, "KILIT_BEKLE_SN", 0.5)
    p = subprocess.Popen([sys.executable, "-c", "pass"])
    p.wait(timeout=30)
    makine = (socket.gethostname() or "bilinmeyen").replace(" ", "_")
    (tmp_path / "butce.lock").write_text(f"{p.pid} {makine}\n", encoding="ascii")
    r = bm.neon_metin(
        "olu kilit", SCHEMA_SIMPLE, yedek_izin=False, onbellek=False,
        veri_dizin=tmp_path, calistirici=lambda **kw: ('{"ok": true, "puan": 5}', {}),
        retry_bekle_sn=0,
    )
    assert r["veri"]["puan"] == 5
    # heyet-1 F3: the lock file itself is persistent now (never unlinked, so no WinError 32 race); what must
    # hold is that the dead owner's leftover blocks nobody - the lock is free again right after the call.
    t0 = time.monotonic()
    with bm._dosya_kilidi(tmp_path / "butce.lock", bekle_sn=0.5):
        pass
    assert time.monotonic() - t0 < 0.3


def test_dab_c1_bilinmeyen_katman_komixi_kullanimini_okur_ve_yazar(tmp_path):
    """C1: an unknown tier is read AND charged as 'komixi' (it cannot bypass the komixi ceiling)."""
    tavan, paylar, tabanlar = bm._tavan_pay_ve_tabanlar(None)
    tavan_map, _ = bm._oncelik_limitleri(tavan, paylar, tabanlar)
    komixi_tavan = tavan_map["komixi"]["neon"]
    for _ in range(komixi_tavan - 1):
        assert bm._butce_kontrol_ve_ayir("neon", "komixi", veri_dizin=tmp_path, tuket=True)[0]
    assert bm._butce_kontrol_ve_ayir("neon", "bilinmeyen_katman", veri_dizin=tmp_path, tuket=True)[0]
    veri = json.loads((tmp_path / "butce.json").read_text(encoding="utf-8"))
    assert veri["oncelikler"]["komixi"]["neon"] == komixi_tavan
    assert "bilinmeyen_katman" not in veri["oncelikler"]
    izin, neden = bm._butce_kontrol_ve_ayir("neon", "bilinmeyen_katman", veri_dizin=tmp_path, tuket=True)
    assert izin is False and "katman sınırı" in neden
