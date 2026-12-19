"""neon-astra v4 §8.5 çok süreçli stres işçisi (test değildir; `test_v4_l.py` süreç olarak başlatır).

Kullanım: py defter_stres.py defter <tools dizini> <veri dizini> <K> <ayar.json>   -> stdout: verilen hak sayısı
"""
import json
import os
import pathlib
import sys

if __name__ == "__main__":
    for ad in [a for a in os.environ if a.startswith("BUYUK_MODEL_")]:
        del os.environ[ad]
    tur, tools, vd, k, ayar_yolu = sys.argv[1:6]
    sys.path.insert(0, tools)
    import buyuk_model as bm

    ayar = json.loads(pathlib.Path(ayar_yolu).read_text(encoding="utf-8"))
    verilen = 0
    if tur == "defter":
        for _ in range(int(k)):
            try:
                ok, _neden = bm._butce_kontrol_ve_ayir("neon", "voice", veri_dizin=pathlib.Path(vd), ayar=ayar, tuket=True)
            except bm.BuyukModelKilitMesgul:
                continue
            verilen += 1 if ok else 0
    print(verilen)
