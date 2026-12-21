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


# ---------------------------------------------------------------------------------------------------------------
# OpenAI strict structured-output JSON Schema regression tests
# ---------------------------------------------------------------------------------------------------------------
def _strict_schema_errors(node, path="$"):
    """Independent OpenAI strict structured-outputs validator (recursive)."""
    errors = []
    if not isinstance(node, dict):
        return [f"{path}: schema must be an object"]

    if path == "$" and (node.get("type") != "object" or "anyOf" in node):
        errors.append(f"{path}: root must be an object without anyOf")
    allowed = {
        "type", "properties", "required", "additionalProperties", "items",
        "enum", "const", "anyOf", "$ref", "$defs", "title", "description",
        "minLength", "maxLength", "pattern", "format",
        "minimum", "maximum", "exclusiveMinimum", "exclusiveMaximum", "multipleOf",
        "minItems", "maxItems",
    }
    for key in sorted(set(node.keys()) - allowed):
        errors.append(f"{path}: unsupported keyword {key}")

    t = node.get("type")
    is_obj = t == "object" or (isinstance(t, list) and "object" in t) or "properties" in node
    if is_obj:
        if node.get("additionalProperties") is not False:
            errors.append(f"{path}: additionalProperties must be False")
        props = node.get("properties")
        if not isinstance(props, dict):
            errors.append(f"{path}: object missing properties dict")
            props = {}
        req = node.get("required")
        if not isinstance(req, list):
            errors.append(f"{path}: object missing required list")
            req = []
        missing = [k for k in props if k not in req]
        if missing:
            errors.append(f"{path}: properties not in required: {missing}")
        extra = [k for k in req if k not in props]
        if extra:
            errors.append(f"{path}: required keys absent from properties: {extra}")
        for k, sub in props.items():
            errors.extend(_strict_schema_errors(sub, f"{path}.properties.{k}"))

    items = node.get("items")
    if (t == "array" or isinstance(t, list) and "array" in t) and not isinstance(items, dict):
        errors.append(f"{path}: arrays require an items schema")
    if isinstance(items, dict):
        errors.extend(_strict_schema_errors(items, f"{path}.items"))
    elif isinstance(items, list):
        for i, sub in enumerate(items):
            errors.extend(_strict_schema_errors(sub, f"{path}.items[{i}]"))

    for key in ("prefixItems", "anyOf", "oneOf", "allOf"):
        branches = node.get(key)
        if isinstance(branches, list):
            for i, sub in enumerate(branches):
                errors.extend(_strict_schema_errors(sub, f"{path}.{key}[{i}]"))

    for key in ("$defs", "definitions"):
        defs = node.get(key)
        if isinstance(defs, dict):
            for k, sub in defs.items():
                errors.extend(_strict_schema_errors(sub, f"{path}.{key}.{k}"))

    for key in ("not", "if", "then", "else"):
        if isinstance(node.get(key), dict):
            errors.extend(_strict_schema_errors(node[key], f"{path}.{key}"))

    return errors


def _production_schemas():
    import kesit_uret
    import klip_juri
    import klip_konusma
    import klip_oyun

    return [
        ("klip_juri.ASTRA_IKINCI_GORUS_SEMA", klip_juri.ASTRA_IKINCI_GORUS_SEMA),
        ("klip_oyun.NEON_KLIP_SEMA", klip_oyun.NEON_KLIP_SEMA),
        ("klip_konusma.NEON_VOD_SEMA", klip_konusma.NEON_VOD_SEMA),
        ("kesit_uret.SEMA", kesit_uret.SEMA),
    ]


@pytest.mark.parametrize("schema", [
    {"type": "array", "items": {"type": "string"}},
    {"type": "object", "anyOf": [{"type": "object"}]},
    {"type": "object", "properties": {"x": {"type": "array"}}},
    {"type": "object", "properties": {"x": {"type": "array", "items": []}}},
    *[{"type": "object", "properties": {"x": {"type": "string", key: value}}}
      for key, value in [("default", "x"), ("oneOf", [{"type": "string"}]),
                         ("allOf", [{"type": "string"}]), ("not", {"type": "null"})]],
])
def test_siki_sema_gecersiz_sozlesmeyi_gondermeden_reddeder(schema):
    with pytest.raises(ValueError):
        bm.siki_sema(schema)


