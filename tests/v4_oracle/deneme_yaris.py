"""neon-astra v4 T-F4a yarış işçisi (test değildir; `test_v4_f.py` süreç olarak başlatır).

Kullanım: py deneme_yaris.py <tools> <veri dizini> <talep|gonderim> <asama> <basla_epoch (gerçek saat)> <simdi>
  talep    -> ortak anahtar için `deneme_al`; stdout 1 = talep alındı
  gonderim -> kendi aşaması için talep alır, başlama anını bekler, `gonderim_al("neon")`; stdout 1 = gönderim hakkı alındı
"""
import pathlib
import sys
import time

if __name__ == "__main__":
    tools, vd, tur, asama, basla, simdi = sys.argv[1:7]
    sys.path.insert(0, tools)
    import bm_sonuc as bs

    vd, basla, simdi = pathlib.Path(vd), float(basla), float(simdi)
    k = bs.Kimlik("klip-yaris", "c" * 64, asama, "4")
    if tur == "talep":
        while time.time() < basla:
            pass
        print(1 if bs.deneme_al(k, veri_dizin=vd, simdi=simdi).var else 0)
    else:
        izin = bs.deneme_al(k, veri_dizin=vd, simdi=simdi)
        if not izin.var:
            print("talep-yok")
            sys.exit(3)
        while time.time() < basla:
            pass
        print(1 if bs.gonderim_al(k, izin.talep_id, "neon", veri_dizin=vd, simdi=simdi) else 0)
