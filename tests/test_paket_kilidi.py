"""Panel işi ile günlük klip üretimi aynı anda (DA ek madde, 2026-12-16).

Kural: günlük üretim genel kilidi tutarken panel, YENİ düzeni bilen bir sahipse (kilitte `paket_kilidi`) yalnız düzenlediği
klibin paket klasörünü kilitleyip çalışır; günlük üretim aynı klasöre yazmadan önce aynı kilidi alır. Eski kodla başlamış
günlük tur (kilitte alan yok) bitene kadar panel eskisi gibi bekler ve bunu bildirir. Ortak kütüphane dosyası kısa kilitle,
benzersiz geçici dosyayla yazılır."""
from __future__ import annotations

import json
import os
import pathlib
import sys
import threading
import time
from unittest import mock

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "tools"))
import klip_kilit as kl  # noqa: E402
import komixi_kutuphane as kk  # noqa: E402
import panel_ajan as pa  # noqa: E402
import yayin_klip as yk  # noqa: E402


@pytest.fixture()
def dizin(tmp_path, monkeypatch):
    calisma = tmp_path / "calisma"
    paket = calisma / "cikti" / "eray-20261216-abcdef12"
    paket.mkdir(parents=True)
    monkeypatch.setenv("KOMIXI_PANEL_DIZIN", str(tmp_path / "panel"))
    monkeypatch.setattr(pa.yk, "calisma_dizini", lambda: calisma)
    return calisma


def _paket(calisma):
    return calisma / "cikti" / "eray-20261216-abcdef12"


def _gunluk_kilit(calisma, yeni: bool):
    """Başka bir süreç gibi duran günlük tur kilidi (pid canlı: bu süreç)."""
    v = {"pid": os.getpid(), "sahip": "günlük otomatik", "zaman": "2026-12-16 04:00:02"}
    if yeni:
        v["paket_kilidi"] = kl.PROTOKOL
    (calisma / kl.KILIT_ADI).write_text(json.dumps(v), encoding="utf-8")


# ------------------------------------------------------------------------------------------ klip_kilit
def test_genel_kilit_yeni_duzeni_ilan_eder(tmp_path):
    with kl.Kilit(tmp_path, "günlük otomatik"):
        v = json.loads((tmp_path / kl.KILIT_ADI).read_text(encoding="utf-8"))
        assert v["paket_kilidi"] == kl.PROTOKOL
        assert kl.paralel_izinli(kl.sahip_bilgisi(tmp_path)) is True
    assert kl.sahip_bilgisi(tmp_path) is None


def test_eski_surec_kilidi_paralel_izin_vermez(tmp_path):
    _gunluk_kilit(tmp_path, yeni=False)
    assert kl.paralel_izinli(kl.sahip_bilgisi(tmp_path)) is False


def test_paket_kilidi_tek_sahipli(tmp_path):
    with kl.PaketKilidi(tmp_path, "panel"):
        assert (tmp_path / kl.PAKET_KILIT_ADI).exists()
        with pytest.raises(kl.KilitDolu):
            kl.PaketKilidi(tmp_path, "günlük").al()
    assert not (tmp_path / kl.PAKET_KILIT_ADI).exists()


# ------------------------------------------------------------------------------------------ panel ajanı
def test_eski_gunluk_tur_surerken_panel_eskisi_gibi_bekler(dizin):
    _gunluk_kilit(dizin, yeni=False)
    with pytest.raises(pa.Gecici):
        with pa.klip_kilidi("yazıyı yeniden basma", 0, paket=_paket(dizin)):
            pytest.fail("eski kodlu günlük tur sürerken panel işi başlamamalı")
    assert not (_paket(dizin) / kl.PAKET_KILIT_ADI).exists()


def test_yeni_gunluk_tur_surerken_panel_yalniz_kendi_paketini_kilitleyip_calisir(dizin):
    _gunluk_kilit(dizin, yeni=True)
    girdi = False
    with pa.klip_kilidi("yazıyı yeniden basma", 0, paket=_paket(dizin)):
        girdi = True
        assert (_paket(dizin) / kl.PAKET_KILIT_ADI).exists()
        assert json.loads((dizin / kl.KILIT_ADI).read_text(encoding="utf-8"))["sahip"] == "günlük otomatik"
    assert girdi
    assert not (_paket(dizin) / kl.PAKET_KILIT_ADI).exists()
    assert (dizin / kl.KILIT_ADI).exists()                       # günlük turun kilidine dokunulmadı


