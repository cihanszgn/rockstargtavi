"""neon-astra v4 — S1 oracle (TASARIM-v4 §8.0, T-S1 / T-Y2 / T-Y5 anahtar kapalı kısmı).

Üretici TEMİZ bir alt süreçte koşar; çıktısı taban (da477336f0) üzerinde alınıp saklanan dosyayla birebir aynı olmalıdır.
Anahtar (`buyuk_model.komixi_etkin`) kapalıyken her adımdan sonra yeşil kalır.
"""
import json
import pathlib
import subprocess
import sys

KOK = pathlib.Path(__file__).resolve().parents[1]
URET = KOK / "tests" / "v4_oracle" / "uret.py"
BEKLENEN = KOK / "tests" / "v4_oracle" / "beklenen" / "taban.json"


def _uret(tmp_path, ortam=None):
    import os
    cikti = tmp_path / "oracle.json"
    env = {k: v for k, v in os.environ.items() if not k.startswith("BUYUK_MODEL_")}
    env.update(ortam or {})
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    r = subprocess.run([sys.executable, str(URET), str(KOK), str(cikti)], capture_output=True, text=True, env=env, timeout=300)
    assert r.returncode == 0, r.stderr[-2000:]
    return json.loads(cikti.read_text(encoding="utf-8"))


def test_anahtar_islenmis_ayarda_kapali():
    ayar = json.loads((KOK / "sosyal" / "ayarlar.json").read_text(encoding="utf-8"))
    assert ayar["buyuk_model"]["komixi_etkin"] is False


def test_anahtar_kapali_davranis_taban_oracle_ile_ayni(tmp_path):
    beklenen = json.loads(BEKLENEN.read_text(encoding="utf-8"))
    gercek = _uret(tmp_path)
    for bolum in ("okuyucu", "defter", "gunluk_ozet"):
        assert gercek[bolum] == beklenen[bolum], bolum


def test_ortam_degiskeni_okuyucu_cevabini_degistirmez(tmp_path):
    """Okuyucu ortam değişkenine bakmaz (Y3): BUYUK_MODEL_KOMIXI=1 iken okuyucu bölümü taban ile aynı."""
    beklenen = json.loads(BEKLENEN.read_text(encoding="utf-8"))
    # üretici BUYUK_MODEL_* değişkenlerini kendisi temizler; okuyucu için ayrı ad kullanılır
    gercek = _uret(tmp_path, {"V4_ORACLE_KOMIXI_ACIK": "1"})
    assert gercek["okuyucu"] == beklenen["okuyucu"]
