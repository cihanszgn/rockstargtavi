"""Multi-process stress for the buyuk_model budget ledger lock (HEYET-1 F3). Offline, temp ledger only.

Runner:  py tests/kilit_stres.py [--tools DIR] [--surec 8] [--adet 30] [--tavan 90] [--veri DIR]
It starts N worker processes that each try `adet` budget reservations at the same moment, plus one reader
process that polls `butce_ozeti` (an unlocked reader holding butce.json open is what breaks os.replace on
Windows). It prints one JSON summary line and exits 0 only when:
  orphaned locks == 0, raw PermissionError == 0, other raw errors == 0, lock timeouts == 0,
  granted reservations == cap and the ledger total == cap exactly.
`--tools` lets the same harness run against another copy of buyuk_model.py (e.g. the pre-fix version).
"""
from __future__ import annotations

import argparse
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import time

KOK = pathlib.Path(__file__).resolve().parents[1]


def _ayar(tavan: int) -> dict:
    return {
        "neon_gunluk_tavan": tavan,
        "astra_gunluk_tavan": tavan,
        "oncelik_tabanlari": {"voice": 0.0, "news": 0.0, "komixi": 0.0, "backfill": 0.0},
    }


def _bm_yukle(tools: str):
    sys.path.insert(0, tools)
    import buyuk_model as bm  # noqa: PLC0415
    return bm


def _basla_bekle(veri: pathlib.Path) -> None:
    son = time.monotonic() + 60
    while not (veri / "basla").exists():
        if time.monotonic() > son:
            raise SystemExit("start signal never came")
        time.sleep(0.002)


def isci(tools: str, veri: pathlib.Path, adet: int, tavan: int, simdi: float) -> dict:
    bm = _bm_yukle(tools)
    ayar = _ayar(tavan)
    s = {"ok": 0, "doldu": 0, "mesgul": 0, "bozuk": 0, "permission": 0, "diger": 0, "en_uzun_sn": 0.0, "hatalar": []}
    _basla_bekle(veri)
    for _ in range(adet):
        t0 = time.monotonic()
        try:
            izin, _neden = bm._butce_kontrol_ve_ayir("neon", "voice", veri_dizin=veri, ayar=ayar, simdi=simdi, tuket=True)
            s["ok" if izin else "doldu"] += 1
        except bm.BuyukModelKilitMesgul as e:
            s["mesgul"] += 1
            s["hatalar"].append(f"KilitMesgul: {e}"[:160])
        except bm.BuyukModelButceDoldu as e:
            s["bozuk"] += 1
            s["hatalar"].append(f"ButceDoldu: {e}"[:160])
        except PermissionError as e:
            s["permission"] += 1
            s["hatalar"].append(f"PermissionError: {e}"[:160])
        except Exception as e:  # noqa: BLE001 - the stress must count every raw error
            s["diger"] += 1
            s["hatalar"].append(f"{type(e).__name__}: {e}"[:160])
        s["en_uzun_sn"] = max(s["en_uzun_sn"], round(time.monotonic() - t0, 3))
    s["hatalar"] = s["hatalar"][:5]
    return s


def okuyucu(tools: str, veri: pathlib.Path, tavan: int, simdi: float) -> dict:
    bm = _bm_yukle(tools)
    ayar = _ayar(tavan)
    s = {"okuma": 0, "bozuk": 0, "ham_hata": 0, "hatalar": []}
    _basla_bekle(veri)
    while not (veri / "dur").exists():
        try:
            oz = bm.butce_ozeti(veri_dizin=veri, ayar=ayar, simdi=simdi)
            s["okuma"] += 1
            if oz.get("bozuk"):
                s["bozuk"] += 1
                s["hatalar"].append(str(oz.get("hata"))[:160])
        except Exception as e:  # noqa: BLE001
            s["ham_hata"] += 1
            s["hatalar"].append(f"{type(e).__name__}: {e}"[:160])
    s["hatalar"] = s["hatalar"][:5]
    return s


