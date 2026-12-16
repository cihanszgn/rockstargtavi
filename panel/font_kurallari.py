"""Açık depoya alınan yazı tipleri: sınırlı boyut, gerçek ayrıştırma, güvenli önbellek."""
import base64
import hashlib
import io
import os
import re
import tempfile
from functools import lru_cache
from pathlib import Path

EN_COK_FONT = 512 * 1024
EN_COK_TOPLAM = 1024 * 1024
TURKCE = "ğüşıöçİ"


@lru_cache(maxsize=8)
def _ayristir(veri, uzanti):
    from fontTools.ttLib import TTFont
    if len(veri) > EN_COK_FONT * 2:
        raise ValueError("Yazı tipi en çok 512 KB olabilir.")
    ham = base64.b64decode(veri, validate=True)
    if not 1 <= len(ham) <= EN_COK_FONT:
        raise ValueError("Yazı tipi en çok 512 KB olabilir.")
    if uzanti not in (".ttf", ".otf", ".woff2"):
        raise ValueError("Yalnız .ttf, .otf ve .woff2 alınabilir.")
    beklenen = {".ttf": (b"\x00\x01\x00\x00", b"true"), ".otf": (b"OTTO",), ".woff2": (b"wOF2",)}
    if ham[:4] not in beklenen[uzanti]:
        raise ValueError("Yazı tipinin içeriği uzantısıyla uyuşmuyor.")
    with TTFont(io.BytesIO(ham), lazy=False, checkChecksums=2) as font:
        font.ensureDecompiled()
        if not all(ord(c) in (font.getBestCmap() or {}) for c in TURKCE):
            raise ValueError("Yazı tipinde ğ ü ş ı ö ç İ harfleri gerekli.")
        if not 1 <= font["maxp"].numGlyphs <= 65535 or not any(t in font for t in ("glyf", "CFF ", "CFF2")):
            raise ValueError("Yazı tipi çizimleri geçersiz.")
        font.flavor = None
        cikti = io.BytesIO()
        font.save(cikti)
        if len(cikti.getvalue()) > 4 * 1024 * 1024:
            raise ValueError("Açılan yazı tipi çok büyük.")
        return ham, cikti.getvalue(), ".otf" if font.sfntVersion == "OTTO" else ".ttf"


def font_dogrula(t):
    if not isinstance(t, dict) or not re.fullmatch(r"ek-[a-z0-9-]{1,28}", str(t.get("kimlik", ""))):
        return ["Yazı tipi kimliği geçersiz."]
    if set(t) - {"kimlik", "ad", "uzanti", "veri", "lisans", "acik_depo"}:
        return ["Yazı tipi alanları geçersiz."]
    if not isinstance(t.get("ad"), str) or not 1 <= len(t["ad"].strip()) <= 60:
        return ["Yazı tipi adı 1–60 karakter olmalı."]
    if not isinstance(t.get("lisans"), str) or not 1 <= len(t["lisans"].strip()) <= 1000:
        return ["Lisans notu gerekli; en çok 1000 karakter."]
    if t.get("acik_depo") is not True:
        return ["Bu deponun herkese açık olduğunu onaylayın."]
    if not isinstance(t.get("veri"), str):
        return ["Yazı tipi dosyası gerekli."]
    try:
        _ayristir(t["veri"], t.get("uzanti"))
    except (ValueError, TypeError, KeyError) as e:
        return [str(e)]
    except Exception:
        return ["Yazı tipi açılamadı; geçerli bir dosya seçin."]
    return []


def font_yolu(t):
    hatalar = font_dogrula(t)
    if hatalar:
        raise ValueError(hatalar[0])
    _, ham, uzanti = _ayristir(t["veri"], t["uzanti"])
    # Kullanıcının adı/yolu dosya sistemine taşınmaz. Yazı tipi depo dışına açılır.
    kok = Path(os.environ.get("PANEL_FONT_ONBELLEK") or Path(tempfile.gettempdir()) / "icerik-paneli-fontlar")
    kok.mkdir(parents=True, exist_ok=True)
    yol = kok / (hashlib.sha256(ham).hexdigest() + uzanti)
    if not yol.exists() or hashlib.sha256(yol.read_bytes()).digest() != hashlib.sha256(ham).digest():
        fd, gecici = tempfile.mkstemp(prefix="font-", dir=kok)
        with os.fdopen(fd, "wb") as f:
            f.write(ham)
            f.flush()
            os.fsync(f.fileno())
        os.replace(gecici, yol)
    return str(yol)
