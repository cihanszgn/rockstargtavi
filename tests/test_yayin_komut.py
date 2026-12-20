"""E1 komutları: şema doğrulaması (panel + iş akışı), sonuç defterine yapılandırılmış sonuç, iş akışı dağıtımı."""
from __future__ import annotations

import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

KOK = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(KOK))
sys.path.insert(0, str(KOK / "tools"))

import panel_komut  # noqa: E402
import yayin_duzenle as yd  # noqa: E402
from panel import dogrula  # noqa: E402
from panel import paylasim_kurallari as pk  # noqa: E402

SIMDI = datetime(2026, 12, 16, 9, 0, tzinfo=timezone.utc)
VID = "AbCdEfGhIjK"


def guncelle(**ek):
    k = {"id": "a" * 32, "tur": "yayin_guncelle", "oge": "elden-ring-xbox-disc", "dil": "tr", "ad": "youtube",
         "bicim": "short", "kimlik": VID, "alanlar": {"baslik": "Yeni başlık"},
         "onceki_ozet": pk.yt_alan_ozeti({"baslik": "Eski"}), "metin_ozeti": pk.yt_alan_ozeti({"baslik": "Yeni başlık"}),
         "olusturma": SIMDI.isoformat(), "son": (SIMDI + timedelta(hours=6)).isoformat(), "kim": "sahip"}
    k.update(ek)
    return {a: v for a, v in k.items() if v is not None}


def geri_al(**ek):
    k = {"id": "b" * 32, "tur": "yayin_geri_al", "oge": "elden-ring-xbox-disc", "dil": "tr", "ad": "youtube",
         "bicim": "short", "kimlik": VID, "hedef": "a" * 32, "olusturma": SIMDI.isoformat(),
         "son": (SIMDI + timedelta(hours=6)).isoformat(), "kim": "sahip"}
    k.update(ek)
    return {a: v for a, v in k.items() if v is not None}


@pytest.mark.parametrize("k", [guncelle(), geri_al(),
                               guncelle(alanlar={"etiketler": ["a", "b"]},
                                        metin_ozeti=pk.yt_alan_ozeti({"etiketler": ["a", "b"]}))])
def test_gecerli_komutlar_her_iki_tarafta_kabul(k):
    assert dogrula.komut_hatasi(k, yeni=True) == []
    assert panel_komut.komut_gecerli(k)


@pytest.mark.parametrize("k", [
    guncelle(ad="instagram"), guncelle(dil="klip"), guncelle(dil="en"), guncelle(kimlik="kisa"),
    guncelle(kimlik=None), guncelle(bicim=None), guncelle(alanlar={}), guncelle(alanlar="baslik"),
    guncelle(alanlar={"gorunurluk": "private"}), guncelle(onceki_ozet="x"), guncelle(metin_ozeti=None),
    guncelle(hedef="b" * 32), geri_al(hedef="a" * 31), geri_al(hedef="b" * 32), geri_al(alanlar={"baslik": "x"}),
    geri_al(ad="instagram"),
])

def test_gecersiz_komutlar_her_iki_tarafta_red(k):
    assert dogrula.komut_hatasi(k, yeni=True)
    assert not panel_komut.komut_gecerli(k)


def test_panel_metin_kuralini_kayit_aninda_uygular():
    # Yürütücü yalnız yapıyı denetler; metin kuralı panelde ve işin kendisinde (yayin_duzenle) ayrıca uygulanır.
    uzun = {"baslik": "a" * 101}
    k = guncelle(alanlar=uzun, metin_ozeti=pk.yt_alan_ozeti(uzun))
    assert any("100" in h for h in dogrula.komut_hatasi(k, yeni=True))


def test_sonuc_defteri_yapilandirilmis_sonucu_saklar(tmp_path):
    (tmp_path / panel_komut.KOMUT_AD).write_text(json.dumps({"surum": 1, "komutlar": [guncelle()]}), encoding="utf-8")
    yayin = {"islem": "guncelle", "kimlik": VID, "alanlar": ["baslik"], "yazildi": True,
             "onceki": {"baslik": "Eski"}, "sonraki": {"baslik": "Yeni başlık"}, "birim": 53}
    panel_komut.komutlari_isle(tmp_path, SIMDI, lambda k: ("tamam", {"ileti": "Güncellendi.", "yayin": yayin}),
                               dry_run=False, cikti=lambda *_: None)
    s = panel_komut.sonuclari_oku(tmp_path)["a" * 32]
    assert s["durum"] == "tamam" and s["ayrinti"] == "Güncellendi." and s["yayin"] == yayin