def test_oneof_tam_bir_dal_eslesmesini_gerektirir():
    schema = {"oneOf": [{"type": "number"}, {"type": "integer"}]}
    assert bm.sema_dogrula(2, schema)
    assert bm.sema_dogrula(2.5, schema) == []
    assert bm.sema_dogrula("2", schema)


def _schema_sample(schema):
    if "anyOf" in schema:
        return _schema_sample(schema["anyOf"][0])
    types = schema.get("type")
    if isinstance(types, list):
        if "null" in types:
            return None
        types = types[0]
    if "enum" in schema:
        return schema["enum"][0]
    if types == "object":
        return {key: _schema_sample(value) for key, value in schema["properties"].items()}
    return {"string": "test", "number": schema.get("minimum", 0), "integer": 0,
            "boolean": False, "array": [], "null": None}[types]


def test_gercek_sema_envanteri_ve_iki_saglayici_sozlesmesi(tmp_path, monkeypatch):
    """Inventory every production schema argument, then spy on the public dispatch and both CLI boundaries."""
    import ast
    schemas = dict(_production_schemas())
    names = {name.rsplit(".", 1)[1] for name in schemas}
    found = set()
    for path in (KOK / "tools").glob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8-sig"))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            args = [kw.value for kw in node.keywords if kw.arg in ("schema", "sema")]
            func = node.func.attr if isinstance(node.func, ast.Attribute) else getattr(node.func, "id", "")
            if func in ("neon_metin", "neon_izle", "cagir_metin", "cagir_izle"):
                args += node.args[1:2] if func in ("neon_metin", "cagir_metin") else node.args[2:3]
            for arg in args:
                name = arg.id if isinstance(arg, ast.Name) else getattr(arg, "attr", "")
                if name.endswith("SEMA"):
                    found.add(name)
                assert not isinstance(arg, ast.Dict), f"unregistered inline schema at {path.name}:{node.lineno}"
    assert found == names
    monkeypatch.setenv("KOTA_DURUMU_YOLU", str(tmp_path / "board.json"))
    for name, schema in schemas.items():
        before = json.dumps(schema, sort_keys=True)
        codex_reply = _schema_sample(bm.siki_sema(schema))
        gemini_reply = _schema_sample(schema)
        emitted = []

        def codex_run(cmd, **kw):
            wire = json.loads(pathlib.Path(cmd[cmd.index("--output-schema") + 1]).read_text(encoding="utf-8"))
            emitted.append(("codex", wire))
            event = {"type": "item.completed", "item": {"type": "agent_message", "text": json.dumps(codex_reply)}}
            return mock.Mock(returncode=0, stdout=json.dumps(event), stderr="")

        def gemini_run(prompt, **kw):
            emitted.append(("gemini", json.loads(prompt[prompt.index("{", prompt.index("JSON Schema")):])))
            return json.dumps(gemini_reply), {}

        with mock.patch.object(bm, "cagir", wraps=bm.cagir) as dispatch, \
                mock.patch.object(bm, "codex_komutu", return_value=["codex"]), \
                mock.patch.object(bm.subprocess, "run", side_effect=codex_run), \
                mock.patch.object(bm, "_gemini_cli_calistir", side_effect=gemini_run):
            res_astra = bm.astra_yaz("contract probe", schema=schema, veri_dizin=tmp_path / name,
                                     onbellek=False, yedek_izin=False)
            res_neon = bm.neon_metin("contract probe", schema=schema, veri_dizin=tmp_path / name,
                                     onbellek=False, yedek_izin=False)
            assert res_astra["veri"] == codex_reply
            assert res_neon["veri"] == gemini_reply
            assert dispatch.call_count == 2
            assert all(call.kwargs["sema"] == schema for call in dispatch.call_args_list)
        assert [p for p, _ in emitted] == ["codex", "gemini"]
        codex_wire, gemini_wire = emitted[0][1], emitted[1][1]
        assert codex_wire == bm.siki_sema(schema), name
        assert gemini_wire == schema, name
        assert not _strict_schema_errors(codex_wire), name
        assert bm.sema_dogrula(codex_reply, codex_wire) == []
        assert bm.sema_dogrula(gemini_reply, gemini_wire, opsiyonel_null=True) == []
        assert json.dumps(schema, sort_keys=True) == before


