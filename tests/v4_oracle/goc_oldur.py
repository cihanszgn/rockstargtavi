"""neon-astra v4 T-L10: `bm_goc kur`'u N'inci kalıcı yazmadan hemen sonra süreç ölümüyle keser (os._exit).

Kullanım: py goc_oldur.py <tools dizini> <veri dizini> <N> <simdi>     çıkış kodu 9 = N'inci yazmadan sonra öldü
"""
import os
import pathlib
import sys

for ad in [a for a in os.environ if a.startswith("BUYUK_MODEL_")]:
    del os.environ[ad]
sys.path.insert(0, sys.argv[1])
import bm_depo  # noqa: E402
import bm_goc  # noqa: E402

kalan = [int(sys.argv[3])]
asil = bm_depo.yaz_atomik


def sayan(yol, veri):
    ham = asil(yol, veri)
    kalan[0] -= 1
    if kalan[0] == 0:
        os._exit(9)
    return ham


bm_depo.yaz_atomik = sayan
bm_goc.kur(pathlib.Path(sys.argv[2]), simdi=float(sys.argv[4]), denetim=False)