def test_gunluk_tur_ayni_pakete_yazarken_panel_bekler(dizin):
    _gunluk_kilit(dizin, yeni=True)
    with kl.PaketKilidi(_paket(dizin), "günlük üretim"):
        with pytest.raises(pa.Gecici):
            with pa.klip_kilidi("yazıyı yeniden basma", 0, paket=_paket(dizin)):
                pytest.fail("aynı paket yazılırken panel işi başlamamalı")


def test_kilit_bosken_panel_genel_ve_paket_kilidini_alir(dizin):
    with pa.klip_kilidi("yazıyı yeniden basma", 0, paket=_paket(dizin)):
        assert (dizin / kl.KILIT_ADI).exists()
        assert (_paket(dizin) / kl.PAKET_KILIT_ADI).exists()
    assert not (dizin / kl.KILIT_ADI).exists()


def test_beklerken_panele_neyi_ve_ne_zamandan_beri_bekledigi_gider(dizin):
    _gunluk_kilit(dizin, yeni=False)
    sonuc = {}

    def calis():
        pa._is_baglami.kimlik = "is-123"
        try:
            with pa.klip_kilidi("yazıyı yeniden basma", 1.5, paket=_paket(dizin)):
                pass
        except pa.Gecici:
            sonuc["gecici"] = True

    t = threading.Thread(target=calis)
    t0 = time.time()
    t.start()
    goruldu = []
    while t.is_alive() and not goruldu:
        goruldu = pa.bekleme_listesi()
        time.sleep(0.02)
    t.join()
    assert sonuc.get("gecici")
    assert goruldu and goruldu[0]["id"] == "is-123"
    assert goruldu[0]["neden"] == "Günlük klip üretimi"
    assert t0 - 1 <= goruldu[0]["beri"] <= time.time()
    assert pa.bekleme_listesi() == []                              # iş bitti/ertelendi: bekleme kalkar


def test_durum_mesaji_beklemeyi_tasir(dizin):
    a = pa.Ajan.__new__(pa.Ajan)
    a.etkin = {True: "", False: ""}
    a.calisan, a.jetonlar, a.giden = {}, {}, []
    a._giden_k = threading.Lock()
    with mock.patch.object(pa, "bekleme_listesi", return_value=[{"id": "x", "beri": 1, "neden": "Günlük klip üretimi"}]):
        assert a.durum_mesaji()["veri"]["bekleme"] == [{"id": "x", "beri": 1, "neden": "Günlük klip üretimi"}]


# ------------------------------------------------------------------------------------------ günlük üretim
def _kes(tmp_path, klipler, klip_kes):
    vayar = {**yk.AYAR_VARSAYILAN, "konusma": False}
    vod = {"platform": "kick", "vod_id": "abcdef1234", "anahtar": "kick:abcdef1234", "yayinci": "Eray",
           "kanal": "eray", "tarih": "2026-12-16", "t0_epoch": 1700000000}
    sonuc = {"ayar": vayar, "klipler": klipler}
    with mock.patch.object(yk, "analiz_komutu", return_value=(vod, sonuc)), \
         mock.patch.object(yk, "ffmpeg_bul", return_value="ffmpeg"), \
         mock.patch.object(yk, "font_bul", return_value="font"), \
         mock.patch.object(yk.klip_youtube, "metin_tekrar", return_value=None), \
         mock.patch.object(yk, "paket_guncel", return_value=False), \
         mock.patch.object(yk, "paket_json", side_effect=lambda vod, klip, mp4, bilgi, vayar: {"no": klip["no"]}), \
         mock.patch.object(yk, "klip_kes", side_effect=klip_kes):
        return yk.kes_komutu("kick:abcdef1234", tmp_path, {"ayar": vayar, "yayincilar": []})


def _k(no):
    return {"no": no, "klip_baslangic_sn": no * 100.0, "klip_bitis_sn": no * 100.0 + 40, "zirve_sn": no * 100.0 + 20}


def _paket_dizini(tmp_path):
    return tmp_path / "cikti" / "eray-20261216-abcdef12"


def test_gunluk_kesim_paket_kilidini_tutarak_yazar(tmp_path):
    goruldu = []

    def kes(vod, klip, mp4, ff, font, vayar):
        goruldu.append((mp4.parent / kl.PAKET_KILIT_ADI).exists())
        mp4.parent.mkdir(parents=True, exist_ok=True)
        mp4.write_bytes(b"yeni")
        return {}

    uretilen = _kes(tmp_path, [_k(1)], kes)
    assert goruldu == [True]
    assert len(uretilen) == 1
    assert not (_paket_dizini(tmp_path) / kl.PAKET_KILIT_ADI).exists()


