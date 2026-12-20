"""YouTube açıklama sınırı: panel (sunucu) ile bilgisayardaki `tools/klip_duzenle.py` aynı kuralı buradan alır.

YouTube açıklaması hem karakter hem bayt (UTF-8) sınırına bakar; Kiril/Türkçe/emoji harfleri birden çok bayttır."""
from __future__ import annotations

import re
from datetime import datetime, timezone


def yayin_sirasi(kayit):
    """Sırasız eski kayıtlar önce, kendi aralarında zamana göre. Eşitlikte geri alma güvenli değildir."""
    if not isinstance(kayit, dict):
        return (0, float("-inf"))
    sira = kayit.get("sira")
    if type(sira) is int and sira > 0:
        return (sira, 0)
    z = kayit.get("zaman")
    try:
        z = z if isinstance(z, datetime) else datetime.fromisoformat(str(z).replace("Z", "+00:00"))
        return (0, (z if z.tzinfo else z.replace(tzinfo=timezone.utc)).timestamp())
    except (ValueError, OSError, OverflowError):
        return (0, float("-inf"))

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


# --- E1: yayındaki ctrl-agame YouTube videosunun başlık/açıklama/etiket düzenlemesi --------------------------
# Panel önizlemesi ve iş akışı (tools/yayin_duzenle.py) aynı kuralı ve aynı özeti buradan alır.

YT_BASLIK_KARAKTER = 100
YT_ETIKET_TOPLAM = 500
YT_DUZENLENEN_ALANLAR = ("baslik", "aciklama", "etiketler")


def yt_baslik_hatasi(baslik: str) -> str | None:
    b = str(baslik or "")
    if not b.strip():
        return "Başlık boş olamaz."
    if "\n" in b or "\r" in b:
        return "Başlık tek satır olmalı."
    if re.search(r"[<>]", b):
        return "Başlıkta < ve > işaretleri kullanılamaz (YouTube kabul etmiyor)."
    if len(b) > YT_BASLIK_KARAKTER:
        return f"Başlık çok uzun (şu an {len(b)} karakter; sınır {YT_BASLIK_KARAKTER})."
    return None


def yt_etiketleri_coz(ham: str) -> list[str]:
    """Virgül/satırla ayrılmış etiketler: boşluk ve baştaki # atılır, boşlar ve (büyük/küçük harf farkıyla) tekrarlar düşer."""
    out, gorulen = [], set()
    for p in re.split(r"[,\n\r]+", str(ham or "")):
        p = p.strip().lstrip("#").strip()
        if p and p.casefold() not in gorulen:
            gorulen.add(p.casefold())
            out.append(p)
    return out


def yt_etiket_hatasi(etiketler: list[str]) -> str | None:
    """YouTube etiket toplamını şöyle sayar: her etiketin harfleri, boşluklu etikette +2 (tırnak), aradaki virgüller."""
    if any(re.search(r"[<>]", str(e)) for e in etiketler):
        return "Etiketlerde < ve > işaretleri kullanılamaz."
    toplam = sum(len(e) + (2 if " " in e else 0) for e in etiketler) + max(len(etiketler) - 1, 0)
    if toplam > YT_ETIKET_TOPLAM:
        return f"Etiketler çok uzun (toplam {toplam} karakter; sınır {YT_ETIKET_TOPLAM}). Birkaç etiketi silin."
    return None


def yt_metin_hatalari(alanlar: dict) -> list[str]:
    h = []
    if set(alanlar) - set(YT_DUZENLENEN_ALANLAR):
        h.append("Yalnız başlık, açıklama ve etiketler düzenlenebilir.")
    if "baslik" in alanlar:
        e = yt_baslik_hatasi(alanlar["baslik"])
        if e:
            h.append(e)
    if "aciklama" in alanlar:
        a = str(alanlar["aciklama"] or "")
        e = ("Açıklamada < ve > işaretleri kullanılamaz (YouTube kabul etmiyor)." if re.search(r"[<>]", a)
             else yt_aciklama_hatasi(a))
        if e:
            h.append(e)
    if "etiketler" in alanlar:
        et = alanlar["etiketler"]
        e = (yt_etiket_hatasi(et) if isinstance(et, list) and all(isinstance(x, str) for x in et)
             else "Etiketler liste olmalı.")
        if e:
            h.append(e)
    return h


