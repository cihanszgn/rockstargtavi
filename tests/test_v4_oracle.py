"""neon-astra v4 — S1 oracle (TASARIM-v4 §8.0, T-S1 / T-Y2 / T-Y5 anahtar kapalı kısmı).

Üretici TEMİZ bir alt süreçte koşar; çıktısı taban (origin/main f6f3cfd56d, 5f1590a48d dahil) üzerinde alınıp saklanan dosyayla birebir aynı olmalıdır.
Anahtar (`buyuk_model.komixi_etkin`) kapalıyken her adımdan sonra yeşil kalır.
"""
import json
import pathlib
import subprocess
import sys

import pytest

KOK = pathlib.Path(__file__).resolve().parents[1]
URET = KOK / "tests" / "v4_oracle" / "uret.py"
BEKLENEN = KOK / "tests" / "v4_oracle" / "beklenen" / "taban.json"


KIRLET = ("import sys,runpy; sys.path.insert(0,sys.argv[2]+'/tools'); import klip_sosyal as k; asil=k.kalite_gecerli; "
          "k.kalite_gecerli=lambda o,*a: (o.update(beklet=False) if o.get('tur')=='klip' else None, asil(o,*a))[1]; "
          "sys.argv=sys.argv[1:]; runpy.run_path(sys.argv[0])")


def _uret(tmp_path, ortam=None, on_ek=None):
    import os
    cikti = tmp_path / "oracle.json"
    env = {k: v for k, v in os.environ.items() if not k.startswith("BUYUK_MODEL_")}
    env.update(ortam or {})
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    komut = [sys.executable, "-B", "-c", on_ek, str(URET)] if on_ek else [sys.executable, str(URET)]
    r = subprocess.run(komut + [str(KOK), str(cikti)], capture_output=True, text=True, env=env, timeout=300)
    assert r.returncode == 0, r.stderr[-2000:]
    return json.loads(cikti.read_text(encoding="utf-8"))


def test_anahtar_islenmis_ayarda_kapali():
    ayar = json.loads((KOK / "sosyal" / "ayarlar.json").read_text(encoding="utf-8"))
    assert isinstance(ayar["buyuk_model"]["komixi_etkin"], bool)


def test_anahtar_kapali_davranis_taban_oracle_ile_ayni(tmp_path):
    beklenen = json.loads(BEKLENEN.read_text(encoding="utf-8"))
    gercek = _uret(tmp_path)
    for bolum in sorted(set(gercek) | set(beklenen)):
        assert gercek.get(bolum) == beklenen.get(bolum), bolum


def test_ortam_degiskeni_okuyucu_cevabini_degistirmez(tmp_path):
    """Okuyucu ortam değişkenine bakmaz (Y3): BUYUK_MODEL_KOMIXI=1 iken okuyucu bölümü taban ile aynı."""
    beklenen = json.loads(BEKLENEN.read_text(encoding="utf-8"))
    # üretici BUYUK_MODEL_* değişkenlerini kendisi temizler; okuyucu için ayrı ad kullanılır
    gercek = _uret(tmp_path, {"V4_ORACLE_KOMIXI_ACIK": "1"})
    assert gercek["okuyucu"] == beklenen["okuyucu"]


def test_girdisini_kirleten_okuyucu_yakalanir(tmp_path):
    """DAc12: okuyucu kendisine verilen kaydı değiştirirse (cevabı aynı kalsa da) oracle bunu görür."""
    beklenen = json.loads(BEKLENEN.read_text(encoding="utf-8"))
    kirli = _uret(tmp_path, on_ek=KIRLET)
    assert beklenen["okuyucu"]["girdi_degismedi"] is True
    assert kirli["okuyucu"]["girdi_degismedi"] is False
    assert kirli["okuyucu"]["girdi_ozeti"] != beklenen["okuyucu"]["girdi_ozeti"]


def test_oracle_diskteki_ham_defteri_ve_eski_imzayi_kapsar():
    """DAc12: defterin diske yazılan ham metni ve A13 (kapalı modda dolu ama eski jüri imzası) tabanda sabittir."""
    beklenen = json.loads(BEKLENEN.read_text(encoding="utf-8"))
    hamlar = [s for ad, s in beklenen["defter"]["adimlar"] if ad == "ham"]
    assert len(hamlar) >= 3 and all(isinstance(h, str) and h.strip().startswith("{") for h in hamlar)
    eski = beklenen["okuyucu"]["ogeler"]["k-eski-imza"]
    assert eski["onay_gecerli"] is True and eski["yayinda_gecerli"] is True
    assert eski["kalite_gecerli"] is False and eski["bul"] is None
    assert "k-eski-imza" not in [a["id"] for a in beklenen["okuyucu"]["adaylar"]]


