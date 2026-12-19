"""Türü bozuk taslak dosyası: liste ve diğer taslaklar çalışır, bozuk taslak sessizce kaybolmaz (listede tek Türkçe
uyarı, dosyaya dokunulmaz) ve okunamayan taslak aynı videonun ikinci kez paylaşılmasına yol açmaz."""
import json
import pathlib
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

from panel import kesit  # noqa: E402
from test_kesit_panel import _paket, ajan_bitir, kc, sha, yeni_taslak  # noqa: E402,F401
from test_kesit_panel_paylas import eski_kopya, hazir_taslak, ko  # noqa: E402,F401
from test_panel_yazma import ortam  # noqa: E402,F401

BOZ = {
    "surum_no_yazi": lambda t: t.__setitem__("surumler", [{"no": "1"}]),
    "etkin_surum_yazi": lambda t: t.__setitem__("etkin_surum", "1"),
    "etiketler_sayi": lambda t: t["metin"].__setitem__("etiketler", 5),
    "platformlar_yazi": lambda t: t["hedef"].__setitem__("platformlar", "youtube"),
    "ham_sure_yazi": lambda t: t["ham"].__setitem__("sure", "abc"),
    "secim_bas_yazi": lambda t: t["secim"].__setitem__("bas", "0"),
    "baslik_sayi": lambda t: t["metin"].__setitem__("baslik", 7),
    "boyut_yazi": lambda t: t["ham"].__setitem__("boyut", "12"),
    "vurgular_yok": lambda t: t.__setitem__("vurgular", None),
}


@pytest.mark.parametrize("tur", list(BOZ))
def test_turu_bozuk_taslak_sayfalari_dusurmez_listede_bildirilir(kc, tur):
    iyi = hazir_taslak(kc)
    d = kesit.depo(kc.app)
    kimlik = "ab" * 16
    t = json.loads(json.dumps(d.taslak(iyi)))
    t["id"] = kimlik
    BOZ[tur](t)
    yol = d.kok / "taslak" / f"{kimlik}.json"
    metin = json.dumps(t)
    yol.write_text(metin, encoding="utf-8")
    liste = kc.get("/kesit")
    assert liste.status_code == 200
    assert "1 taslak okunamadı" in liste.text and kimlik in liste.text
    for adres in (f"/kesit/{iyi}", f"/api/kesit/{iyi}"):
        assert kc.get(adres).status_code == 200
    for adres in (f"/kesit/{kimlik}", f"/api/kesit/{kimlik}"):
        assert kc.get(adres).status_code == 404
    assert yol.read_text(encoding="utf-8") == metin


def test_saglam_taslaklarda_uyari_yok(kc):
    hazir_taslak(kc)
    assert "okunamadı" not in kc.get("/kesit").text


def _defter(p, kimlik):
    yol = p.kok / "sosyal/gonderilenler.json"
    yol.parent.mkdir(exist_ok=True)
    yol.write_text(json.dumps({"k": {"id": "kesit-" + kimlik, "platform": "youtube", "durum": "tamam"}}))


@pytest.mark.parametrize("bozma", ["etiketler_sayi", "yarim_json", "bos"])
def test_bozuk_taslak_paylasilmis_videoyu_ikinci_kez_paylastirmaz(ko, bozma):
    ilk, t = eski_kopya(ko)
    p = ko.ic.state.panel
    _defter(p, ilk)
    assert "YouTube" in kesit.paylasim_engeli(p, t)
    yol = kesit.depo(ko.app).kok / "taslak" / f"{ilk}.json"
    if bozma == "etiketler_sayi":
        b = json.loads(yol.read_text(encoding="utf-8"))
        b["metin"]["etiketler"] = 5
        yol.write_text(json.dumps(b), encoding="utf-8")
    else:
        yol.write_text('{"id": "' + ilk + '", "ham": {"sha' if bozma == "yarim_json" else "", encoding="utf-8")
    assert kesit.depo(ko.app).taslak(ilk) is None
    assert "YouTube" in kesit.paylasim_engeli(p, t)


def test_bozuk_taslak_baska_videoysa_engellemez(ko):
    ilk, t = eski_kopya(ko)
    p = ko.ic.state.panel
    _defter(p, ilk)
    yol = kesit.depo(ko.app).kok / "taslak" / f"{ilk}.json"
    b = json.loads(yol.read_text(encoding="utf-8"))
    b["metin"]["etiketler"] = 5
    b["ham"]["sha256"] = sha(b"baska video")
    yol.write_text(json.dumps(b), encoding="utf-8")
    assert kesit.paylasim_engeli(p, t) is None
