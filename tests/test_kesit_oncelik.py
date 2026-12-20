"""Cio'nun yüklediği kesit önce gelir (Faz E, 2026-12-16).

Ölçülen sorun: günlük klip turu genel kilidi bir yayıncının bütün işi boyunca tutuyor; panelden yüklenen kesit ~43 dk
bekledi. Kural: kesit işi beklerken çalışma dizinine bir öncelik isteği yazar. Günlük tur (yeni kod) döküm parçaları
arasındaki güvenli noktada bir devir izni yazar, kesit işi bitene kadar durur, sonra kaldığı parçadan sürer (biten parça
diskte kalır, yeniden dökülmez). Genel kilit dosyası hiç bırakılmaz: üçüncü bir iş araya giremez, yeniden alma yarışı yok.
Bütün testler geçici dizinde çalışır; canlı kilit dosyasına dokunulmaz."""
from __future__ import annotations

import json
import os
import pathlib
import subprocess
import sys
import threading
import time

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "tools"))
import klip_kilit as kl  # noqa: E402


@pytest.fixture(scope="module")
def olu_pid():
    p = subprocess.Popen([sys.executable, "-c", "pass"])
    p.wait()
    assert not kl.pid_canli(p.pid)
    return p.pid


@pytest.fixture
def gunluk(tmp_path):
    with kl.Kilit(tmp_path, "daily", devreder=True):
        yield


def _nokta(dizin, **kw):
    kw.setdefault("aralik", 0.01)
    return kl.DevirNoktasi(dizin, **kw)


def _istek_yaz(dizin, pid, kimlik="abc", yas_sn=0.0):
    yol = pathlib.Path(dizin) / kl.ONCELIK_ADI
    yol.write_text(json.dumps({"pid": pid, "kimlik": kimlik, "sahip": "içerik paneli ajanı: video yükleme taslağı",
                               "zaman": time.time() - yas_sn}), encoding="utf-8")
    if yas_sn:
        os.utime(yol, (time.time() - yas_sn, time.time() - yas_sn))
    return yol


def _izin_yaz(dizin, veren, kimlik="abc", calisan=None, yas_sn=0.0):
    v = {"veren": veren, "kimlik": kimlik, "zaman": time.time() - yas_sn}
    if calisan is not None:
        v["calisan"] = calisan
    (pathlib.Path(dizin) / kl.DEVIR_ADI).write_text(json.dumps(v), encoding="utf-8")


# ------------------------------------------------------------------------------------------ kilit alanı
def test_gunluk_tur_kilidi_devri_ilan_eder_panel_kilidi_etmez(tmp_path):
    with kl.Kilit(tmp_path, "günlük otomatik", devreder=True):
        assert kl.devir_destekli(kl.sahip_bilgisi(tmp_path)) is True
    with kl.Kilit(tmp_path, "içerik paneli ajanı: x"):
        assert kl.devir_destekli(kl.sahip_bilgisi(tmp_path)) is False
    assert kl.devir_destekli(None) is False
    # Bu düzenden önce başlamış günlük süreç: alan yok -> panel eskisi gibi bekler
    assert kl.devir_destekli({"pid": os.getpid(), "sahip": "günlük otomatik", "paket_kilidi": 1}) is False
    assert kl.devir_destekli({"devir": True}) is False                     # bool alan sayılmaz


# ------------------------------------------------------------------------------------------ istek
def test_istek_yoksa_nokta_beklemez(tmp_path):
    t = time.monotonic()
    assert _nokta(tmp_path).nokta() == 0
    assert time.monotonic() - t < 0.5
    assert not (tmp_path / kl.DEVIR_ADI).exists()


def test_ikinci_istek_ilkini_ezmez(tmp_path):
    a = kl.OncelikIstegi(tmp_path, "a")
    b = kl.OncelikIstegi(tmp_path, "b")
    assert a.iste() is True
    assert b.iste() is False
    assert kl.gecerli_istek(tmp_path)["kimlik"] == a.kimlik
    a.birak()
    assert b.iste() is True
    assert kl.gecerli_istek(tmp_path)["kimlik"] == b.kimlik
    b.birak()
    assert kl.gecerli_istek(tmp_path) is None