def test_null_alanlar_tuketici_yollarinda_guvenli():
    import klip_juri as jury
    import klip_konusma as talk
    import klip_oyun as game
    import kesit_uret as clip
    payloads = {name: _schema_sample(schema) for name, schema in _production_schemas()}
    vote = payloads["klip_juri.ASTRA_IKINCI_GORUS_SEMA"]
    vote.update(gorsel_komedi=None, gorsel_olaylar=None)
    result = jury._neon_oy_dogrula(vote, {"klip_baslangic_sn": 0, "klip_bitis_sn": 30}, 7)
    assert result["onay"] is False
    moments = [{"bas_sn": 0, "bit_sn": 15, "puan": 7, "anlasilir": True,
                "gorsel_komedi": None, "kisa_aciklama": None, "baslik": "Test", "gerekce": "test"}]
    converted = talk._neon_vod_cevaplari_cevir(moments, 30, talk.AYAR)
    assert converted[0][1]["gorsel_komedi"] is False
    assert converted[0][1]["kisa_aciklama"] is None
    review = game._inceleme_paketi_kur(payloads["klip_oyun.NEON_KLIP_SEMA"], {}, {}, None,
                                      model_adi="test", sure_sn=30, cagri_sure_sn=0, onbellek=False)
    assert review["baslik"] is None and review["kisa_aciklama"] is None
    assert clip._metin_temizle({"baslik": None, "aciklama": None, "etiketler": None, "kanca": None})


def test_yerel_uretim_kisitlari_korunur():
    for name, schema in _production_schemas():
        normalized = bm.siki_sema(schema)
        assert _strict_schema_errors(normalized) == [], name
        assert bm.siki_sema(normalized) == normalized, name
        payload = _schema_sample(normalized)
        if "puan" in payload:
            payload["puan"] = 11
            assert bm.sema_dogrula(payload, normalized), name
            assert bm.sema_dogrula(payload, schema, opsiyonel_null=True), name


def _capture_codex_emitted_schema(sema):
    captured = {}

    def fake_run(cmd, **kw):
        idx = cmd.index("--output-schema")
        captured["schema"] = json.loads(pathlib.Path(cmd[idx + 1]).read_text(encoding="utf-8"))
        event = json.dumps({"type": "item.completed", "item": {"type": "agent_message", "text": "{}"}})
        return mock.Mock(returncode=0, stdout=event + "\n", stderr="")

    with mock.patch.object(bm, "codex_komutu", return_value=["codex"]), \
            mock.patch.object(bm.subprocess, "run", side_effect=fake_run):
        bm._codex_cli_calistir("ping", model=bm.ASTRA_MODEL, sema=sema)
    return captured["schema"]


def _extract_gemini_emitted_schema(sema):
    talimat = bm._sema_talimati(sema)
    start = talimat.index("{")
    return json.loads(talimat[start:])


def test_tum_hat_semalari_openai_siki_kurallarina_uyar():
    """Every production schema strictifies cleanly for Codex while Gemini receives the original schema."""
    all_errors = []
    for name, sema in _production_schemas():
        for err in _strict_schema_errors(bm.siki_sema(sema), f"{name}[siki]"):
            all_errors.append(err)
        codex_schema = _capture_codex_emitted_schema(sema)
        for err in _strict_schema_errors(codex_schema, f"{name}[codex]"):
            all_errors.append(err)
        gemini_schema = _extract_gemini_emitted_schema(sema)
        assert gemini_schema == sema, f"{name}: Gemini prompt schema must stay original"
    assert all_errors == [], "\n".join(all_errors)


