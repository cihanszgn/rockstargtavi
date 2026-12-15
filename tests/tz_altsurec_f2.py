"""Child process for the HEYET-1 F2 tests: runs with a forced host time zone (TZ env var) and prints one JSON line.

Not collected by pytest (no test_ prefix). Offline: fake provider hook, temp data dir, temp quota board, and the
`kota.py yaz` subprocess is mocked (the real shared board is never written).
Usage: python tz_altsurec_f2.py <temp_dir>
"""
from __future__ import annotations

import datetime
import json
import os
import pathlib
import sys
import time
from unittest import mock

KOK = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(KOK / "tools"))


def main() -> int:
    tmp = pathlib.Path(sys.argv[1])
    tmp.mkdir(parents=True, exist_ok=True)
    os.environ["BUYUK_MODEL_VERI_DIZINI"] = str(tmp / "veri")
    os.environ["KOTA_DURUMU_YOLU"] = str(tmp / "bos-pano.json")
    sahte_kota_py = tmp / "kota.py"
    sahte_kota_py.write_text("# mock\n", encoding="utf-8")
    os.environ["KOTA_PY_YOLU"] = str(sahte_kota_py)

    import buyuk_model as bm
    import yayin_klip as yk

    now = time.time()
    utc = datetime.timezone.utc
    out: dict = {
        "now": now,
        # Host offset really in effect inside this process (proves the TZ variable was honoured).
        "host_ofset_sn": datetime.datetime.fromtimestamp(now).astimezone().utcoffset().total_seconds(),
        "bes_dk_fark_sn": bm._tarih_epoch(bm._ist_sonra_str(300, now)) - now,
        "gece_yarisi_str": bm._ist_yarin_gece_yarisi_str(now),
        "gece_yarisi_epoch": bm._tarih_epoch(bm._ist_yarin_gece_yarisi_str(now)),
        "sabit_dk": bm._tarih_epoch("2026-12-15 12:00"),
        "sabit_sn": bm._tarih_epoch("2026-12-15 12:00:30"),
        "iso_naif": bm._tarih_epoch("2026-12-15T12:00:00"),
        "iso_z": bm._tarih_epoch("2026-12-15T09:00:00Z"),
        "iso_ofsetli": bm._tarih_epoch("2026-12-15T10:00:00+01:00"),
    }

    # 1) yayin_klip: a 5-minute lock-busy reset must not block the VOD for 3 more hours.
    dizin = tmp / "klip"
    exc = bm.BuyukModelKilitMesgul("kilit mesgul", en_erken_sifirlama=bm._ist_sonra_str(300, now))
    bilgi = yk.vod_engelli_isaretle(dizin, {"anahtar": "v1", "yayinci": "x"}, exc)
    durum = yk.durum_oku(dizin)
    out["vod_sifirlama_epoch_fark_sn"] = bilgi["sifirlama_epoch"] - now
    out["vod_bekliyor_1dk_sonra"] = yk.engelli_bekliyor_mu(durum, "v1", simdi=now + 60)
    out["vod_bekliyor_10dk_sonra"] = yk.engelli_bekliyor_mu(durum, "v1", simdi=now + 600)
    # Same record without the stored epoch (older records): falls back to parsing the IST string.
    durum["vod"]["v1"].pop("sifirlama_epoch", None)
    out["vod_eski_kayit_bekliyor_10dk_sonra"] = yk.engelli_bekliyor_mu(durum, "v1", simdi=now + 600)

    # 2) cagir(): shared board cooldown. The board keeps kota.py's own format = HOST-LOCAL naive time.
    pano = tmp / "pano.json"
    pano.write_text(json.dumps([
        {"provider": "gemini", "model": "gemini-4-neon", "until": "2026-12-16 09:00"},
    ]), encoding="utf-8")
    os.environ["KOTA_DURUMU_YOLU"] = str(pano)
    ts = datetime.datetime(2026, 12, 15, 10, 0, tzinfo=utc).timestamp()
    try:
        bm.neon_metin("t", yedek_izin=False, onbellek=False, veri_dizin=tmp / "v2", simdi=ts)
        out["pano_engel"] = None
    except bm.BuyukModelEngelli as e:
        out["pano_engel"] = e.en_erken_sifirlama
        out["pano_engel_epoch"] = bm._tarih_epoch(e.en_erken_sifirlama)
    out["pano_until_host_yerel_epoch"] = datetime.datetime(2026, 12, 16, 9, 0).timestamp()
    os.environ["KOTA_DURUMU_YOLU"] = str(tmp / "bos-pano.json")

    # 3) cagir(): a REAL usage-limit error with a relative reset ("resets in 2h").
    def kota_hatasi(**kw):
        raise bm.BuyukModelHatasi("usage limit reached, resets in 2h")

    with mock.patch.object(bm.subprocess, "run") as sahte_run:
        try:
            bm.neon_metin("t", yedek_izin=False, onbellek=False, veri_dizin=tmp / "v3", simdi=ts,
                          calistirici=kota_hatasi, retry_bekle_sn=0)
            out["kota_engel"] = None
        except bm.BuyukModelEngelli as e:
            out["kota_engel"] = e.en_erken_sifirlama
            out["kota_engel_epoch"] = bm._tarih_epoch(e.en_erken_sifirlama)
        out["kota_py_argv_bitis"] = sahte_run.call_args[0][0][5] if sahte_run.called else None
    out["kota_beklenen_epoch"] = ts + 7200
    # The fresh local cooldown must be honoured by the next call with the same reset moment.
    ep, _ = bm.saglayici_soguma_bitisi("gemini", bm.NEON_MODEL, veri_dizin=tmp / "v3", simdi=ts + 60)
    out["kota_soguma_epoch"] = ep

    print(json.dumps(out))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