def _kanon_metin(s) -> str:
    import unicodedata
    return unicodedata.normalize("NFC", str(s or "")).replace("\r\n", "\n").replace("\r", "\n").strip()


def yt_alan_kanon(alanlar: dict) -> dict:
    """Karşılaştırma biçimi: NFC, tek tip satır sonu, kenar boşluğu yok; etiket sırası korunur."""
    out = {}
    for k, v in alanlar.items():
        out[k] = [_kanon_metin(x) for x in (v or [])] if k == "etiketler" else _kanon_metin(v)
    return out


def yt_alan_ozeti(alanlar: dict) -> str:
    """Düzenlenen alanların özeti: eşzamanlı düzenleme ve geri almada 'bu arada değişti mi' sorusunu cevaplar."""
    import hashlib
    import json
    return hashlib.sha256(json.dumps(yt_alan_kanon(alanlar), ensure_ascii=False, sort_keys=True)
                          .encode("utf-8")).hexdigest()


def sira_bozuk(kayit) -> bool:
    """`sira` alanı var ama pozitif tam sayı değil (None, "5", True, eksi): işlem sırası bilinemez."""
    return isinstance(kayit, dict) and "sira" in kayit and not (type(kayit["sira"]) is int and kayit["sira"] > 0)


def yayin_geri_engeli(sonuclar, hedef, kimlik, oge, simdiki=None):
    """Panel ve yürütücü aynı defterden karar verir. Çöken işte video yerine öğe bilgisi kalır."""
    s = (sonuclar or {}).get(hedef)
    y = s.get("yayin") if isinstance(s, dict) else None
    if not (isinstance(y, dict) and s.get("durum") == "tamam" and s.get("oge") == oge
            and y.get("islem") == "guncelle" and y.get("yazildi") is True and y.get("kimlik") == kimlik
            and isinstance(y.get("onceki"), dict) and isinstance(y.get("sonraki"), dict)
            and set(y["onceki"]) == set(y["sonraki"]) and set(y["onceki"])
            and set(y["onceki"]) <= {"baslik", "aciklama", "etiketler"}):
        return "Geri alınacak düzenleme bulunamadı ya da tamamlanmamış. Hiçbir şey değiştirilmedi."
    hedef_sira = yayin_sirasi(s)
    for sid, diger in sonuclar.items():
        if sid in (hedef, simdiki) or not isinstance(diger, dict):
            continue
        dy = diger.get("yayin") if isinstance(diger.get("yayin"), dict) else {}
        ayni = dy.get("kimlik") == kimlik or (
            not dy.get("kimlik") and diger.get("oge") == oge
            and diger.get("ad") == "youtube" and diger.get("dil") == "tr")
        engel = diger.get("durum") in ("elle_bak", "isleniyor") or (
            diger.get("durum") == "tamam" and dy.get("yazildi") is True)
        sira = yayin_sirasi(diger)
        bilinmez = sira_bozuk(diger) or sira_bozuk(s)
        if not (ayni and engel and (bilinmez or sira >= hedef_sira
                                    or (not hedef_sira[0] and sira[1] == float("-inf")))):
            continue
        if bilinmez and not sira >= hedef_sira:
            return ("Bu videonun işlem kayıtlarından birinin sırası okunamıyor; hangi işlemin önce yapıldığı "
                    "bilinmiyor. Eski düzenleme geri alınamaz. Videoyu YouTube Studio'dan kontrol edin.")
        if dy.get("kimlik") == kimlik:
            return ("Bu düzenlemeden sonra aynı videoya başarılı ya da sonucu belirsiz bir işlem yapıldı. "
                    "Eski düzenleme geri alınamaz. Videoyu YouTube Studio'dan kontrol edin.")
        return ("Bu düzenlemeden sonra aynı içeriğin Türkçe YouTube videolarından birine (kısa ya da uzun) "
                "başarılı ya da sonucu belirsiz bir işlem yapıldı; kayıtta hangi video olduğu yazmıyor. "
                "Eski düzenleme güvenle geri alınamaz. Her iki videoyu da YouTube Studio'dan kontrol edin.")
    return None