def test_panel_paketi_duzenlerken_gunluk_kesim_yazmaz(tmp_path, monkeypatch):
    monkeypatch.setattr(yk, "PAKET_KILIT_BEKLE_SN", 0)
    d = _paket_dizini(tmp_path)
    d.mkdir(parents=True)
    (d / "klip-01.json").write_text('{"panel": "düzenleme sürüyor"}', encoding="utf-8")
    kes = mock.Mock()
    with kl.PaketKilidi(d, "içerik paneli ajanı: yazıyı yeniden basma"):
        with pytest.raises(yk.KlipHatasi, match="panel"):
            _kes(tmp_path, [_k(1)], kes)
    kes.assert_not_called()
    assert (d / "klip-01.json").read_text(encoding="utf-8") == '{"panel": "düzenleme sürüyor"}'
    assert "kick:abcdef1234" not in yk.durum_oku(tmp_path)["vod"]          # işlenmiş sayılmaz: sonraki tur dener


def test_gunluk_kesim_panelde_duzenlenmis_klibe_ve_surumlerine_dokunmaz(tmp_path):
    d = _paket_dizini(tmp_path)
    d.mkdir(parents=True)
    duz = json.dumps({"no": 1, "duzenleme": {"metin": "Vay be", "zaman": "x"}})
    (d / "klip-01.json").write_text(duz, encoding="utf-8")
    (d / "klip-01.mp4").write_bytes(b"panel basimi")
    (d / "klip-03.json").write_text('{"no": 3}', encoding="utf-8")       # sürümü olan eski numara: eski/'ye taşınmaz
    (d / "klip-03.mp4").write_bytes(b"panel 3")
    (d / "klip-03.onceki").mkdir()
    (d / "klip-03.onceki" / "abc.mp4").write_bytes(b"eski")
    (d / "klip-04.json").write_text('{"no": 4}', encoding="utf-8")       # dokunulmamış artık: eskisi gibi taşınır
    kesilen = []

    def kes(vod, klip, mp4, ff, font, vayar):
        kesilen.append(klip["no"])
        mp4.write_bytes(b"yeni")
        return {}

    uretilen = _kes(tmp_path, [_k(1), _k(2)], kes)
    assert kesilen == [2]
    assert (d / "klip-01.json").read_text(encoding="utf-8") == duz
    assert (d / "klip-01.mp4").read_bytes() == b"panel basimi"
    assert d / "klip-01.mp4" in uretilen
    assert (d / "klip-03.mp4").read_bytes() == b"panel 3" and (d / "klip-03.onceki" / "abc.mp4").exists()
    assert (d / "eski" / "klip-04.json").exists()


# ------------------------------------------------------------------------------------------ ortak kütüphane
def test_kutuphane_ayni_anda_yazilsa_da_bozulmaz(tmp_path):
    yol = tmp_path / "komixi-kutuphane.json"
    hatalar = []

    def yazar(n):
        for j in range(25):
            try:
                kk.yaz({"yazar": n, "j": j, "ogeler": [{"x": "y" * 2000}] * 20}, yol)
            except Exception as e:  # noqa: BLE001
                hatalar.append(repr(e))

    ts = [threading.Thread(target=yazar, args=(n,)) for n in range(8)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    assert hatalar == []
    assert json.loads(yol.read_text(encoding="utf-8"))["j"] == 24
    # Geçici dosya ve kilit dosyası kalmaz. `.kilit.guard` tasarım gereği kalıcıdır (silinirse ikinci sahip
    # doğar; tools/klip_kilit.py IsletimKilidi) ve .gitignore'dadır.
    kalan = sorted(p.name for p in tmp_path.iterdir())
    assert [a for a in kalan if not a.endswith(".kilit.guard")] == ["komixi-kutuphane.json"]
    assert set(kalan) <= {"komixi-kutuphane.json", "komixi-kutuphane.json.kilit.guard"}


def test_kutuphane_guncelle_okuma_yazmayi_kilit_altinda_yapar(tmp_path):
    yol = tmp_path / "komixi-kutuphane.json"
    kk.yaz({"sayac": 0}, yol)

    def artir():
        for _ in range(30):
            with kk.guncelle(yol) as belge:
                belge["sayac"] = int(belge.get("sayac", 0)) + 1

    ts = [threading.Thread(target=artir) for _ in range(6)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    assert json.loads(yol.read_text(encoding="utf-8"))["sayac"] == 180


def test_kutuphane_guncelle_okunamayan_dosyayi_bos_sayip_ezmez(tmp_path):
    yol = tmp_path / "komixi-kutuphane.json"
    yol.write_text('{"ogeler": [{"imza": "a"', encoding="utf-8")          # yarım yazılmış/bozuk
    with pytest.raises(ValueError):
        with kk.guncelle(yol) as belge:
            belge["x"] = 1
    assert yol.read_text(encoding="utf-8") == '{"ogeler": [{"imza": "a"'
