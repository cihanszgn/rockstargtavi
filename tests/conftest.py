"""Test koruması: hiçbir test çalıştığı depo kopyasında kilit dosyası bırakmaz.

Canlı çalışma kopyasında koşan test `otomasyon/*.json.kilit.guard` gibi kilitler yaratırsa canlı JSON dosyalarının
kilidi testle yarışır (heyet-2 bulgusu). Kilit `tmp_path` altında olmalı. Denetim depo kökünü ve iki alt düzeyi tarar
(test başına birkaç ms); oturum sonunda tüm ağaç bir kez daha taranır."""
import atexit
import os
import pathlib
import shutil
import tempfile

import pytest

KOK = pathlib.Path(__file__).resolve().parents[1]

# Yalıtım: testler canlı `otomasyon/stiller.json`, `otomasyon/klip-yayincilar.json` ve kullanıcının
# `~/.icerik-paneli/stiller.json` önbelleği yerine oturumluk geçici kopyaları okur/yazar; kilitleri de orada açılır.
# Test modülleri bu dosyadan sonra içe aktarıldığı için modül sabitleri (klip_stil.STILLER/ONBELLEK) bu yolları alır.
_YALITIM = pathlib.Path(tempfile.mkdtemp(prefix="rgt-test-"))
atexit.register(shutil.rmtree, _YALITIM, True)
for _ad, _env in (("stiller.json", "KLIP_STILLER"), ("klip-yayincilar.json", "KLIP_YAYINCILAR")):
    _kaynak = KOK / "otomasyon" / _ad
    if _kaynak.exists():
        shutil.copy2(_kaynak, _YALITIM / _ad)
    os.environ[_env] = str(_YALITIM / _ad)
os.environ["KLIP_STIL_ONBELLEK"] = str(_YALITIM / "onbellek" / "stiller.json")
os.environ["KLIP_YAYINCI_YEDEK"] = str(_YALITIM / "yayinci-yedek")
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


def pytest_sessionstart(session):
    _taban.update(_tara(KOK, None))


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
