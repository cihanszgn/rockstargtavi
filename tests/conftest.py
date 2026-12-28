"""Test koruması: hiçbir test çalıştığı depo kopyasında kilit dosyası bırakmaz.

Canlı çalışma kopyasında koşan test `otomasyon/*.json.kilit.guard` gibi kilitler yaratırsa canlı JSON dosyalarının
kilidi testle yarışır (heyet-2 bulgusu). Kilit `tmp_path` altında olmalı. Denetim depo kökünü ve iki alt düzeyi tarar
(test başına birkaç ms); oturum sonunda tüm ağaç bir kez daha taranır."""
import atexit
import json
import os
import pathlib
import shutil
import sys
import tempfile

import pytest

KOK = pathlib.Path(__file__).resolve().parents[1]

# Fail closed for native SSH/CURL from collection through interpreter exit. The actual Telegram
# transport invokes ssh.exe, not Python sockets. Unit tests can still mock subprocess.run.
def _yasak_dis_komut(event, args):
    if event != "subprocess.Popen":
        return
    executable, argv, _, _ = args
    # Windows audit executable can be None; only argv[0] is relevant. Python -c
    # and other arguments contain valid nested Windows quoting incompatible with shlex.
    komut = argv[0] if isinstance(argv, (list, tuple)) and argv else ""
    if isinstance(argv, str) and argv.strip():
        line = argv.lstrip()
        if line.startswith('"'):
            end = line.find('"', 1)
            if end < 0:
                raise AssertionError("Invalid quoted test executable")
            komut = line[1:end]
        else:
            komut = line.split(None, 1)[0]
    names = {pathlib.PureWindowsPath(str(x)).name.lower().removesuffix(".exe").removesuffix(".cmd")
             for x in (executable, komut)}
    if names.intersection({"ssh", "scp", "sftp", "plink", "rsync", "curl"}):
        raise AssertionError("Test gerçek dış komut çalıştıramaz")

sys.addaudithook(_yasak_dis_komut)

# Yalıtım: testler canlı `otomasyon/stiller.json`, `otomasyon/klip-yayincilar.json` ve kullanıcının
# `~/.icerik-paneli/stiller.json` önbelleği yerine oturumluk geçici kopyaları okur/yazar; kilitleri de orada açılır.
# Test modülleri bu dosyadan sonra içe aktarıldığı için modül sabitleri (klip_stil.STILLER/ONBELLEK) bu yolları alır.
_YALITIM = pathlib.Path(tempfile.mkdtemp(prefix="rgt-test-"))
atexit.register(shutil.rmtree, _YALITIM, True)

# GitHub transport guard (active from conftest import / collection through pytest_sessionfinish until pytest_unconfigure):
# Layer 1: rewrite every GitHub URL prefix expressible by git's insteadOf/pushInsteadOf to a nonexistent local path.
# Layer 2: GIT_ALLOW_PROTOCOL=file blocks ALL non-file Git transports (including userinfo, mixed case, custom ports),
#          while keeping local bare paths and file:// test remotes working.
# Layer 3: invalidate GH_TOKEN/GITHUB_TOKEN and disable interactive Git prompts.
# Honest limit: this protects git/gh subprocesses inheriting os.environ (plus panel.yazici/panel.repo which forward
# these variables); it is not an OS-level network sandbox for arbitrary HTTP clients or env-wiping subprocesses.
_GITHUB_ONEKLERI = (
    "https://github.com/",
    "http://github.com/",
    "https://www.github.com/",
    "http://www.github.com/",
    "https://github.com:443/",
    "http://github.com:80/",
    "git@github.com:",
    "git@ssh.github.com:",
    "git@www.github.com:",
    "ssh://git@github.com/",
    "ssh://github.com/",
    "ssh://git@ssh.github.com/",
    "ssh://git@ssh.github.com:443/",
    "ssh://ssh.github.com/",
    "ssh://ssh.github.com:443/",
    "git://github.com/",
    "git://www.github.com/",
)
_YOK = object()
_GITHUB_KORUMA_ESKI: dict[str, object] | None = None


def _github_korumasini_kur() -> None:
    global _GITHUB_KORUMA_ESKI
    dead = (_YALITIM / "no-github").as_posix() + "/"
    pairs = [(kind, prefix) for kind in ("insteadOf", "pushInsteadOf") for prefix in _GITHUB_ONEKLERI]
    hedef: dict[str, str] = {
        "GIT_CONFIG_COUNT": str(len(pairs)),
        "GIT_ALLOW_PROTOCOL": "file",
        "GIT_TERMINAL_PROMPT": "0",
        "GH_TOKEN": "invalid-test-token",
        "GITHUB_TOKEN": "invalid-test-token",
    }
    for i, (kind, prefix) in enumerate(pairs):
        hedef[f"GIT_CONFIG_KEY_{i}"] = f"url.{dead}.{kind}"
        hedef[f"GIT_CONFIG_VALUE_{i}"] = prefix
    eski_git_cfg = [k for k in os.environ if k.startswith(("GIT_CONFIG_KEY_", "GIT_CONFIG_VALUE_")) and k not in hedef]
    if _GITHUB_KORUMA_ESKI is None:
        _GITHUB_KORUMA_ESKI = {k: os.environ.get(k, _YOK) for k in (*hedef.keys(), *eski_git_cfg)}
    for k in eski_git_cfg:
        os.environ.pop(k, None)
    os.environ.update(hedef)