def test_siki_sema_tek_kaynakta_ic_ice_ve_opsiyonel_alanlari_duzeltir():
    """The Codex strict normalizer fixes loose nested/array/optional schemas without mutating input or altering Gemini."""
    loose = {
        "type": "object",
        "required": ["id"],
        "properties": {
            "id": {"type": "string"},
            "flag": {"type": "boolean"},
            "tag": {"type": ["string", "null"]},
            "mode": {"type": "string", "enum": ["a", "b"]},
            "meta": {
                "type": "object",
                "required": ["k"],
                "properties": {
                    "k": {"type": "string"},
                    "note": {"type": "string"},
                },
            },
            "events": {
                "type": "array",
                "items": {
                    "type": "object",
                    "required": ["sn"],
                    "properties": {
                        "sn": {"type": "number", "minimum": 0},
                        "label": {"type": "string"},
                    },
                },
            },
        },
    }
    before = json.dumps(loose, sort_keys=True)

    codex_schema = _capture_codex_emitted_schema(loose)
    gemini_schema = _extract_gemini_emitted_schema(loose)

    assert json.dumps(loose, sort_keys=True) == before  # non-mutating
    assert _strict_schema_errors(codex_schema) == []
    assert gemini_schema == loose  # Gemini keeps the original loose schema

    # Optional fields became nullable and required
    assert codex_schema["properties"]["flag"]["type"] == ["boolean", "null"]
    assert codex_schema["properties"]["tag"]["type"] == ["string", "null"]
    assert codex_schema["properties"]["mode"]["type"] == ["string", "null"]
    assert None in codex_schema["properties"]["mode"]["enum"]
    meta_branches = codex_schema["properties"]["meta"]["anyOf"]
    assert {"type": "null"} in meta_branches
    meta_obj = next(b for b in meta_branches if b.get("type") == "object")
    assert meta_obj["additionalProperties"] is False
    assert meta_obj["properties"]["note"]["type"] == ["string", "null"]
    assert codex_schema["properties"]["events"]["type"] == ["array", "null"]
    assert codex_schema["properties"]["events"]["items"]["additionalProperties"] is False
    assert codex_schema["properties"]["events"]["items"]["properties"]["label"]["type"] == ["string", "null"]
    assert bm.siki_sema(codex_schema) == codex_schema  # idempotent

    # Local validator accepts nulls and valid nested objects, rejects extra properties
    valid_payload = {"id": "x", "flag": None, "tag": None, "mode": None, "meta": None, "events": None}
    assert bm.sema_dogrula(valid_payload, codex_schema) == []
    assert bm.sema_dogrula({**valid_payload, "meta": {"k": "v", "note": None}}, codex_schema) == []
    assert bm.sema_dogrula({**valid_payload, "meta": {"k": "v", "note": None, "bad": 1}}, codex_schema) != []
    assert bm.sema_dogrula({**valid_payload, "extra": 1}, codex_schema) != []


def test_cagir_astra_siki_sema_ve_null_opsiyonel_alanlari_kabul_eder(tmp_path, monkeypatch):
    """End-to-end bm.cagir -> _codex_cli_calistir sends strict ASTRA_IKINCI_GORUS_SEMA and accepts null optionals."""
    import klip_juri

    monkeypatch.setenv("KOTA_DURUMU_YOLU", str(tmp_path / "bos.json"))
    reply = {
        "puan": 7.0,
        "onay": True,
        "alinti": "Abi kendi bombama öldüm ya.",
        "espri_sn": 112.0,
        "kurulum_alintisi": "Bak şimdi profesyonel atış geliyor.",
        "kurulum_sn": 100.5,
        "gorsel_komedi": None,
        "gorsel_olaylar": None,
        "gerekce": "Temiz sözlü komedi.",
    }
    captured = {}

    def fake_run(cmd, **kw):
        idx = cmd.index("--output-schema")
        captured["schema"] = json.loads(pathlib.Path(cmd[idx + 1]).read_text(encoding="utf-8"))
        event = json.dumps({"type": "item.completed", "item": {"type": "agent_message", "text": json.dumps(reply)}})
        return mock.Mock(returncode=0, stdout=event + "\n", stderr="")

    with mock.patch.object(bm, "codex_komutu", return_value=["codex"]), \
            mock.patch.object(bm.subprocess, "run", side_effect=fake_run):
        res = bm.cagir(
            "komixi_juri_ikinci",
            "test",
            sema=klip_juri.ASTRA_IKINCI_GORUS_SEMA,
            tercih="astra",
            yedek_izin=False,
            onbellek=False,
            veri_dizin=tmp_path,
            retry_bekle_sn=0,
        )

    assert _strict_schema_errors(captured["schema"]) == []
    assert res["veri"] == reply
    assert res["model"] == bm.ASTRA_MODEL


