"""Yaklaşan paylaşım sırası: deponun kendi kuru benzetimini (sosyal_yayinla.py --kuru --saat-benzet 24) çalıştırır.

Benzetim ağ/model/yazma kullanmaz (aracın kendi beyanı). Panel çıktıyı yalnız okur; sonuç tahminidir.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

SATIR = re.compile(r"^(\S+)\s+dil=(\S+)\s+platform=(\S+)\s+(?:biçim=(\S+)\s+)?tür=(\S+)\s+id=(\S+)(?:\s+\((.*)\))?\s*$")
SURE = 120
BICIM_AD = {"short": "Short", "reel": "Reels", "gorsel": "Görsel", "": ""}
TUR_AD = {"haber": "Haber", "arsiv": "Arşiv", "rehber": "Rehber", "takvim": "Takvim", "firsat": "Fırsat",
          "ucretsiz": "Ücretsiz oyun", "klip": "Klip", "derleme": "Derleme", "BOŞ": ""}


@dataclass
class Sira:
    zaman_hesap: datetime | None = None
    sha: str = ""
    ogeler: list = field(default_factory=list)   # dolu yuvalar
    bos: int = 0
    ozet: str = ""
    hata: str = ""


def cozumle(cikti: str, basliklar: dict[str, str]) -> tuple[list[dict], int, str]:
    ogeler, bos, ozet = [], 0, ""
    for satir in cikti.splitlines():
        satir = satir.strip()
        if satir.startswith("ÖZET:"):
            ozet = satir[5:].strip()
            continue
        m = SATIR.match(satir)
        if not m:
            continue
        zaman, dil, platform, bicim, tur, kimlik, _not = m.groups()
        if tur == "BOŞ" or kimlik == "-":
            bos += 1
            continue
        try:
            z = datetime.fromisoformat(zaman)
        except ValueError:
            continue
        ogeler.append({"zaman": z, "dil": dil, "platform": platform, "bicim": bicim or "",
                       "bicim_ad": BICIM_AD.get(bicim or "", bicim or ""), "tur": tur, "tur_ad": TUR_AD.get(tur, tur),
                       "kimlik": kimlik, "baslik": basliklar.get(kimlik) or kimlik.replace("-", " ")})
    return ogeler, bos, ozet


def basliklar(kok: Path) -> dict[str, str]:
    try:
        veri = json.loads((kok / "data" / "icerik.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    out = {}
    for x in veri if isinstance(veri, list) else []:
        if isinstance(x, dict) and x.get("id"):
            d = (x.get("diller") or {}).get("tr") or {}
            if d.get("baslik"):
                out[str(x["id"])] = str(d["baslik"])
    return out


def hesapla(kok: Path, sha: str) -> Sira:
    s = Sira(zaman_hesap=datetime.now(timezone.utc), sha=sha)
    betik = kok / "tools" / "sosyal_yayinla.py"
    if not betik.exists():
        s.hata = "Benzetim aracı depoda bulunamadı."
        return s
    ortam = {"PATH": "/usr/local/bin:/usr/bin:/bin", "LANG": "C.UTF-8", "PYTHONIOENCODING": "utf-8",
             "PYTHONDONTWRITEBYTECODE": "1", "HOME": "/tmp"}
    if os.name == "nt":  # yerel deneme (Windows) için
        ortam.update({k: os.environ[k] for k in ("SYSTEMROOT", "PATH", "TEMP") if k in os.environ})
    try:
        r = subprocess.run([sys.executable, "-B", "-I", "-X", "utf8", str(betik), "--kuru", "--saat-benzet", "24"], cwd=str(kok),
                           env=ortam, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=SURE)
    except subprocess.TimeoutExpired:
        s.hata = "Benzetim zaman aşımına uğradı."
        return s
    # çıkış 1 = "24 saatin hepsi dolmadı" (araç tasarımı), hata değil; ÖZET satırı yoksa hatadır
    if r.returncode not in (0, 1) or "ÖZET:" not in r.stdout:
        son = (r.stderr or r.stdout or "").strip().splitlines()[-1:] or [""]
        s.hata = f"Benzetim hata verdi (çıkış {r.returncode}): {son[0][:200]}"
        return s
    s.ogeler, s.bos, s.ozet = cozumle(r.stdout, basliklar(kok))
    return s