def test_olu_ya_da_tazelenmeyen_istek_bayattir(tmp_path, olu_pid):
    _istek_yaz(tmp_path, olu_pid)
    assert kl.gecerli_istek(tmp_path) is None
    assert _nokta(tmp_path).nokta() == 0
    _istek_yaz(tmp_path, os.getpid(), yas_sn=kl.ONCELIK_TAZE_SN + 5)        # ajan askıda: istek tazelenmiyor
    assert kl.gecerli_istek(tmp_path) is None
    assert _nokta(tmp_path).nokta() == 0
    assert not (tmp_path / kl.DEVIR_ADI).exists()
    # Bayat istek yeni isteği engellemez
    a = kl.OncelikIstegi(tmp_path, "a")
    assert a.iste() is True
    a.birak()


# ------------------------------------------------------------------------------------------ devir
def _panel_isi(dizin, olaylar, sure=0.2, dur=None):
    """Panel tarafı: istek yaz, izin gelene kadar tazele, işi yap, bırak."""
    ist = kl.OncelikIstegi(dizin, "içerik paneli ajanı: video yükleme taslağı")
    try:
        while True:
            ist.iste()
            if ist.izin():
                break
            if dur is not None and dur.is_set():
                return
            time.sleep(0.01)
        olaylar.append("kesit-basladi")
        time.sleep(sure)
        olaylar.append("kesit-bitti")
    finally:
        ist.birak()


@pytest.mark.usefixtures("gunluk")
def test_taze_istekte_gunluk_tur_durur_kesit_biter_sonra_surer(tmp_path):
    olaylar = []
    n = _nokta(tmp_path)
    t = threading.Thread(target=_panel_isi, args=(tmp_path, olaylar))
    t.start()
    while kl.gecerli_istek(tmp_path) is None:
        time.sleep(0.005)
    bekledi = n.nokta()
    olaylar.append("gunluk-surdu")
    t.join()
    assert olaylar == ["kesit-basladi", "kesit-bitti", "gunluk-surdu"]
    assert bekledi >= 0.15
    assert not (tmp_path / kl.DEVIR_ADI).exists() and not (tmp_path / kl.ONCELIK_ADI).exists()


@pytest.mark.usefixtures("gunluk")
def test_art_arda_kesitler_gunluk_turu_ac_birakmaz(tmp_path):
    """Kesitler arka arkaya gelse de her devirden sonra günlük tur en az bir parça döker: sonsuza dek durdurulamaz."""
    olaylar, dur = [], threading.Event()

    def panel():
        while not dur.is_set():
            _panel_isi(tmp_path, olaylar, 0.02, dur)

    t = threading.Thread(target=panel)
    t.start()
    n = _nokta(tmp_path)
    for i in range(3):
        while kl.gecerli_istek(tmp_path) is None:
            time.sleep(0.002)
        n.nokta(tamamlandi=i > 0)
        olaylar.append(f"parca-{i}")
    dur.set()
    t.join()
    assert [o for o in olaylar if o.startswith("parca")] == ["parca-0", "parca-1", "parca-2"]
    sira = [o for o in olaylar if o in ("kesit-basladi", "parca-0", "parca-1", "parca-2")]
    ilk = sira.index("parca-0")
    for x, y in zip(sira[ilk:], sira[ilk + 1:]):                 # iki kesit arasında hep bir parça var
        assert not (x == y == "kesit-basladi")


@pytest.mark.usefixtures("gunluk")
def test_en_az_parca_kurali_devirden_sonra_bekletmez(tmp_path):
    n = _nokta(tmp_path, en_az_parca=2)
    ilk = []
    t = threading.Thread(target=_panel_isi, args=(tmp_path, ilk, 0.05))
    t.start()
    while kl.gecerli_istek(tmp_path) is None:
        time.sleep(0.005)
    assert n.nokta() > 0                                        # 1. parça öncesi: devretti
    t.join()
    ikinci = kl.OncelikIstegi(tmp_path, "ikinci")
    assert ikinci.iste() is True
    assert n.nokta(tamamlandi=True) == 0                                       # 2. parça: henüz 1 parça ilerledi, devir yok
    assert not (tmp_path / kl.DEVIR_ADI).exists()
    ikinci.birak()


@pytest.mark.usefixtures("gunluk")
def test_izni_alinmayan_devir_kisa_surede_geri_alinir(tmp_path):
    """İstek yazıp izni hiç kullanmayan panel (başka yoldan kilit aldı, kapandı): günlük tur takılmaz."""
    ist = kl.OncelikIstegi(tmp_path, "x")
    assert ist.iste()
    t = time.monotonic()
    bekledi = _nokta(tmp_path, basla_sn=0.2).nokta()
    assert 0.15 <= bekledi < 2 and time.monotonic() - t < 2
    assert not (tmp_path / kl.DEVIR_ADI).exists()
    ist.birak()


