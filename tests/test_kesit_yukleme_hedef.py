"""Kesit yükleme: aynı baytlar ikinci kez yüklenince parçalar geride kalmaz ve terk edilmiş yarım yükleme sonraki
tam yüklemenin hedefini düşürmez (bir platform için hiçbir zaman iki taslak olmaz)."""
import os
import pathlib
import sys
from urllib.parse import unquote

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

from panel import kesit  # noqa: E402
from test_kesit_panel import VERI, baslat, bitir, hepsini_yukle, kc  # noqa: E402,F401
from test_panel_yazma import ortam  # noqa: E402,F401


def _platformlar(d):
    return sorted(p for t in d.taslaklar() for p in t["hedef"]["platformlar"])


def _hedefi_genislet(d, kimlik):
    t = d.taslak(kimlik)
    t["hedef"]["platformlar"] = ["youtube", "instagram"]
    d.kaydet(t)


def test_zaten_yuklenmis_videonun_parcalari_ham_dosya_varken_birakilmaz(kc):
    u1 = hepsini_yukle(kc, VERI, platformlar=["youtube"])
    u2 = hepsini_yukle(kc, VERI, platformlar=["instagram"])
    tb = bitir(kc, u2["id"]).json()["taslak"]
    d = kesit.depo(kc.app)
    _hedefi_genislet(d, tb)
    r = bitir(kc, u1["id"]).json()
    assert r["taslak"] == tb and r["mesaj"] == "Bu video zaten yüklenmiş."
    dizin = d.kok / "yukleme" / u1["id"]
    assert not list(dizin.glob("*.parca")) and not list(dizin.glob("*.ozet"))
    assert d.ham_yolu(tb).read_bytes() == VERI
    assert bitir(kc, u1["id"]).json()["taslak"] == tb          # yinelenen bitir isteği aynı yanıtı alır


def test_zaten_yuklenmis_ama_ham_dosyasi_yoksa_parcalar_silinmez_copa_tasinir(kc):
    u1 = hepsini_yukle(kc, VERI, platformlar=["youtube"])
    u2 = hepsini_yukle(kc, VERI, platformlar=["instagram"])
    tb = bitir(kc, u2["id"]).json()["taslak"]
    d = kesit.depo(kc.app)
    _hedefi_genislet(d, tb)
    ham = d.ham_yolu(tb)
    os.replace(ham, d.kok / "baska-yer.mp4")
    assert bitir(kc, u1["id"]).json()["taslak"] == tb
    assert not list((d.kok / "yukleme" / u1["id"]).glob("*.parca"))
    tasinan = sorted((d.kok / "cop").glob(f"*{u1['id']}*/*.parca"))
    assert b"".join(p.read_bytes() for p in sorted(tasinan, key=lambda p: int(p.stem))) == VERI


def test_terk_edilen_yarim_yukleme_sonraki_tam_yuklemenin_hedefini_dusurmez(kc):
    baslat(kc, VERI, platformlar=["youtube"])                  # terk edildi, hiç parça yok
    v = hepsini_yukle(kc, VERI, platformlar=["youtube", "instagram"])
    r = bitir(kc, v["id"]).json()
    d = kesit.depo(kc.app)
    assert d.taslak(r["taslak"])["hedef"]["platformlar"] == ["youtube", "instagram"]
    assert "yalnız" not in unquote(r["adres"])
    d.temizle(yas_sn=-1)
    assert _platformlar(d) == ["instagram", "youtube"]


def test_terk_edilen_yukleme_sonradan_biterse_ayni_platforma_ikinci_taslak_acilmaz(kc):
    u1 = hepsini_yukle(kc, VERI, platformlar=["youtube"])
    v = hepsini_yukle(kc, VERI, platformlar=["youtube", "instagram"])
    tv = bitir(kc, v["id"]).json()["taslak"]
    d = kesit.depo(kc.app)
    assert bitir(kc, u1["id"]).json()["taslak"] == tv
    assert _platformlar(d) == ["instagram", "youtube"] and len(d.taslaklar()) == 1


def test_ham_video_varken_yarim_yukleme_yeni_hedefi_bekletmez(kc):
    a = hepsini_yukle(kc, VERI, platformlar=["youtube"])
    yarim = baslat(kc, VERI, platformlar=["youtube", "instagram"]).json()   # yalnız Instagram için açıldı
    assert yarim["id"] and "yalnız" in yarim["mesaj"]
    bitir(kc, a["id"])
    r = baslat(kc, VERI, platformlar=["instagram"]).json()
    assert r.get("taslak") and not r.get("id"), "ham dosya sunucuda varken 2 GB yeniden yükletilmez"
    d = kesit.depo(kc.app)
    assert _platformlar(d) == ["instagram", "youtube"]