# ---------------------------------------------------------------------------------------------------------------
# Review-panel cycle 1 regressions (Findings 1-4)
# ---------------------------------------------------------------------------------------------------------------
def test_neon_c1_c4_orijinal_sema_ve_opsiyonel_null_kabul_eder(tmp_path, monkeypatch):
    """Finding 1 (seat B C1-C4): Gemini/Neon uses original schema, accepts omitted/null optionals and extra keys."""
    import klip_juri
    import klip_konusma

    monkeypatch.setenv("KOTA_DURUMU_YOLU", str(tmp_path / "board.json"))

    # C1: bridge komixi_juri_ikinci_neon (tek_gonderim=True), speech-joke vote missing gorsel_komedi & gorsel_olaylar
    c1_reply = {
        "puan": 7.5,
        "onay": True,
        "alinti": "Abi kendi bombama öldüm ya.",
        "espri_sn": 108.0,
        "kurulum_alintisi": "Bak şimdi profesyonel atış geliyor.",
        "kurulum_sn": 96.5,
        "gerekce": "Temiz sözlü komedi.",
    }
    calls = []

    def fake_c1(**kw):
        calls.append(kw)
        return json.dumps(c1_reply), {}

    res_c1 = bm.cagir(
        "komixi_juri_ikinci_neon",
        "c1 prompt",
        sema=klip_juri.ASTRA_IKINCI_GORUS_SEMA,
        tercih="neon",
        yedek_izin=False,
        onbellek=False,
        tek_gonderim=True,
        veri_dizin=tmp_path / "c1",
        retry_bekle_sn=0,
        calistirici=fake_c1,
    )
    assert res_c1["veri"] == c1_reply
    assert len(calls) == 1
    assert calls[0]["sema"] == klip_juri.ASTRA_IKINCI_GORUS_SEMA
    assert calls[0]["sema"].get("additionalProperties") is not False

    # C2: same missing-optional answer in normal mode (tek_gonderim=False) -> 1 call, no retry
    calls.clear()
    res_c2 = bm.cagir(
        "komixi_juri_ikinci_neon",
        "c2 prompt",
        sema=klip_juri.ASTRA_IKINCI_GORUS_SEMA,
        tercih="neon",
        yedek_izin=False,
        onbellek=False,
        tek_gonderim=False,
        veri_dizin=tmp_path / "c2",
        retry_bekle_sn=0,
        calistirici=fake_c1,
    )
    assert res_c2["veri"] == c1_reply
    assert len(calls) == 1

    # C3: extra key (kanit_turu) in an otherwise valid vote on tek_gonderim=True -> accepted on Gemini
    c3_reply = {**c1_reply, "kanit_turu": "soz"}
    calls.clear()

    def fake_c3(**kw):
        calls.append(kw)
        return json.dumps(c3_reply), {}

    res_c3 = bm.cagir(
        "komixi_juri_ikinci_neon",
        "c3 prompt",
        sema=klip_juri.ASTRA_IKINCI_GORUS_SEMA,
        tercih="neon",
        yedek_izin=False,
        onbellek=False,
        tek_gonderim=True,
        veri_dizin=tmp_path / "c3",
        retry_bekle_sn=0,
        calistirici=fake_c3,
    )
    assert res_c3["veri"] == c3_reply
    assert len(calls) == 1

    # C4: NEON_VOD_SEMA item without optional kisa_aciklama and gorsel_komedi -> accepted in 1 call
    c4_reply = {
        "anlar": [{
            "bas_sn": 10.0,
            "bit_sn": 35.0,
            "puan": 8.0,
            "anlasilir": True,
            "gerekce": "Çok iyi zamanlama.",
            "baslik": "Kendi bombasına öldü",
        }],
    }
    calls.clear()

    def fake_c4(**kw):
        calls.append(kw)
        return json.dumps(c4_reply), {}

    res_c4 = bm.neon_metin(
        "vod prompt",
        klip_konusma.NEON_VOD_SEMA,
        rol="komixi_vod_tara",
        yedek_izin=False,
        onbellek=False,
        veri_dizin=tmp_path / "c4",
        retry_bekle_sn=0,
        calistirici=fake_c4,
    )
    assert res_c4["veri"] == c4_reply
    assert len(calls) == 1

    # Gemini answers that explicitly use null for an optional field are ALSO accepted
    null_opt_reply = {**c1_reply, "gorsel_komedi": None, "gorsel_olaylar": None}
    calls.clear()

    def fake_null_opt(**kw):
        calls.append(kw)
        return json.dumps(null_opt_reply), {}

    res_null = bm.cagir(
        "komixi_juri_ikinci_neon",
        "null opt prompt",
        sema=klip_juri.ASTRA_IKINCI_GORUS_SEMA,
        tercih="neon",
        yedek_izin=False,
        onbellek=False,
        tek_gonderim=True,
        veri_dizin=tmp_path / "c5",
        retry_bekle_sn=0,
        calistirici=fake_null_opt,
    )
    assert res_null["veri"] == null_opt_reply
    assert len(calls) == 1

    # Required non-nullable field set to null MUST still be rejected on Gemini
    bad_req_null = {**c1_reply, "puan": None}
    with pytest.raises(bm.BuyukModelHatasi):
        bm.cagir(
            "komixi_juri_ikinci_neon",
            "bad req null",
            sema=klip_juri.ASTRA_IKINCI_GORUS_SEMA,
            tercih="neon",
            yedek_izin=False,
            onbellek=False,
            tek_gonderim=True,
            veri_dizin=tmp_path / "c6",
            retry_bekle_sn=0,
            calistirici=lambda **kw: (json.dumps(bad_req_null), {}),
        )