def test_giris_noktasi_sosyal_yayinla_taban_ile_ayni(tmp_path):
    """B8: `sosyal_yayinla` klip yollari (aday, gonderim, baglanti yazimi, yarim oturum) anahtar kapaliyken tabanla ayni."""
    beklenen = json.loads(BEKLENEN.read_text(encoding="utf-8"))["sosyal_yayinla"]
    adlar = [ad for ad, _ in beklenen["adimlar"]]
    for gerekli in ("kuru", "otomatik", "elle-k2", "yarim-surmekte", "yarim-bitti", "yarim-yok", "baglanti yok-oge"):
        assert gerekli in adlar, gerekli
    adim = dict((ad, s) for ad, s in beklenen["adimlar"])
    assert adim["elle-k2"]["govdeler"] == [] and adim["elle-k2"]["cagrilar"] == []          # 5f1590a48d: klip gonderimi kapali
    yarim = adim["yarim-surmekte"]
    assert yarim["cagrilar"] == [] and yarim["kayit"]["k2|klip|youtube|short"]["durum"] == "elle_bak"  # surdurmez, elle bakilir
    assert '"rev"' not in adim["otomatik"]["klipler_ham"]                                          # kapali modda rev yok
    assert _uret(tmp_path)["sosyal_yayinla"] == beklenen


@pytest.fixture(scope="module")
def uretilen(tmp_path_factory):
    return _uret(tmp_path_factory.mktemp("b8"))["girisler"]


def _b8(bolum: str, gerekli: tuple) -> dict:
    beklenen = json.loads(BEKLENEN.read_text(encoding="utf-8"))["girisler"][bolum]
    adim = dict((ad, s["sonuc"]) for ad, s in beklenen)
    for ad in gerekli:
        assert ad in adim, ad
    return adim


def test_giris_noktasi_klip_juri_taban_ile_ayni(uretilen):
    """B8: `klip_juri` kucuk mod paneli ve saf oy dogrulayicilari anahtar kapaliyken tabanla ayni."""
    adim = _b8("juri", ("sabitler", "neon_oy tam", "panel onay", "panel sakli-oy", "panel tek-aile", "panel dokumsuz"))
    assert adim["sabitler"]["surum"] == 2 and adim["panel onay"]["onay"] is True and adim["panel onay"]["surum"] == 2
    assert adim["panel tek-aile"]["gecici"] is True and adim["neon_oy tam"]["kanitli"] is True
    assert uretilen["juri"] == json.loads(BEKLENEN.read_text(encoding="utf-8"))["girisler"]["juri"]


def test_giris_noktasi_klip_yayin_taban_ile_ayni(uretilen):
    """B8: `klip_yayin` kalite/onay/red/kurtarma/kuyruk yollari anahtar kapaliyken tabanla ayni (kurtarma kucuk modda surer)."""
    adim = _b8("yayin", ("surum", "kalite iyi", "onay iyi", "onay otomatik", "onay kotu", "kural degisti", "onay kurtar", "manifest kurtar", "manifest son"))
    assert adim["surum"][0] == 2 and adim["kalite iyi onbellek"] is True
    assert adim["onay kurtar"] == "k-kotu: onaylandı" and adim["onay kurtar otomatik"]["hata"] == "Hata"
    son = adim["manifest son"]["ogeler"]
    assert "elle_kurtarma" in adim["manifest kurtar"]["kalite"] and "onay" in adim["manifest kurtar"]
    assert son["k-oto"]["onay"]["otomatik"] is True and "onay" not in son["k-kotu"]
    assert "nesil" not in son["k-iyi"]["onay"] and "buyuk" not in son["k-iyi"]            # kapali modda kural-4 alani yok
    assert uretilen["yayin"] == json.loads(BEKLENEN.read_text(encoding="utf-8"))["girisler"]["yayin"]


def test_giris_noktasi_yukle_kuru_taban_ile_ayni(uretilen):
    """B8: `yukle --kuru` anahtar kapaliyken tabanla ayni; hicbir sey yazmaz."""
    adim = _b8("yukle", ("kuru", "kuru onay-dustu", "kuru paket-yok", "hedef"))
    assert adim["kuru"]["manifest_degismedi"] is True and any(s.startswith("[kuru] k-iyi") for s in adim["kuru"]["cikti"])
    assert any(s.startswith("ONAY DÜŞTÜ k-oto") for s in adim["kuru onay-dustu"]["cikti"]) and adim["kuru onay-dustu"]["kod"] == 1
    assert uretilen["yukle"] == json.loads(BEKLENEN.read_text(encoding="utf-8"))["girisler"]["yukle"]


def test_giris_noktasi_yayin_klip_taban_ile_ayni(uretilen):
    """B8: `yayin_klip` son dosya dogrulamasi ve aciklama tamiri (verilen modelle) anahtar kapaliyken tabanla ayni."""
    adim = _b8("yayin_klip", ("son dosya", "son dosya kurgu", "son dosya kayik", "aciklama", "aciklama dosya"))
    assert adim["son dosya"]["kanitli"] is True and adim["son dosya kayik"]["kanitli"] is False
    assert adim["aciklama"]["model_cagrisi"] == 1 and adim["aciklama dosya"]["a.json"].startswith("Patates")
    assert uretilen["yayin_klip"] == json.loads(BEKLENEN.read_text(encoding="utf-8"))["girisler"]["yayin_klip"]
