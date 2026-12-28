"""Ortak kota panosu (C:\\Cihan.Ai\\skills\\orkestrasyon) yalnız canlı hattın gördüğü gerçek sınırı taşır.

27.12.2026 15:49'da bir test iki Claude satırını (neden boş, 20:00'ye kadar) gerçek panoya yazdı; canlı tur bir yayını
bu yüzden bekletti. Kod koruması conftest'i görmeyen düz `unittest` ve betikler için de geçerlidir."""
import os
import pathlib
import subprocess
import sys

import pytest

KOK = pathlib.Path(__file__).resolve().parents[1]
sys.path[:0] = [str(KOK / "tools"), str(KOK / "tests")]

import bm_claude  # noqa: E402
import buyuk_model as bm  # noqa: E402
from test_bm_claude import OPUS, SONNET, _cagir, _Kosucu, _neon_dolu, cli, video  # noqa: E402,F401
from test_buyuk_model_antigravity import _T0, v4  # noqa: E402,F401

SINIR = "You've hit your session limit"


@pytest.fixture
def pano(tmp_path, monkeypatch):
    """Panonun yazıcısı çağrılırsa argümanları kaydeder; gerçek program çalışmaz."""
    kpy = tmp_path / "gercek" / "kota.py"
    kpy.parent.mkdir()
    kpy.write_text("", encoding="utf-8")
    yazilan = []
    monkeypatch.setattr(bm, "kota_py_yolu", lambda: kpy)
    monkeypatch.setattr(bm.subprocess, "run", lambda komut, **kw: yazilan.append(komut[2:]))
    monkeypatch.delenv("KOTA_PY_YOLU", raising=False)
    monkeypatch.delenv("KOTA_DURUMU_YOLU", raising=False)
    return yazilan


def _yaz(vd, metin=SINIR):
    return bm._gercek_kota_kaydet_epoch("claude", OPUS, metin, veri_dizin=vd, simdi=_T0)


def test_gecici_klasor_ya_da_kopya_panoya_yazmaz(pano, tmp_path):
    kopya = tmp_path / "kopya" / "otomasyon" / "buyuk-model"
    for vd in (tmp_path / "veri", kopya):
        vd.mkdir(parents=True)
        _yaz(vd)
        assert (vd / "kota-soguma.json").exists()          # kendi klasöründe bekletme sürer
    assert pano == []


def test_canli_veri_klasoru_panoya_yazar(pano, tmp_path, monkeypatch):
    canli = tmp_path / "canli"
    canli.mkdir()
    monkeypatch.setattr(bm, "CANLI_VERI", canli, raising=False)
    _yaz(canli)
    assert [k[:3] for k in pano] == [["yaz", "claude", OPUS]] and SINIR in pano[0][-1]


def test_panosu_baska_yere_cevrilen_kosu_gercek_panoya_yazmaz(pano, tmp_path, monkeypatch):
    """`kota.py` KOTA_DURUMU_YOLU'nu bilmez, hep kendi yanındaki dosyaya yazar: yalnız onu çevirmek yetmiyordu."""
    monkeypatch.setattr(bm, "CANLI_VERI", tmp_path, raising=False)
    monkeypatch.setenv("KOTA_DURUMU_YOLU", str(tmp_path / "kendi.json"))
    _yaz(tmp_path)
    assert pano == []
    monkeypatch.setenv("KOTA_PY_YOLU", str(bm.kota_py_yolu()))      # yazıcıyı kendisi seçen koşu
    _yaz(tmp_path)
    assert len(pano) == 1


def test_conftest_iki_yolu_da_oturum_klasorune_cevirir():
    for ad in ("KOTA_DURUMU_YOLU", "KOTA_PY_YOLU"):
        assert "rgt-test-" in os.environ[ad] and not pathlib.Path(os.environ[ad]).exists()
    r = subprocess.run([sys.executable, "-c", "import sys; sys.path.insert(0, 'tools'); import buyuk_model as b; "
                        "print(b.kota_py_yolu(), b.kota_durumu_yolu())"], cwd=KOK, capture_output=True, text=True)
    assert r.returncode == 0 and r.stdout.startswith("None ") and "rgt-test-" in r.stdout, r.stderr


# ------------------------------------------------------------------------------------------------ sınırın kanıtı
@pytest.mark.parametrize("bitis", [None, _T0 + 7200])
@pytest.mark.parametrize("neden", ["", "  \n"])
def test_nedeni_bos_sinir_modeli_uyutmaz(v4, video, neden, bitis):  # noqa: F811
    _neon_dolu(v4.vd)
    k = _Kosucu(claude=bm._KotaHatasi("usage limit reached", cli_metni=neden, bitis=bitis, modeller=(OPUS, SONNET)))
    with pytest.raises(bm.BuyukModelHatasi):
        _cagir(v4.vd, k, medya=[video])
    for m in (OPUS, SONNET):
        assert bm.saglayici_soguma_bitisi("claude", m, veri_dizin=v4.vd, simdi=_T0) == (None, None)
    assert bm._gercek_kota_kaydet_epoch("claude", OPUS, neden, veri_dizin=v4.vd, simdi=_T0) == _T0
    assert bm.saglayici_soguma_bitisi("claude", OPUS, veri_dizin=v4.vd, simdi=_T0) == (None, None)