def test_cagir_onbellek_anahtari_orijinal_semayi_korur(tmp_path, monkeypatch):
    """Finding 1 / P3 cache key: cagir hashes the original schema (not siki_sema) so pre-change keys stay valid."""
    monkeypatch.setenv("KOTA_DURUMU_YOLU", str(tmp_path / "board.json"))
    loose = {
        "type": "object",
        "required": ["ad"],
        "properties": {
            "ad": {"type": "string"},
            "not": {"type": "string"},
        },
    }
    expected_key = bm._onbellek_anahtari(
        rol="cache_probe",
        model=bm.NEON_MODEL,
        prompt="hello",
        medyalar=[],
        gorseller=[],
        sema=loose,
        proxy_bilgi=(True, 480, None, False),
    )
    strict_key = bm._onbellek_anahtari(
        rol="cache_probe",
        model=bm.NEON_MODEL,
        prompt="hello",
        medyalar=[],
        gorseller=[],
        sema=bm.siki_sema(loose),
        proxy_bilgi=(True, 480, None, False),
    )
    assert expected_key != strict_key

    bm.cagir(
        "cache_probe",
        "hello",
        sema=loose,
        tercih="neon",
        yedek_izin=False,
        onbellek=True,
        veri_dizin=tmp_path,
        retry_bekle_sn=0,
        calistirici=lambda **kw: (json.dumps({"ad": "x"}), {}),
    )
    assert (tmp_path / "onbellek" / f"{expected_key}.json").is_file()
    assert not (tmp_path / "onbellek" / f"{strict_key}.json").exists()

    # Codex cache entry with null optional field also uses original-schema cache key and hits cache
    codex_key = bm._onbellek_anahtari(
        rol="cache_probe_codex",
        model=bm.ASTRA_MODEL,
        prompt="hello",
        medyalar=[],
        gorseller=[],
        sema=loose,
        proxy_bilgi=(True, 480, None, False),
    )
    calls = []

    def codex_once(**kw):
        calls.append(kw)
        return json.dumps({"ad": "x", "not": None}), {}

    r1 = bm.cagir(
        "cache_probe_codex",
        "hello",
        sema=loose,
        tercih="astra",
        yedek_izin=False,
        onbellek=True,
        veri_dizin=tmp_path,
        retry_bekle_sn=0,
        calistirici=codex_once,
    )
    r2 = bm.cagir(
        "cache_probe_codex",
        "hello",
        sema=loose,
        tercih="astra",
        yedek_izin=False,
        onbellek=True,
        veri_dizin=tmp_path,
        retry_bekle_sn=0,
        calistirici=codex_once,
    )
    assert (tmp_path / "onbellek" / f"{codex_key}.json").is_file()
    assert r1["onbellek"] is False and r2["onbellek"] is True and len(calls) == 1