def test_duz_metin_sonucu_eskisi_gibi_kalir(tmp_path):
    (tmp_path / panel_komut.KOMUT_AD).write_text(json.dumps({"surum": 1, "komutlar": [guncelle()]}), encoding="utf-8")
    panel_komut.komutlari_isle(tmp_path, SIMDI, lambda k: ("hata", "düz metin"), dry_run=False, cikti=lambda *_: None)
    s = panel_komut.sonuclari_oku(tmp_path)["a" * 32]
    assert s["ayrinti"] == "düz metin" and "yayin" not in s


# --- iş akışı dağıtımı (sosyal_yayinla.main içindeki yurut bunu çağırır) -------------------------

def kok_kur(tmp_path, defter):
    (tmp_path / "sosyal").mkdir()
    (tmp_path / "sosyal" / "gonderilenler.json").write_text(json.dumps(defter, ensure_ascii=False), encoding="utf-8")
    (tmp_path / "sosyal" / "marka-kimlik.json").write_text(json.dumps(
        {"hesaplar": {"tr": {"youtube_kanal_kimligi": "UCx"}, "klip": {"youtube_kanal_kimligi": "UCk"}}}),
        encoding="utf-8")
    return tmp_path


class YasakAg:
    def istek(self, *a, **k):
        raise AssertionError("ağa çıkılmamalı")


def test_dagitim_yayin_turlerini_tanir():
    assert yd.TURLER == ("yayin_guncelle", "yayin_geri_al")


def test_dagitim_komixi_komutunda_sir_okumaz_defteri_degistirmez(tmp_path):
    anahtar = "elden-ring-xbox-disc|tr|youtube|short"
    kok = kok_kur(tmp_path, {anahtar: {"durum": "tamam", "platform": "youtube", "kimlik": VID, "hesap": "klip"}})
    once = (kok / "sosyal" / "gonderilenler.json").read_bytes()

    def sir_al():
        raise AssertionError("sır okunmamalı")
    durum, ayrinti = yd.komut_yurut(guncelle(), kok=kok, ag=YasakAg(), dry_run=False, simdi=SIMDI, sir_al=sir_al)
    assert durum == "atlandi" and "Komixi" in ayrinti["ileti"]
    assert (kok / "sosyal" / "gonderilenler.json").read_bytes() == once


def test_dagitim_geri_almada_sonuc_defterini_okur(tmp_path):
    kok = kok_kur(tmp_path, {})
    (kok / "sosyal" / panel_komut.SONUC_AD).write_text(json.dumps({"surum": 1, "sonuclar": {}}), encoding="utf-8")
    durum, ayrinti = yd.komut_yurut(geri_al(), kok=kok, ag=YasakAg(), dry_run=False, simdi=SIMDI,
                                    sir_al=lambda: None)
    assert durum == "atlandi"


def test_yayin_akisi_e1_komutunu_ise_yonlendirir_yalniz_tr_youtube_sirri_ister(tmp_path, monkeypatch):
    import sosyal_yayinla as sy
    kok = kok_kur(tmp_path, {"elden-ring-xbox-disc|tr|youtube|short": {
        "durum": "tamam", "platform": "youtube", "dil": "tr", "bicim": "short", "kimlik": VID}})
    istenen = []
    monkeypatch.setattr(sy, "KOK", kok)
    monkeypatch.setattr(sy, "sirlari_oku", lambda: {"YT_TR_CLIENT_ID": "x"})
    monkeypatch.setattr(sy, "hesap_sirri", lambda tum, p, d: istenen.append((p, d)) or None)
    durum, ayrinti = sy.yayin_komutu_yurut(guncelle(), dry_run=True, simdi=SIMDI)
    assert durum == "atlandi" and "deneme" in ayrinti["ileti"].lower()
    assert istenen == []  # deneme kipinde sır bile okunmaz
    assert sy.yayin_komutu_mu(guncelle()) and sy.yayin_komutu_mu(geri_al())
    assert not sy.yayin_komutu_mu({"tur": "paylas"}) and not sy.yayin_komutu_mu({"tur": "komixi_paylas"})
