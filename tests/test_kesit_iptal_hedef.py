"""Madde 2: yalnız iptal İSTEĞİ hedefi boşaltmaz; yayın akışının kendi sonucu 'iptal' (gönderilmedi) olana dek dolu."""
import json
import sys
from datetime import timedelta
from pathlib import Path

import pytest
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from panel import kesit, dogrula  # noqa: E402
from test_panel_yazma import ortam, git  # noqa: F401
from test_kesit_panel import kc, csrf  # noqa: F401
from test_kesit_panel_paylas import ko, paylas, onayla, kuyruk, eski_kopya  # noqa: F401


def _iptal_iste(ko, ilk, t):
    t["hedef"]["platformlar"] = ["youtube"]
    kesit.depo(ko.app).kaydet(t)
    assert onayla(ko, paylas(ko, ilk).text).status_code == 303
    r = ko.post(f"/kesit/{ilk}/paylasim_iptal", data={"csrf": csrf(ko)}, follow_redirects=False)
    assert r.status_code == 303 and len(kuyruk(ko, "komixi_iptal")) == 1
    return ko.ic.state.panel, kuyruk(ko)[0]["id"]


def test_iptal_istegi_tek_basina_kardes_taslagi_acmaz(ko):
    ilk, t = eski_kopya(ko)
    p, _ = _iptal_iste(ko, ilk, t)
    engel = kesit.paylasim_engeli(p, kesit.depo(ko.app).taslak(t["id"]))
    assert engel and "YouTube" in engel and "iptal" in engel.lower()
    s = paylas(ko, t["id"])
    o = onayla(ko, s.text) if s.status_code == 200 else s
    assert len(kuyruk(ko)) == 1, "ilk komutun sonucu belli değilken ikinci YouTube komutu yazıldı"


@pytest.mark.parametrize("durum", ["isleniyor", "elle_bak", "tamam"])
def test_iptal_istendi_ama_sonuc_belirsiz_ya_da_yuklendiyse_dolu(ko, durum):
    ilk, t = eski_kopya(ko)
    p, kid = _iptal_iste(ko, ilk, t)
    (p.kok / dogrula.SONUC).write_text(json.dumps({"sonuclar": {kid: {"durum": durum}}}))
    assert "YouTube" in (kesit.paylasim_engeli(p, kesit.depo(ko.app).taslak(t["id"])) or "")


def test_yayin_akisi_iptali_dogrulayinca_kardes_acilir(ko):
    ilk, t = eski_kopya(ko)
    p, kid = _iptal_iste(ko, ilk, t)
    (p.kok / dogrula.SONUC).write_text(json.dumps({"sonuclar": {kid: {"durum": "iptal",
                                                                      "ayrinti": "Panelden iptal edildi."}}}))
    assert kesit.paylasim_engeli(p, kesit.depo(ko.app).taslak(t["id"])) is None


def test_islenirken_kalan_hedefe_iptal_gonderilmedi_demez(tmp_path):
    import panel_komut as pc
    import test_yayin_duzenle as tyd
    iptal = {"id": "9" * 32, "tur": "komixi_iptal", "hedef": "c" * 32, "oge": "kesit-" + "c" * 32, "dil": "tr",
             "ad": "youtube", "olusturma": tyd.SIMDI.isoformat(), "son": (tyd.SIMDI + timedelta(hours=6)).isoformat(),
             "kim": "cio"}
    (tmp_path / pc.SONUC_AD).write_text(json.dumps({"sonuclar": {"c" * 32: {"durum": "isleniyor"}}}), encoding="utf-8")
    (tmp_path / pc.KOMUT_AD).write_text(json.dumps({"surum": 1, "komutlar": [iptal]}), encoding="utf-8")
    pc.komutlari_isle(tmp_path, tyd.SIMDI, lambda _k: ("tamam", "ok"), dry_run=False, cikti=lambda *_: None)
    s = json.loads((tmp_path / pc.SONUC_AD).read_text(encoding="utf-8"))["sonuclar"]["9" * 32]
    assert "paylaşılmadan" not in s["ayrinti"] and "bilinmiyor" in s["ayrinti"]