def _github_korumasini_kaldir() -> None:
    global _GITHUB_KORUMA_ESKI
    if _GITHUB_KORUMA_ESKI is None:
        return
    for k, eski in _GITHUB_KORUMA_ESKI.items():
        if eski is _YOK:
            os.environ.pop(k, None)
        else:
            os.environ[k] = str(eski)
    _GITHUB_KORUMA_ESKI = None


_github_korumasini_kur()
for _ad, _env in (("stiller.json", "KLIP_STILLER"), ("klip-yayincilar.json", "KLIP_YAYINCILAR")):
    _kaynak = KOK / "otomasyon" / _ad
    if _kaynak.exists():
        shutil.copy2(_kaynak, _YALITIM / _ad)
    os.environ[_env] = str(_YALITIM / _ad)
# Ortak kota panosu: testler ne okur ne yazar. `kota.py` yalnız KOTA_PY_YOLU ile çevrilir, KOTA_DURUMU_YOLU okuyana özgüdür.
os.environ["KOTA_DURUMU_YOLU"] = str(_YALITIM / "kota_durumu.json")
os.environ["KOTA_PY_YOLU"] = str(_YALITIM / "kota-yok.py")
os.environ["KLIP_STIL_ONBELLEK"] = str(_YALITIM / "onbellek" / "stiller.json")
os.environ["KLIP_YAYINCI_YEDEK"] = str(_YALITIM / "yayinci-yedek")

