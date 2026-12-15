"""sosyal_olcum kanal listesi dışa aktarımı: öz-sınama + kısmi liste birleşimi."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

import sosyal_olcum as so  # noqa: E402


def test_selftest_gecer():
    assert so.selftest() == 0


def test_birlestir_tamam_yeni_listeyi_alir():
    eski = [{"kimlik": "a", "zaman": "1"}, {"kimlik": "b", "zaman": "2"}]
    yeni = [{"kimlik": "a", "zaman": "1"}]
    assert so.kanal_birlestir(yeni, "tamam", eski) == yeni  # silinen öğe düşer


def test_birlestir_kismi_eskileri_korur_yeni_onde():
    eski = [{"kimlik": "a", "zaman": "2026-01-01", "izlenme": 1}, {"kimlik": "b", "zaman": "2026-01-02"}]
    yeni = [{"kimlik": "a", "zaman": "2026-01-01", "izlenme": 5}, {"kimlik": "c", "zaman": "2026-01-03"}]
    out = so.kanal_birlestir(yeni, "kismi", eski)
    assert [x["kimlik"] for x in out] == ["c", "b", "a"]
    assert next(x for x in out if x["kimlik"] == "a")["izlenme"] == 5


def test_birlestir_hata_bos_ise_eskiyi_tutar():
    eski = [{"kimlik": "a", "zaman": "1"}]
    assert so.kanal_birlestir([], "hata", eski) == eski
    assert so.kanal_birlestir([], "hata", []) == []
