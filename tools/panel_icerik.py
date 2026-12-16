"""Üretim hattı için panelin salt veri düzeltmelerini okuyan ortak köprü."""
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from panel import icerik_kurallari as K


def haberler(kok, veri):
    return K.haberleri_uygula(veri, K.oku(kok, K.METIN))


def senaryo(kok, kimlik, veri):
    return K.senaryoyu_uygula(veri, K.oku(kok, K.METIN).get("senaryo", {}).get(kimlik))


def modeller(kok, veri):
    alan = "klip" if "roller" in veri else "haber"
    return K.modelleri_uygula(veri, alan, K.oku(kok, K.MODEL))