# Varsayılan test yalıtımı: canlı `sosyal/ayarlar.json` içindeki `buyuk_model.komixi_etkin` değeri ne olursa olsun,
# testler varsayılan olarak bu anahtarın `false` olduğu geçici bir kopyayı görür. Kendi ayarını geçiren ya da yazan
# (komixi_etkin=true dahil) testler etkilenmez; ortam değişkeni BUYUK_MODEL_KOMIXI küresel olarak ayarlanmaz.
def _ayarlar_kapali_yaz(hedef: pathlib.Path) -> pathlib.Path:
    hedef.parent.mkdir(parents=True, exist_ok=True)
    kaynak = KOK / "sosyal" / "ayarlar.json"
    veri = json.loads(kaynak.read_text(encoding="utf-8")) if kaynak.exists() else {}
    if isinstance(veri, dict):
        bm_bolum = veri.get("buyuk_model")
        if not isinstance(bm_bolum, dict):
            bm_bolum = {}
            veri["buyuk_model"] = bm_bolum
        bm_bolum["komixi_etkin"] = False
        # Claude yedeği ve biten yayın da varsayılan kapalı: hiçbir test gerçek `claude` komutuna ulaşamaz.
        bm_bolum["claude_yedek"] = bm_bolum["biten_yayin"] = False
        # Sahibin seçtiği değerler testlere geçmez; bir testin istediği değeri testin kendisi yazar.
        bm_bolum.update(claude_min_puan=None, claude_tek_oy=False, claude_gunluk_tavan=40)
    hedef.write_text(json.dumps(veri, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return hedef


_AYARLAR_KAPALI = _ayarlar_kapali_yaz(_YALITIM / "sosyal" / "ayarlar.json")
_TOOLS_STR = str(KOK / "tools")
if _TOOLS_STR not in sys.path:
    sys.path.insert(0, _TOOLS_STR)

import buyuk_model as _bm  # noqa: E402
import gunluk_ozet as _go  # noqa: E402
import klip_gozetim as _kg  # noqa: E402
import klip_otomatik as _kot  # noqa: E402
import klip_sosyal as _ks  # noqa: E402
import klip_yayin as _ky  # noqa: E402
import sosyal_derle as _sd  # noqa: E402
import sosyal_yayinla as _sy  # noqa: E402

_ORIG_BM_SOSYAL_AYAR_OKU = _bm.sosyal_ayar_oku
_ORIG_KOT_KALITE_OZETI = _kot.kalite_ozeti
_ORIG_GO_OZET_HESAPLA = _go.ozet_hesapla
_ORIG_SD_AYARLAR = _sd.ayarlar


def _izole_bm_sosyal_ayar_oku(kok: pathlib.Path = KOK):
    if pathlib.Path(kok).resolve() == KOK:
        veri = _bm._json_oku(_AYARLAR_KAPALI, {})
        return veri if isinstance(veri, dict) else {}
    return _ORIG_BM_SOSYAL_AYAR_OKU(kok)


def _izole_ky_sosyal_ayar_oku() -> dict:
    yol = _AYARLAR_KAPALI if pathlib.Path(_ky.KOK).resolve() == KOK else (pathlib.Path(_ky.KOK) / "sosyal" / "ayarlar.json")
    try:
        ham = json.loads(yol.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return ham if isinstance(ham, dict) else {}


def _izole_kot_kalite_ozeti() -> str:
    if pathlib.Path(_kot.KOK).resolve() != KOK:
        return _ORIG_KOT_KALITE_OZETI()
    eski = _kot.KOK
    _kot.KOK = _YALITIM
    try:
        return _ORIG_KOT_KALITE_OZETI()
    finally:
        _kot.KOK = eski


def _izole_go_ozet_hesapla(*args, **kwargs):
    kok_arg = kwargs.get("kok", KOK)
    if kwargs.get("ayarlar") is None and pathlib.Path(kok_arg).resolve() == KOK:
        kwargs = {**kwargs, "ayarlar": _go._json_oku(_AYARLAR_KAPALI, {})}
    return _ORIG_GO_OZET_HESAPLA(*args, **kwargs)


def _izole_sd_ayarlar() -> dict:
    if pathlib.Path(_sd.KOK).resolve() == KOK:
        return json.loads(_AYARLAR_KAPALI.read_text(encoding="utf-8"))
    return _ORIG_SD_AYARLAR()


_ks.BUYUK_AYAR_YOLU = _AYARLAR_KAPALI
_bm.sosyal_ayar_oku = _izole_bm_sosyal_ayar_oku
_ky.sosyal_ayar_oku = _izole_ky_sosyal_ayar_oku
_kot.kalite_ozeti = _izole_kot_kalite_ozeti
_go.ozet_hesapla = _izole_go_ozet_hesapla
_sy.AYAR = _AYARLAR_KAPALI
_sd.ayarlar = _izole_sd_ayarlar
_ATLA = {".git", "node_modules", "__pycache__", ".venv", "venv", ".pytest_cache"}


def kilit_adi_mi(ad: str) -> bool:
    ad = ad.lower()
    return ad.endswith((".kilit", ".kilit.guard", ".guard")) or ".kilit." in ad


def _tara(kok: pathlib.Path, derinlik: int | None) -> set[str]:
    bulunan = set()
    yigin = [(str(kok), 0)]
    while yigin:
        yol, d = yigin.pop()
        try:
            girdiler = list(os.scandir(yol))
        except OSError:
            continue
        for g in girdiler:
            try:
                klasor = g.is_dir(follow_symlinks=False)
            except OSError:
                continue
            if klasor:
                if g.name not in _ATLA and (derinlik is None or d < derinlik):
                    yigin.append((g.path, d + 1))
            elif kilit_adi_mi(g.name):
                bulunan.add(os.path.relpath(g.path, kok))
    return bulunan


_taban: set[str] = set()


def pytest_configure(config):
    _github_korumasini_kur()


def pytest_sessionstart(session):
    _taban.update(_tara(KOK, None))


@pytest.fixture(autouse=True)
def _komixi_ayari_yalit(monkeypatch):
    """Her test varsayılan olarak komixi_etkin=false kopyasını görür; ortam değişkeni sızmaz."""
    monkeypatch.delenv("BUYUK_MODEL_KOMIXI", raising=False)
    monkeypatch.setattr(_ks, "BUYUK_AYAR_YOLU", _AYARLAR_KAPALI)
    monkeypatch.setattr(_bm, "sosyal_ayar_oku", _izole_bm_sosyal_ayar_oku)
    monkeypatch.setattr(_ky, "sosyal_ayar_oku", _izole_ky_sosyal_ayar_oku)
    monkeypatch.setattr(_kot, "kalite_ozeti", _izole_kot_kalite_ozeti)
    monkeypatch.setattr(_kot, "en_yeni_once", lambda adlar, log: list(adlar))  # aslı yayın listesini ağdan okur
    monkeypatch.setattr(_kg, "_manifest_oku", lambda: {})  # aslı canlı data/klipler.json'u okur
    monkeypatch.setattr(_go, "ozet_hesapla", _izole_go_ozet_hesapla)
    monkeypatch.setattr(_sy, "AYAR", _AYARLAR_KAPALI)
    monkeypatch.setattr(_sd, "ayarlar", _izole_sd_ayarlar)


@pytest.fixture(autouse=True)
def _depoda_kilit_yok():
    yield
    yeni = _tara(KOK, 2) - _taban
    if yeni:
        _taban.update(yeni)     # aynı kalıntı sonraki testleri de düşürmesin
        pytest.fail(f"Test depo içinde kilit dosyası bıraktı (tmp_path kullanın): {sorted(yeni)}", pytrace=False)


def pytest_sessionfinish(session, exitstatus):
    yeni = _tara(KOK, None) - _taban
    if yeni:
        print(f"\nDEPODA KİLİT KALDI: {sorted(yeni)}")
        session.exitstatus = 1


def pytest_unconfigure(config):
    _github_korumasini_kaldir()