# Wording from https://code.claude.com/docs/en/errors (read 2026-12-27); the docs call the first two unrelated to the plan.
GECICI = ["API Error: Server is temporarily limiting requests (not your usage limit)",
          "API Error: Request rejected (429) · this may be a temporary capacity issue. If it persists, check "
          "https://status.claude.com."]
REDDEDILDI = {"type": "rate_limit_event", "rate_limit_info": {"status": "rejected", "resetsAt": 4102444800}}


def _calistir(cli, once=(), **sonuc):  # noqa: F811
    from test_bm_claude import _olaylar
    cli.ayarla([*once, *_olaylar(is_error=True, **sonuc)], kod=1)
    with pytest.raises(bm.BuyukModelCliHatasi) as e:
        cli.bc.calistir("x", model=OPUS, medyalar=[], gorseller=[], timeout=30)
    return e.value


@pytest.mark.parametrize("sonuc", [*({"result": m, **ek} for m in GECICI for ek in ({}, {"api_error_status": 429})),
                                   {"result": None, "api_error_status": 429},
                                   {"result": "API Error", "api_error_status": 429}])
def test_gecici_yogunluk_sinir_sayilmaz(cli, sonuc):  # noqa: F811
    e = _calistir(cli, **sonuc)
    assert type(e) is bm.BuyukModelCliHatasi
    assert not bm.kota_hatasi_mi(e.cli_metni) and bm.gecici_hata_mi(e.cli_metni)


@pytest.mark.parametrize("metin", GECICI)
def test_gecici_yogunluk_bir_kez_yeniden_denenir_model_uyumaz(v4, video, metin):  # noqa: F811
    _neon_dolu(v4.vd)
    k = _Kosucu(claude=bm.BuyukModelCliHatasi("Claude", cli_metni=metin))
    with pytest.raises(bm.BuyukModelHatasi):
        _cagir(v4.vd, k, medya=[video], tek_gonderim=False)
    assert k.sira == ["claude", "claude"]
    assert bm.saglayici_soguma_bitisi("claude", OPUS, veri_dizin=v4.vd, simdi=_T0) == (None, None)


@pytest.mark.parametrize("once,sonuc,modeller", [
    ([], {"result": "You've hit your session limit · resets 3:45pm"}, (OPUS, SONNET)),
    ([], {"result": "You've hit your weekly limit · resets Mon 12:00am", "api_error_status": 429}, (OPUS, SONNET)),
    ([], {"result": "You've hit your Sonnet limit · resets 3:45pm"}, (SONNET,)),
    ([], {"result": "You've hit your monthly spend limit"}, (OPUS, SONNET)),
    ([REDDEDILDI], {"result": None}, (OPUS, SONNET)),
    ([REDDEDILDI], {"result": GECICI[0]}, (OPUS, SONNET)),        # the service's own block outweighs the sentence
])
def test_gercek_sinir_sinir_kalir_ve_nedeni_dolu(cli, once, sonuc, modeller):  # noqa: F811
    e = _calistir(cli, once, **sonuc)
    assert type(e) is bm._KotaHatasi and e.modeller == modeller and e.cli_metni.strip()
    assert e.bitis == (4102444800 if once else e.bitis)


def test_giris_reddinin_nedeni_de_dolu(cli):  # noqa: F811
    e = _calistir(cli, result=None, api_error_status=401)
    assert type(e) is bm._GirisGecersiz and "401" in e.cli_metni


# Bu makinenin diski ya da belleği: planın sınırı değildir.
@pytest.mark.parametrize("metin", ["Error: EDQUOT: disk quota exceeded, write", "EDQUOT: disk quota exceeded, open 'C:\\x.jsonl'",
                                   "Not enough quota is available to process this command"])
def test_disk_kotasi_claude_siniri_sayilmaz(metin):
    assert not bm.kota_hatasi_mi(metin)
    e = bm_claude._hata(metin, None, None)
    assert not isinstance(e, bm._KotaHatasi)
    assert isinstance(bm_claude._hata(f"{metin}\n{SINIR}", None, None), bm._KotaHatasi)     # yanındaki gerçek sınır yine sayılır


# Sızıntının kaynağı olan dosya, KOTA_* değişkenleri olmadan. Varsayılan yollar gerçek pano yerine geçici bir panoya bakar;
# yazıcısı çağrılırsa o panoyu gerçekten değiştirir.
_KOSUCU = r"""
import os, pathlib, sys
kok, pano, nasil = pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2]), sys.argv[3]
sys.path[:0] = [str(kok / "tools"), str(kok / "tests")]
import buyuk_model as bm
yazan, okunan = bm.kota_py_yolu, bm.kota_durumu_yolu
bm.kota_py_yolu = lambda: yazan() if os.environ.get("KOTA_PY_YOLU") else pano.with_name("kota.py")
bm.kota_durumu_yolu = lambda: okunan() if os.environ.get("KOTA_DURUMU_YOLU") else pano
ad = "test_komixi_hakem_zinciri"
if nasil == "pytest":
    import pytest
    sys.exit(pytest.main(["-q", "-p", "no:cacheprovider", str(kok / "tests" / (ad + ".py"))]))
import unittest
unittest.main(module=ad, argv=[ad])
"""