def kos(tools: str, surec: int, adet: int, tavan: int, veri: pathlib.Path) -> dict:
    veri.mkdir(parents=True, exist_ok=True)
    simdi = time.time()
    ortak = ["--tools", tools, "--veri", str(veri), "--adet", str(adet), "--tavan", str(tavan), "--simdi", repr(simdi)]
    env = {**os.environ, "PYTHONUTF8": "1", "BUYUK_MODEL_VERI_DIZINI": str(veri),
           "KOTA_DURUMU_YOLU": str(veri / "bos_kota.json"), "KOTA_PY_YOLU": str(veri / "yok_kota.py")}

    def baslat(rol: str) -> subprocess.Popen:
        return subprocess.Popen([sys.executable, __file__, "--rol", rol, *ortak], env=env,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8")

    isciler = [baslat("isci") for _ in range(surec)]
    oku = baslat("okuyucu")
    time.sleep(1.0)  # let every process import and reach the start line
    t0 = time.monotonic()
    (veri / "basla").write_text("1", encoding="utf-8")
    sonuclar, cokme = [], []
    for p in isciler:
        out, err = p.communicate(timeout=600)
        if p.returncode != 0:
            cokme.append((p.returncode, err.strip()[-300:]))
        else:
            sonuclar.append(json.loads(out.strip().splitlines()[-1]))
    sure = round(time.monotonic() - t0, 2)
    (veri / "dur").write_text("1", encoding="utf-8")
    o_out, o_err = oku.communicate(timeout=120)
    okuyucu_s = json.loads(o_out.strip().splitlines()[-1]) if oku.returncode == 0 else {"cokme": o_err.strip()[-300:]}

    bm = _bm_yukle(tools)
    kilit = veri / "butce.lock"
    # An orphaned lock is one nobody holds any more but that still blocks the next caller.
    oksuz = 0
    t1 = time.monotonic()
    try:
        with bm._dosya_kilidi(kilit, bekle_sn=1.0):
            pass
    except TimeoutError:
        oksuz = 1
    yeniden_alma_sn = round(time.monotonic() - t1, 3)
    try:
        defter = json.loads((veri / "butce.json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        defter = {"toplam": {"neon": f"okunamadi: {e}"}}
    top = lambda k: sum(s[k] for s in sonuclar)  # noqa: E731
    ozet = {
        "surec": surec, "adet": adet, "tavan": tavan, "sure_sn": sure,
        "verilen": top("ok"), "reddedilen": top("doldu"),
        "kilit_zaman_asimi": top("mesgul"), "bozuk_defter": top("bozuk"),
        "ham_permission_error": top("permission"), "ham_diger_hata": top("diger"),
        "en_uzun_tek_bekleme_sn": max((s["en_uzun_sn"] for s in sonuclar), default=0.0),
        "defter_toplam_neon": defter.get("toplam", {}).get("neon"),
        "oksuz_kilit": oksuz, "yeniden_alma_sn": yeniden_alma_sn,
        "kalan_tmp_dosya": len(list(veri.glob("*.tmp"))),
        "okuyucu": okuyucu_s, "cokme": cokme,
        "ornek_hatalar": [h for s in sonuclar for h in s["hatalar"]][:6],
    }
    ozet["gecti"] = bool(
        not cokme and oksuz == 0 and ozet["ham_permission_error"] == 0 and ozet["ham_diger_hata"] == 0
        and ozet["kilit_zaman_asimi"] == 0 and ozet["bozuk_defter"] == 0
        and ozet["verilen"] == tavan and ozet["defter_toplam_neon"] == tavan
        and ozet["verilen"] + ozet["reddedilen"] == surec * adet
        and okuyucu_s.get("ham_hata") == 0 and okuyucu_s.get("bozuk") == 0
    )
    return ozet


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--rol", default="kos", choices=("kos", "isci", "okuyucu"))
    ap.add_argument("--tools", default=str(KOK / "tools"))
    ap.add_argument("--surec", type=int, default=8)
    ap.add_argument("--adet", type=int, default=30)
    ap.add_argument("--tavan", type=int, default=90)
    ap.add_argument("--veri", default="")
    ap.add_argument("--simdi", type=float, default=0.0)
    a = ap.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")  # Turkish text in the summary, whatever the console code page
    if a.rol == "isci":
        print(json.dumps(isci(a.tools, pathlib.Path(a.veri), a.adet, a.tavan, a.simdi)))
        return 0
    if a.rol == "okuyucu":
        print(json.dumps(okuyucu(a.tools, pathlib.Path(a.veri), a.tavan, a.simdi)))
        return 0
    if a.veri:
        ozet = kos(a.tools, a.surec, a.adet, a.tavan, pathlib.Path(a.veri))
    else:
        with tempfile.TemporaryDirectory(prefix="kilit-stres-") as td:
            ozet = kos(a.tools, a.surec, a.adet, a.tavan, pathlib.Path(td))
    print(json.dumps(ozet, ensure_ascii=False))
    return 0 if ozet["gecti"] else 1


if __name__ == "__main__":
    sys.exit(main())