def test_vod_istemi_kisa_aciklama_semayla_tutarli(tmp_path):
    """Finding 2: klip_konusma VOD prompt and NEON_VOD_SEMA agree on optional/nullable kisa_aciklama."""
    import klip_konusma as kk

    item_schema = kk.NEON_VOD_SEMA["properties"]["anlar"]["items"]
    assert "kisa_aciklama" not in item_schema["required"]
    assert "null" in item_schema["properties"]["kisa_aciklama"]["type"]

    captured = {}

    def fake_metin(istem, sema):
        captured["istem"] = istem
        captured["sema"] = sema
        return {"veri": {"anlar": []}, "model": bm.NEON_MODEL, "sure_sn": 0.1}

    vod = {"anahtar": "kick:test", "yayinci": "Test", "sure_sn": 600.0}
    sentences = [{"bas": 10.0, "bit": 15.0, "metin": "deneme cumlesi"}]
    kk.neon_vod_tara(vod, sentences, [], tmp_path, {"konusma_zirve_proxy": False}, None, cagir_metin=fake_metin)
    assert "optional kisa_aciklama (string or null" in captured["istem"]


@pytest.mark.parametrize("schema", [
    # Dict-valued additionalProperties (map schema)
    {"type": "object", "properties": {"skor": {"type": "object", "additionalProperties": {"type": "number"}}}, "required": ["skor"]},
    # Explicit additionalProperties: True
    {"type": "object", "properties": {"ad": {"type": "string"}}, "required": ["ad"], "additionalProperties": True},
    # Required key missing from properties
    {"type": "object", "properties": {"ad": {"type": "string"}}, "required": ["id", "ad"]},
    # Free-form object at root and nested (no properties)
    {"type": "object"},
    {"type": "object", "properties": {"meta": {"type": "object"}}, "required": ["meta"]},
    # Unsupported OpenAI strict keywords (official docs)
    {"type": "object", "properties": {"m": {"type": "object", "properties": {"a": {"type": "string"}}, "patternProperties": {"^x": {"type": "string"}}}}},
    {"type": "object", "properties": {"m": {"type": "object", "properties": {"a": {"type": "string"}}, "minProperties": 1}}},
    {"type": "object", "properties": {"m": {"type": "object", "properties": {"a": {"type": "string"}}, "maxProperties": 2}}},
    {"type": "object", "properties": {"m": {"type": "object", "properties": {"a": {"type": "string"}}, "propertyNames": {"pattern": "^a"}}}},
    {"type": "object", "properties": {"m": {"type": "object", "properties": {"a": {"type": "string"}}, "unevaluatedProperties": False}}},
    {"type": "object", "properties": {"a": {"type": "array", "items": {"type": "string"}, "uniqueItems": True}}},
    {"type": "object", "properties": {"a": {"type": "array", "items": {"type": "string"}, "contains": {"type": "string"}}}},
    {"type": "object", "properties": {"a": {"type": "array", "items": {"type": "string"}, "unevaluatedItems": False}}},
    {"type": "object", "properties": {"s": {"type": "string", "format": "uri"}}},
])
def test_siki_sema_anlam_degistiren_ve_desteklenmeyen_semalari_reddeder(schema):
    """Finding 3: siki_sema raises ValueError instead of silently changing meaning or forwarding unsupported keywords."""
    with pytest.raises(ValueError):
        bm.siki_sema(schema)


