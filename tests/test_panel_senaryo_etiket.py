"""Video yazısı düzenleyicisinde her senaryo alanının sade Türkçe bir etiketi olmalı (iç anahtar görünmez)."""
import json
import re
from pathlib import Path

import pytest

from panel import icerik_kurallari as K

ROOT = Path(__file__).resolve().parents[1]
SENARYOLAR = sorted((ROOT / "video/senaryo").glob("*.json"))


def _tum_yollar():
    yollar = set()
    for f in SENARYOLAR:
        yollar.update(K.yazilar(json.loads(f.read_text(encoding="utf-8"))))
    return yollar


def test_gercek_senaryo_var():
    assert len(SENARYOLAR) > 10


def test_gercek_senaryolarin_her_alaninin_turkce_etiketi_var():
    """Yeni bir anahtar eklenirse etiketi yazılmadan geçemez."""
    eksik, ham = set(), set()
    for yol in _tum_yollar():
        e = K.yazi_etiketi(yol)
        if not e:
            eksik.add(re.sub(r"/\d+", "/N", yol))
            continue
        # eski hata: "Sahne 1 · ust_etiket", "Sahne 1 · 0" — iç anahtar ya da sıra numarası tek başına
        son = e.split(" · ", 1)[-1]
        if "_" in e or son in yol.split("/") or not e.startswith("Sahne "):
            ham.add(e)
    assert not eksik, sorted(eksik)
    assert not ham, sorted(ham)


@pytest.mark.parametrize("yol,beklenen", [
    ("0/anlatim", "Sahne 1 · Anlatım"),
    ("2/veri/ust_etiket", "Sahne 3 · Üst etiket"),
    ("0/veri/baslik", "Sahne 1 · Başlık"),
    ("0/veri/vurgu/0", "Sahne 1 · Vurgu 1"),
    ("1/veri/maddeler/2/metin", "Sahne 2 · Madde 3 metni"),
    ("1/veri/maddeler/0/tetik", "Sahne 2 · Madde 1 · anlatımda göründüğü kelime"),
    ("0/alt_kart/baslik", "Sahne 1 · Alt kart başlığı"),
    ("4/veri/satirlar/1/eski", "Sahne 5 · Satır 2 eski değeri"),
])
def test_ornek_etiketler(yol, beklenen):
    assert K.yazi_etiketi(yol) == beklenen


def test_bilinmeyen_alan_none_doner():
    assert K.yazi_etiketi("0/veri/yeni_bir_alan") is None
    assert K.yazi_etiketi("x/anlatim") is None


def test_duzenleyici_form_adlari_degismez_etiketler_turkce(tmp_path, monkeypatch):
    """Form alanı adı (kayıt anahtarı) birebir senaryo yolu kalır; değişen yalnız görünen etiket."""
    from types import SimpleNamespace
    from panel import duzenleyici as D
    f = next(f for f in SENARYOLAR if "maddeler" in f.read_text(encoding="utf-8"))
    kok = tmp_path
    (kok / "video/senaryo").mkdir(parents=True)
    (kok / "video/senaryo" / f.name).write_bytes(f.read_bytes())
    p = SimpleNamespace(kok=kok)
    monkeypatch.setattr(D.Y, "_belge", lambda p, dosya: {"senaryo": {}})   # elle yazı yok: değerler kaynaktan
    _, _, alanlar, _, _ = D.hazirla(p, "senaryo", {"oge": f.stem})
    kaynak = json.loads(f.read_text(encoding="utf-8"))
    assert [a["ad"] for a in alanlar] == list(K.yazilar(kaynak))
    assert [a["deger"] for a in alanlar] == list(K.yazilar(kaynak).values())
    for a in alanlar:
        assert a["etiket"] == K.yazi_etiketi(a["ad"]), a
