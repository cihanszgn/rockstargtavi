"""Üretim hattı için panelin salt veri düzeltmelerini okuyan ortak köprü."""
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from panel import icerik_kurallari as K


def _dil_yok_uyarisi(kimlik, dil):
    print(f"UYARI: elle yazılan haber metni atlandı: {kimlik}/{dil} (haberde bu dil artık yok; "
          "panelden yazıyı denetleyin).", file=sys.stderr, flush=True)


def haberler(kok, veri):
    # Derleme yolu: bayat tek yazı yüzünden bütün site/sosyal derlemesi düşmez.
    return K.haberleri_uygula(veri, K.oku(kok, K.METIN), atla=_dil_yok_uyarisi)


def senaryo(kok, kimlik, veri):
    return K.senaryoyu_uygula(veri, K.oku(kok, K.METIN).get("senaryo", {}).get(kimlik))


def modeller(kok, veri):
    alan = "klip" if "roller" in veri else "haber"
    return K.modelleri_uygula(veri, alan, K.oku(kok, K.MODEL))
