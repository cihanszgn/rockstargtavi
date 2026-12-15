"""Biçim koruyan JSON yazımı.

Panelin düzenlediği dosyalar (sosyal/ayarlar.json, otomasyon/kaynaklar.json) elle biçimlenmiş:
1 boşluk girinti, bazı sözlükler tek satırda, kaynaklar tek satırlık sıkı nesneler. `json.dumps`
bütün dosyayı yeniden biçimler ve her kayıtta yüzlerce satırlık fark üretir. Bu modül özgün metni
konumlarıyla okur; değeri değişmeyen her parçayı harfi harfine korur, değişen parçayı da çevresindeki
biçimle (girinti, tek satır / çok satır, ayraç boşlukları) yeniden yazar. Böylece bir ayar değişince
fark tek satır olur.

Yalnız standart kitaplık kullanır (sunucudaki yazıcı da aynı dosyayı içe aktarır).
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field

_DEC = json.JSONDecoder()
_BOS = " \t\r\n"


@dataclass
class Dugum:
    tur: str                    # "obj" | "arr" | "deger"
    bas: int
    son: int
    deger: object = None
    anahtarlar: dict = field(default_factory=dict)   # obj: anahtar -> Dugum
    ogeler: list = field(default_factory=list)       # arr: [Dugum]


def _bosluk(s: str, i: int) -> int:
    while i < len(s) and s[i] in _BOS:
        i += 1
    return i


def _coz(s: str, i: int) -> Dugum:
    i = _bosluk(s, i)
    if i >= len(s):
        raise ValueError("beklenmeyen dosya sonu")
    c = s[i]
    if c == "{":
        d = Dugum("obj", i, i)
        j = _bosluk(s, i + 1)
        sozluk = {}
        if s[j] == "}":
            d.son, d.deger = j + 1, sozluk
            return d
        while True:
            j = _bosluk(s, j)
            anahtar, j = json.decoder.scanstring(s, j + 1)
            j = _bosluk(s, j)
            if s[j] != ":":
                raise ValueError(f"':' bekleniyordu ({j})")
            alt = _coz(s, j + 1)
            d.anahtarlar[anahtar] = alt
            sozluk[anahtar] = alt.deger
            j = _bosluk(s, alt.son)
            if s[j] == ",":
                j += 1
                continue
            if s[j] == "}":
                d.son, d.deger = j + 1, sozluk
                return d
            raise ValueError(f"',' ya da '}}' bekleniyordu ({j})")
    if c == "[":
        d = Dugum("arr", i, i)
        j = _bosluk(s, i + 1)
        liste = []
        if s[j] == "]":
            d.son, d.deger = j + 1, liste
            return d
        while True:
            alt = _coz(s, j)
            d.ogeler.append(alt)
            liste.append(alt.deger)
            j = _bosluk(s, alt.son)
            if s[j] == ",":
                j += 1
                continue
            if s[j] == "]":
                d.son, d.deger = j + 1, liste
                return d
            raise ValueError(f"',' ya da ']' bekleniyordu ({j})")
    deger, son = _DEC.raw_decode(s, i)
    return Dugum("deger", i, son, deger)


def coz(metin: str) -> Dugum:
    """Metni konumlu ağaç olarak okur. Sonuç `json.loads` ile aynı değeri taşır."""
    if metin.startswith("﻿"):
        raise ValueError("dosya BOM ile başlıyor")
    d = _coz(metin, 0)
    if _bosluk(metin, d.son) != len(metin):
        raise ValueError("JSON sonrasında fazladan metin var")
    return d


def ayni(a, b) -> bool:
    """Tür duyarlı eşitlik (1 ile True, 2 ile 2.0 aynı sayılmaz)."""
    if type(a) is not type(b):
        return False
    if isinstance(a, dict):
        return list(a) == list(b) and all(ayni(a[k], b[k]) for k in a)
    if isinstance(a, list):
        return len(a) == len(b) and all(ayni(x, y) for x, y in zip(a, b))
    return a == b


@dataclass
class _Bicim:
    cok_satir: bool
    oge_ayrac: str = ", "       # tek satırda öğeler arası
    anahtar_ayrac: str = ": "   # tek satırda anahtar: değer


def _bicim_bul(metin: str, d: Dugum) -> _Bicim | None:
    """Var olan kabın biçimi; boş kapta (karar verilemez) None."""
    if d.tur == "obj" and not d.anahtarlar or d.tur == "arr" and not d.ogeler:
        return None
    parca = metin[d.bas:d.son]
    if "\n" in parca:
        return _Bicim(True)
    # tek satır: ilk iki öğe arasındaki ayraç ve ilk anahtar ayracı
    if d.tur == "obj":
        dugumler = list(d.anahtarlar.values())
        ilk = dugumler[0]
        k = metin.rfind(":", d.bas, ilk.bas)
        anahtar_ayrac = metin[k:ilk.bas]
    else:
        dugumler = d.ogeler
        anahtar_ayrac = ": "
    oge_ayrac = ", "
    if len(dugumler) > 1:
        oge_ayrac = metin[dugumler[0].son:_ayrac_son(metin, dugumler[0].son, dugumler[1].bas)]
    return _Bicim(False, oge_ayrac if oge_ayrac.startswith(",") else ", ", anahtar_ayrac or ": ")


def _ayrac_son(metin: str, bas: int, son: int) -> int:
    """`dugum.son` ile sonraki anahtarın / öğenin başı arasındaki ',' + boşluk parçasının sonu."""
    k = metin.find(",", bas, son)
    if k < 0:
        return bas
    j = k + 1
    while j < son and metin[j] in " \t":
        j += 1
    return j


def _skaler(v) -> str:
    return json.dumps(v, ensure_ascii=False)


def _girinti_bul(metin: str) -> str:
    for satir in metin.splitlines()[1:]:
        dolu = satir.lstrip(" \t")
        if dolu and dolu != satir:
            return satir[: len(satir) - len(dolu)]
    return " "


class _Yazici:
    def __init__(self, metin: str, girinti: str):
        self.m = metin
        self.g = girinti

    def yaz(self, d: Dugum | None, v, duzey: int, ust: _Bicim | None, kardes: Dugum | None) -> str:
        if d is not None and ayni(d.deger, v):
            return self.m[d.bas:d.son]
        if not isinstance(v, (dict, list)):
            return _skaler(v)
        if not v:
            return "{}" if isinstance(v, dict) else "[]"
        tur = "obj" if isinstance(v, dict) else "arr"
        bicim = None
        if d is not None and d.tur == tur:
            bicim = _bicim_bul(self.m, d)
        if bicim is None and kardes is not None and kardes.tur == tur:
            bicim = _bicim_bul(self.m, kardes)
        if bicim is None:
            bicim = _Bicim(True) if (ust is None or ust.cok_satir) else ust
        eski = d if d is not None and d.tur == tur else None
        if not bicim.cok_satir:
            return self._tek_satir(eski, v, bicim)
        ic = self.g * (duzey + 1)
        parcalar = []
        if tur == "obj":
            kardesler = list(eski.anahtarlar.values()) if eski else []
            for k, alt in v.items():
                ad = eski.anahtarlar.get(k) if eski else None
                kd = _kardes_sec(kardesler, alt)
                parcalar.append(f"{ic}{_skaler(k)}: {self.yaz(ad, alt, duzey + 1, bicim, kd)}")
            return "{\n" + ",\n".join(parcalar) + "\n" + self.g * duzey + "}"
        kardesler = eski.ogeler if eski else []
        for n, alt in enumerate(v):
            ad = _oge_eslestir(eski, alt, n)
            kd = _kardes_sec(kardesler, alt)
            parcalar.append(f"{ic}{self.yaz(ad, alt, duzey + 1, bicim, kd)}")
        return "[\n" + ",\n".join(parcalar) + "\n" + self.g * duzey + "]"

    def _tek_satir(self, d: Dugum | None, v, b: _Bicim) -> str:
        if isinstance(v, dict):
            kardesler = list(d.anahtarlar.values()) if d else []
            ic = [f"{_skaler(k)}{b.anahtar_ayrac}{self._ic(d.anahtarlar.get(k) if d else None, x, b, kardesler)}"
                  for k, x in v.items()]
            return "{" + b.oge_ayrac.join(ic) + "}"
        kardesler = d.ogeler if d else []
        ic = [self._ic(_oge_eslestir(d, x, n), x, b, kardesler) for n, x in enumerate(v)]
        return "[" + b.oge_ayrac.join(ic) + "]"

    def _ic(self, d: Dugum | None, v, b: _Bicim, kardesler: list) -> str:
        if d is not None and ayni(d.deger, v):
            return self.m[d.bas:d.son]
        if not isinstance(v, (dict, list)) or not v:
            return self.yaz(None, v, 0, b, None)
        kd = _kardes_sec(kardesler, v)
        alt = _bicim_bul(self.m, d) if d is not None and d.tur == ("obj" if isinstance(v, dict) else "arr") else None
        if alt is None and kd is not None:
            alt = _bicim_bul(self.m, kd)
        if alt is None or alt.cok_satir:
            alt = b
        return self._tek_satir(d if d is not None and d.tur == ("obj" if isinstance(v, dict) else "arr") else None, v, alt)


def _kardes_sec(kardesler: list, v) -> Dugum | None:
    tur = "obj" if isinstance(v, dict) else "arr" if isinstance(v, list) else None
    if tur is None:
        return None
    for k in kardesler:
        if k.tur == tur and (k.anahtarlar or k.ogeler):
            return k
    return None


def _oge_eslestir(d: Dugum | None, v, n: int) -> Dugum | None:
    """Liste öğesini eski düğümle eşleştir: kimlikli sözlükte `id` ile, yoksa sırayla."""
    if d is None:
        return None
    if isinstance(v, dict) and "id" in v:
        for o in d.ogeler:
            if isinstance(o.deger, dict) and o.deger.get("id") == v["id"]:
                return o
        return None
    return d.ogeler[n] if n < len(d.ogeler) else None


def yaz(eski_metin: str, yeni_deger) -> str:
    """`yeni_deger`i `eski_metin`in biçimini koruyarak yazar. Sonuç `json.loads` ile `yeni_deger` olur."""
    kok = coz(eski_metin)
    yz = _Yazici(eski_metin, _girinti_bul(eski_metin))
    govde = yz.yaz(kok, yeni_deger, 0, None, None)
    bas = eski_metin[:kok.bas]
    son = eski_metin[kok.son:]
    sonuc = bas + govde + son
    if not ayni(json.loads(sonuc), yeni_deger):     # güvenlik ağı: asla bozuk/farklı dosya yazma
        raise ValueError("biçim koruyan yazım doğrulanamadı")
    return sonuc


def yeni_dosya(deger) -> str:
    return json.dumps(deger, ensure_ascii=False, indent=1) + "\n"
