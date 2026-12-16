"""YouTube açıklama sınırı: panel (sunucu) ile bilgisayardaki `tools/klip_duzenle.py` aynı kuralı buradan alır.

YouTube açıklaması hem karakter hem bayt (UTF-8) sınırına bakar; Kiril/Türkçe/emoji harfleri birden çok bayttır."""
from __future__ import annotations

import re

YT_ACIKLAMA_KARAKTER = 4900
YT_ACIKLAMA_BAYT = 5000


def yt_aciklama_hatasi(metin: str) -> str | None:
    """Paylaşılacak tam YouTube açıklaması sınırı aşıyorsa sade Türkçe hata, yoksa None."""
    k, b = len(metin), len(metin.encode("utf-8"))
    if k <= YT_ACIKLAMA_KARAKTER and b <= YT_ACIKLAMA_BAYT:
        return None
    return (f"YouTube açıklaması çok uzun (şu an {k} karakter, {b} bayt; sınır {YT_ACIKLAMA_KARAKTER} karakter / "
            f"{YT_ACIKLAMA_BAYT} bayt).")


def yt_aciklama_ust_siniri(aciklama: str, etiket_ham: str, tur: str = "klip") -> str:
    """Panelin elindeki ham alanlardan paylaşılacak açıklamanın en uzun hâli (klip_duzenle.sayilar ile aynı birleştirme;
    emoji silme ve etiket ayıklama yalnız kısaltır, bu yüzden burada geçen metin bilgisayarda da geçer)."""
    etiketler = " ".join("#" + p.lstrip("#") for p in re.split(r"[\s,;]+", etiket_ham or "") if p.strip("#"))
    metin = "\n\n".join(p for p in (aciklama, etiketler) if p)
    if tur == "klip":
        metin = (metin + " #Shorts").strip()
    return re.sub(r"[<>]", "", metin)