def test_sizintinin_dosyasi_panoyu_degistirmez(tmp_path):
    kosular = []
    for nasil in ("pytest", "unittest"):
        pano_yolu = tmp_path / nasil / "kota_durumu.json"
        pano_yolu.parent.mkdir()
        pano_yolu.write_bytes(b"{}\n")
        pano_yolu.with_name("kota.py").write_text("import pathlib, sys\nwith open(pathlib.Path(__file__).with_name('kota_durumu.json'), 'a') "
                                                  "as f:\n    f.write(repr(sys.argv[1:]) + chr(10))\n", encoding="utf-8")
        cikti = open(pano_yolu.with_name("cikti.txt"), "wb")
        ortam = {k: v for k, v in os.environ.items() if not k.startswith("KOTA_")}
        kosular.append((pano_yolu, cikti, subprocess.Popen([sys.executable, "-c", _KOSUCU, str(KOK), str(pano_yolu), nasil], cwd=KOK,
                                                           env={**ortam, "PYTHONUTF8": "1"}, stdout=cikti, stderr=cikti)))
    for pano_yolu, cikti, kosu in kosular:
        try:
            kod = kosu.wait(timeout=1500)
        finally:
            kosu.kill()
            cikti.close()
        son = pano_yolu.with_name("cikti.txt").read_text(encoding="utf-8", errors="replace")[-1500:]
        assert pano_yolu.read_bytes() == b"{}\n", (pano_yolu.parent.name, pano_yolu.read_text(encoding="utf-8")[:1500])
        assert kod == 0, son

# Unknown throttles/capacity are not proof of exhausted plan allowance.
GECICI_BELIRSIZ = ["HTTP 429", "HTTP 429 overloaded", "Too many requests",
                  "rate limit", "capacity exceeded", "429 RESOURCE_EXHAUSTED",
                  "temporarily at capacity, retry after 30s", "HTTP 429 rate limit exceeded"]

@pytest.mark.parametrize("metin", GECICI_BELIRSIZ)
def test_belirsiz_sinir_kota_kaniti_degil(metin):
    assert not bm.kota_hatasi_mi(metin)
    assert bm.gecici_hata_mi(metin)
    assert type(bm_claude._hata(metin, 429, None)) is bm.BuyukModelCliHatasi

@pytest.mark.parametrize("metin", ["quota exceeded", "HTTP 429 individual quota",
    "You've hit your weekly limit", "HTTP 429 usage limit reached",
    "429 RESOURCE_EXHAUSTED: You have exhausted your capacity. Resets in 3h",
    "HTTP 402: Your prepayment credits are depleted"])
def test_acik_plan_siniri_kota_kanitidir(metin):
    assert bm.kota_hatasi_mi(metin)

def test_native_guard_only_parses_windows_executable():
    import subprocess
    import sys
    from conftest import _yasak_dis_komut

    # A legitimate Windows command line containing an apostrophe in its Python
    # source used to make shlex raise before the synthetic child could run.
    snippet = 'print("apostrophe: ' + "'" + '")'
    argv = subprocess.list2cmdline([sys.executable, "-c", snippet])
    _yasak_dis_komut("subprocess.Popen", (None, argv, None, None))
    result = subprocess.run([sys.executable, "-c", snippet], capture_output=True, text=True, check=True)
    assert result.stdout.strip() == "apostrophe: '"
    with pytest.raises(AssertionError):
        _yasak_dis_komut("subprocess.Popen", (None, r'"C:\path with spaces\ssh.exe" -V', None, None))


def test_native_ssh_guard_fails_before_attempt():
    import subprocess
    with pytest.raises(AssertionError, match="(?:dış komut|external command)"):
        subprocess.Popen(["ssh", "-V"])

@pytest.mark.parametrize("metin", GECICI_BELIRSIZ)
def test_belirsiz_klip_cagrisi_kota_panosunu_acmaz(v4, video, metin):  # noqa: F811
    _neon_dolu(v4.vd)
    k = _Kosucu(claude=bm.BuyukModelCliHatasi("Claude", cli_metni=metin))
    with pytest.raises(bm.BuyukModelHatasi):
        _cagir(v4.vd, k, medya=[video], tek_gonderim=False)
    assert k.sira == ["claude", "claude"]
    assert bm.saglayici_soguma_bitisi("claude", OPUS, veri_dizin=v4.vd, simdi=_T0) == (None, None)

def test_yapisal_ret_metni_gecici_olsa_da_kayitta_kanit_kalir(cli):  # noqa: F811
    e = _calistir(cli, [REDDEDILDI], result=GECICI[0])
    assert type(e) is bm._KotaHatasi and bm.kota_hatasi_mi(e.cli_metni)
