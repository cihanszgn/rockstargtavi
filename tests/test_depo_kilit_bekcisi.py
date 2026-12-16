"""conftest.py bekçisi ve yalıtımı: testler canlı JSON dosyalarına ve kullanıcının önbelleğine kilit açmaz."""
import os
import pathlib
import sys

import conftest

KOK = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(KOK / "tools"))


def _depo_disinda(yol) -> bool:
    yol = pathlib.Path(yol).resolve()
    return KOK not in yol.parents and pathlib.Path.home() / ".icerik-paneli" not in yol.parents


def test_kilit_adlari_taninir():
    for ad in ("stiller.json.kilit", "stiller.json.kilit.guard", "x.guard", "a.kilit.tmp"):
        assert conftest.kilit_adi_mi(ad), ad
    for ad in ("stiller.json", "kilitler.md", "guard.py"):
        assert not conftest.kilit_adi_mi(ad), ad


def test_tarama_yeni_kilidi_bulur(tmp_path):
    (tmp_path / "otomasyon").mkdir()
    (tmp_path / "otomasyon" / "a.json").write_text("{}")
    assert conftest._tara(tmp_path, 2) == set()
    (tmp_path / "otomasyon" / "a.json.kilit.guard").write_text("")
    (tmp_path / "node_modules").mkdir()
    (tmp_path / "node_modules" / "b.kilit").write_text("")
    assert conftest._tara(tmp_path, 2) == {os.path.join("otomasyon", "a.json.kilit.guard")}


def test_canli_yollar_gecici_kopyaya_yonlenir():
    import klip_stil
    import klip_yayincilar
    for env in ("KLIP_STILLER", "KLIP_YAYINCILAR", "KLIP_STIL_ONBELLEK", "KLIP_YAYINCI_YEDEK"):
        assert _depo_disinda(os.environ[env]), env
    assert _depo_disinda(klip_stil.STILLER) and _depo_disinda(klip_stil.ONBELLEK)
    assert _depo_disinda(klip_yayincilar.ayar_dosyasi())
    assert klip_stil.yukle(klip_stil.STILLER, onbellek=pathlib.Path("/yok"))   # kopya okunabilir
