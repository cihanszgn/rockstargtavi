"""komixi_surum_denetle: onaylanan videonun özeti (video_sha256) komut, onay ve yayındaki dosyada aynı olmalı.

Heyet-2 M4 bulgusu: bu kapı kapatılınca tüm testler yeşil kalıyordu."""
import pathlib
import sys

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "tools"))
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import sosyal_yayinla as sy  # noqa: E402

A, B = "a" * 64, "b" * 64
KOMUT_ID = "c-20261216-0001"


def _komut(sha=A):
    k = {"id": KOMUT_ID, "metin_ozeti": "m" * 64, "olusturma": "2026-12-16T09:00:00+00:00"}
    if sha is not None:
        k["video_sha256"] = sha
    return k


def _oge(onay_sha=A, yayinda_sha=A):
    onay = {"panel_komut": KOMUT_ID, "metin_ozeti": "m" * 64, "zaman": "2026-12-16T09:01:00+00:00"}
    if onay_sha is not None:
        onay["video_sha256"] = onay_sha
    oge = {"onay": onay}
    if yayinda_sha != "yok":
        oge["yayinda"] = {} if yayinda_sha is None else {"video_sha256": yayinda_sha}
    return oge


def test_hepsi_ayni_ise_gonderilir():
    assert sy.komixi_surum_denetle(_komut(), _oge()) is None


@pytest.mark.parametrize("komut_sha, onay_sha, yayinda_sha", [
    (A, None, A),        # onayda özet yok
    (A, A, None),        # yayındaki dosyanın özeti yok
    (A, A, "yok"),       # yayında kaydı hiç yok
    (A, B, A),           # onaylanan video farklı
    (A, A, B),           # yüklenen video farklı
    (A, B, B),           # onay ve yayın aynı ama komutun dondurduğu sürüm değil
    (None, A, A),        # komutta özet yok
    ("", A, A),          # komutta boş özet
    (None, None, None),  # hiçbir yerde özet yok: None == None eşitliğiyle geçmemeli
])
def test_video_ozeti_eksik_ya_da_farkli_ise_atlanir(komut_sha, onay_sha, yayinda_sha):
    sonuc = sy.komixi_surum_denetle(_komut(komut_sha), _oge(onay_sha, yayinda_sha))
    assert sonuc is not None and sonuc[0] == "atlandi", sonuc
    assert "Video" in sonuc[1]