def test_kesit_calisirken_panel_ajani_olurse_gunluk_tur_surer(tmp_path, olu_pid, gunluk):
    _istek_yaz(tmp_path, olu_pid)
    _izin_yaz(tmp_path, veren=12345678, calisan=olu_pid)
    t = time.monotonic()
    assert _nokta(tmp_path).nokta() < 1 and time.monotonic() - t < 1
    assert not (tmp_path / kl.DEVIR_ADI).exists()


def test_gunluk_tur_devirdeyken_oldurulurse_yeni_tur_calisan_kesiti_bekler(tmp_path, olu_pid, gunluk):
    """Durmuş günlük süreç öldü (veren ölü), kesit hâlâ çalışıyor: sonraki yayıncının süreci kesit bitene kadar bekler."""
    ist = kl.OncelikIstegi(tmp_path, "kesit")
    ist.iste()
    _izin_yaz(tmp_path, veren=olu_pid, kimlik=ist.kimlik, calisan=os.getpid())
    threading.Timer(0.3, ist.birak).start()
    bekledi = _nokta(tmp_path).nokta()
    assert bekledi >= 0.25
    assert not (tmp_path / kl.DEVIR_ADI).exists()


def test_olu_verenin_izniyle_kesit_baslamaz(tmp_path, olu_pid):
    ist = kl.OncelikIstegi(tmp_path, "kesit")
    ist.iste()
    _izin_yaz(tmp_path, veren=olu_pid, kimlik=ist.kimlik)
    assert ist.izin() is False
    assert not (tmp_path / kl.DEVIR_ADI).exists()              # bayat izin temizlendi, kimse onu beklemez
    ist.birak()


def test_baskasinin_izni_kullanilmaz(tmp_path):
    ist = kl.OncelikIstegi(tmp_path, "kesit")
    ist.iste()
    _izin_yaz(tmp_path, veren=os.getpid(), kimlik="baska")
    assert ist.izin() is False
    ist.birak()
    assert (tmp_path / kl.DEVIR_ADI).exists()                  # başkasının iznine dokunmaz


def test_askida_kalan_kesit_gunluk_turu_en_cok_azami_sure_durdurur(tmp_path):
    ist = kl.OncelikIstegi(tmp_path, "kesit")
    ist.iste()
    _izin_yaz(tmp_path, veren=os.getpid(), kimlik=ist.kimlik, calisan=os.getpid())
    satirlar = []
    t = time.monotonic()
    with pytest.raises(kl.DevirErtelendi):
        _nokta(tmp_path, azami_sn=0.3, gunluk=satirlar.append).nokta()
    assert 0.25 <= time.monotonic() - t < 2
    assert (tmp_path / kl.DEVIR_ADI).exists()
    assert satirlar and "sürüyor" in satirlar[-1]
    ist.birak()


def test_ayni_surecte_nokta_tek_ornek(tmp_path):
    a = kl.devir_noktasi(tmp_path)
    assert kl.devir_noktasi(tmp_path / ".") is a
    assert kl.devir_noktasi(tmp_path / "baska") is not a


# ------------------------------------------------------------------------------------------ yayıncılar arası
def test_yayincilar_arasinda_gunluk_tur_bekleyen_kesite_yol_verir(tmp_path):
    """Günlük tur bir yayıncıyı bitirip kilidi bıraktığında hemen yeniden alıyordu; panel 10 sn'de bir baktığı için yarışı
    hep kaybediyordu. Taze istek varken günlük tur, panel genel kilidi alana dek (en çok azami süre) bekler."""
    ist = kl.OncelikIstegi(tmp_path, "kesit")
    ist.iste()
    panel = kl.Kilit(tmp_path, "içerik paneli ajanı: video yükleme taslağı")

    def al():
        panel.al()
    threading.Timer(0.2, al).start()
    bekledi = kl.oncelige_yol_ver(tmp_path, azami_sn=5, aralik=0.01)
    assert 0.15 <= bekledi < 3
    with pytest.raises(kl.KilitDolu):
        kl.Kilit(tmp_path, "günlük otomatik", devreder=True).al()
    panel.birak()
    ist.birak()
    assert kl.oncelige_yol_ver(tmp_path, azami_sn=5, aralik=0.01) == 0   # istek yok: beklemez


def test_yol_verme_azami_sureyi_asmaz(tmp_path):
    ist = kl.OncelikIstegi(tmp_path, "kesit")
    ist.iste()
    t = time.monotonic()
    kl.oncelige_yol_ver(tmp_path, azami_sn=0.2, aralik=0.01)
    assert time.monotonic() - t < 1.5
    ist.birak()
