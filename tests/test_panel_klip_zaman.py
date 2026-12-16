from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from panel import komixi_c
from panel.kuyruk import Sira


def test_klip_karti_taze_gercek_kuyruk_tahmini_veya_kisa_neden():
    an = datetime.now(timezone.utc)
    p = SimpleNamespace(sira=Sira(zaman_hesap=an, sha="abc", ogeler=[
        {"kimlik": "bir", "zaman": an + timedelta(hours=1), "platform": "youtube", "tur": "klip"}]),
        depo=SimpleNamespace(durum=SimpleNamespace(sha="abc")))
    assert komixi_c.sonraki_yayin(p, {"kimlik": "bir"}) == {"zaman": (an + timedelta(hours=1)).isoformat(), "neden": ""}
    assert komixi_c.sonraki_yayin(p, {"kimlik": "iki"})["neden"]
    p.sira.zaman_hesap = an - timedelta(minutes=20)
    assert komixi_c.sonraki_yayin(p, {"kimlik": "bir"})["zaman"] is None
    p.sira.zaman_hesap = an
    p.sira.sha = "eski"
    assert komixi_c.sonraki_yayin(p, {"kimlik": "bir"})["zaman"] is None