def test_siki_sema_openai_desteklenen_temel_kisitlara_izin_verir():
    """Finding 3: OpenAI base-model supported string/number/array keywords pass siki_sema cleanly."""
    schema = {
        "type": "object",
        "required": ["s", "n", "arr"],
        "properties": {
            "s": {"type": "string", "minLength": 1, "maxLength": 80, "pattern": "^[a-z]+$", "format": "email"},
            "n": {"type": "number", "minimum": 0, "maximum": 10, "multipleOf": 0.5},
            "arr": {"type": "array", "items": {"type": "string"}, "minItems": 0, "maxItems": 5},
        },
    }
    strict = bm.siki_sema(schema)
    assert _strict_schema_errors(strict) == []
    assert strict["properties"]["s"]["minLength"] == 1
    assert strict["properties"]["s"]["maxLength"] == 80


def test_tum_uretim_sema_sabitleri_hatasiz_sikilasir():
    """Finding 3: every production schema constant strictifies without error, idempotently, without mutation."""
    for name, schema in _production_schemas():
        before = json.dumps(schema, sort_keys=True)
        strict = bm.siki_sema(schema)
        assert _strict_schema_errors(strict) == [], name
        assert bm.siki_sema(strict) == strict, name
        assert json.dumps(schema, sort_keys=True) == before, name


def test_cagir_desteklenmeyen_sema_buyuk_model_hatasina_sarilir_ve_yedekler(tmp_path, monkeypatch):
    """Finding 4: unsupported schema raises BuyukModelHatasi (not raw ValueError), allowing fallback with 0 spend."""
    monkeypatch.setenv("KOTA_DURUMU_YOLU", str(tmp_path / "board.json"))
    bad_schema = {
        "type": "object",
        "required": ["x"],
        "properties": {"x": {"type": "string", "default": "abc"}},
    }

    # 1) tek_gonderim=True, yedek_izin=False (klip_buyuk_hat._astra path): raises BuyukModelHatasi (not YerelHata/ValueError)
    with pytest.raises(bm.BuyukModelHatasi) as exc_info:
        bm.cagir(
            "komixi_juri_ikinci",
            "test",
            sema=bad_schema,
            tercih="astra",
            yedek_izin=False,
            tek_gonderim=True,
            onbellek=False,
            veri_dizin=tmp_path / "t1",
            retry_bekle_sn=0,
            calistirici=lambda **kw: (_ for _ in ()).throw(AssertionError("should not invoke CLI")),
        )
    assert not isinstance(exc_info.value, bm.BuyukModelYerelHata)
    assert bm.butce_ozeti(veri_dizin=tmp_path / "t1")["toplam"]["astra"] == 0

    # 2) tercih="astra", yedek_izin=True, tek_gonderim=False: falls back to Gemini (which uses original schema)
    seen = []

    def fallback_runner(**kw):
        seen.append(kw["saglayici"])
        return json.dumps({"x": "ok"}), {}

    res = bm.cagir(
        "fallback_probe",
        "test",
        sema=bad_schema,
        tercih="astra",
        yedek_izin=True,
        tek_gonderim=False,
        onbellek=False,
        veri_dizin=tmp_path / "t2",
        retry_bekle_sn=0,
        calistirici=fallback_runner,
    )
    assert seen == ["gemini"]
    assert res["veri"] == {"x": "ok"}
    assert bm.butce_ozeti(veri_dizin=tmp_path / "t2")["toplam"]["astra"] == 0

    # 3) tercih="astra", yedek_izin=False, tek_gonderim=False: raises BuyukModelEngelli (subclass of BuyukModelHatasi)
    with pytest.raises(bm.BuyukModelEngelli):
        bm.cagir(
            "blocked_probe",
            "test",
            sema=bad_schema,
            tercih="astra",
            yedek_izin=False,
            tek_gonderim=False,
            onbellek=False,
            veri_dizin=tmp_path / "t3",
            retry_bekle_sn=0,
            calistirici=lambda **kw: (_ for _ in ()).throw(AssertionError("should not invoke CLI")),
        )
