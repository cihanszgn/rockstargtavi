#!/usr/bin/env python3
"""Haber videosu: senaryo doğrulama, seslendirme, kelime zamanlama, Hyperframes (varsayılan) ya da Remotion render ve manifest.

Komutlar:
  py tools/video_uret.py dogrula --id ID --dil tr
  py tools/video_uret.py uret --id ID --dil tr [--ses azure|edge] [--yukle] [--zorla]
                              [--motor hyperframes|remotion] [--onizleme KLASOR [--tema PAKET]]
  py tools/video_uret.py bekleyenler [--dil tr] [--gunluk]

Senaryo `video/senaryo/<haber id>-<dil>.json`, çıktı `video/cikti/` (git dışı), manifest `data/videolar.json`.
Senaryo metni yalnız veridir: kod olarak değerlendirilmez, kabuğa verilmez; alt süreçlere liste argümanı ve
dosya olarak gider. Seslendirme servisine yalnız haberin herkese açık anlatım metni gider. Kelime sınırı göndermeyen
seslerde (MAI) zamanlar üretilen sesin kendisinden Azure konuşma tanımayla ölçülür; tanımaya yalnız o ses gider.
"""
from __future__ import annotations

import argparse
import copy
import difflib
import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit

import video_gemini
import video_hf

ROOT = Path(__file__).resolve().parents[1]
ICERIK = ROOT / "data" / "icerik.json"
MANIFEST = ROOT / "data" / "videolar.json"
AYARLAR = ROOT / "sosyal" / "ayarlar.json"
VIDEO = ROOT / "video"
SENARYO = VIDEO / "senaryo"
CIKTI = VIDEO / "cikti"
GECICI = VIDEO / "tmp"
DUZEN_YOLU = VIDEO / "src" / "olcu" / "duzen.json"
GENISLIK_YOLU = VIDEO / "src" / "olcu" / "genislik.json"
YARDIMCI = Path(__file__).with_name("video_ses_yardimci.py")
REMOTION_CLI = VIDEO / "node_modules" / "@remotion" / "cli" / "remotion-cli.js"

SABLON_SURUMU = 5
# 2. sürümde şablonların görünüşü, 3. sürümde kapak resmi, 4. sürümde güvenli alanlar (platform arayüzünün altında
# yazı kalmaz) değişti; 5. sürümde video motoru Hyperframes oldu ve habere özel tema geldi (senaryoya isteğe bağlı
# "tema" alanı eklendi). Senaryo verisi aynı kaldı: eski sürümle yazılmış senaryolar da okunur.
OKUNAN_SURUMLER = (1, 2, 3, 4, 5)
TABAN = "https://medya.ctrl-agame.com/v/"
TZ = timezone(timedelta(hours=3))
EN_KISA, EN_UZUN = 15.0, 80.0
KELIME_ALT, KELIME_UST = 35, 65  # Türkçe (sondan eklemeli: az kelime, çok harf; hedef 20–35 sn kısa dikey video)
# en/es/fr aynı sürede ~1,5 kat kelime söyler; uyarı eşiği dile göre
# de/nl/zh: Remotion günlerinden kalan ölçü yok; en/es/fr ile aynı (zh boşluksuz yazılır: kelime sayısı güvenilmez).
KELIME_ARALIGI = {"tr": (35, 65), "en": (55, 95), "es": (55, 95), "fr": (55, 95), "de": (50, 85), "nl": (55, 95),
                  "zh": (1, 240)}
KANCA_KELIME_UST = {"tr": 18, "en": 24, "es": 24, "fr": 24, "de": 22, "nl": 24, "zh": 60}
HEDEF_SURE_UST = 40.0
ONDEN = 0.25      # sahne görüntüsü sesten biraz önce gelir
KUYRUK = 0.7      # son sözden sonra kapanış için kalan süre
# Kapak resmi (site oynatıcısının posteri, Reels kapağı, YouTube küçük resmi) başlık sahnesinin bir karesidir. Süreler
# video/src ile aynı: sabit girişler (pencere, marka şeridi, çipler, tuşlar, kehribar şerit, alt kart) en geç 1 sn'de
# biter; başlık kelimesi söylendikten 0.25 sn sonra yerine oturur, eşleşmeyen son kelimeler son sözden en çok 0.3 sn
# sonraya yayılır; vurgu kutusu kelime başına 0.07 sn gecikmeyle 0.16 sn'de dolar; kamera sahne sonundan önceki
# 0.6 sn'de bütün başlığı gösterir; pencere sahne sonunda kaymaya başlar, kapak ondan en az 0.1 sn önce alınır.
KAPAK_GIRIS, KAPAK_SOZ, KAPAK_IZ = 1.0, 0.25, 0.3
KAPAK_VURGU, KAPAK_VURGU_ARA = 0.16, 0.07
KAPAK_KAMERA, KAPAK_PAY = 0.6, 0.1
HIZ = "+0%"
DURAK_DB, DURAK_SN = -40, 0.15  # konuşma arası sayılan sessizlik: bu düzeyin altında, en az bu kadar süren
WHISPER_PAKETI = "faster-whisper==1.2.1"   # klon ve Gemini sesinin kelime zamanları için yerel tanıma (Azure'suz)
SES_PAKETLERI = {"edge": "edge-tts==7.3.1", "azure": "azure-cognitiveservices-speech==1.53.1",
                 "gemini": WHISPER_PAKETI}  # Gemini'nin sesi paketsiz gelir, yalnız kelime zamanı ölçülür
VARSAYILAN_KONUSMACI = {"tr": "tr-TR-AhmetNeural", "en": "en-US-AndrewNeural",
                        "fr": "fr-FR-HenriNeural", "es": "es-ES-AlvaroNeural", "de": "de-DE-ChristophNeural",
                        "nl": "nl-NL-MaartenNeural", "zh": "zh-CN-YunxiNeural"}
SABLONLAR = ("baslik", "kaynak", "maddeler", "yama_fark", "tarih", "fiyat", "platform", "kapanis")
SIMGELER = ("haber", "guncelleme", "indirim", "ucretsiz", "cikis", "kaynak", "liste", "yama", "takvim",
            "fiyat", "platform", "site")
HAREKETLER = ("zipla", "bas", "tara", "bekle")
TURLER = ("haber", "guncelleme", "indirim", "ucretsiz", "cikis")
TUR_ETIKET = {
    "tr": {"haber": "HABER", "guncelleme": "GÜNCELLEME", "indirim": "İNDİRİM", "ucretsiz": "ÜCRETSİZ", "cikis": "ÇIKIŞ"},
    "en": {"haber": "NEWS", "guncelleme": "UPDATE", "indirim": "DEAL", "ucretsiz": "FREE", "cikis": "RELEASE"},
    "fr": {"haber": "ACTU", "guncelleme": "MISE À JOUR", "indirim": "PROMO", "ucretsiz": "GRATUIT", "cikis": "SORTIE"},
    "es": {"haber": "NOTICIA", "guncelleme": "ACTUALIZACIÓN", "indirim": "OFERTA", "ucretsiz": "GRATIS",
           "cikis": "LANZAMIENTO"},
    "de": {"haber": "NEWS", "guncelleme": "UPDATE", "indirim": "ANGEBOT", "ucretsiz": "GRATIS", "cikis": "RELEASE"},
    "nl": {"haber": "NIEUWS", "guncelleme": "UPDATE", "indirim": "AANBIEDING", "ucretsiz": "GRATIS", "cikis": "RELEASE"},
    "zh": {"haber": "资讯", "guncelleme": "更新", "indirim": "折扣", "ucretsiz": "免费", "cikis": "发售"},
}
AYLAR = {
    "tr": ["ocak", "şubat", "mart", "nisan", "mayıs", "haziran", "temmuz", "ağustos", "eylül", "ekim", "kasım", "aralık"],
    "en": ["january", "february", "march", "april", "may", "june", "july", "august", "september", "october",
           "november", "december"],
    "fr": ["janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre", "octobre",
           "novembre", "décembre"],
    "es": ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre",
           "noviembre", "diciembre"],
    "de": ["januar", "februar", "märz", "april", "mai", "juni", "juli", "august", "september", "oktober", "november",
           "dezember"],
    "nl": ["januari", "februari", "maart", "april", "mei", "juni", "juli", "augustus", "september", "oktober",
           "november", "december"],
    "zh": ["1月", "2月", "3月", "4月", "5月", "6月", "7月", "8月", "9月", "10月", "11月", "12月"],
}
HAFTA = {"tr": "PSÇPCCP", "en": "MTWTFSS", "fr": "LMMJVSD", "es": "LMXJVSD", "de": "MDMDFSS", "nl": "MDWDVZZ",
         "zh": "一二三四五六日"}
KAYNAK_ETIKET = {"tr": "RESMÎ KAYNAK", "en": "OFFICIAL SOURCE", "fr": "SOURCE OFFICIELLE", "es": "FUENTE OFICIAL",
                 "de": "OFFIZIELLE QUELLE", "nl": "OFFICIËLE BRON", "zh": "官方来源"}
SAYI = re.compile(r"\d+(?:[.,]\d+)*")
# Haber metninde sayı yazıyla geçiyorsa ("ilk üç bölüm") rakam da kanıtlanmış sayılır.
# Yalnız belirsiz olmayan sözcükler: "bir", "one", "un", "on" gibi sıradan kelimeler sayıya dönüştürülmez.
SAYI_KELIMELERI = {
    "tr": {"iki": 2, "üç": 3, "dört": 4, "beş": 5, "altı": 6, "yedi": 7, "sekiz": 8, "dokuz": 9},
    "en": {"two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10},
    "fr": {"deux": 2, "trois": 3, "quatre": 4, "cinq": 5, "six": 6, "sept": 7, "huit": 8, "neuf": 9, "dix": 10},
    "es": {"dos": 2, "tres": 3, "cuatro": 4, "cinco": 5, "seis": 6, "siete": 7, "ocho": 8, "nueve": 9, "diez": 10},
}
NOKTALAMA = "\"'“”‘’()[]{}.,;:!?…«»"
KESMELER = ("'", "’")
CUMLE_SONU = ".!?…:;"
# Dile özel metin kuralları tek yerde. Altyazı parçası "bagli_son" kelimeleriyle bitmez (sonraki kelimeye bağlılar),
# "bagli_bas" eklerle başlamaz (öncekine bağlılar). "elision": kelime başına yapışan kesmeli ön ekler (Fransızca l'opération).
# "kapanis": son sahnenin kapanış cümlesi şablonu; site adı her dilde söylenir, web adresi seslendirilmez.
# Türkçe kümesi eskiden dilden bağımsız birleşim olarak kullanıldı (oyun adlarındaki "The", "of" dahil); aynen korunur.
SITE_ADI = "Control A Game"
DIL_KURALI = {
    "tr": {
        "bagli_son": frozenset("ve veya ile ya ama fakat ancak hem en bu şu o bir her çok daha "
                               "the a an and or of to in on for with at by "
                               "le la les un une des et ou du au el los las y del con".split()),
        "bagli_bas": frozenset("de da ki mi mı mu mü".split()),
        "elision": (),
        "kapanis": "Tamamı sitemizde, Control A Game'de.",
    },
    "en": {
        "bagli_son": frozenset("the a an and or but nor of to in on for with at by from as into than that this these "
                               "those its their our your his her my is are was were will be".split()),
        "bagli_bas": frozenset(),
        "elision": (),
        "kapanis": "Read the full story on our site, Control A Game.",
    },
    "es": {
        "bagli_son": frozenset("el la los las un una unos unas y e o u de del al a en con por para sin que se su sus "
                               "lo les mi sobre entre hasta desde como".split()),
        "bagli_bas": frozenset(),
        "elision": (),
        "kapanis": "Todos los detalles en nuestra web, Control A Game.",
    },
    "fr": {
        "bagli_son": frozenset("le la les un une des et ou du de au aux en à sur dans pour par avec sans que qui ce "
                               "cet cette ces son sa ses leur leurs mon ma mes ne se sous chez entre vers".split()),
        "bagli_bas": frozenset(),
        # d', l', qu' ... kelime başına yapışır ve ayrı okunmaz: "l'opération" tek sözlü birimdir.
        "elision": ("qu", "jusqu", "lorsqu", "puisqu", "d", "l", "j", "n", "s", "c", "m", "t"),
        "kapanis": "Tout est sur notre site, Control A Game.",
    },
    "de": {
        "bagli_son": frozenset("der die das den dem des ein eine einen einem einer und oder aber von zu in auf für mit "
                               "bei nach aus an als wie".split()),
        "bagli_bas": frozenset(),
        "elision": (),
        "kapanis": "Alles auf unserer Seite, Control A Game.",
    },
    "nl": {
        "bagli_son": frozenset("de het een en of maar van te in op voor met bij naar uit aan als dan dat deze die".split()),
        "bagli_bas": frozenset(),
        "elision": (),
        "kapanis": "Alles op onze site, Control A Game.",
    },
    "zh": {
        "bagli_son": frozenset(),
        "bagli_bas": frozenset(),
        "elision": (),
        "kapanis": "全部内容请访问我们的网站 Control A Game。",
    },
}
BAGLI_SON = DIL_KURALI["tr"]["bagli_son"]
BAGLI_BAS = DIL_KURALI["tr"]["bagli_bas"]


def dil_kurali(dil: str | None) -> dict:
    """Dilin kural tablosu; dil yoksa/tanınmıyorsa Türkçe satırı (eski davranış: dilden bağımsız birleşim)."""
    return DIL_KURALI.get(dil or "", DIL_KURALI["tr"])


def kapanis_cumlesi(dil: str) -> str:
    """Kapanış sahnesi için örnek cümle (site adı söylenir, web adresi yok); senaryo yazarken şablon."""
    return dil_kurali(dil)["kapanis"]


def site_adi_var(metin: str) -> bool:
    return _norm(SITE_ADI) in _norm(metin)


KIRILMAZ = 100.0
KIMLIK = re.compile(r"^[a-z0-9][a-z0-9-]{2,150}$")
DIL = re.compile(r"^[a-z]{2}$")
# Neural sesler "tr-TR-AhmetNeural", MAI sesleri "tr-TR-Aydin:MAI-Voice-2.1" biçiminde.
KONUSMACI = re.compile(r"^[a-z]{2,3}-[A-Z]{2}-[A-Za-z]+(?:Neural|:[A-Za-z][A-Za-z0-9.-]{0,40}[A-Za-z0-9])$")
HEDEF = re.compile(r"^(?:[A-Za-z0-9._-]+@)?[A-Za-z0-9._-]+:[A-Za-z0-9._/~-]*$")
# Ses adresi harf harf ya da "nokta kom" diye okur; sahibi bunu duymak istemiyor (2026-11-16). Anlatım sitenin adını söyler.
WEB_ADRESI = re.compile(r"\b[\w-]+\.(?:com|net|org|io|gg|tv|co)(?:\.[a-z]{2})?\b|\bwww\.|\bhttps?://"
                        r"|\b(?:nokta|dot|point|punto)\s+(?:com|kom|net|org)\b", re.I)

_calistir = subprocess.run  # testler sahte koşucu verir


class SenaryoHatasi(ValueError):
    """Senaryo geçersiz; mesaj tüm hataları satır satır içerir."""

    def __init__(self, hatalar: list[str]):
        super().__init__("\n".join(hatalar))
        self.hatalar = hatalar


class UretimHatasi(RuntimeError):
    pass


class SesErtelendi(UretimHatasi):
    """Seçili ses bu çalışmada alınamadı, başka sese de düşülmez: video atlanır, sonraki çalışmada yeniden denenir."""


class KlonErtelendi(SesErtelendi):
    """Klon ses (Vlk) bu çalışmada gelmedi ve yedek ses kapalı."""


# ---------------------------------------------------------------- yardımcılar

def json_oku(yol: Path):
    return json.loads(Path(yol).read_text(encoding="utf-8"))


def json_yaz(yol: Path, deger, sirali: bool = False) -> None:
    """Atomik yazım: yarım dosya bırakmaz."""
    yol = Path(yol)
    yol.parent.mkdir(parents=True, exist_ok=True)
    metin = json.dumps(deger, ensure_ascii=False, indent=1, sort_keys=sirali) + "\n"
    fd, gecici = tempfile.mkstemp(dir=yol.parent, prefix=yol.name, suffix=".tmp")
    with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
        f.write(metin)
    os.replace(gecici, yol)


def tr_upper(metin: str, dil: str = "tr") -> str:
    """Türkçe büyük harf: i→İ, ı→I (str.upper() i'yi I yapar). Zaten büyük yazılmış yabancı adlar korunur."""
    if dil in ("tr", "az"):
        metin = metin.replace("i", "İ").replace("ı", "I")
    return metin.upper()


def _bosluk(metin: str) -> str:
    return " ".join(metin.split())


_DUZEN = None
_GENISLIK = None


def duzen() -> dict:
    global _DUZEN
    if _DUZEN is None:
        _DUZEN = json_oku(DUZEN_YOLU)
    return _DUZEN


def yazi_genisligi(metin: str, punto: float, agirlik: int = 800, aralik: float = 0.0) -> float:
    """Archivo genişlik tablosuyla piksel genişlik (kerning yok sayılır, pay ile örtülür)."""
    global _GENISLIK
    if _GENISLIK is None:
        _GENISLIK = json_oku(GENISLIK_YOLU)
    harf = _GENISLIK["agirlik"][str(agirlik)]
    yok = _GENISLIK["varsayilan"]
    return punto * sum(harf.get(h, yok) + aralik for h in metin)


def satirlara_bol(metin: str, punto: float, agirlik: int, genislik: float, aralik: float = 0.0) -> list[str]:
    pay = duzen()["altyazi"]["pay"]
    satirlar, simdiki = [], ""
    for kelime in metin.split():
        aday = f"{simdiki} {kelime}" if simdiki else kelime
        if not simdiki or yazi_genisligi(aday, punto, agirlik, aralik) * pay <= genislik:
            simdiki = aday
        else:
            satirlar.append(simdiki)
            simdiki = kelime
    if simdiki:
        satirlar.append(simdiki)
    return satirlar


def _parcala(kelime: str) -> tuple[str, str, str]:
    """Kelimeyi (öndeki noktalama, gövde, arkadaki noktalama) olarak böler."""
    i, j = 0, len(kelime)
    while i < j and kelime[i] in NOKTALAMA:
        i += 1
    while j > i and kelime[j - 1] in NOKTALAMA:
        j -= 1
    return kelime[:i], kelime[i:j], kelime[j:]


def _norm(metin: str) -> str:
    return "".join(c for c in metin.casefold() if c.isalnum())


def _cumle_sonu(kelime: str, sonraki: str | None) -> bool:
    arka = _parcala(kelime)[2]
    if not any(c in CUMLE_SONU for c in arka):
        return False
    if any(c in ":;!?…" for c in arka) or sonraki is None:
        return True
    # "11. yıl" gibi sıra sayıları cümle bitirmez
    govde = _parcala(sonraki)[1]
    return not (govde[:1].islower() and _parcala(kelime)[1].isdigit())


# ---------------------------------------------------------------- doğrulama

class Denetci:
    def __init__(self, haber: dict, dil: str):
        self.hatalar: list[str] = []
        self.uyarilar: list[str] = []
        self.haber = haber
        self.dil = dil
        d = haber["diller"][dil]
        self.kaynak_metin = " ".join([d.get("baslik", ""), d.get("ozet", ""), d.get("metin", "")])
        izin = " ".join([self.kaynak_metin, haber.get("oyun", ""), haber.get("tarih", "").replace("-", " ")])
        sayilar = {m.group() for m in SAYI.finditer(izin)}
        kelimeler = SAYI_KELIMELERI.get(dil, {})
        sayilar |= {str(kelimeler[k]) for k in re.findall(r"\w+", izin.lower()) if k in kelimeler}
        # Haberde "15.000" yazıyorsa anlatımdaki "15 bin" / "1,5 milyon" aynı değerdir.
        for s in list(sayilar):
            if re.fullmatch(r"\d{1,3}(?:[.,]\d{3})+|\d+000", s):
                n = int(re.sub(r"[.,]", "", s))
                for bolen in (10 ** 3, 10 ** 6, 10 ** 9):
                    if n >= bolen and n % bolen == 0:
                        sayilar.add(str(n // bolen))
                    elif n > bolen and n % (bolen // 10) == 0:
                        sayilar.add(f"{n // bolen},{n % bolen // (bolen // 10)}")
        sayilar |= {s.lstrip("0") or "0" for s in sayilar}
        sayilar |= {s.replace(",", ".") for s in sayilar} | {s.replace(".", ",") for s in sayilar}
        self.izinli_sayilar = sayilar

    def hata(self, yol: str, mesaj: str) -> None:
        self.hatalar.append(f"{yol}: {mesaj}")

    def anahtarlar(self, d, izinli: set, yol: str) -> bool:
        if not isinstance(d, dict):
            self.hata(yol, "nesne olmalı")
            return False
        for k in sorted(set(d) - izinli):
            self.hata(f"{yol}.{k}", "bilinmeyen alan")
        return True

    def metin(self, d: dict, anahtar: str, yol: str, en_fazla: int, zorunlu: bool = True,
              alan: str | None = None, buyuk: bool = False) -> str | None:
        v = d.get(anahtar)
        y = f"{yol}.{anahtar}"
        if v is None:
            if zorunlu:
                self.hata(y, "zorunlu")
            return None
        if not isinstance(v, str) or not v.strip():
            self.hata(y, "boş olmayan metin olmalı")
            return None
        if any(ord(c) < 32 for c in v.replace("\n", " ")):
            self.hata(y, "denetim karakteri içeriyor")
            return None
        v = _bosluk(v)
        if buyuk:
            v = tr_upper(v, self.dil)
        if len(v) > en_fazla:
            self.hata(y, f"en çok {en_fazla} karakter ({len(v)})")
        self.sayi(y, v)
        if alan:
            self.sigdir(y, v, alan)
        return v

    def sayi(self, yol: str, metin: str) -> None:
        """Ekranda görünen ya da söylenen her sayı haberin kendi metninde (veya tarihinde) geçmeli."""
        for m in SAYI.finditer(metin):
            if m.group() not in self.izinli_sayilar:
                self.hata(yol, f'"{m.group()}" sayısı haber metninde yok')

    def sigdir(self, yol: str, metin: str, alan: str) -> None:
        o = duzen()["alanlar"][alan]
        aralik = o.get("aralik", 0.0)
        pay = duzen()["altyazi"]["pay"]
        for kelime in metin.split():
            if yazi_genisligi(kelime, o["punto"], o["agirlik"], aralik) * pay > o["genislik"]:
                self.hata(yol, f'"{kelime}" kelimesi alana sığmıyor')
                return
        satir = len(satirlara_bol(metin, o["punto"], o["agirlik"], o["genislik"], aralik))
        if satir > o["satir"]:
            self.hata(yol, f"{satir} satıra taşıyor (en çok {o['satir']})")

    def liste(self, d: dict, anahtar: str, yol: str, en_az: int, en_cok: int, zorunlu: bool = True) -> list:
        v = d.get(anahtar)
        if v is None:
            if zorunlu:
                self.hata(f"{yol}.{anahtar}", "zorunlu")
            return []
        if not isinstance(v, list) or not en_az <= len(v) <= en_cok:
            self.hata(f"{yol}.{anahtar}", f"{en_az}–{en_cok} ögeli liste olmalı")
            return v if isinstance(v, list) else []
        return v


def _tetik(D: Denetci, oge: dict, yol: str, kelimeler: list[str]) -> str | None:
    t = oge.get("tetik")
    if t is None:
        return None
    if not isinstance(t, str) or not t.strip():
        D.hata(f"{yol}.tetik", "metin olmalı")
        return None
    if tetik_bul(t, kelimeler) is None:
        D.hata(f"{yol}.tetik", f'"{t}" bu sahnenin anlatımında geçmiyor')
    return _bosluk(t)


def tetik_bul(tetik: str, kelimeler: list[str]) -> int | None:
    """Tetik ifadesinin anlatımda başladığı kelime sırası (büyük/küçük harf ve ek duyarsız)."""
    parca = [_norm(p) for p in tetik.split()]
    govde = [_norm(_parcala(k)[1]) for k in kelimeler]
    for i in range(len(govde) - len(parca) + 1):
        if all(govde[i + m] == parca[m] if m < len(parca) - 1 else govde[i + m].startswith(parca[m])
               for m in range(len(parca))):
            return i
    return None


def _ogeler(D: Denetci, ham: list, yol: str, kelimeler: list[str], alan: str, en_fazla: int) -> list[dict]:
    cikti = []
    for i, oge in enumerate(ham):
        y = f"{yol}[{i}]"
        if isinstance(oge, str):
            oge = {"metin": oge}
        if not D.anahtarlar(oge, {"metin", "tetik"}, y):
            continue
        cikti.append({"metin": D.metin(oge, "metin", y, en_fazla, alan=alan) or "",
                      "tetik": _tetik(D, oge, y, kelimeler)})
    return cikti


def _ay_bul(ad: str, dil: str) -> int | None:
    ad = ad.casefold()
    for d in (dil, "tr", "en", "fr", "es", "de", "nl"):
        if ad in AYLAR[d]:
            return AYLAR[d].index(ad) + 1
    return None


class _EnTarih:
    """İngilizce "Month D" eşleşmesini gün-önce eşleşmesiyle aynı alanlara (1. ve 2. gün) çevirir."""

    def __init__(self, bas: str, bit: str | None):
        self._g = {1: bas, 2: bit}

    def group(self, i: int):
        return self._g.get(i)


def tarih_coz(metin: str, haber_tarihi: str, dil: str) -> dict | None:
    """"1 Aralık", "13–16 Kasım", "1 de diciembre 2026" → gün aralığı, ay, yıl (yıl yoksa haber tarihinden)."""
    metin = metin.strip()
    m = re.fullmatch(r"(\d{1,2})(?:er)?(?:\s*[–-]\s*(\d{1,2}))?\s+(?:de\s+)?([^\W\d_]+)(?:\s+(?:de\s+)?(\d{4}))?",
                     metin, re.IGNORECASE)
    if m:
        ay_adi, yil_metni = m.group(3), m.group(4)
    else:
        # İngilizce sıra: "December 1", "November 13–16", "December 1, 2026"
        m = re.fullmatch(r"([^\W\d_]+)\s+(\d{1,2})(?:st|nd|rd|th)?(?:\s*[–-]\s*(\d{1,2})(?:st|nd|rd|th)?)?(?:,?\s+(\d{4}))?",
                         metin, re.IGNORECASE)
        if not m:
            return None
        ay_adi, yil_metni = m.group(1), m.group(4)
        m = _EnTarih(m.group(2), m.group(3))
    ay = _ay_bul(ay_adi, dil)
    if not ay:
        return None
    gun_bas = int(m.group(1))
    gun_bit = int(m.group(2) or m.group(1))
    h = date.fromisoformat(haber_tarihi)
    yil = int(yil_metni) if yil_metni else (h.year + 1 if ay < h.month else h.year)
    try:
        ilk = date(yil, ay, 1)
        date(yil, ay, gun_bit)
    except ValueError:
        return None
    if gun_bit < gun_bas:
        return None
    gun_sayisi = ((date(yil + (ay == 12), ay % 12 + 1, 1)) - ilk).days
    return {"gun_bas": gun_bas, "gun_bit": gun_bit, "ay": ay, "yil": yil, "ilk_haftagunu": ilk.weekday(),
            "gun_sayisi": gun_sayisi}


def tarih_metni(iso: str, dil: str) -> str:
    g = date.fromisoformat(iso)
    ay = AYLAR[dil][g.month - 1]
    if dil == "en":
        return tr_upper(f"{ay} {g.day}, {g.year}", dil)
    if dil == "es":
        return tr_upper(f"{g.day} de {ay} de {g.year}", dil)
    if dil == "zh":
        return f"{g.year}年{g.month}月{g.day}日"
    if dil == "de":
        return tr_upper(f"{g.day}. {ay} {g.year}", dil)
    return tr_upper(f"{g.day} {ay} {g.year}", dil)


def platform_anahtari(ad: str) -> str:
    a = ad.casefold()
    if "playstation" in a or a.startswith("ps"):
        return "ps"
    if "xbox" in a:
        return "xbox"
    if "switch" in a or "nintendo" in a:
        return "switch"
    if a in ("mobil", "mobile", "ios", "android"):
        return "mobil"
    return "pc" if a in ("pc", "windows", "steam", "mac", "linux") else "diger"


def _alan_adi(url: str) -> tuple[str, str]:
    p = urlsplit(url)
    alan = (p.hostname or "").removeprefix("www.")
    yol = p.path.rstrip("/")
    if len(yol) > 30:
        yol = yol[:29] + "…"
    return alan, yol


def _sayi_degeri(metin: str) -> float | None:
    m = SAYI.search(metin)
    if not m:
        return None
    try:
        return float(m.group().replace(".", "").replace(",", ".")) if "," in m.group() else float(m.group())
    except ValueError:
        return None


# Her şablonun veri alanları: doğrulayıcı ve modelsiz onarım aynı listeyi kullanır.
VERI_ANAHTARLARI = {
    "baslik": {"ust_etiket", "baslik", "vurgu", "tuslar"},
    "kaynak": {"kaynak", "ad", "alinti", "etiket"},
    "maddeler": {"baslik", "maddeler"},
    "yama_fark": {"baslik", "satirlar"},
    "tarih": {"etiket", "tarih", "not"},
    "fiyat": {"durum", "etiket", "bitis", "eski_fiyat", "yeni_fiyat", "indirim", "magazalar"},
    "platform": {"baslik", "platformlar", "not", "sayilar"},
    "kapanis": {"cagri", "alt"},
}


def _tuslar_denetle(D, tuslar, y: str) -> list[str]:
    """Başlık tuşları: 1–4 öge, en çok 3 karakter, sayı ve alan kuralına uyan. Hatalıysa boş liste döner."""
    if not isinstance(tuslar, list) or not 1 <= len(tuslar) <= 4 or not all(isinstance(t, str) and 0 < len(t) <= 3 for t in tuslar):
        D.hata(f"{y}.tuslar", "1–4 ögeli, en çok 3 karakterlik tuş listesi olmalı")
        tuslar = []
    tuslar = [tr_upper(t, D.dil) for t in tuslar]
    for i, t in enumerate(tuslar):
        D.sayi(f"{y}.tuslar[{i}]", t)
        D.sigdir(f"{y}.tuslar[{i}]", t, "baslik.tus")
    return tuslar


def _veri_baslik(D, v, y, kel):
    D.anahtarlar(v, VERI_ANAHTARLARI["baslik"], y)
    baslik = D.metin(v, "baslik", y, 90, alan="baslik.baslik") or ""
    vurgu = []
    for i, s in enumerate(D.liste(v, "vurgu", y, 0, 3, zorunlu=False)):
        if not isinstance(s, str) or not s.strip() or s not in baslik:
            D.hata(f"{y}.vurgu[{i}]", "başlıkta aynen geçen bir parça olmalı")
            continue
        vurgu.append({"metin": s, "tetik": s.split()[0] if tetik_bul(s.split()[0], kel) is not None else None})
    tuslar = v.get("tuslar")
    if tuslar is None:
        tuslar = [w[0] for w in D.haber.get("oyun", "").split() if w[:1].isalnum()][:4]
    tuslar = _tuslar_denetle(D, tuslar, y)
    return {"ust_etiket": D.metin(v, "ust_etiket", y, 32, alan="baslik.ust_etiket", buyuk=True) or "",
            "baslik": baslik, "vurgu": vurgu, "tuslar": tuslar}


def _veri_kaynak(D, v, y, kel):
    D.anahtarlar(v, VERI_ANAHTARLARI["kaynak"], y)
    kaynaklar = D.haber.get("kaynaklar") or []
    i = v.get("kaynak", 0)
    if not isinstance(i, int) or isinstance(i, bool) or not 0 <= i < len(kaynaklar):
        D.hata(f"{y}.kaynak", f"haberin kaynak listesinde sıra olmalı (0–{len(kaynaklar) - 1})")
        i = 0
    k = kaynaklar[i] if kaynaklar else {"url": "", "ad": ""}
    alan, yol = _alan_adi(k.get("url", ""))
    if not alan:
        D.hata(f"{y}.kaynak", "kaynağın adresi yok")
    ad = D.metin(v, "ad", y, 60, zorunlu=False, alan="kaynak.ad") or _bosluk(k.get("ad", ""))[:60]
    etiket = D.metin(v, "etiket", y, 24, zorunlu=False, alan="kaynak.etiket", buyuk=True) or KAYNAK_ETIKET.get(D.dil, "")
    return {"alan": alan, "yol": yol, "ad": ad, "etiket": etiket,
            "alinti": D.metin(v, "alinti", y, 150, alan="kaynak.alinti") or "",
            "tarih": tarih_metni(k.get("tarih") or D.haber["tarih"], D.dil)}


def _veri_maddeler(D, v, y, kel):
    D.anahtarlar(v, VERI_ANAHTARLARI["maddeler"], y)
    return {"baslik": D.metin(v, "baslik", y, 30, alan="pencere_basligi", buyuk=True) or "",
            "maddeler": _ogeler(D, D.liste(v, "maddeler", y, 2, 4), f"{y}.maddeler", kel, "maddeler.metin", 70)}


def _veri_yama_fark(D, v, y, kel):
    D.anahtarlar(v, VERI_ANAHTARLARI["yama_fark"], y)
    satirlar = []
    for i, s in enumerate(D.liste(v, "satirlar", y, 1, 3)):
        ys = f"{y}.satirlar[{i}]"
        if not D.anahtarlar(s, {"ad", "eski", "yeni", "birim", "tetik"}, ys):
            continue
        eski = D.metin(s, "eski", ys, 12, alan="yama_fark.deger") or ""
        yeni = D.metin(s, "yeni", ys, 12, alan="yama_fark.deger") or ""
        a, b = _sayi_degeri(eski), _sayi_degeri(yeni)
        yon = "ayni" if a is None or b is None or a == b else ("azalis" if b < a else "artis")
        tepe = max(a or 0, b or 0) or 1
        satirlar.append({"ad": D.metin(s, "ad", ys, 30, alan="yama_fark.ad", buyuk=True) or "", "eski": eski,
                         "yeni": yeni, "birim": D.metin(s, "birim", ys, 12, zorunlu=False, buyuk=True) or "",
                         "yon": yon, "eski_oran": round((a or 0) / tepe, 4), "yeni_oran": round((b or 0) / tepe, 4),
                         "tetik": _tetik(D, s, ys, kel)})
    return {"baslik": D.metin(v, "baslik", y, 30, alan="pencere_basligi", buyuk=True) or "", "satirlar": satirlar}


def _veri_tarih(D, v, y, kel):
    D.anahtarlar(v, VERI_ANAHTARLARI["tarih"], y)
    metin = D.metin(v, "tarih", y, 24) or ""
    cozum = tarih_coz(metin, D.haber["tarih"], D.dil) if metin else None
    if metin and not cozum:
        D.hata(f"{y}.tarih", 'gün ve ay adı olmalı ("1 Aralık", "13–16 Kasım")')
    if metin and _norm(metin.replace("–", "-")) not in _norm(D.kaynak_metin.replace("–", "-")):
        D.hata(f"{y}.tarih", f'"{metin}" haber metninde aynen geçmiyor')
    cikti = {"etiket": D.metin(v, "etiket", y, 30, alan="pencere_basligi", buyuk=True) or "",
             "not": D.metin(v, "not", y, 70, zorunlu=False, alan="tarih.not") or "",
             "hafta": list(HAFTA.get(D.dil, HAFTA["en"]))}
    if cozum:
        cikti.update(cozum)
        cikti["ay_adi"] = tr_upper(AYLAR[D.dil][cozum["ay"] - 1], D.dil)
        # yıl yalnız haberde geçiyorsa yazılır (ekrandaki her sayı kaynaktan gelir)
        cikti["yil_metin"] = str(cozum["yil"]) if str(cozum["yil"]) in D.izinli_sayilar else ""
        h = date.fromisoformat(D.haber["tarih"])
        cikti["haber_gunu"] = h.day if (h.year, h.month) == (cozum["yil"], cozum["ay"]) else 0
    return cikti


def _veri_fiyat(D, v, y, kel):
    D.anahtarlar(v, VERI_ANAHTARLARI["fiyat"], y)
    durum = v.get("durum")
    if durum not in ("ucretsiz", "indirim"):
        D.hata(f"{y}.durum", '"ucretsiz" veya "indirim" olmalı')
    magazalar = []
    for i, m in enumerate(D.liste(v, "magazalar", y, 0, 6, zorunlu=False)):
        if not isinstance(m, str):
            D.hata(f"{y}.magazalar[{i}]", "metin olmalı")
            continue
        magazalar.append(D.metin({"m": m}, "m", f"{y}.magazalar[{i}]", 24, alan="fiyat.magaza") or "")
    return {"durum": durum or "ucretsiz",
            "etiket": D.metin(v, "etiket", y, 22, alan="fiyat.etiket", buyuk=True) or "",
            "bitis": D.metin(v, "bitis", y, 30, zorunlu=False, alan="fiyat.bitis", buyuk=True) or "",
            "eski_fiyat": D.metin(v, "eski_fiyat", y, 14, zorunlu=False, alan="fiyat.fiyat") or "",
            "yeni_fiyat": D.metin(v, "yeni_fiyat", y, 14, zorunlu=False, alan="fiyat.fiyat") or "",
            "indirim": D.metin(v, "indirim", y, 8, zorunlu=False) or "", "magazalar": magazalar}


def _veri_platform(D, v, y, kel):
    D.anahtarlar(v, VERI_ANAHTARLARI["platform"], y)
    haber_pl = D.haber.get("platform") or []
    pl = v.get("platformlar", haber_pl)
    if not isinstance(pl, list) or len(pl) > 4 or any(p not in haber_pl for p in pl):
        D.hata(f"{y}.platformlar", f"haberin platform listesinden en çok 4 öge olmalı ({', '.join(haber_pl) or 'haberde yok'})")
        pl = [p for p in pl if p in haber_pl] if isinstance(pl, list) else []
    platformlar = []
    for p in pl:
        ad = p.upper()  # marka adı: Türkçe i→İ kuralı uygulanmaz (PLAYSTATION)
        D.sigdir(f"{y}.platformlar", ad, "platform.ad")
        platformlar.append({"ad": ad, "renk": platform_anahtari(p),
                            "tetik": p if tetik_bul(p, kel) is not None else None})
    sayilar = []
    for i, s in enumerate(D.liste(v, "sayilar", y, 0, 3, zorunlu=False)):
        ys = f"{y}.sayilar[{i}]"
        if not D.anahtarlar(s, {"deger", "etiket", "tetik"}, ys):
            continue
        sayilar.append({"deger": D.metin(s, "deger", ys, 8, alan="platform.deger") or "",
                        "etiket": D.metin(s, "etiket", ys, 26, alan="platform.etiket", buyuk=True) or "",
                        "tetik": _tetik(D, s, ys, kel)})
    if not platformlar and not sayilar:
        D.hata(y, "platform rozeti ya da sayı kutusu olmalı (ikisi birden boş)")
    baslik = D.metin(v, "baslik", y, 30, alan="pencere_basligi", buyuk=True) or ""
    if baslik:
        D.sigdir(f"{y}.baslik", baslik, "platform.baslik")
    return {"baslik": baslik,
            "platformlar": platformlar, "not": D.metin(v, "not", y, 110, zorunlu=False, alan="platform.not") or "",
            "sayilar": sayilar}


def _veri_kapanis(D, v, y, kel):
    D.anahtarlar(v, VERI_ANAHTARLARI["kapanis"], y)
    return {"cagri": D.metin(v, "cagri", y, 60, alan="kapanis.cagri") or "",
            "alt": D.metin(v, "alt", y, 70, zorunlu=False, alan="kapanis.alt") or "", "adres": "ctrl-agame.com"}


VERI = {"baslik": _veri_baslik, "kaynak": _veri_kaynak, "maddeler": _veri_maddeler, "yama_fark": _veri_yama_fark,
        "tarih": _veri_tarih, "fiyat": _veri_fiyat, "platform": _veri_platform, "kapanis": _veri_kapanis}


def _kisalt(metin: str, alan: str) -> str:
    """Hesaplanan başlık (oyun adı, alan adı) alana sığmazsa sondan kısaltıp … ekler."""
    o = duzen()["alanlar"][alan]
    pay = duzen()["altyazi"]["pay"]

    def sigar(m: str) -> bool:
        return yazi_genisligi(m, o["punto"], o["agirlik"], o.get("aralik", 0.0)) * pay <= o["genislik"]

    if sigar(metin):
        return metin
    kel = metin.split()
    while len(kel) > 1 and not sigar(" ".join(kel) + "…"):
        kel.pop()
    m = " ".join(kel)
    while len(m) > 1 and not sigar(m + "…"):
        m = m[:-1]
    return m.rstrip() + "…"


def _pencere(D: Denetci, sablon: str, veri: dict) -> str:
    """Uygulama penceresinin başlık çubuğundaki yazı."""
    # Platform sahnesi başlığını içerikte büyük yazar; pencerede tekrarlamamak için oyun adı.
    if sablon in ("baslik", "fiyat", "platform"):
        m = (D.haber.get("oyun") or "").upper()  # oyun adı marka: Türkçe büyütme uygulanmaz
    elif sablon == "kaynak":
        m = veri.get("alan", "")
    elif sablon == "tarih":
        m = veri.get("etiket", "")
    elif sablon == "kapanis":
        m = veri.get("adres", "")
    else:
        m = veri.get("baslik", "")
    return _kisalt(m, "pencere_basligi") if m else ""


def _alt_kart(D: Denetci, a, y: str) -> dict:
    if not D.anahtarlar(a, {"simge", "baslik", "alt"}, y):
        return {"simge": "haber", "baslik": "", "alt": "", "baslik_olcek": 1, "alt_olcek": 1}
    simge = a.get("simge")
    if simge not in SIMGELER:
        D.hata(f"{y}.simge", f"şunlardan biri olmalı: {', '.join(SIMGELER)}")
    k = duzen()["kart"]
    genislik = k["genislik"] - k["yazi_sol"] - k["yazi_sag"]
    cikti = {"simge": simge if simge in SIMGELER else "haber"}
    for ad, punto, agirlik, en_fazla in (("baslik", k["baslik_punto"], 800, 26), ("alt", k["alt_punto"], 700, 40)):
        metin = D.metin(a, ad, y, en_fazla, buyuk=True) or ""
        olcek = min(1.0, genislik / max(1.0, yazi_genisligi(metin, punto, agirlik) * duzen()["altyazi"]["pay"]))
        if olcek < k["en_kucuk_olcek"]:
            D.hata(f"{y}.{ad}", "bilgi kartına sığmıyor, kısaltın")
        cikti[ad] = metin
        cikti[f"{ad}_olcek"] = round(olcek, 3)
    return cikti


def _elision_ayir(govde: str, dil: str | None) -> tuple[str, str]:
    """Fransızca kelime başı kesmeyi ayırır: "l'Operation" → ("l'", "Operation"). Kesme yoksa ("", govde)."""
    for ek in dil_kurali(dil)["elision"]:
        for ks in KESMELER:
            if govde.casefold().startswith(ek + ks) and len(govde) > len(ek) + 1:
                return govde[:len(ek) + 1], govde[len(ek) + 1:]
    return "", govde


def okunus_uygula(kelimeler: list[str], okunus: dict, kullanilan: set | None = None,
                  dil: str | None = None) -> list[tuple[list[int], str]]:
    """Gösterilen kelimeleri sözlü birimlere çevirir: [(kelime sıraları, söylenecek metin)].
    Anahtar tam kelime(ler)le, büyük/küçük harf duyarlı eşleşir; kesmeden sonraki ek korunur (Siege'in → Siyc'in).
    Fransızcada (dil="fr") kelime başındaki kesme ön eki ayrı sayılır: anahtar "Operation" ise "l'Operation" da
    eşleşir ve ön ek korunur ("l'" + okunuş)."""
    anahtarlar = sorted(((k.split(), k, v) for k, v in okunus.items()), key=lambda x: -len(x[0]))
    birimler, i = [], 0
    while i < len(kelimeler):
        for parca, ham, deger in anahtarlar:
            n = len(parca)
            if not parca or i + n > len(kelimeler):
                continue
            govde = [_parcala(kelimeler[i + m])[1] for m in range(n)]
            on_ek = ""
            if govde[0] != parca[0]:
                on_ek, ayri = _elision_ayir(govde[0], dil)
                if on_ek:
                    govde[0] = ayri
            if govde[:-1] != parca[:-1]:
                continue
            ek = "" if govde[-1] == parca[-1] else next(
                (govde[-1][len(parca[-1]):] for ks in KESMELER if govde[-1].startswith(parca[-1] + ks)), None)
            if ek is None:
                continue
            birimler.append((list(range(i, i + n)),
                             _parcala(kelimeler[i])[0] + on_ek + deger + ek + _parcala(kelimeler[i + n - 1])[2]))
            if kullanilan is not None:
                kullanilan.add(ham)
            i += n
            break
        else:
            birimler.append(([i], kelimeler[i]))
            i += 1
    return birimler


# Sesin kendi başına yanlış okuduğu iki yazım (ölçüm 2026-11-22, deneme sesleri yazıya dökülerek): MAI sesleri
# Roma rakamını uyduruyor ("Kings III'ün" → "King Serd'ün", "XIV's" → "X category's"; tr ve en'de 9 denemenin 9'u),
# Türkçe sesler sayıya bitişik birimi her seferinde başka okuyor ("512GB" → "ce be", "gigabay", İngilizce "twelve
# gigabytes"). Sözcükle yazılınca 9 denemenin 9'u doğru okundu; bu yüzden ikisi de seslendirmeden önce çevrilir.
# Altyazı ve ekrandaki yazı değişmez: yalnız sese giden metin çevrilir.
_ROMA_DEGER = {"I": 1, "V": 5, "X": 10}
ROMA = re.compile(r"^(?=[IVX]{2,})(X{0,3})(IX|IV|V?I{0,3})$")  # 2–39; tek harf (I, V, X) ad ya da sürüm olabilir
BIRIM_OKUNUSU = {"tr": {"KB": "kilobayt", "MB": "megabayt", "GB": "gigabayt", "TB": "terabayt"}}
BIRIM = re.compile(r"^(\d+)?(KB|MB|GB|TB)$")
# İki sözcük arasındaki eğik çizgi ("Solo/Duo"): İspanyolca ses "solo barra diagonal duo" okudu (ölçüm 2026-11-22).
_EGIK = re.compile(r"(?<=[^\W\d_])/(?=[^\W\d_])")
# "GB'ye" harf okunuşuna göre yazılmış ektir; "gigabayt"a uyan ek takılır (gigabayta, gigabaytlık).
_BIRIM_EKI_TR = {"yi": "ı", "i": "ı", "ı": "ı", "ye": "a", "e": "a", "a": "a", "de": "ta", "da": "ta", "te": "ta",
                 "ta": "ta", "den": "tan", "dan": "tan", "ten": "tan", "tan": "tan", "nin": "ın", "in": "ın",
                 "ın": "ın", "lik": "lık", "lık": "lık", "li": "lı", "lı": "lı", "yle": "la", "le": "la", "la": "la"}


def roma_degeri(metin: str) -> int | None:
    """"XIV" → 14; Roma rakamı değilse (ya da tek harfse) None."""
    if not ROMA.match(metin):
        return None
    toplam = 0
    for i, c in enumerate(metin):
        d = _ROMA_DEGER[c]
        toplam += -d if i + 1 < len(metin) and _ROMA_DEGER[metin[i + 1]] > d else d
    return toplam


def _tam_sayi_oku(n: int, dil: str | None) -> str:
    oku = {"tr": sayi_oku_tr, "en": sayi_oku_en, "es": sayi_oku_es, "fr": sayi_oku_fr}.get(dil or "")
    return oku(n) if oku else str(n)


def _govde_eki(govde: str) -> tuple[str, str, str]:
    """"III'ün" → ("III", "'", "ün"); kesme yoksa (govde, "", "")."""
    for i, c in enumerate(govde):
        if c in KESMELER:
            return govde[:i], c, govde[i + 1:]
    return govde, "", ""


def yazim_oku(birimler: list[tuple[list[int], str]], dil: str | None) -> list[tuple[list[int], str]]:
    """Sözlü birimlerde sesin yanlış okuduğu yazımları sözcüğe çevirir: Roma rakamı ("III'ün" → "üç'ün",
    "XIV's" → "fourteen's") ve Türkçede sayıya bağlı birim ("512GB" → "beş yüz on iki gigabayt", "2 TB'ye" →
    "2 terabayta"); iki sözcük arasındaki eğik çizgi boşluk olur ("Solo/Duo" → "Solo Duo"). Senaryodaki `okunus` önce
    uygulanır; onun yazdığı metne dokunulmaz."""
    birim_adi = BIRIM_OKUNUSU.get(dil or "", {})
    cikti = []
    for sira, (idx, soz) in enumerate(birimler):
        if len(idx) == 1 and " " not in soz:
            on, govde, arka = _parcala(soz)
            kok, kesme, ek = _govde_eki(govde)
            deger = roma_degeri(kok)
            m = BIRIM.match(kok) if birim_adi else None
            onceki = _parcala(birimler[sira - 1][1])[1] if sira else ""
            if deger is not None:
                soz = on + _tam_sayi_oku(deger, dil) + kesme + ek + arka
            elif m and (m.group(1) or onceki[-1:].isdigit()):
                sayi = _tam_sayi_oku(int(m.group(1)), dil) + " " if m.group(1) else ""
                soz = on + sayi + birim_adi[m.group(2)] + _BIRIM_EKI_TR.get(ek, kesme + ek) + arka
            elif _EGIK.search(soz):
                soz = _EGIK.sub(" ", soz)
        cikti.append((idx, soz))
    return cikti


HARF_HIZI = {"tr": 13.0, "en": 14.5, "es": 15.0, "fr": 14.5}  # neural ses harf/sn (kaba; gerçek süreyi uret ölçer)


def tahmini_sure(sozlu: str, dil: str = "tr") -> float:
    """Kaba süre tahmini (doğrulama için; gerçek süreyi uret ölçer). Türkçe neural ses ~13 harf/sn, rakamlar uzun okunur."""
    harf = sum(1 for c in sozlu if c.isalpha())
    rakam = sum(1 for c in sozlu if c.isdigit())
    cumle = sum(1 for c in sozlu if c in ".!?:;")
    return harf / HARF_HIZI.get(dil, 13.0) + rakam * 0.32 + cumle * 0.3 + KUYRUK


RENK = re.compile(r"^#[0-9a-fA-F]{6}$")
TEMA_PALET_ANAHTARLARI = ("bg", "ana", "ana2", "vurgu")
TEMA_OGELERI = ("piksel", "gunbatimi", "keskin", "altigen")


def _tema_denetle(D: "Denetci", tema) -> dict:
    """Senaryodaki isteğe bağlı "tema": {"paket": esports|gazete|neon|kolaj, "palet": {bg|ana|ana2|vurgu: #rrggbb},
    "oge": [piksel|gunbatimi|keskin|altigen, ...]}. Yoksa tema habere göre kendiliğinden seçilir; eski senaryolar geçerli."""
    if tema is None:
        return {}
    if not isinstance(tema, dict) or not D.anahtarlar(tema, {"paket", "palet", "oge"}, "tema"):
        D.hata("tema", "nesne olmalı: paket, palet, oge")
        return {}
    if "paket" in tema and tema["paket"] not in video_hf.PAKETLER:
        D.hata("tema.paket", f"şunlardan biri olmalı: {', '.join(video_hf.PAKETLER)}")
    palet = tema.get("palet", {})
    if not isinstance(palet, dict) or not all(k in TEMA_PALET_ANAHTARLARI and isinstance(v, str) and RENK.match(v)
                                              for k, v in palet.items()):
        D.hata("tema.palet", f"{'/'.join(TEMA_PALET_ANAHTARLARI)} anahtarlı, #rrggbb renkli nesne olmalı")
    oge = tema.get("oge", [])
    if not isinstance(oge, list) or len(oge) > 3 or not all(o in TEMA_OGELERI for o in oge):
        D.hata("tema.oge", f"en çok 3 öğe, şunlardan: {', '.join(TEMA_OGELERI)}")
    return tema


def senaryo_hazirla(senaryo, haber: dict, dil: str) -> dict:
    """Senaryoyu doğrular ve şablon verisini Remotion'a hazır biçime getirir. Hata varsa SenaryoHatasi."""
    if dil not in (haber.get("diller") or {}):
        raise SenaryoHatasi([f"dil: haberde {dil} metni yok"])
    D = Denetci(haber, dil)
    if not D.anahtarlar(senaryo, {"id", "dil", "fps", "boyut", "sablon_surumu", "okunus", "sahneler", "ses", "tema"}, "senaryo"):
        raise SenaryoHatasi(D.hatalar)
    if senaryo.get("id") != haber["id"]:
        D.hata("id", f"haber kimliğiyle aynı olmalı ({haber['id']})")
    if senaryo.get("dil") != dil:
        D.hata("dil", f'"{dil}" olmalı')
    if senaryo.get("fps", 30) != 30:
        D.hata("fps", "30 olmalı")
    if senaryo.get("boyut", [1080, 1920]) != [1080, 1920]:
        D.hata("boyut", "[1080, 1920] olmalı")
    if senaryo.get("sablon_surumu", SABLON_SURUMU) not in OKUNAN_SURUMLER:
        D.hata("sablon_surumu", f"şunlardan biri olmalı: {', '.join(map(str, OKUNAN_SURUMLER))}")
    tema = _tema_denetle(D, senaryo.get("tema"))
    okunus = senaryo.get("okunus", {})
    if not isinstance(okunus, dict) or not all(
            isinstance(k, str) and isinstance(v, str) and k.strip() and v.strip() and len(k) <= 60 and len(v) <= 80
            for k, v in okunus.items()):
        D.hata("okunus", "metin → metin eşlemesi olmalı (anahtar ≤60, değer ≤80 karakter)")
        okunus = {}
    for k, v in okunus.items():
        D.sayi(f"okunus.{k}", v)
    sahneler = senaryo.get("sahneler")
    if not isinstance(sahneler, list) or not 3 <= len(sahneler) <= 9:
        D.hata("sahneler", "3–9 sahnelik liste olmalı")
        raise SenaryoHatasi(D.hatalar)
    hazir, kullanilan, sozlu = [], set(), []
    for i, s in enumerate(sahneler):
        y = f"sahneler[{i}]"
        if not D.anahtarlar(s, {"sablon", "anlatim", "veri", "alt_kart", "maskot", "bas", "bit", "altyazi"}, y):
            continue
        for k in ("bas", "bit", "altyazi"):
            if k in s:
                D.uyarilar.append(f"{y}.{k}: zamanlamadan hesaplanır, yazılan değer yok sayıldı")
        sablon = s.get("sablon")
        if sablon not in SABLONLAR:
            D.hata(f"{y}.sablon", f"şunlardan biri olmalı: {', '.join(SABLONLAR)}")
            continue
        anlatim = D.metin(s, "anlatim", y, 600) or ""
        kel = anlatim.split()
        veri = VERI[sablon](D, s.get("veri") if isinstance(s.get("veri"), dict) else {}, f"{y}.veri", kel)
        if not isinstance(s.get("veri"), dict):
            D.hata(f"{y}.veri", "nesne olmalı")
        veri["pencere"] = _pencere(D, sablon, veri)
        maskot = s.get("maskot") or {}
        hareket = None
        if D.anahtarlar(maskot, {"hareket", "konum"}, f"{y}.maskot"):
            hareket = maskot.get("hareket")
            if hareket is not None and hareket not in HAREKETLER:
                D.hata(f"{y}.maskot.hareket", f"şunlardan biri olmalı: {', '.join(HAREKETLER)}")
            if "konum" in maskot:
                D.uyarilar.append(f"{y}.maskot.konum: maskotun yeri şablondan gelir, yok sayıldı")
        birimler = yazim_oku(okunus_uygula(kel, okunus, kullanilan, dil), dil)
        sozlu.append(" ".join(b[1] for b in birimler))
        if WEB_ADRESI.search(anlatim) or WEB_ADRESI.search(sozlu[-1]):
            D.hata(f"{y}.anlatim", "web adresi seslendirilmez; sitenin adını yazın "
                                   "(ör. \"tamamı sitemizde, Control A Game'de\")")
        hazir.append({"sablon": sablon, "anlatim": anlatim, "kelimeler": kel, "birimler": birimler, "veri": veri,
                      "alt_kart": _alt_kart(D, s.get("alt_kart"), f"{y}.alt_kart"),
                      "maskot": {"hareket": hareket or ""}})
    if hazir and (hazir[0]["sablon"] != "baslik" or hazir[-1]["sablon"] != "kapanis"):
        D.hata("sahneler", "ilk sahne baslik, son sahne kapanis olmalı")
    if hazir and hazir[-1]["sablon"] == "kapanis" and not site_adi_var(hazir[-1]["anlatim"]):
        D.hata(f"sahneler[{len(hazir) - 1}].anlatim",
               f'kapanış anlatımı sitenin adını söylemeli ("{SITE_ADI}"); örnek: "{kapanis_cumlesi(dil)}"')
    for k in sorted(set(okunus) - kullanilan):
        D.uyarilar.append(f'okunus.{k}: anlatımda geçmiyor')
    kelime_sayisi = sum(len(h["kelimeler"]) for h in hazir)
    alt, ust = KELIME_ARALIGI.get(dil, (KELIME_ALT, KELIME_UST))
    if not alt <= kelime_sayisi <= ust:
        D.uyarilar.append(f"anlatım {kelime_sayisi} kelime; önerilen {alt}–{ust}")
    if hazir and hazir[0]["sablon"] == "baslik":
        kanca_ust = KANCA_KELIME_UST.get(dil, 18)
        if len(hazir[0]["kelimeler"]) > kanca_ust:
            D.uyarilar.append(f"sahneler[0].anlatim {len(hazir[0]['kelimeler'])} kelime; "
                              f"ilk 2 sn kancası için en çok {kanca_ust} kelime önerilir")
        if not hazir[0]["veri"].get("vurgu"):
            D.uyarilar.append("sahneler[0].veri.vurgu boş; ilk karede 1–2 kanca kelimesi vurgulanması önerilir")
    tts = "\n".join(_cumle_bitir(x) for x in sozlu)
    tahmin = tahmini_sure(tts, dil)
    if not EN_KISA <= tahmin <= EN_UZUN:
        D.hata("sahneler", f"tahmini süre {tahmin:.1f} sn; {EN_KISA:.0f}–{EN_UZUN:.0f} sn olmalı")
    elif tahmin > HEDEF_SURE_UST:
        D.uyarilar.append(f"tahmini süre {tahmin:.1f} sn; kısa dikey video için 20–35 sn "
                          f"(en çok {HEDEF_SURE_UST:.0f} sn) önerilir")
    if D.hatalar:
        raise SenaryoHatasi(D.hatalar)
    return {"dil": dil, "sahneler": hazir, "tts": tts, "kelime_sayisi": kelime_sayisi,
            "tahmini_sure": round(tahmin, 1), "uyarilar": D.uyarilar, "tema": tema}


def _cumle_bitir(metin: str) -> str:
    metin = metin.strip()
    return metin if not metin or metin[-1] in ".!?…" else metin + "."


def senaryo_oku(haber_id: str, dil: str, klasor: Path | None = None):
    if not KIMLIK.match(haber_id) or not DIL.match(dil):
        raise SenaryoHatasi([f"geçersiz kimlik/dil: {haber_id!r} {dil!r}"])
    yol = (klasor or SENARYO) / f"{haber_id}-{dil}.json"
    if not yol.exists():
        raise SenaryoHatasi([f"senaryo yok: {yol.relative_to(ROOT) if yol.is_relative_to(ROOT) else yol}"])
    try:
        from panel_icerik import senaryo
        return senaryo(ROOT, f"{haber_id}-{dil}", json_oku(yol)) if klasor is None else json_oku(yol)
    except json.JSONDecodeError as e:
        raise SenaryoHatasi([f"{yol.name}: JSON okunamadı ({e})"]) from e


def senaryo_dosyasi_denetle(yol: Path, haber: dict, dil: str) -> list[str]:
    """haber_oto için: senaryo dosyası geçerliyse boş liste, değilse hata satırları."""
    try:
        senaryo_hazirla(json_oku(yol), haber, dil)
    except json.JSONDecodeError as e:
        return [f"{Path(yol).name}: JSON okunamadı ({e})"]
    except SenaryoHatasi as e:
        return e.hatalar
    return []


def _hatasiz(haber: dict, dil: str, denetle) -> bool:
    """Doğrulayıcının tek bir parçasını ayrı bir denetçiyle sınar; hata yoksa True. Ana denetçiye yazılmaz."""
    D = Denetci(haber, dil)
    denetle(D)
    return not D.hatalar


SITE_ETIKETI = "CTRL+A GAME"


def _ust_etiket_denetle(D: Denetci, metin: str) -> None:
    D.metin({"ust_etiket": metin}, "ust_etiket", "y", 32, alan="baslik.ust_etiket", buyuk=True)


def _kart_alani_denetle(D: Denetci, alan: str, metin: str) -> None:
    _alt_kart(D, {"simge": "haber", "baslik": "A", "alt": "A", alan: metin}, "y")


def _olgusuz_etiket(haber: dict, dil: str, denetle, oyun: bool = True) -> str | None:
    """Ölçüye sığan, olgu taşımayan ilk etiket: oyunun adı (oyun=True ise), sonra site etiketi; sığan yoksa None."""
    adaylar = [tr_upper(_bosluk(str(haber.get("oyun") or "")), dil)] if oyun else []
    for aday in [*adaylar, SITE_ETIKETI]:
        if aday and _hatasiz(haber, dil, lambda D, a=aday: denetle(D, a)):
            return aday
    return None


def senaryo_onar(senaryo, haber: dict, dil: str) -> tuple[dict, list[str]]:
    """Yazarın kusurlu senaryosunu modelsiz onarır. Yalnız şu kusurlar ele alınır: bilinmeyen veri alanı,
    geçersiz başlık tuşları (varsayılana döner), anlatımda geçmeyen tetik (tetik kaldırılır), haberin
    platform listesinde olmayan ya da alana sığmayan platform (düşürülür), haber metninde olmayan sayı
    (sayı kutusu düşürülür). Yeni olgu eklenmez ve değer değiştirilmez; yalnız silinir ya da düşürülür.
    Her değişiklik için Türkçe bir not döner. Kusur yoksa senaryo aynen döner. Onarım senaryo_hazirla'yı
    gevşetmez: onarılan senaryo yine tam denetimden geçer."""
    notlar: list[str] = []
    if (not isinstance(senaryo, dict) or dil not in (haber.get("diller") or {})
            or not isinstance(senaryo.get("sahneler"), list)):
        return senaryo, notlar
    cikti = copy.deepcopy(senaryo)
    haber_pl = haber.get("platform") or []
    for i, s in enumerate(cikti["sahneler"]):
        ad = f"sahne {i + 1}"
        if (not isinstance(s, dict) or s.get("sablon") not in VERI_ANAHTARLARI
                or not isinstance(s.get("veri"), dict) or not isinstance(s.get("anlatim"), str)):
            continue
        sablon, veri, kel = s["sablon"], s["veri"], s["anlatim"].split()
        for k in sorted(set(veri) - VERI_ANAHTARLARI[sablon]):
            del veri[k]
            notlar.append(f"{ad}: bilinmeyen alan silindi ({k})")
        if sablon == "baslik" and veri.get("tuslar") is not None and not _hatasiz(
                haber, dil, lambda D, tus=veri["tuslar"]: _tuslar_denetle(D, tus, "y")):
            del veri["tuslar"]
            notlar.append(f"{ad}: tuşlar geçersiz, varsayılan tuşlar kullanıldı")
        for anahtar in ("maddeler", "satirlar", "sayilar"):
            ogeler = veri.get(anahtar)
            for oge in ogeler if isinstance(ogeler, list) else []:
                if isinstance(oge, dict) and oge.get("tetik") is not None and not _hatasiz(
                        haber, dil, lambda D, o=oge: _tetik(D, o, "y", kel)):
                    notlar.append(f"{ad}: \"{oge['tetik']}\" anlatımda geçmiyor, tetik kaldırıldı")
                    del oge["tetik"]
        # Taşan/ölçüye uymayan etiket kısaltılmaz (kısaltma "... İDDİASI" gibi anlam taşıyan sözcüğü düşürebilir);
        # olgu taşımayan etiketle değiştirilir: oyunun adı, o da sığmazsa site etiketi.
        if sablon == "baslik" and isinstance(veri.get("ust_etiket"), str) and not _hatasiz(
                haber, dil, lambda D, m=veri["ust_etiket"]: _ust_etiket_denetle(D, m)):
            yeni = _olgusuz_etiket(haber, dil, _ust_etiket_denetle)
            if yeni:
                notlar.append(f"{ad}: ust_etiket ölçüye uymuyor, \"{yeni}\" kullanıldı")
                veri["ust_etiket"] = yeni
        kart = s.get("alt_kart")
        for alan in ("baslik", "alt") if isinstance(kart, dict) else ():
            if isinstance(kart.get(alan), str) and not _hatasiz(
                    haber, dil, lambda D, m=kart[alan], a=alan: _kart_alani_denetle(D, a, m)):
                yeni = _olgusuz_etiket(haber, dil, lambda D, m, a=alan: _kart_alani_denetle(D, a, m),
                                       oyun=alan == "baslik")
                if yeni:
                    notlar.append(f"{ad}: alt_kart.{alan} ölçüye uymuyor, \"{yeni}\" kullanıldı")
                    kart[alan] = yeni
        if i == len(cikti["sahneler"]) - 1 and sablon == "kapanis" and not site_adi_var(s["anlatim"]):
            s["anlatim"] = f"{s['anlatim'].rstrip()} {kapanis_cumlesi(dil)}"
            notlar.append(f"{ad}: kapanış anlatımında site adı yoktu, dilin kapanış cümlesi eklendi")
        if sablon != "platform":
            continue
        pl = veri.get("platformlar", haber_pl)
        if not isinstance(pl, list):
            notlar.append(f"{ad}: platform listesi geçersiz, haberin platformları kullanıldı")
            pl = haber_pl
        tutulan: list[str] = []
        for p in pl:
            if not isinstance(p, str) or p not in haber_pl:
                notlar.append(f"{ad}: {p} haberin platformlarında yok, çıkarıldı")
            elif len(tutulan) == 4:
                notlar.append(f"{ad}: {p} fazla (en çok 4), çıkarıldı")
            elif not _hatasiz(haber, dil, lambda D, p=p: D.sigdir("y", p.upper(), "platform.ad")):
                notlar.append(f"{ad}: {p} alana sığmıyor, çıkarıldı")
            else:
                tutulan.append(p)
        if tutulan != veri.get("platformlar", haber_pl):
            veri["platformlar"] = tutulan
        sayilar = veri.get("sayilar")
        if isinstance(sayilar, list):
            kalan = []
            for oge in sayilar:
                if isinstance(oge, dict) and not _hatasiz(
                        haber, dil, lambda D, o=oge: _veri_platform(D, {"baslik": "P", "platformlar": [], "sayilar": [o]}, "y", kel)):
                    notlar.append(f"{ad}: sayı kutusu ({oge.get('deger')}) haber metninde yok ya da sığmıyor, çıkarıldı")
                else:
                    kalan.append(oge)
            if len(kalan) != len(sayilar):
                veri["sayilar"] = kalan
    return (cikti, notlar) if notlar else (senaryo, notlar)


# ---------------------------------------------------------------- zamanlama

_BIRLER = ("", "bir", "iki", "üç", "dört", "beş", "altı", "yedi", "sekiz", "dokuz")
_ONLAR = ("", "on", "yirmi", "otuz", "kırk", "elli", "altmış", "yetmiş", "seksen", "doksan")
_BUYUKLER = ((10 ** 12, "trilyon"), (10 ** 9, "milyar"), (10 ** 6, "milyon"), (1000, "bin"))


def sayi_oku_tr(n: int) -> str:
    """Tam sayının Türkçe okunuşu: 750 → "yedi yüz elli", 1000 → "bin", 2026 → "iki bin yirmi altı"."""
    if n == 0:
        return "sıfır"
    parca = []
    for deger, ad in _BUYUKLER:
        if n >= deger:
            kat, n = divmod(n, deger)
            if not (deger == 1000 and kat == 1):
                parca.append(sayi_oku_tr(kat))
            parca.append(ad)
    yuz, n = divmod(n, 100)
    if yuz:
        parca.extend(([_BIRLER[yuz]] if yuz > 1 else []) + ["yüz"])
    on, bir = divmod(n, 10)
    parca.extend(x for x in (_ONLAR[on], _BIRLER[bir]) if x)
    return " ".join(parca)


_EN_BIR = ("", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve",
           "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen", "nineteen")
_EN_ON = ("", "", "twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety")
_EN_SIRA = {"one": "first", "two": "second", "three": "third", "five": "fifth", "eight": "eighth", "nine": "ninth",
            "twelve": "twelfth"}
_ES_BIR = ("", "uno", "dos", "tres", "cuatro", "cinco", "seis", "siete", "ocho", "nueve", "diez", "once", "doce", "trece",
           "catorce", "quince", "dieciséis", "diecisiete", "dieciocho", "diecinueve", "veinte", "veintiuno", "veintidós",
           "veintitrés", "veinticuatro", "veinticinco", "veintiséis", "veintisiete", "veintiocho", "veintinueve")
_ES_ON = ("", "", "", "treinta", "cuarenta", "cincuenta", "sesenta", "setenta", "ochenta", "noventa")
_ES_YUZ = ("", "ciento", "doscientos", "trescientos", "cuatrocientos", "quinientos", "seiscientos", "setecientos",
           "ochocientos", "novecientos")
_FR_BIR = ("", "un", "deux", "trois", "quatre", "cinq", "six", "sept", "huit", "neuf", "dix", "onze", "douze", "treize",
           "quatorze", "quinze", "seize")
_FR_ON = ("", "", "vingt", "trente", "quarante", "cinquante", "soixante")


def sayi_oku_en(n: int) -> str:
    """İngilizce okunuş: 750 → "seven hundred fifty", 1000 → "one thousand", 2026 → "two thousand twenty-six"."""
    if n == 0:
        return "zero"
    parca = []
    for deger, ad in ((10 ** 12, "trillion"), (10 ** 9, "billion"), (10 ** 6, "million"), (1000, "thousand")):
        if n >= deger:
            kat, n = divmod(n, deger)
            parca += [sayi_oku_en(kat), ad]
    yuz, n = divmod(n, 100)
    if yuz:
        parca += [_EN_BIR[yuz], "hundred"]
    if n:
        parca.append(_EN_BIR[n] if n < 20 else _EN_ON[n // 10] + ("-" + _EN_BIR[n % 10] if n % 10 else ""))
    return " ".join(parca)


def yil_oku_en(n: int) -> str:
    """Yıl okunuşu: 2026 → "twenty twenty-six", 1999 → "nineteen ninety-nine"; 2000–2009 ve yüzlükler tam sayı gibi."""
    if 1100 <= n <= 2099 and n % 100 and not 2000 <= n <= 2009:
        ust, alt = divmod(n, 100)
        return f"{sayi_oku_en(ust)} {'oh-' + _EN_BIR[alt] if alt < 10 else sayi_oku_en(alt)}"
    return sayi_oku_en(n)


def sira_oku_en(n: int) -> str:
    """11 → "eleventh", 21 → "twenty-first", 40 → "fortieth"."""
    soz = sayi_oku_en(n)
    kesim = max(soz.rfind(" "), soz.rfind("-"))
    bas, son = soz[:kesim + 1], soz[kesim + 1:]
    if son in _EN_SIRA:
        son = _EN_SIRA[son]
    elif son.endswith("y"):
        son = son[:-1] + "ieth"
    else:
        son += "th"
    return bas + son


def sayi_oku_es(n: int) -> str:
    """İspanyolca okunuş: 750 → "setecientos cincuenta", 1000 → "mil", 2026 → "dos mil veintiséis"."""
    if n == 0:
        return "cero"
    parca = []
    if n >= 10 ** 6:
        kat, n = divmod(n, 10 ** 6)
        parca += ["un millón"] if kat == 1 else [sayi_oku_es(kat), "millones"]
    if n >= 1000:
        kat, n = divmod(n, 1000)
        parca += ["mil"] if kat == 1 else [sayi_oku_es(kat), "mil"]
    yuz, n = divmod(n, 100)
    if yuz == 1 and n == 0:
        parca.append("cien")
    elif yuz:
        parca.append(_ES_YUZ[yuz])
    if n and n < 30:
        parca.append(_ES_BIR[n])
    elif n:
        parca.append(_ES_ON[n // 10] + (" y " + _ES_BIR[n % 10] if n % 10 else ""))
    return " ".join(parca)


def _fr_yuz_alti(n: int) -> str:
    if n < 17:
        return _FR_BIR[n]
    if n < 20:
        return "dix-" + _FR_BIR[n - 10]
    if n < 70:
        on, bir = divmod(n, 10)
        return _FR_ON[on] + ("-et-un" if bir == 1 else "-" + _FR_BIR[bir] if bir else "")
    if n < 80:
        return "soixante-et-onze" if n == 71 else "soixante-" + _fr_yuz_alti(n - 60)
    return "quatre-vingts" if n == 80 else "quatre-vingt-" + _fr_yuz_alti(n - 80)


def sayi_oku_fr(n: int, son: bool = True) -> str:
    """Fransızca okunuş: 750 → "sept cent cinquante", 80 → "quatre-vingts", 2026 → "deux mille vingt-six".
    Çarpanlı "cent" ve "vingt" yalnız sayının sonunda çoğul olur (`son`)."""
    if n == 0:
        return "zéro"
    parca = []
    if n >= 10 ** 6:
        kat, n = divmod(n, 10 ** 6)
        parca += [sayi_oku_fr(kat, False), "millions" if kat > 1 else "million"]
    if n >= 1000:
        kat, n = divmod(n, 1000)
        parca += ["mille"] if kat == 1 else [sayi_oku_fr(kat, False), "mille"]
    yuz, n = divmod(n, 100)
    if yuz:
        parca.append("cent" if yuz == 1 else _FR_BIR[yuz] + (" cents" if n == 0 and son else " cent"))
    if n:
        soz = _fr_yuz_alti(n)
        parca.append(soz[:-1] if soz == "quatre-vingts" and not son else soz)
    return " ".join(parca)


def _tam(metin: str, ayrac: str) -> int:
    return int("".join(c for c in metin if c not in ayrac))


def _sayi_tr(t: str) -> str:
    return sayi_oku_tr(int(t.replace(".", "")))


def _sayi_en(t: str) -> str:
    sira = re.fullmatch(r"(\d+)(?:st|nd|rd|th)", t)
    if sira:
        return sira_oku_en(int(sira.group(1)))
    tam, _, ondalik = t.partition(".")
    n = _tam(tam, ",")
    soz = yil_oku_en(n) if "," not in tam and len(tam) == 4 and not ondalik else sayi_oku_en(n)
    return soz + (" point " + " ".join(_EN_BIR[int(c)] or "zero" for c in ondalik) if ondalik else "")


def _ondalik_oku(ondalik: str, oku) -> str:
    return " ".join(oku(int(c)) for c in ondalik)


def _sayi_es(t: str) -> str:
    tam, _, ondalik = t.partition(",")
    return sayi_oku_es(_tam(tam, ".")) + (" coma " + _ondalik_oku(ondalik, sayi_oku_es) if ondalik else "")


def _sayi_fr(t: str) -> str:
    tam, _, ondalik = t.partition(",")
    return (sayi_oku_fr(_tam(tam, ".   "))
            + (" virgule " + _ondalik_oku(ondalik, sayi_oku_fr) if ondalik else ""))


# Dil başına sayı kuralı: (rakam dizisi kalıbı, okuyucu). Konuşma tanıma "750"yi sözcükle verir; iki taraf da aynı çevrilir.
SAYI_KURALI = {
    "tr": (re.compile(r"\d{1,3}(?:\.\d{3})+(?!\d)|\d+"), _sayi_tr),
    "en": (re.compile(r"\d{1,3}(?:,\d{3})+(?:\.\d+)?(?!\d)|\d+(?:st|nd|rd|th)\b|\d+(?:\.\d+)?"), _sayi_en),
    "es": (re.compile(r"\d{1,3}(?:\.\d{3})+(?:,\d+)?(?![\d,])|\d+(?:,\d+)?"), _sayi_es),
    "fr": (re.compile(r"\d{1,3}(?:[.   ]\d{3})+(?:,\d+)?(?![\d,])|\d+(?:,\d+)?"), _sayi_fr),
}


def sayilari_oku(metin: str, dil: str | None) -> str:
    """Rakamları dilin okunuşuna çevirir ("750 mermi" → "yedi yüz elli mermi"); dil tanınmıyorsa metne dokunmaz."""
    kural = SAYI_KURALI.get(dil or "")
    if not kural:
        return metin
    kalip, oku = kural
    return kalip.sub(lambda m: f" {oku(m.group())} ", metin)


_TANINAN_BIRIM = re.compile(r"(\d)\s*(KB|MB|GB|TB)(?![a-z])", re.IGNORECASE)


def _soz_norm(metin: str, dil: str | None) -> str:
    """Eşleme için sözlü biçim: rakamlar okunduğu gibi yazılır (konuşma tanıma "750"yi "yedi yüz elli" verir).
    Seslendirici sınırları rakamı rakam olarak verse de iki taraf aynı çevrildiği için eşleşme bozulmaz."""
    adlar = BIRIM_OKUNUSU.get(dil or "")
    if adlar:  # konuşma tanıma birimi kısaltmayla da verebilir ("512 GB"); söylenen "gigabayt"la aynı harflere iner
        metin = _TANINAN_BIRIM.sub(lambda m: f"{m.group(1)} {adlar[m.group(2).upper()]}", metin)
    return _norm(sayilari_oku(metin, dil))


def okuma_kusuru(okunan: str, duyulan: str, dil: str | None) -> str:
    """Sesin söylediği (Whisper dökümü) okunması istenen metinle aynı mı ("" = evet): önce harfler, sonra sayı ve anlam."""
    iki_taraf = [video_gemini.kapi_yazimi(x, dil) for x in (okunan, duyulan)]
    return (video_gemini.metin_kusuru(*(_soz_norm(x, dil) for x in iki_taraf))
            or video_gemini.anlam_kusuru(*(sayilari_oku(x, dil) for x in iki_taraf)))


def hizala(sozlu_birimler: list[str], sinirlar: list[dict], dil: str | None = None) -> list[tuple[float, float] | None]:
    """Sözlü birimleri seslendirme kelime sınırlarına harf düzeyinde eşler.
    Bir sınır birden çok birimi kapsıyorsa (ör. "1 Aralık'ta") süresi harf payına göre bölünür. Sınırlar seslendiricinin
    kendi olayları da olabilir, sesten konuşma tanımayla çıkmış kelimeler de: ikincisinde yanlış duyulan adlar
    eşleşmeyen harf olarak kalır, o birimler komşularının arasına _doldur ile yerleşir."""
    a, a_sahip, b, b_sahip = [], [], [], []
    for u, s in enumerate(sozlu_birimler):
        for c in _soz_norm(s, dil):
            a.append(c)
            a_sahip.append(u)
    for j, s in enumerate(sinirlar):
        for c in _soz_norm(s["k"], dil):
            b.append(c)
            b_sahip.append(j)
    eslesme: dict[int, dict[int, int]] = {}
    for blok in difflib.SequenceMatcher(None, "".join(a), "".join(b), autojunk=False).get_matching_blocks():
        for d in range(blok.size):
            sayim = eslesme.setdefault(b_sahip[blok.b + d], {})
            u = a_sahip[blok.a + d]
            sayim[u] = sayim.get(u, 0) + 1
    araliklar: list = [None] * len(sozlu_birimler)
    for j in sorted(eslesme):
        sayim, s = eslesme[j], sinirlar[j]
        ilk, son_birim = min(sayim), max(sayim)
        # Tanıma birkaç sözü tek kelimede birleştirebiliyor ("EA app, Steam, Epic" → "epic"). Eşleşme sıralı olduğundan
        # iki uç arasındaki birimler başka kelimeye düşemez; o sürede söylenmişlerdir ve tam harf payı alırlar.
        pay = {u: sayim[u] if u in (ilk, son_birim) else len(_soz_norm(sozlu_birimler[u], dil)) or 1
               for u in range(ilk, son_birim + 1)}
        toplam, bas, sure = sum(pay.values()), s["b"], s["s"] - s["b"]
        for u in range(ilk, son_birim + 1):
            son = bas + sure * pay[u] / toplam
            eski = araliklar[u]
            araliklar[u] = (bas, son) if eski is None else (min(eski[0], bas), max(eski[1], son))
            bas = son
    return araliklar


def _doldur(araliklar: list, agirlik: list[float], son: float) -> list[tuple[float, float]]:
    """Eşleşmeyen birimlere komşular arasındaki boşluğu harf payına göre dağıtır; sırayı tekdüze yapar."""
    n, sonuc, i = len(araliklar), list(araliklar), 0
    while i < n:
        if sonuc[i] is not None:
            i += 1
            continue
        j = i
        while j < n and sonuc[j] is None:
            j += 1
        sol = sonuc[i - 1][1] if i else 0.0
        sag = sonuc[j][0] if j < n else max(son, sol + 0.35 * (j - i))
        sag = max(sag, sol)
        toplam = sum(agirlik[i:j]) or (j - i)
        t = sol
        for k in range(i, j):
            d = (sag - sol) * (agirlik[k] or 1) / toplam
            sonuc[k] = (t, t + d)
            t += d
        i = j
    for k in range(n):
        b, s = sonuc[k]
        if k:
            b = max(b, sonuc[k - 1][0] + 0.01)
        sonuc[k] = (b, max(s, b + 0.05))
    return sonuc


def _duraklara_yerlestir(araliklar: list[tuple[float, float]], duraklar) -> list[tuple[float, float]]:
    """Sesteki durak söz değildir: durağın içinde başlayıp sonra süren birim durak bitince başlar, durağa taşan birim
    durak başında biter. Harf payıyla bölünmüş birleşik tanıma kelimesinin sözleri böylece aralarındaki duraklara
    oturur. Durağı baştan sona kapsayan birime dokunulmaz (kod içi durak: "MBZ-19"). Duraktan sonraki ilk söz
    durak bitiminden en çok 0,25 sn geç başlıyorsa durak bitimine, duraktan önceki son söz durak başından en çok
    0,25 sn önce bitiyorsa durak başına uzatılır: ses orada başlamış ya da sürüyordur (tanıma, MAI sesinde bazı
    kelimeleri ~0,1–0,2 sn geç başlatıp erken bitiriyor, ölçüm 2026-11-16)."""
    sonuc = list(araliklar)
    for d0, d1 in duraklar:
        for k, (b, s) in enumerate(sonuc):
            sonraki = sonuc[k + 1][0] if k + 1 < len(sonuc) else None
            if d0 - 0.03 <= b < d1 < s:
                sonuc[k] = (d1, s)
            elif b < d0 < s <= d1 + 0.03:
                sonuc[k] = (b, d0)
            elif d1 < b <= d1 + 0.25 and (k == 0 or sonuc[k - 1][1] <= d1 + 0.02):
                sonuc[k] = (d1, s)
            elif b < s < d0 and d0 - s <= 0.25 and (sonraki is None or sonraki >= d1 - 0.02):
                sonuc[k] = (b, d0)
    return sonuc


def _tetik_zamani(tetik, kelimeler, zamanlar):
    if not tetik:
        return None
    i = tetik_bul(tetik, kelimeler)
    return None if i is None else zamanlar[i]["b"]


def _gosterim_zamanlari(ogeler: list[dict], kelimeler, zamanlar, bas: float, bit: float) -> None:
    """Ögelerin görünme anı: tetik kelimesi söylendiğinde, yoksa sahnenin konuşma aralığına eşit dağıtılmış.
    Son öge sahnenin %92 güvenli-alan denetiminden ve sahne sonundan yeterince önce yerleşir ki giriş animasyonu
    tamamlansın ve izleyici okuyabilsin; erken ya da ters sıralı tetikler son ögeyi sona sıkıştırmaz."""
    if not ogeler:
        return
    sure = max(0.0, bit - bas)
    ilk = zamanlar[0]["b"] if zamanlar else bas + 0.3
    son = zamanlar[-1]["s"] if zamanlar else bit - 0.5
    adim = max(0.35, (son - ilk) / len(ogeler))
    taban = min(bas + 0.2, max(bas, bit - 0.4))
    son_tavan = max(taban, min(bit - 0.85, bas + sure * 0.92 - 0.5))
    min_ara = min(0.3, max(0.0, son_tavan - taban) / (len(ogeler) - 1)) if len(ogeler) > 1 else 0.0
    onceki = taban
    for j, o in enumerate(ogeler):
        t = _tetik_zamani(o.pop("tetik", None), kelimeler, zamanlar)
        if t is None:
            t = ilk + 0.15 + j * adim
        kalan = len(ogeler) - 1 - j
        tavan = max(taban, son_tavan - kalan * min_ara)
        t = min(max(t, onceki + (min_ara if j else 0.0)), tavan)
        o["goster"] = round(t, 3)
        onceki = t


def satir_dagit(kelimeler: list[str]) -> tuple[list[list[int]], float] | None:
    """Altyazı parçasını en çok iki satıra böler: tek satıra sığıyorsa tek, değilse en dengeli iki satır.
    Sığmıyorsa None; tek kelime sığmıyorsa küçültme ölçeğiyle döner."""
    A = duzen()["altyazi"]
    en = A["en_genis_kutu"] - 2 * (A["dolgu_x"] + A["cerceve"])
    w = [yazi_genisligi(k, A["punto"], A["agirlik"]) * A["pay"] for k in kelimeler]
    bosluk = yazi_genisligi(" ", A["punto"], A["agirlik"])
    toplam = sum(w) + bosluk * (len(w) - 1)
    if toplam <= en:
        return [list(range(len(w)))], 1.0
    if len(w) == 1:
        return [[0]], round(en / toplam, 3)
    en_iyi = None
    for k in range(1, len(w)):
        uzun = max(sum(w[:k]) + bosluk * (k - 1), sum(w[k:]) + bosluk * (len(w) - k - 1))
        if uzun <= en and (en_iyi is None or uzun < en_iyi[0]):
            en_iyi = (uzun, k)
    if en_iyi is None:
        return None
    k = en_iyi[1]
    return [list(range(k)), list(range(k, len(w)))], 1.0


def kirma_cezasi(onceki: str, sonraki: str, dil: str | None = None) -> float:
    """İki kelime arasında altyazıyı kırmanın bedeli. Sayı, ardındaki birimden ya da sıra sayısının
    ait olduğu kelimeden ayrılmaz ("11. / yılın", "750 / mermi"); bağlaçta bitmek, ekle başlamak pahalı.
    Bağlaç ve ek kümesi dile özeldir (DIL_KURALI); dil verilmezse Türkçe satırı (eski davranış)."""
    kural = dil_kurali(dil)
    _, govde, arka = _parcala(onceki)
    sg = _parcala(sonraki)[1].casefold()
    if govde.isdigit() and arka in ("", "."):
        return KIRILMAZ
    ceza = 0.0 if arka else 0.8  # noktalamada kırmak daha doğal
    if govde.isdigit():
        ceza += 4  # "2, 3 veya 5 kişilik" gibi sayı dizileri
    if not arka and govde.casefold() in kural["bagli_son"]:
        ceza += 4
    if sg in kural["bagli_bas"]:
        ceza += 4
    if govde[:1].isdigit() and sg[:1].isdigit():
        ceza += 3  # "50'den 30'a" aralığı
    return ceza


def parcalara_bol(kelimeler: list[dict], dil: str | None = None) -> list[dict]:
    """Altyazı parçaları: sahne ve cümle sonları kesin kırılır; parça 3–5 kelime (çoğu 4), en çok iki satır,
    tek satır yeğlenir. Ölçüler örnek videodan: parça başına ortalama 3,6 kelime, parçaların ~%28'i iki satır."""
    A = duzen()["altyazi"]
    bolumler, simdiki = [], []
    for i, w in enumerate(kelimeler):
        if simdiki and kelimeler[simdiki[-1]]["sahne"] != w["sahne"]:
            bolumler.append(simdiki)
            simdiki = []
        simdiki.append(i)
        sonraki = kelimeler[i + 1]["k"] if i + 1 < len(kelimeler) and kelimeler[i + 1]["sahne"] == w["sahne"] else None
        if _cumle_sonu(w["k"], sonraki):
            bolumler.append(simdiki)
            simdiki = []
    if simdiki:
        bolumler.append(simdiki)
    parcalar = []
    for bolum in bolumler:
        n = len(bolum)
        en_iyi = [math.inf] * (n + 1)
        geri: list = [None] * (n + 1)
        en_iyi[0] = 0.0
        for j in range(1, n + 1):
            for i in range(max(0, j - A["en_cok_kelime"]), j):
                if en_iyi[i] == math.inf:
                    continue
                dagilim = satir_dagit([kelimeler[x]["k"] for x in bolum[i:j]])
                if dagilim is None:
                    continue
                boy = j - i
                ceza = 1.0 + abs(boy - A["hedef_kelime"]) * A["boy_ceza"]
                if boy < A["en_az_kelime"] and n >= A["en_az_kelime"]:
                    ceza += (A["en_az_kelime"] - boy) * 3
                if len(dagilim[0]) > 1:
                    ceza += A["iki_satir_ceza"]
                if j < n:
                    ceza += kirma_cezasi(kelimeler[bolum[j - 1]]["k"], kelimeler[bolum[j]]["k"], dil)
                sure = kelimeler[bolum[j - 1]]["s"] - kelimeler[bolum[i]]["b"]
                ceza += max(0.0, sure - 3.0) * 4
                if dagilim[1] < 1:
                    ceza += 10
                if en_iyi[i] + ceza < en_iyi[j]:
                    en_iyi[j] = en_iyi[i] + ceza
                    geri[j] = (i, dagilim)
        kesim, j = [], n
        while j > 0:
            i, dagilim = geri[j]
            kesim.append((i, j, dagilim))
            j = i
        for i, j, (satirlar, olcek) in reversed(kesim):
            idx = bolum[i:j]
            parcalar.append({"b": kelimeler[idx[0]]["b"], "s": kelimeler[idx[-1]]["s"],
                             "satirlar": [[idx[x] for x in satir] for satir in satirlar], "olcek": olcek})
    for p, sonraki in zip(parcalar, parcalar[1:] + [None]):
        bitis = p["s"] + A["bekleme"]
        p["bitis"] = round(min(bitis, sonraki["b"]) if sonraki else bitis, 3)
    return parcalar


def zamanla(hazir: dict, sinirlar: list[dict], ses_suresi: float, duraklar=()) -> dict:
    """Kelime zamanlarını sahnelere bağlar: sahne ilk sözünden biraz önce başlar, sonrakine kadar sürer.
    duraklar verilirse birim zamanları sesteki duraklara yerleştirilir (_duraklara_yerlestir)."""
    birim_sozlu, birim_kelime, kelimeler = [], [], []
    for si, s in enumerate(hazir["sahneler"]):
        taban = len(kelimeler)
        kelimeler.extend({"k": k, "sahne": si} for k in s["kelimeler"])
        for idx, soz in s["birimler"]:
            birim_sozlu.append(soz)
            birim_kelime.append([taban + x for x in idx])
    dil = hazir.get("dil")
    agirlik = [float(len(_soz_norm(s, dil)) or 1) for s in birim_sozlu]
    son_sinir = max((s["s"] for s in sinirlar), default=0.0)
    birim_zaman = _duraklara_yerlestir(_doldur(hizala(birim_sozlu, sinirlar, dil), agirlik, son_sinir), duraklar)
    for (b, s), idx in zip(birim_zaman, birim_kelime):
        uzunluk = [len(_norm(kelimeler[x]["k"])) or 1 for x in idx]
        t = b
        for x, u in zip(idx, uzunluk):
            d = (s - b) * u / sum(uzunluk)
            kelimeler[x]["b"], kelimeler[x]["s"] = round(t, 3), round(t + d, 3)
            t += d
    sahneler, toplam = [], max(ses_suresi, max((w["s"] for w in kelimeler), default=0) + 0.3) + KUYRUK
    baslar = []
    for si in range(len(hazir["sahneler"])):
        ilk = next((w["b"] for w in kelimeler if w["sahne"] == si), None)
        if si == 0 or ilk is None:
            bas = 0.0 if si == 0 else baslar[-1] + 1.0
        else:
            bas = max(baslar[-1] + 0.8, ilk - ONDEN)
        baslar.append(round(bas, 3))
    for si, s in enumerate(hazir["sahneler"]):
        bas = baslar[si]
        bit = baslar[si + 1] if si + 1 < len(baslar) else round(toplam, 3)
        ws = [w for w in kelimeler if w["sahne"] == si]
        zaman = [{"k": w["k"], "b": w["b"], "s": w["s"]} for w in ws]
        veri = json.loads(json.dumps(s["veri"]))
        for alan in ("maddeler", "satirlar", "sayilar", "vurgu", "platformlar"):
            if isinstance(veri.get(alan), list):
                _gosterim_zamanlari(veri[alan], s["kelimeler"], zaman, bas, bit)
        if s["sablon"] in ("tarih", "fiyat", "kaynak", "kapanis"):
            veri["goster"] = round(min(bas + 0.45, bit - 0.5), 3)
        if s["sablon"] == "fiyat":
            ogeler = [{"ad": m, "tetik": m.split()[0] if tetik_bul(m.split()[0], s["kelimeler"]) is not None else None}
                      for m in veri["magazalar"]]
            _gosterim_zamanlari(ogeler, s["kelimeler"], zaman, bas + 0.9, bit)
            veri["magazalar"] = ogeler
        sahneler.append({"sablon": s["sablon"], "bas": bas, "bit": bit, "veri": veri, "alt_kart": s["alt_kart"],
                         "maskot": s["maskot"], "altyazi": zaman})
    sade = [{"k": w["k"], "b": w["b"], "s": w["s"], "sahne": w["sahne"]} for w in kelimeler]
    parcalar = parcalara_bol(sade, dil)
    return {"sahneler": sahneler, "kelimeler": [{"k": w["k"], "b": w["b"], "s": w["s"]} for w in sade],
            "parcalar": parcalar, "sure": round(toplam, 3)}


def kapak_karesi(sahne: dict, fps: int) -> int:
    """Kapak karesi: başlık sahnesinin bütün girişleri bitmiş, kamera bütün başlıkta, pencere henüz kaymıyor."""
    bas, bit = sahne["bas"], sahne["bit"]
    son_soz = max((w["s"] for w in sahne.get("altyazi") or []), default=bas)
    vurgular = [x["goster"] + KAPAK_VURGU_ARA * (len(str(x.get("metin", "")).split()) - 1) + KAPAK_VURGU
                for x in sahne["veri"].get("vurgu") or []
                if isinstance(x, dict) and isinstance(x.get("goster"), (int, float))]
    an = max(bas + KAPAK_GIRIS, max(bas + 0.4, son_soz) + KAPAK_IZ + KAPAK_SOZ, bit - KAPAK_KAMERA, *vurgular)
    # Anlatım sahne sonuna dayanırsa kare pencere kaymadan önceye çekilir; şablon kapakta başlığı yine tam çizer.
    return max(0, min(math.ceil(an * fps - 1e-6), math.floor((bit - KAPAK_PAY) * fps)))


def vtt_yaz(kelimeler: list[dict], parcalar: list[dict]) -> str:
    def zd(t: float) -> str:
        ms = int(round(t * 1000))
        return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d}.{ms % 1000:03d}"

    def kac(s: str) -> str:
        return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

    satirlar = ["WEBVTT", ""]
    for p in parcalar:
        satirlar.append(f"{zd(p['b'])} --> {zd(max(p['bitis'], p['b'] + 0.2))}")
        satirlar.extend(kac(" ".join(kelimeler[i]["k"] for i in satir)) for satir in p["satirlar"])
        satirlar.append("")
    return "\n".join(satirlar)


# ---------------------------------------------------------------- anahtar, manifest, ayar

def anahtar(haber: dict, dil: str, senaryo, ses_ayari: dict, tema: dict | None = None) -> str:
    """sha12: haber metni + senaryo + ses ayarı + şablon sürümü (+ Hyperframes tema girdileri). Biri değişince video
    yeniden üretilir."""
    d = haber["diller"][dil]
    govde = {"haber": {"id": haber["id"], "tarih": haber.get("tarih"), "oyun": haber.get("oyun"),
                       "tur": haber.get("tur"), "platform": haber.get("platform"),
                       "kaynaklar": [k.get("url") for k in haber.get("kaynaklar") or []],
                       "baslik": d.get("baslik"), "ozet": d.get("ozet"), "metin": d.get("metin")},
             "senaryo": senaryo, "ses": ses_ayari, "sablon_surumu": SABLON_SURUMU}
    if tema:
        govde["tema"] = tema
    ham = json.dumps(govde, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(ham.encode("utf-8")).hexdigest()[:12]


def manifest_oku(yol: Path | None = None) -> dict:
    yol = yol or MANIFEST
    m = json_oku(yol) if Path(yol).exists() else {}
    if not isinstance(m, dict):
        raise UretimHatasi(f"{yol}: nesne değil")
    m.setdefault("surum", 1)
    m.setdefault("taban", TABAN)
    if not isinstance(m.setdefault("videolar", {}), dict):
        raise UretimHatasi(f"{yol}: videolar nesne değil")
    return m


def manifest_guncelle(m: dict, haber_id: str, dil: str, kayit: dict) -> dict:
    """Yalnız bu aracın alanlarını yazar; youtube/instagram ve bilinmeyen alanlar korunur.
    Onay izlenmiş içeriğe verilir: anahtar değişince video yeniden onaysız döner."""
    girdi = m["videolar"].setdefault(haber_id, {}).setdefault(dil, {})
    if girdi.get("anahtar") != kayit.get("anahtar"):
        girdi.pop("onay", None)
        girdi.pop("beklet", None)
    girdi.update(kayit)
    girdi.setdefault("youtube", "")
    girdi.setdefault("instagram", "")
    return m


def manifest_yaz(m: dict, yol: Path | None = None) -> None:
    json_yaz(yol or MANIFEST, m, sirali=True)  # tools/video_site.py ile aynı biçim


def _zaman(metin) -> datetime | None:
    """Saat dilimli ISO zamanı; bozuk ya da saat dilimsiz değer None."""
    try:
        an = datetime.fromisoformat(metin)
    except (TypeError, ValueError):
        return None
    return an if an.tzinfo else None


def video_ayari(yol: Path | None = None) -> dict:
    yol = yol or AYARLAR
    ayar = (json_oku(yol) if Path(yol).exists() else {}).get("video") or {}
    harita = ayar.get("konusmaci") or {}
    if not isinstance(harita, dict):  # eski tek değerli biçim: yalnız kendi dilinin konuşmacısı olarak okunur
        harita = {str(harita)[:2].lower(): str(harita)} if harita else {}
    # Dil başına 3 ses listesi (yeni) ya da tek ses (eski): hepsi liste olarak okunur.
    konusmaci = {str(d): [str(x) for x in (k if isinstance(k, list) else [k]) if x] for d, k in harita.items() if k}
    klon = ayar.get("klon") if isinstance(ayar.get("klon"), dict) else {}
    if klon.get("surum") and klon.get("kuyruk") and isinstance(klon.get("diller"), list) and klon["diller"]:
        klon = {"diller": [str(d) for d in klon["diller"]], "surum": str(klon["surum"]), "kuyruk": str(klon["kuyruk"]),
                "bekleme_sn": int(klon.get("bekleme_sn", 1500)), "en_az_eslesme": float(klon.get("en_az_eslesme", 0.7)),
                # zaman: kelime zamanlarını ölçen tanıma ("whisper" yerel ve anahtarsız, "azure" eski yol).
                # azure_yedek: klon gelmezse Azure sesine düşülsün mü (false: video atlanır, sonra yeniden denenir).
                "zaman": "whisper" if klon.get("zaman") == "whisper" else "azure",
                "azure_yedek": klon.get("azure_yedek", True) is not False,
                # etkin: video.gemini varken Vlk'ya dönmenin tek yolu (varsayılan kapalı, bkz. seslendirici).
                "etkin": klon.get("etkin", False)}
        if type(klon["etkin"]) is not bool:
            raise UretimHatasi("video.klon.etkin yalnız true ya da false olabilir")
    else:  # klon ayarı yok ya da eksik: bütün diller eskisi gibi Azure sesiyle okunur
        klon = None
    gemini = ayar.get("gemini")
    if gemini is not None:  # bozuk ayar sessizce başka sese düşmez, üretim açık hatayla durur
        diller, ses = (gemini.get("diller"), str(gemini.get("konusmaci"))) if isinstance(gemini, dict) else (None, "")
        if (not isinstance(diller, list) or not video_gemini.KONUSMACI.match(ses)
                or any(d != ses.split("-")[0] for d in diller)):
            raise UretimHatasi('video.gemini ayarı bozuk: "diller" listesi ve o dilin "tr-TR-<ses>:gemini-<model>" '
                               'biçiminde "konusmaci" adı gerekli')
        baslangic = gemini.get("baslangic")
        if baslangic is not None and (baslangic := _zaman(baslangic)) is None:
            raise UretimHatasi('video.gemini.baslangic bozuk: saat dilimli tarih gerekli (2026-12-25T14:00:00+03:00)')
        gemini = {"diller": diller, "konusmaci": ses} | ({"baslangic": baslangic} if baslangic else {})
    return {"ses": ayar.get("ses") or "azure", "konusmaci": konusmaci,
            "yukleme_hedefi": ayar.get("yukleme_hedefi") or "", "gunluk_en_fazla": int(ayar.get("gunluk_en_fazla", 2)),
            "hype_esigi": int(ayar.get("hype_esigi", 7)), "klon": klon, "gemini": gemini}


def hype_yeterli(haber: dict, esik: int) -> bool:
    """Puansız (eski) haber eskisi gibi kalır; puanlı haber yalnız eşiğe ulaşınca video kuyruğuna girer."""
    hype = (haber.get("otomasyon") or {}).get("hype")
    if hype is None:
        return True
    return type(hype) is int and hype >= esik


def uretim_esigi(ayarlar: dict) -> int:
    """Üretim eşiği: Reels eşiği (video.hype_esigi_reel) Shorts'tan düşükse ona göre üretilir; yoksa
    video.hype_esigi (varsayılan 7). Böylece Reels'e gidecek (hype 4-5) haber de render kuyruğuna girer."""
    video = (ayarlar or {}).get("video") or {}
    esikler = [video.get("hype_esigi", 7)]
    esikler += [video[a] for a in ("hype_esigi_reel", "hype_esigi_short") if type(video.get(a)) is int]
    return min(int(e) for e in esikler)


# ---------------------------------------------------------------- seslendirme

class Seslendirici:
    """Ortak arayüz: seslendir(metin, klasor) → (mp3 yolu, [{k, b, s}] saniye)."""
    ad = ""

    def __init__(self, konusmaci: str, dil: str):
        if not KONUSMACI.match(konusmaci):
            raise UretimHatasi(f"geçersiz konuşmacı adı: {konusmaci!r}")
        self.konusmaci, self.dil, self.paket = konusmaci, dil, SES_PAKETLERI[self.ad]

    def ayar(self) -> dict:
        return {"saglayici": self.ad, "konusmaci": self.konusmaci, "hiz": HIZ, "paket": self.paket}

    def eski_ayarlar(self) -> list[dict]:
        """Bu seslendiricinin yerini aldığı ses ayarları: onlarla üretilmiş video da hazır sayılır."""
        return []

    def onbellek_kimligi(self, metin: str) -> list:
        """Bitmiş sesin yeniden kullanılacağı koşul (GECICI/ses); video anahtarından ayrıdır."""
        return [metin, self.ayar()]

    def _whisper_tani(self, ses: Path, klasor: Path) -> list[dict]:
        """Kelime zamanları videoya giren mp3'ün kendisinden, yerel ve anahtarsız tanımayla ölçülür."""
        wav, girdi, olay = klasor / "tani.wav", klasor / "tani-girdi.json", klasor / "tani-olaylar.json"
        ffmpeg("-i", str(ses), "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", str(wav))
        json_yaz(girdi, {"dil": self.konusmaci[:5]})
        self._yardimci("whisper", girdi, wav, olay, "konuşma tanıma", wav, paket=WHISPER_PAKETI)
        return tanima_sonlarini_kirp(olaylari_kelimeye(json_oku(olay)), sessizlikler(ses))

    def on_kosul(self) -> None:
        pass

    def seslendir(self, metin: str, klasor: Path) -> tuple[Path, list[dict]]:
        self.on_kosul()
        klasor.mkdir(parents=True, exist_ok=True)
        girdi, ses, olay = klasor / "tts-girdi.json", klasor / "ses.mp3", klasor / "tts-olaylar.json"
        json_yaz(girdi, {"metin": metin, "konusmaci": self.konusmaci, "hiz": HIZ,
                         "dil": self.konusmaci[:5]})
        self._yardimci(self.ad, girdi, ses, olay, "seslendirme", ses)
        return ses, olaylari_kelimeye(json_oku(olay))

    def _yardimci(self, mod: str, girdi: Path, ses: Path, olay: Path, is_adi: str, beklenen: Path,
                  paket: str | None = None) -> None:
        uv = shutil.which("uv")
        if not uv:
            raise UretimHatasi("uv bulunamadı (seslendirme yardımcısı uv ile çalışır)")
        komut = [uv, "run", "--quiet", "--no-project", "--with", paket or self.paket, "python", "-I", str(YARDIMCI),
                 mod, str(girdi), str(ses), str(olay)]
        r = _calistir(komut, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=900)
        if r.returncode != 0 or not beklenen.exists() or not olay.exists():
            raise UretimHatasi(f"{self.ad} {is_adi} başarısız: {(r.stderr or r.stdout or '').strip()[-800:]}")


class EdgeSes(Seslendirici):
    ad = "edge"


def _mai_istek_hatasi(mesaj: str) -> bool:
    """Azure MAI-Voice-2.1'in reddettiği istekler (ör. 1007 / Bad MAI Request / invalid_request)."""
    m = mesaj.casefold()
    return "bad mai request" in m or "invalid_request" in m or "error code: 1007" in m


# Bugüne kadar yayınlanan videoların sesleri. Ses değişince hepsi hazır sayılır: eski video yeniden üretilip yeniden
# paylaşılmaz. Yeni klon sürümü ya da Gemini sesi buraya eklenir, eskisi silinmez (test ayarla karşılaştırır).
KLON_SURUMLERI = ("vlk-harman-1",)
GEMINI_SESLERI = ("tr-TR-Iapetus:gemini-3.8-flash-tts",)


def yayin_sesleri(azure_konusmaci: str, dil: str) -> list[dict]:
    """Bu haberin videosu şimdiye dek hangi ses ayarlarıyla çıkmış olabilir."""
    azure = AzureSes(azure_konusmaci, dil).ayar()
    return [azure, *({**azure, "klon": k} for k in KLON_SURUMLERI),
            *(GeminiSes(g, dil, azure_konusmaci).ayar() for g in GEMINI_SESLERI if g.split("-")[0] == dil)]


class AzureSes(Seslendirici):
    ad = "azure"

    def eski_ayarlar(self) -> list[dict]:
        return [a for a in yayin_sesleri(self.konusmaci, self.dil) if a != self.ayar()]

    def on_kosul(self) -> None:
        eksik = [k for k in ("AZURE_SPEECH_KEY", "AZURE_SPEECH_REGION") if not os.environ.get(k)]
        if eksik:
            raise UretimHatasi(f"Azure için ortam değişkeni yok: {', '.join(eksik)} (önizleme için --ses edge)")

    def _seslendir_konusmaci(self, metin: str, klasor: Path, konusmaci: str) -> tuple[Path, list[dict]]:
        self.on_kosul()
        klasor.mkdir(parents=True, exist_ok=True)
        girdi, ses, olay = klasor / "tts-girdi.json", klasor / "ses.mp3", klasor / "tts-olaylar.json"
        json_yaz(girdi, {"metin": metin, "konusmaci": konusmaci, "hiz": HIZ, "dil": konusmaci[:5]})
        self._yardimci(self.ad, girdi, ses, olay, "seslendirme", ses)
        return ses, olaylari_kelimeye(json_oku(olay))

    def seslendir(self, metin: str, klasor: Path) -> tuple[Path, list[dict]]:
        konusmaci = self.konusmaci
        try:
            ses, sinirlar = self._seslendir_konusmaci(metin, klasor, konusmaci)
        except UretimHatasi as e:
            yedek = VARSAYILAN_KONUSMACI.get(self.dil)
            if ":" not in konusmaci or not yedek or yedek == konusmaci or not _mai_istek_hatasi(str(e)):
                raise
            # MAI-Voice-2.1 geçersiz istek/1007 verirse aynı dilin kararlı Neural sesine düşülür;
            # self.konusmaci ve manifest anahtarı korunur ki bekleyenler kuyruğu döngüye girmesin.
            for yol in (klasor / "ses.mp3", klasor / "tts-olaylar.json"):
                yol.unlink(missing_ok=True)
            ses, sinirlar = self._seslendir_konusmaci(metin, klasor, yedek)
            konusmaci = yedek
        if sinirlar:
            return ses, sinirlar
        return ses, self._tani(ses, klasor, konusmaci)

    def _tani(self, ses: Path, klasor: Path, konusmaci: str) -> list[dict]:
        # MAI-Voice kelime sınırı göndermiyor: zamanlar videoya giren mp3'ün kendisinden, Azure konuşma tanımayla
        # ölçülür. mp3, Remotion'ın da kullandığı ffmpeg ile açılır; böylece iki taraf aynı zaman çizgisini görür.
        wav, girdi, olay = klasor / "tani.wav", klasor / "tani-girdi.json", klasor / "tani-olaylar.json"
        ffmpeg("-i", str(ses), "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", str(wav))
        json_yaz(girdi, {"dil": konusmaci[:5]})
        self._yardimci("tani", girdi, wav, olay, "konuşma tanıma", wav)
        return tanima_sonlarini_kirp(olaylari_kelimeye(json_oku(olay)), sessizlikler(ses))


# Klon ses (yalnız video.klon.diller içindeki dillerde): anlatımı gerçek bir kişinin izinli klon sesi okur. Ses örneği
# ve model bu depoda ve iş koşucusunda durmaz; medya sunucusundaki dosya kuyruğuna metin bırakılır, hazır mp3 alınır.
# Kelime zamanları video.klon.zaman ile ölçülür: "whisper" (yerel, anahtarsız) ya da "azure" konuşma tanıma.
# Klon gelmezse video.klon.azure_yedek açıksa aynı dilin Azure sesine düşülür; kapalıysa video bu çalışmada atlanır.
KLON_HARF = {"A": "ey", "B": "bi", "C": "si", "D": "di", "E": "i", "F": "ef", "G": "ci", "H": "eyç", "I": "ay",
             "J": "cey", "K": "key", "L": "el", "M": "em", "N": "en", "O": "o", "P": "pi", "Q": "kyu", "R": "ar",
             "S": "es", "T": "ti", "U": "yu", "V": "vi", "W": "dabılyu", "X": "eks", "Y": "vay", "Z": "zed"}
KLON_KISALTMA = {"GTA", "EA", "AI", "UI", "AMD", "USB", "API", "IGN", "MMO", "NBA", "UFC", "EU", "UK", "USA", "ESA"}
KLON_OKUNUS = {"CTRL+A GAME": "Kontrol Ey Geym", "Control A Game": "Kontrol Ey Geym", "TL": "lira"}
# Yabancı adların Türkçe okunuşu (Fortnite → Fortnayt): klon model Türkçe okuduğu için İngilizce adı harf harf
# okuyordu (Cio, 2026-12-24). Sözlük kod dışında durur; yeni ad koda dokunmadan eklenir.
KLON_OKUNUS_DOSYASI = ROOT / "otomasyon" / "klon-okunus.json"
_HARF = "A-Za-zÇĞİÖŞÜçğıöşüÂÎÛâîûÉé"
_klon_sozluk_onbellek: dict[str, tuple[re.Pattern, dict[str, str]]] = {}
_KLON_BUYUK = re.compile(r"(?<![A-Za-zÇĞİÖŞÜçğıöşü0-9])[A-Z]{2,5}(?![A-Za-zÇĞİÖŞÜçğıöşü])")
_KLON_ROMA = re.compile(r"^[IVX]{2,5}$")
KLON_KAPALI_SN = 3 * 3600
_uyu = time.sleep


def klon_okunus_oku(yol: Path | None = None) -> dict[str, str]:
    """Yerleşik okunuşlar + otomasyon/klon-okunus.json ("okunus": yazım → okunuş). Dosya yoksa ya da bozuksa yalnız
    yerleşikler döner: bozuk sözlük video üretimini durdurmaz, yalnız uyarı yazılır."""
    sozluk = dict(KLON_OKUNUS)
    yol = yol or KLON_OKUNUS_DOSYASI
    try:
        ham = json.loads(Path(yol).read_text(encoding="utf-8")).get("okunus")
        if not isinstance(ham, dict):
            raise ValueError('"okunus" nesnesi yok')
    except FileNotFoundError:
        return sozluk
    except (OSError, ValueError, AttributeError) as e:
        print(f"uyarı: {yol} okunamadı, yabancı ad okunuşları uygulanmıyor: {str(e)[:120]}", file=sys.stderr)
        return sozluk
    sozluk.update({k.strip(): v.strip() for k, v in ham.items()
                   if isinstance(k, str) and isinstance(v, str) and k.strip() and v.strip()})
    return sozluk


def klon_okunus_uygula(metin: str, yol: Path | None = None) -> str:
    """Sözlükteki adları okunuşuyla değiştirir. Yalnız tam kelime eşleşir (eski kod kelimenin içini de değiştiriyordu:
    "TL" → "lira" yüzünden "Battlefield" → "Batliraefield"), büyük/küçük harf fark etmez, uzun anahtar önce gelir
    ("Call of Duty", "of"tan önce), kesmeden sonraki ek yerinde kalır. Sayıya bitişik birim de eşleşir ("950TL")."""
    yol = yol or KLON_OKUNUS_DOSYASI
    if str(yol) not in _klon_sozluk_onbellek:
        harita = {k.casefold(): v for k, v in klon_okunus_oku(yol).items()}
        secenek = "|".join(re.escape(k) for k in sorted(harita, key=len, reverse=True))
        _klon_sozluk_onbellek[str(yol)] = (
            re.compile(rf"(?<![{_HARF}])(?:{secenek})(?![{_HARF}0-9])", re.IGNORECASE), harita)
    kalip, harita = _klon_sozluk_onbellek[str(yol)]

    return kalip.sub(lambda m: harita.get(m.group().casefold(), m.group()), metin)


def klon_metni(metin: str, dil: str) -> str:
    """Klon modeline giden yazım: rakam, Roma rakamı ve kısaltma okunduğu gibi yazılır ("SP'den" → "es pi'den",
    "GTA VI" → "ci ti ey altı", "3.4" → "üç nokta dört"). Ölçüm (2026-12-07): model kısaltmayı ve rakamı yutuyordu.
    Harf okunuşları ve "nokta/virgül/yüzde" Türkçedir: başka dilde yalnız rakamlar o dilin okunuşuyla yazılır."""
    if dil != "tr":
        return "\n".join(re.sub(r" ([.,;:!?'])", r"\1", re.sub(r"[ \t]+", " ", s).strip())
                         for s in sayilari_oku(metin.replace("’", "'"), dil).split("\n"))
    metin = klon_okunus_uygula(metin.replace("’", "'"))

    def buyuk(m: re.Match) -> str:
        s = m.group()
        if _KLON_ROMA.match(s) and (n := roma_degeri(s)):
            return _tam_sayi_oku(n, dil)
        if s in KLON_KISALTMA or not set(s) & set("AEIOU"):
            return " ".join(KLON_HARF[c] for c in s)
        return s

    metin = _KLON_BUYUK.sub(buyuk, metin.replace("’", "'"))
    metin = re.sub(r"(?<![\d.,])(\d+)\.(\d{1,2})(?![\d.,]\d)(?!\d)", r"\1 nokta \2", metin)   # 3.4 (1.000 değil)
    metin = re.sub(r"(?<![\d.,])(\d+),(\d{1,2})(?!\d)", r"\1 virgül \2", metin)               # 8,5
    metin = re.sub(r"%\s*(?=\d)", "yüzde ", metin)
    metin = sayilari_oku(metin, dil)
    # sayilari_oku okunuşun iki yanına boşluk koyar: fazlası alınır, noktalama ve ek ("beş'te") sözcüğe yapışır.
    metin = "\n".join(re.sub(r" ([.,;:!?'])", r"\1", re.sub(r"[ \t]+", " ", s).strip()) for s in metin.split("\n"))
    return konusma_dili(metin) if dil == "tr" else metin


_UNLU_UYUMU = {"a": "ı", "ı": "ı", "e": "i", "i": "i", "o": "u", "u": "u", "ö": "ü", "ü": "ü"}
_KONUSMA_GELECEK = re.compile(r"\b(\w+?)(y?)(acağ|eceğ)[ıi]([mz])\b")
_KONUSMA = [(re.compile(k, re.IGNORECASE), y) for k, y in (
    (r"(?<=[ıiuü])yor(?=(?:sunuz|sun|lar\w*|du\w*|muş\w*|sa\w*|ken)?\b)", "yo"),   # geliyor → geliyo, yapıyorlar → yapıyolar
    (r"\bbir(?= \w)", "bi"),                                                      # bir şey → bi şey
    (r"\bbirkaç", "bikaç"),
    (r"\bdeğil", "diil"),
    (r"\b(bur|şur|or)a(?=d[ae])", r"\1"),                                          # burada → burda
    (r"\bnere(?=d[ae])", "ner"),
    (r"\b(içer|dışar|iler|yukar|aşağ)[iı](?=d[ae])", lambda m: m.group(1) + ("" if m.group(1)[-1] == "r" else "ı")),
    (r"\bdakika", "dakka"),
    (r"\bherhalde\b", "heralde"),
)]


def konusma_dili(metin: str) -> str:
    """Yazı dilini konuşma diline çevirir (yalnız klon sese giden yazım; altyazı senaryodaki yazımla kalır): "geliyor" →
    "geliyo", "bir şey değil" → "bi şey diil", "bakacağız" → "bakıcaz". Cio (2026-12-07): ses kitap okur gibi olmasın."""
    def gelecek(m: re.Match) -> str:
        govde, kaynastirma, ek, kisi = m.groups()
        unluler = [c for c in govde.lower() if c in _UNLU_UYUMU]
        if not unluler:
            return m.group()
        son = ("ca" if ek == "acağ" else "ce") + kisi
        if kaynastirma and govde[-1] in "ae":        # başlayacağız → başlıycaz
            return govde[:-1] + _UNLU_UYUMU[govde[-1]] + "y" + son
        if kaynastirma:                              # yiyeceğim → yiycem
            return govde + "y" + son
        return govde + _UNLU_UYUMU[unluler[-1]] + son  # yapacağım → yapıcam, göreceğiz → görücez

    metin = _KONUSMA_GELECEK.sub(gelecek, metin)
    for kalip, yeni in _KONUSMA:
        def degistir(m: re.Match, yeni=yeni) -> str:
            s = yeni(m) if callable(yeni) else m.expand(yeni)
            return s[:1].upper() + s[1:] if m.group()[:1].isupper() else s
        metin = kalip.sub(degistir, metin)
    return metin


def _scp(kaynak: str, hedef: str, sure: int = 120) -> bool:
    scp = shutil.which("scp")
    if not scp:
        raise UretimHatasi("scp bulunamadı")
    r = _calistir([scp, "-q", "-B", "-o", "ConnectTimeout=20", "--", kaynak, hedef], capture_output=True, text=True,
                  encoding="utf-8", errors="replace", timeout=sure)
    return r.returncode == 0


class KlonSes(AzureSes):
    def __init__(self, konusmaci: str, dil: str, klon: dict):
        super().__init__(konusmaci, dil)
        self.klon = klon

    def ayar(self) -> dict:
        return {**super().ayar(), "klon": self.klon["surum"]}

    def on_kosul(self) -> None:
        """Azure anahtarı yalnız Azure'a gerçekten gidilecekse gerekir (Azure tanıma ya da Azure yedek sesi)."""
        if self.klon.get("zaman", "azure") == "azure" or self.klon.get("azure_yedek", True):
            super().on_kosul()

    def _tani(self, ses: Path, klasor: Path, konusmaci: str) -> list[dict]:
        if self.klon.get("zaman", "azure") != "whisper":
            return super()._tani(ses, klasor, konusmaci)
        return self._whisper_tani(ses, klasor)

    def _kuyruk(self) -> str:
        kuyruk = (os.environ.get("VIDEO_KLON_KUYRUK") or self.klon["kuyruk"]).rstrip("/")
        if not HEDEF.match(kuyruk) or kuyruk.startswith("-"):
            raise UretimHatasi("video.klon.kuyruk kullanici@sunucu:/yol biçiminde olmalı")
        return kuyruk

    def kimlik(self, metin: str) -> str:
        return hashlib.sha256(json.dumps([klon_metni(metin, self.dil), self.klon["surum"]],
                                         ensure_ascii=False).encode()).hexdigest()[:12]

    def iste(self, metin: str, klasor: Path) -> str:
        """Metni sunucudaki kuyruğa bırakır (aynı metin aynı kimliği alır; sunucu hazır sonucu yeniden üretmez)."""
        kimlik = self.kimlik(metin)
        klasor.mkdir(parents=True, exist_ok=True)
        yol = klasor / f"{kimlik}.json"
        # "dil": sunucu modelinin hangi dilde okuyacağı (eski sunucu yalnız "metin"i okur, Türkçe sayar).
        json_yaz(yol, {"metin": klon_metni(metin, self.dil), "dil": self.dil})
        if not _scp(str(yol), f"{self._kuyruk()}/istek/{kimlik}.json"):
            raise UretimHatasi("klon isteği sunucuya bırakılamadı")
        return kimlik

    def _klon_sesi(self, metin: str, klasor: Path) -> Path:
        kapali = GECICI / "klon-kapali"
        if kapali.exists() and time.time() - kapali.stat().st_mtime < KLON_KAPALI_SN:
            raise UretimHatasi("klon sunucusu bu çalışmada süresinde yanıt vermedi")
        kimlik, kuyruk = self.kimlik(metin), self._kuyruk()
        klasor.mkdir(parents=True, exist_ok=True)
        durum_yolu = klasor / "klon-durum.json"

        def durum() -> dict | None:
            durum_yolu.unlink(missing_ok=True)
            if _scp(f"{kuyruk}/sonuc/{kimlik}.json", str(durum_yolu)) and durum_yolu.exists():
                return json_oku(durum_yolu)
            return None

        d = durum()
        if d is None:
            self.iste(metin, klasor)
            son = time.monotonic() + self.klon["bekleme_sn"]
            while d is None and time.monotonic() < son:
                _uyu(20)
                d = durum()
        if d is None:
            GECICI.mkdir(parents=True, exist_ok=True)
            kapali.write_text(datetime.now(TZ).isoformat(timespec="seconds"), encoding="utf-8")
            raise UretimHatasi("klon sesi süresinde gelmedi")
        if d.get("durum") != "tamam":
            raise UretimHatasi(f"klon sunucusu üretemedi: {str(d.get('neden'))[:200]}")
        ses = klasor / "ses.mp3"
        if not _scp(f"{kuyruk}/sonuc/{kimlik}.mp3", str(ses), 300) or not ses.exists():
            raise UretimHatasi("klon sesi indirilemedi")
        return ses

    def seslendir(self, metin: str, klasor: Path) -> tuple[Path, list[dict]]:
        self.on_kosul()
        try:
            ses = self._klon_sesi(metin, klasor)
            sinirlar = self._tani(ses, klasor, self.konusmaci)
            # Kalite kapısı: tanınan söz anlatımla yeterince örtüşmüyorsa (sayıklama, eksik cümle) klon kullanılmaz.
            # Tanıma konuşma dilini yazı diline çevirebilir ("geliyo" → "geliyor"): iki yazımdan iyi olan sayılır.
            # Harf düzeyinde ölçülür: _soz_norm boşlukları da siler, eski kelime listesi karşılaştırması tek parçaya
            # iniyor ve her klon sesini 0.00 ile eliyordu (Actions kayıtları, 2026-12-15/16: Vlk hiç kullanılmamış).
            taninan = _soz_norm(" ".join(w["k"] for w in sinirlar), self.dil)
            oran = max(difflib.SequenceMatcher(None, _soz_norm(y, self.dil), taninan, autojunk=False).ratio()
                       for y in (klon_metni(metin, self.dil), metin))
            if sinirlar and oran >= self.klon["en_az_eslesme"]:
                print(f"klon ses kullanıldı (eşleşme {oran:.2f})", file=sys.stderr)
                return ses, sinirlar
            neden = f"kalite kapısından geçmedi (eşleşme {oran:.2f})"
        except (UretimHatasi, OSError, ValueError, subprocess.TimeoutExpired) as e:
            neden = str(e)[:300]
        for ad in ("ses.mp3", "tts-olaylar.json", "tani.wav", "tani-olaylar.json"):
            (klasor / ad).unlink(missing_ok=True)
        if not self.klon.get("azure_yedek", True):
            raise KlonErtelendi(f"klon ses kullanılamadı, video sonraki çalışmaya kaldı: {neden}")
        # self.konusmaci ve manifest anahtarı korunur: video Azure sesiyle çıkar, kuyruk döngüye girmez.
        print(f"uyarı: klon ses yerine Azure sesi kullanılıyor: {neden}", file=sys.stderr)
        return super().seslendir(metin, klasor)


_simdi = lambda: datetime.now(TZ)  # noqa: E731 (testte saat verilir)


class GeminiSes(Seslendirici):
    """Google Gemini sesi (video.gemini). Kusursuz ses yoksa video bekler; başka sese düşülmez (Cio, 2026-12-24).
    Ücretsiz günlük sınır küçük olabilir: gelen ham ses denetimden önce saklanır (GECICI/gemini-ham), aynı metin için
    yeniden istek yalnız ses kusurluysa atılır."""
    ad = "gemini"
    GUNLUK_SES, TOPLAM_SES = 2, 6           # metin başına gelen ses
    GUNLUK_ISTEK = 4                        # metin başına istek; yanıtsız kalan ve reddedilen de sayılır
    DENEME = {"gecici": 2, "dakika": 3}     # tek ses için art arda istek
    EN_UZUN_BEKLEME = 90
    SAKLAMA_GUN = 10

    def __init__(self, konusmaci: str, dil: str, azure_konusmaci: str):
        super().__init__(konusmaci, dil)
        self.azure_konusmaci = azure_konusmaci

    def ayar(self) -> dict:
        return {"saglayici": self.ad, "konusmaci": self.konusmaci}

    def eski_ayarlar(self) -> list[dict]:
        return [a for a in yayin_sesleri(self.azure_konusmaci, self.dil) if a != self.ayar()]

    def _istek(self, metin: str) -> dict:
        return video_gemini.govde(video_gemini.ses_metni(metin), self.konusmaci)

    def onbellek_kimligi(self, metin: str) -> list:
        return [metin, self.ayar(), video_gemini.kimlik(self._istek(metin))]

    def _iste(self, istek: dict, harca) -> bytes:
        """harca(): isteği atılmadan önce sayar, günlük pay bittiyse SesErtelendi verir."""
        anahtar_ = (os.environ.get("GEMINI_API_KEY") or "").strip()
        if not anahtar_:
            raise UretimHatasi("Gemini sesi için GEMINI_API_KEY ortam değişkeni yok")
        kapali = GECICI / "gemini-kapali"
        if kapali.exists() and time.time() - kapali.stat().st_mtime < KLON_KAPALI_SN:
            raise SesErtelendi(f"Gemini bu çalışmada kapalı: {kapali.read_text(encoding='utf-8')}")
        sayac: dict[str, int] = {}
        while True:
            harca()
            try:
                return video_gemini.iste(istek, anahtar_)
            except video_gemini.GeminiHatasi as e:
                if e.tur == "kalici":
                    raise UretimHatasi(f"Gemini isteği reddetti: {e}") from None
                sayac[e.tur] = sayac.get(e.tur, 0) + 1
                bekle = 20.0 if e.tur == "gecici" else (60.0 if e.bekle is None else e.bekle) + 1
                if sayac[e.tur] < self.DENEME.get(e.tur, 0) and bekle <= self.EN_UZUN_BEKLEME:
                    print(f"uyarı: Gemini yanıt vermedi, {bekle:.0f} sn sonra yeniden: {e}", file=sys.stderr)
                    _uyu(bekle)
                    continue
                # Kota, kredi ya da süren arıza: aynı çalışmanın sonraki videoları boşuna istek atmasın.
                GECICI.mkdir(parents=True, exist_ok=True)
                kapali.write_text(str(e), encoding="utf-8")
                raise SesErtelendi(f"Gemini sesi alınamadı, video sonraki çalışmaya kaldı: {e}") from None

    def seslendir(self, metin: str, klasor: Path) -> tuple[Path, list[dict]]:
        istek = self._istek(metin)
        depo = GECICI / "gemini-ham"
        ham = depo / video_gemini.kimlik(istek)
        ham.mkdir(parents=True, exist_ok=True)
        durum_yolu = ham / "durum.json"
        # sesler: [{"ad", "gun", "kusur"}]; kusur None = henüz denetlenmedi, "" = geçti
        sesler, istekler = self._durum_oku(durum_yolu)  # istekler: {kota günü: istek sayısı}

        def yaz() -> None:
            json_yaz(durum_yolu, {"sesler": sesler, "istekler": istekler})

        def harca() -> None:
            # Google'ın günlük sınırı Pasifik gece yarısı yenilenir; sayaç da o günle döner.
            gun = _simdi().astimezone(timezone(timedelta(hours=-8))).date().isoformat()
            if istekler.get(gun, 0) >= self.GUNLUK_ISTEK:
                raise SesErtelendi(f"bugün bu metin için {self.GUNLUK_ISTEK} Gemini isteği atıldı, video yarına kaldı")
            istekler[gun] = istekler.get(gun, 0) + 1
            yaz()

        yaz()  # tarih tazelenir: beklenen metnin sesi temizlenmez
        self._eskileri_sil(depo)
        klasor.mkdir(parents=True, exist_ok=True)
        while True:
            for kayit in sesler:
                if kayit["kusur"] or not (ham / kayit["ad"]).exists():
                    continue
                kayit["kusur"], ses, kelimeler = self._denetle(metin, (ham / kayit["ad"]).read_bytes(), klasor)
                yaz()
                if not kayit["kusur"]:
                    return ses, kelimeler
                print(f"uyarı: Gemini sesi elendi ({kayit['ad']}): {kayit['kusur']}", file=sys.stderr)
            bugun = _simdi().date().isoformat()
            son = sesler[-1]["kusur"] if sesler else ""
            if len(sesler) >= self.TOPLAM_SES:
                print(f"uyarı: bu metin {len(sesler)} kez kusurlu okundu, yeni istek atılmıyor; elle bakılmalı: "
                      f"{metin[:60]!r}", file=sys.stderr)
            if len(sesler) >= self.TOPLAM_SES or sum(k["gun"] == bugun for k in sesler) >= self.GUNLUK_SES:
                raise SesErtelendi(f"Gemini sesi kalite kapısından geçmedi, video bekliyor: {son}")
            ses_ham = self._iste(istek, harca)
            ad = f"ses-{len(sesler) + 1}.wav"
            (ham / ad).write_bytes(ses_ham)
            sesler.append({"ad": ad, "gun": bugun, "kusur": None})
            yaz()

    @staticmethod
    def _durum_oku(yol: Path) -> tuple[list[dict], dict[str, int]]:
        """Dosya yoksa, okunamıyorsa ya da biçimi bozuksa henüz ses yok sayılır: önbellek videoyu çökertmez."""
        try:
            durum = json_oku(yol)
        except (OSError, ValueError):
            return [], {}
        durum = durum if isinstance(durum, dict) else {}
        sesler, istekler = durum.get("sesler"), durum.get("istekler")
        if not isinstance(sesler, list) or not all(
                isinstance(k, dict) and isinstance(k.get("ad"), str) and isinstance(k.get("gun"), str)
                and isinstance(k.get("kusur", 0), str | None) for k in sesler):
            sesler = []
        if not isinstance(istekler, dict) or not all(isinstance(n, int) for n in istekler.values()):
            istekler = {}
        return sesler, istekler

    def _denetle(self, metin: str, ham: bytes, klasor: Path) -> tuple[str, Path, list[dict]]:
        """(kusur, videoya girecek mp3, kelime zamanları). Kusurluysa mp3 silinir."""
        okunan = video_gemini.ses_metni(metin)
        ses, wav = klasor / "ses.mp3", klasor / "ham.wav"
        if kusur := video_gemini.ses_kusuru(ham, tahmini_sure(okunan, self.dil)):
            return kusur, ses, []
        wav.write_bytes(ham)
        lufs, tepe = ses_duzeyi(wav)
        ffmpeg("-i", str(wav), "-af", video_gemini.teslim_suzgeci(lufs, tepe, video_gemini.sure(ham)),
               "-c:a", "libmp3lame", "-b:a", "128k", str(ses))
        kelimeler = self._whisper_tani(ses, klasor)
        kusur = okuma_kusuru(okunan, " ".join(w["k"] for w in kelimeler), self.dil)
        if kusur:
            ses.unlink(missing_ok=True)
        return kusur, ses, kelimeler

    def _eskileri_sil(self, depo: Path) -> None:
        sinir = time.time() - self.SAKLAMA_GUN * 86400
        for d in depo.iterdir():
            durum = d / "durum.json"
            if durum.exists() and durum.stat().st_mtime < sinir:
                shutil.rmtree(d, ignore_errors=True)


class BekleyenSes(GeminiSes):
    """Dil video.gemini.diller listesinde yok ya da video.gemini hiç yok: dil sessizce başka sese geçmez, videosu bekler (Cio, 2026-12-24).
    Ses ayarı Gemini'ninkiyle aynıdır, hazır videolar hazır sayılmayı sürdürür."""
    def seslendir(self, metin: str, klasor: Path) -> tuple[Path, list[dict]]:
        raise SesErtelendi("Türkçe ses kapalı (video.gemini yok ya da diller listesi boş, video.klon.etkin kapalı), video bekliyor")


def tanima_sonlarini_kirp(kelimeler: list[dict], duraklar: list[tuple[float, float]]) -> list[dict]:
    """Konuşma tanıma kelime başlarını sesle ölçer (durak sonrası başlar konuşmanın başlangıcına ~16 ms yakın), ama
    durak önündeki kelimenin süresini durağın ~150 ms içine uzatır (ölçüm 2026-11-16). O bitiş durak başına çekilir.
    Yalnız kelimenin bittiği durak sayılır: birleşik tanıma kelimesi ("EA app, Steam, Epic" → "epic") araya giren
    duraklarda kesilmez. Durak kelimenin ortasındaysa (sonraki kelime durak bitmeden başlıyorsa) dokunulmaz."""
    yeni = [dict(w) for w in kelimeler]
    for d0, d1 in duraklar:
        for i, w in enumerate(yeni):
            sonraki = yeni[i + 1]["b"] if i + 1 < len(yeni) else None
            if w["b"] < d0 < w["s"] <= d1 + 0.1 and (sonraki is None or sonraki >= d1 - 0.05):
                w["s"] = round(max(d0, w["b"] + 0.05), 3)
    return yeni


SESLENDIRICILER = {"edge": EdgeSes, "azure": AzureSes}


def konusmaci_listesi(konusmaci: "str | list | dict", dil: str) -> list[str]:
    """Ayardan dilin ses listesi: dil → liste/tek ses haritası, liste ya da tek ses kabul edilir. Ayardaki ses yalnız
    kendi dilinde kullanılır (tr-TR sesi İngilizce metni okumasın); hiçbiri uymazsa dilin varsayılan sesi."""
    if isinstance(konusmaci, dict):
        konusmaci = konusmaci.get(dil) or []
    if isinstance(konusmaci, str):
        konusmaci = [konusmaci] if konusmaci else []
    liste = [k for k in konusmaci if isinstance(k, str) and k.split("-")[0].lower() == dil]
    return liste or ([VARSAYILAN_KONUSMACI[dil]] if dil in VARSAYILAN_KONUSMACI else [])


def seslendirici(ad: str, konusmaci: "str | list | dict", dil: str, haber_id: str = "",
                 klon: dict | None = None, gemini: dict | None = None) -> Seslendirici:
    """`konusmaci` dil → 3 sesli liste haritası (sosyal/ayarlar.json video.konusmaci), liste ya da tek ses adıdır.
    Hangisinin okuyacağı haber kimliğinden türeyen sabit sayıyla seçilir (aynı haber her çalışmada aynı sesi alır).
    Edge'de MAI sesi ("Ad:MAI-...") yoktur: yerel önizlemede (--ses edge) listedeki Neural seslerden biri seçilir."""
    if ad not in SESLENDIRICILER:
        raise UretimHatasi(f"bilinmeyen ses sağlayıcı: {ad!r} (edge veya azure)")
    secilen = video_hf.ses_sec(konusmaci_listesi(konusmaci, dil), haber_id, edge=ad == "edge")
    if ad == "edge" and ":" in secilen:
        secilen = VARSAYILAN_KONUSMACI.get(dil, "")
    if ad == "azure" and klon and klon.get("etkin") and dil in klon["diller"]:
        return KlonSes(secilen, dil, klon)
    if ad == "azure" and (gemini or klon):  # Gemini'nin dilini, ayarı eksik ya da kapalıyken de başka ses okumaz
        ses = gemini["konusmaci"] if gemini else GEMINI_SESLERI[-1]
        if dil == ses.split("-")[0]:
            return (GeminiSes if gemini and dil in gemini["diller"] else BekleyenSes)(ses, dil, secilen)
    return SESLENDIRICILER[ad](secilen, dil)


def ayarli_seslendirici(ayar: dict, dil: str, haber_id: str, ses: str | None = None) -> Seslendirici:
    """Haberi okuyacak ses. Gemini sesinin dilinde (Türkçe): video.klon.etkin açıksa Vlk, değilse Gemini; dil
    video.gemini.diller listesinde yoksa ya da video.gemini hiç yoksa video bekler. Diğer dillerde video.klon açıksa ve
    o dili okuyorsa Vlk, yoksa video.ses."""
    klon = ayar.get("klon") or {"diller": [], "etkin": False}
    return seslendirici(ses or ayar["ses"], ayar["konusmaci"], dil, haber_id, klon, ayar.get("gemini"))


def ses_yollari(ayar: dict, diller: list[str]) -> list[str]:
    """Bu dillerin videoları hangi hizmetlere gider (iş koşucusu hangi anahtarın gerektiğini buradan öğrenir)."""
    yollar = set()
    for dil in diller:
        sesci = ayarli_seslendirici(ayar, dil, "")
        vlk = isinstance(sesci, KlonSes) and sesci.klon["zaman"] == "whisper" and not sesci.klon["azure_yedek"]
        yollar.add("vlk" if vlk else "bekliyor" if isinstance(sesci, BekleyenSes) else sesci.ad)
    return sorted(yollar)


def hazir_anahtarlar(sesci: Seslendirici, haber: dict, dil: str, senaryo: dict, ek) -> list[str]:
    """Videonun hazır sayılacağı anahtarlar: ilki geçerli ses ayarınınki, kalanı yerini aldığı ayarlarınki."""
    return [anahtar(haber, dil, senaryo, a, ek) for a in (sesci.ayar(), *sesci.eski_ayarlar())]


def olaylari_kelimeye(ham: dict) -> list[dict]:
    """Yardımcının ham olayları (100 ns birim) → [{k, b, s}] saniye."""
    cikti = []
    for o in ham.get("olaylar", []):
        if not isinstance(o.get("metin"), str) or not o["metin"].strip():
            continue
        b = int(o["bas"]) / 1e7
        cikti.append({"k": o["metin"], "b": round(b, 3), "s": round(b + int(o["sure"]) / 1e7, 3)})
    cikti.sort(key=lambda w: w["b"])
    return cikti


def sessizlikler(yol: Path) -> list[tuple[float, float]]:
    """Sesteki duraklar (ffmpeg silencedetect): [(baş, bitiş)] saniye."""
    r = _kos([*_arac("ffmpeg"), "-hide_banner", "-nostats", "-i", str(yol), "-af",
              f"silencedetect=noise={DURAK_DB}dB:d={DURAK_SN}", "-f", "null", "-"], cwd=VIDEO, timeout=300)
    bas = [float(x) for x in re.findall(r"silence_start: (-?[0-9.]+)", r.stderr)]
    bit = [float(x) for x in re.findall(r"silence_end: ([0-9.]+)", r.stderr)]
    duraklar = []
    for b, e in zip(bas, bit):
        # silencedetect uzun bir durağı bazen 10 ms arayla ikiye böler (MAI sesinde ölçüldü); tek durak sayılır.
        if duraklar and b - duraklar[-1][1] < 0.03:
            duraklar[-1] = (duraklar[-1][0], e)
        else:
            duraklar.append((max(0.0, b), e))
    return duraklar


def ses_duzeyi(yol: Path) -> tuple[float, float]:
    """(ortalama ses düzeyi LUFS, tepe dB)."""
    r = _kos([*_arac("ffmpeg"), "-hide_banner", "-nostats", "-i", str(yol), "-af", "ebur128=peak=true", "-f", "null",
              "-"], cwd=VIDEO, timeout=300)
    ozet = r.stderr[r.stderr.rfind("Summary:"):]
    lufs, tepe = re.search(r"I:\s+(-?[\d.]+) LUFS", ozet), re.search(r"Peak:\s+(-?[\d.]+) dBFS", ozet)
    if not lufs or not tepe:
        raise UretimHatasi("ses düzeyi ölçülemedi")
    return float(lufs[1]), float(tepe[1])


def sesle_hizala(kelimeler: list[dict], duraklar: list[tuple[float, float]]) -> list[dict]:
    """Seslendiricinin kelime zamanlarını gerçek sese oturtur.

    Ölçüm (edge, 2026-11-16): kelime sınırları sesten ~95 ms önde; paragraf başındaki kelime duraklamanın bir
    kısmını kendine sayıp ~330 ms önde başlıyordu, altyazı sözden önce yanıyordu. Azure'un kendi kelime sınırları da
    aynı (Ahmet: bitişler ~94 ms, durak sonrası başlar ~313 ms önde). Önce duraklardan önceki kelime bitişleriyle sabit
    kayma bulunur, sonra her durağın bittiği andaki kelimenin başı konuşmanın başladığı ana çekilir.
    Konuşma tanımadan gelen zamanlar sesin kendisinden ölçüldüğü için kaymaz: durak önündeki kelimenin bitişi durağın
    ~150 ms içine taşar, o fark aralık dışında kalır ve kayma sıfır çıkar.
    """
    if not kelimeler or not duraklar:
        return kelimeler
    farklar = []
    for d0, _ in duraklar:
        # Duraktan önce başlamış kelimelerden bitişi durak başına en yakın olan: duraktan hemen önceki söz.
        once = [d0 - w["s"] for w in kelimeler if w["b"] < d0]
        if d0 > 0.05 and once and -0.05 <= min(once, key=abs) <= 0.3:
            farklar.append(min(once, key=abs))
    kayma = min(0.25, max(0.0, sorted(farklar)[len(farklar) // 2])) if farklar else 0.0
    yeni = [{**w, "b": w["b"] + kayma, "s": w["s"] + kayma} for w in kelimeler]
    for d0, d1 in duraklar:
        i = next((j for j, w in enumerate(yeni) if w["s"] > d1), None)
        if i is None:
            continue
        w = yeni[i]
        # Durağı çok önceden başlayıp içine alan kelime (birleşik tanıma kelimesi) durak sonrasına taşınmaz.
        if (d0 - 0.15 <= w["b"] < d1 - 0.04 < w["s"] - 0.09
                and (i == 0 or yeni[i - 1]["s"] <= d1 + 0.02)):
            w["b"] = d1
    return [{**w, "b": round(w["b"], 3), "s": round(w["s"], 3)} for w in yeni]


# ---------------------------------------------------------------- render

def _node() -> str:
    node = shutil.which("node")
    if not node:
        raise UretimHatasi("node bulunamadı")
    if not REMOTION_CLI.exists():
        raise UretimHatasi("video/node_modules yok: önce `npm ci` (video klasöründe)")
    return node


def _kos(komut: list[str], **kw) -> subprocess.CompletedProcess:
    r = _calistir(komut, capture_output=True, text=True, encoding="utf-8", errors="replace", **kw)
    if r.returncode != 0:
        raise UretimHatasi(f"{Path(komut[1]).name if len(komut) > 1 else komut[0]} başarısız: "
                           f"{(r.stderr or r.stdout or '').strip()[-1500:]}")
    return r


def _arac(ad: str) -> list[str]:
    """ffmpeg/ffprobe komutu: Remotion kuruluysa onun paketlisi (eski yol, aynı kodek ayarları), değilse sistemdeki."""
    if REMOTION_CLI.exists():
        return [_node(), str(REMOTION_CLI), ad]
    dizin = video_hf.ffmpeg_dizini()
    yol = Path(dizin) / (ad + (".exe" if os.name == "nt" else "")) if dizin else None
    if yol and yol.exists():
        return [str(yol)]
    sistem = shutil.which(ad)
    if not sistem:
        raise UretimHatasi(f"{ad} bulunamadı (ffmpeg kurulu olmalı)")
    return [sistem]


def ffmpeg(*arg: str) -> None:
    _kos([*_arac("ffmpeg"), "-hide_banner", "-loglevel", "error", "-y", *arg], cwd=VIDEO, timeout=900)


def medya_bilgisi(yol: Path) -> dict:
    r = _kos([*_arac("ffprobe"), "-v", "error", "-show_entries", "format=duration:stream=codec_type,width,height",
              "-of", "json", str(yol)], cwd=VIDEO, timeout=120)
    ham = json.loads(r.stdout)
    video = next((s for s in ham.get("streams", []) if s.get("codec_type") == "video"), {})
    return {"sure": float(ham["format"]["duration"]), "genislik": video.get("width"), "yukseklik": video.get("height"),
            "ses_var": any(s.get("codec_type") == "audio" for s in ham.get("streams", []))}


def guvenli_denetle(is_klasoru: Path, cikti=print) -> dict:
    """Her kareyi ve kapağı ölçer (render.mjs --denetle): bir yazı ya da çip karenin güvenli alanından çıkar ya da
    platform düğmelerinin altına girerse üretim durur. Sınırlar video/src/olcu/duzen.json "guvenli" alanında."""
    rapor = is_klasoru / "denetim.json"
    komut = [_node(), str(VIDEO / "render.mjs"), "--girdi", str(is_klasoru / "zamanli.json"), "--denetle", str(rapor)]
    r = _calistir(komut, capture_output=True, text=True, encoding="utf-8", errors="replace", cwd=VIDEO, timeout=1800)
    if r.returncode not in (0, 3) or not rapor.exists():
        raise UretimHatasi(f"güvenli alan denetimi başarısız: {(r.stderr or r.stdout or '').strip()[-1500:]}")
    sonuc = json_oku(rapor)
    if sonuc["ihlal_sayisi"]:
        ilk = "; ".join(f"{i['metin']!r} {i['yon']} {i['kare_sayisi']} kare, en çok {i['en_cok']} px"
                        for i in sonuc["ihlaller"][:5])
        raise UretimHatasi(f"güvenli alan denetimi: {sonuc['ihlal_sayisi']} ihlal ({ilk}); rapor: {rapor}")
    cikti(f"güvenli alan denetimi: {sonuc['kare_sayisi']} ölçüm, {sonuc['oge_sayisi']} öğe, ihlal yok")
    return sonuc


def props_kur(haber: dict, dil: str, hazir: dict, zaman: dict) -> dict:
    fps = 30
    return {"surum": 1, "id": haber["id"], "dil": dil, "fps": fps, "boyut": [1080, 1920], "ses": "ses.mp3",
            "sure": zaman["sure"], "kapak_kare": kapak_karesi(zaman["sahneler"][0], fps),
            "haber": {"oyun": haber.get("oyun", ""), "tur": haber.get("tur") if haber.get("tur") in TURLER else "haber",
                      "tur_etiket": TUR_ETIKET.get(dil, TUR_ETIKET["en"]).get(haber.get("tur"), ""),
                      "platformlar": [{"ad": p.upper(), "renk": platform_anahtari(p)}
                                      for p in (haber.get("platform") or [])[:4]],
                      "tarih": haber.get("tarih", ""), "tarih_metin": tarih_metni(haber["tarih"], dil)},
            "sahneler": zaman["sahneler"], "kelimeler": zaman["kelimeler"], "parcalar": zaman["parcalar"]}


MOTORLAR = ("hyperframes", "remotion")


def _hf_cizim(is_klasoru: Path, props: dict, haber: dict, girdi: dict, ses_yolu: Path, dosya: dict, cikti) -> dict:
    """Hyperframes motoru: tema + oyun videosu + proje klasörü, güvenli alan denetimi (çizimden önce), çizim, 1080p sıkıştırma, kapak.
    Dönen: {ham, tema, crf, oyun_video}; 720/540 çıkışlarını ve vtt yi uret() ortak kısmı yapar."""
    foto = video_hf.foto_hazirla(haber["id"], GECICI / "gorsel", is_klasoru / "foto.jpg", cikti, haber=haber)
    oyun_video = video_hf.oyun_video_hazirla(
        haber["id"], GECICI / "video_kaynak", is_klasoru / "oyun.mp4",
        sure=float(props["sure"]), cikti=cikti, haber=haber, kos=_calistir,
    )
    tema = video_hf.tema_sec(haber, girdi, foto)
    json_yaz(is_klasoru / "tema.json", tema)
    cikti(f"tema: {tema['paket']} (renk kaynağı: {tema['renk']}, oyun: {tema['oyun'] or '-'}, oyun_video: {'var' if oyun_video else 'yok'})")
    hf = video_hf.klasor_kur(is_klasoru / "hf", props, tema, ses_yolu, foto, oyun_video=oyun_video)
    video_hf.guvenli_denetle(hf, props, is_klasoru / "denetim.json", cikti, kos=_calistir)
    ham = is_klasoru / "ham-1080.mp4"
    bas = time.monotonic()
    video_hf.render(hf, ham, kos=_calistir, fps=props["fps"])
    render_sure = time.monotonic() - bas
    crf = video_hf.sikistir(ham, is_klasoru / dosya["mp4_1080"], kos=_calistir)
    kapak_hedef = is_klasoru / dosya["kapak"]
    try:
        kapak_foto = video_hf.foto_hazirla(haber["id"], GECICI / "gorsel", is_klasoru / "kapak-foto.jpg", cikti,
                                           haber=haber, dikey_tercih=True) or foto
        bas_veri = (props["sahneler"][0].get("veri") or {}) if props.get("sahneler") else {}
        video_hf.kapak_ciz(
            kapak_hedef,
            foto=kapak_foto,
            baslik=bas_veri.get("baslik") or props["haber"].get("oyun", ""),
            vurgu=bas_veri.get("vurgu") or [],
            tur_etiket=props["haber"].get("tur_etiket", ""),
            oyun=props["haber"].get("oyun", ""),
            palet=tema["palet"],
            dil=props.get("dil", "tr"),
        )
    except ImportError:
        an = min(max(props["kapak_kare"] / props["fps"], 0.8), max(0.2, props["sahneler"][0]["bit"] - 0.2))
        video_hf.kapak_cikar(is_klasoru / dosya["mp4_1080"], an, kapak_hedef, kos=_calistir)
    return {"ham": ham, "tema": tema, "crf": crf, "render_sure": render_sure, "oyun_video": bool(oyun_video)}


def _remotion_cizim(is_klasoru: Path, ses_yolu: Path, dosya: dict, cikti) -> dict:
    """Eski motor (--motor remotion): senaryo/ses/zamanlama aynı, çizim Remotion ile."""
    guvenli_denetle(is_klasoru, cikti)  # çizimden önce: bozuk video hiç çizilmez
    ham = is_klasoru / "ham-1080.mp4"
    bas = time.monotonic()
    _kos([_node(), str(VIDEO / "render.mjs"), "--girdi", str(is_klasoru / "zamanli.json"), "--ses", str(ses_yolu),
          "--video", str(ham), "--kapak", str(is_klasoru / dosya["kapak"])], cwd=VIDEO, timeout=3600)
    render_sure = time.monotonic() - bas
    ffmpeg("-i", str(ham), "-c", "copy", "-movflags", "+faststart", str(is_klasoru / dosya["mp4_1080"]))
    return {"ham": ham, "tema": None, "crf": None, "render_sure": render_sure}


def uret(haber_id: str, dil: str, ses: str | None = None, yukle: bool = False, zorla: bool = False,
         cikti=print, motor: str = "hyperframes", onizleme: Path | None = None, tema_paketi: str | None = None) -> dict:
    """Videoyu üretir. onizleme=KLASOR: çıktı o klasöre yazılır; manifest (data/videolar.json) ve yükleme atlanır (yerel
    deneme). tema_paketi yalnız onizlemede verilebilir (zorunlu paket denemesi)."""
    if motor not in MOTORLAR:
        raise UretimHatasi(f"bilinmeyen motor: {motor!r} ({', '.join(MOTORLAR)})")
    if onizleme and yukle:
        raise UretimHatasi("önizleme çıktısı yüklenmez (--onizleme ile --yukle birlikte verilmez)")
    if tema_paketi and (not onizleme or motor != "hyperframes"):
        raise UretimHatasi("--tema yalnız Hyperframes önizlemesinde (--onizleme) verilebilir")
    ayar = video_ayari()
    icerik = haberler()
    haber = haber_bul(haber_id, icerik)
    senaryo = senaryo_oku(haber_id, dil)
    hazir = senaryo_hazirla(senaryo, haber, dil)
    for u in hazir["uyarilar"]:
        cikti(f"uyarı: {u}")
    sesci = ayarli_seslendirici(ayar, dil, haber_id, ses)
    try:
        girdi = video_hf.tema_girdisi(haber, senaryo, icerik, tema_paketi) if motor == "hyperframes" else None
    except video_hf.TemaHatasi as e:
        raise UretimHatasi(str(e)) from e
    k, *eski = hazir_anahtarlar(sesci, haber, dil, senaryo, video_hf.anahtar_eki(girdi) if girdi else None)
    m = manifest_oku()
    mevcut = m["videolar"].get(haber_id, {}).get(dil)
    taban = f"{haber_id}-{dil}-{k}"
    if (mevcut and mevcut.get("anahtar") in (k, *eski) and not yeniden_yapilacak(mevcut, k)
            and not zorla and not onizleme):
        cikti(f"atlandı: {haber_id} {dil} zaten hazır (anahtar {mevcut['anahtar']})")
        if yukle:
            yukle_dosyalar([CIKTI / mevcut[a] for a in ("mp4_1080", "mp4_720", "mp4_540", "kapak", "vtt")
                            if mevcut.get(a)], ayar["yukleme_hedefi"], cikti)
        return mevcut
    bas_zaman = time.monotonic()
    ses_anahtari = hashlib.sha256(json.dumps(sesci.onbellek_kimligi(hazir["tts"]), ensure_ascii=False).encode()).hexdigest()[:12]
    ses_klasoru = GECICI / "ses" / ses_anahtari
    if (ses_klasoru / "ses.mp3").exists() and (ses_klasoru / "kelimeler.json").exists():
        ses_yolu, sinirlar = ses_klasoru / "ses.mp3", json_oku(ses_klasoru / "kelimeler.json")
        cikti(f"ses önbellekten: {ses_klasoru.relative_to(ROOT)}")
    else:
        ses_yolu, sinirlar = sesci.seslendir(hazir["tts"], ses_klasoru)
        json_yaz(ses_klasoru / "kelimeler.json", sinirlar)
    if not sinirlar:
        raise UretimHatasi("seslendirme kelime zamanı vermedi")
    # Önbellekte seslendiricinin ham zamanları durur; sese oturtma her üretimde aynı sesten yeniden hesaplanır.
    duraklar = sessizlikler(ses_yolu)
    sinirlar = sesle_hizala(sinirlar, duraklar)
    ses_suresi = medya_bilgisi(ses_yolu)["sure"]
    zaman = zamanla(hazir, sinirlar, ses_suresi, duraklar)
    if not EN_KISA <= zaman["sure"] <= EN_UZUN:
        raise UretimHatasi(f"video süresi {zaman['sure']:.1f} sn; {EN_KISA:.0f}–{EN_UZUN:.0f} sn olmalı, anlatımı ayarlayın")
    is_klasoru = GECICI / taban
    is_klasoru.mkdir(parents=True, exist_ok=True)
    props = props_kur(haber, dil, hazir, zaman)
    json_yaz(is_klasoru / "zamanli.json", props)
    dosya = {"mp4_1080": f"{taban}-1080.mp4", "mp4_720": f"{taban}-720.mp4", "mp4_540": f"{taban}-540.mp4",
             "kapak": f"{taban}-kapak.jpg", "vtt": f"{taban}.vtt"}
    try:
        cizim = (_hf_cizim(is_klasoru, props, haber, girdi, ses_yolu, dosya, cikti) if motor == "hyperframes"
                 else _remotion_cizim(is_klasoru, ses_yolu, dosya, cikti))
    except video_hf.TemaHatasi as e:
        raise UretimHatasi(str(e)) from e
    ham_video, render_sure = cizim["ham"], cizim["render_sure"]
    for ad, boy, crf, ses_bit in (("mp4_720", "720:1280", "24", "96k"), ("mp4_540", "540:960", "26", "80k")):
        ffmpeg("-i", str(ham_video), "-vf", f"scale={boy}:flags=lanczos", "-c:v", "libx264", "-preset", "slow",
               "-crf", crf, "-pix_fmt", "yuv420p", "-colorspace", "bt709", "-color_primaries", "bt709",
               "-color_trc", "bt709", "-color_range", "tv", "-c:a", "aac", "-b:a", ses_bit, "-movflags", "+faststart",
               str(is_klasoru / dosya[ad]))
    (is_klasoru / dosya["vtt"]).write_text(vtt_yaz(props["kelimeler"], props["parcalar"]), encoding="utf-8",
                                           newline="\n")
    olcum = {}
    for ad, boy in (("mp4_1080", (1080, 1920)), ("mp4_720", (720, 1280)), ("mp4_540", (540, 960))):
        b = medya_bilgisi(is_klasoru / dosya[ad])
        if (b["genislik"], b["yukseklik"]) != boy or not b["ses_var"] or not EN_KISA <= b["sure"] <= EN_UZUN:
            raise UretimHatasi(f"{dosya[ad]}: beklenmeyen çıktı {b}")
        olcum[ad] = {**b, "bayt": (is_klasoru / dosya[ad]).stat().st_size}
    hedef = Path(onizleme) if onizleme else CIKTI
    hedef.mkdir(parents=True, exist_ok=True)
    for ad in dosya.values():
        os.replace(is_klasoru / ad, hedef / ad)
    kayit = {"anahtar": k, "sure": round(olcum["mp4_1080"]["sure"], 1), **dosya,
             "uretildi": datetime.now(TZ).isoformat(timespec="seconds")}
    if not onizleme:
        m = manifest_oku()  # render uzun sürer; arada başka yazım olduysa onu koru
        manifest_yaz(manifest_guncelle(m, haber_id, dil, kayit))
    toplam = time.monotonic() - bas_zaman
    cikti(json.dumps({"hazir": haber_id, "dil": dil, "anahtar": k, "motor": motor,
                      "tema": (cizim["tema"] or {}).get("paket"), "oyun_video": bool(cizim.get("oyun_video")),
                      "ses": sesci.konusmaci, "sure": kayit["sure"],
                      "render_sn": round(render_sure, 1), "toplam_sn": round(toplam, 1),
                      "dosyalar": {a: {"ad": dosya[a], "bayt": o["bayt"]} for a, o in olcum.items()}},
                     ensure_ascii=False))
    if yukle:
        yukle_dosyalar([CIKTI / ad for ad in dosya.values()], ayar["yukleme_hedefi"], cikti)
    return kayit


def yukle_dosyalar(dosyalar: list[Path], hedef: str, cikti=print) -> bool:
    if not hedef:
        cikti("yükleme atlandı: sosyal/ayarlar.json içinde video.yukleme_hedefi boş")
        return False
    if not HEDEF.match(hedef) or hedef.startswith("-"):
        raise UretimHatasi("video.yukleme_hedefi kullanici@sunucu:/yol biçiminde olmalı")
    eksik = [d.name for d in dosyalar if not d.exists()]
    if eksik:
        raise UretimHatasi(f"yüklenecek dosya yok: {', '.join(eksik)}")
    scp = shutil.which("scp")
    if not scp:
        raise UretimHatasi("scp bulunamadı")
    _kos([scp, "-q", "-B", "--", *map(str, dosyalar), hedef], timeout=1800)
    cikti(f"yüklendi: {len(dosyalar)} dosya")
    return True


# ---------------------------------------------------------------- komutlar

def haberler() -> list[dict]:
    from panel_icerik import haberler as elle_haberler
    return elle_haberler(ROOT, json_oku(ICERIK))


def haber_bul(haber_id: str, icerik: list[dict] | None = None) -> dict:
    for x in icerik if icerik is not None else haberler():
        if x.get("id") == haber_id:
            return x
    raise SenaryoHatasi([f"haber yok: {haber_id}"])


def dogrula(haber_id: str, dil: str, cikti=print) -> int:
    try:
        hazir = senaryo_hazirla(senaryo_oku(haber_id, dil), haber_bul(haber_id), dil)
    except SenaryoHatasi as e:
        for h in e.hatalar:
            cikti(f"hata: {h}")
        return 1
    for u in hazir["uyarilar"]:
        cikti(f"uyarı: {u}")
    cikti(f"geçerli: {haber_id}-{dil} ({len(hazir['sahneler'])} sahne, {hazir['kelime_sayisi']} kelime, "
          f"tahmini {hazir['tahmini_sure']} sn)")
    return 0


def yeniden_yapilacak(kayit: dict | None, gecerli: str) -> bool:
    """Bekletilen (`beklet`) video, geçerli ses ayarıyla (ilk anahtar) yapılmamışsa yeniden üretilir: yerini aldığı eski
    sesin anahtarı onu hazır saydırmaz. Geçerli anahtarla yapılıp bekletilen video senaryosu değişene dek bekler."""
    return bool(kayit and kayit.get("beklet") and kayit.get("anahtar") != gecerli)


def bugun_uretilen_dil(m: dict, dil: str, bugun: date) -> int:
    """Bugün bu dilde üretilmiş video sayısı (günlük kota dil başınadır).
    Bekletilen (hatalı çıkıp yeniden üretilecek) video sayılmaz: yerine geleni kotayı beklemesin."""
    return sum(1 for v in m["videolar"].values() for d, g in v.items()
               if d == dil and not g.get("beklet") and str(g.get("uretildi", ""))[:10] == bugun.isoformat())


def video_sirasinda(h: dict, dil: str, ayarlar: dict, baslangic: datetime | None, bugun: date, *,
                    arsiv: bool = False, senaryo_dizini: Path | None = None) -> bool:
    """Habere bu dilde video yapılacak mı: yaşı uygun, senaryosu yazılmış, ilgi puanı yeterli, video başlangıcından
    sonra eklenmiş. Üretim sırası (bekleyenler) ve günlük özet (gunluk_ozet.py) aynı kuralı kullanır."""
    import sosyal_kuyruk as sk

    try:
        gun = (bugun - date.fromisoformat(h.get("tarih", ""))).days
    except ValueError:
        return False
    return ((0 <= gun <= ayarlar.get("en_eski_gun", 3) or (arsiv and gun > 0 and sk.arsive_uygun(h)))
            and ((senaryo_dizini or SENARYO) / f"{h['id']}-{dil}.json").exists()
            and hype_yeterli(h, uretim_esigi(ayarlar)) and sk.baslangictan_sonra(h, baslangic))


def bekleyenler(dil: str = "tr", gunluk: bool = False, bugun: date | None = None, cikti=print,
                motor: str = "hyperframes", arsiv: bool = False, *, simdi: datetime | None = None) -> list[str]:
    """Son günlerin (sosyal/ayarlar.json en_eski_gun, varsayılan 3) geçerli senaryolu ama hazır videosu olmayan haberleri.
    gunluk=True: günlük kota dil başınadır (video.gunluk_en_fazla her dil için ayrı sayılır).
    Bekletilen (`beklet`) video, haberi video başlangıcından önce eklenmiş olsa da yeniden sıraya girer."""
    from oyun_adi import takma_adlar
    import sosyal_kuyruk as sk

    ayarlar = json_oku(AYARLAR) if AYARLAR.exists() else {}
    ayar = video_ayari()
    simdi = simdi or datetime.now(TZ)
    bugun = bugun or simdi.astimezone(TZ).date()
    m = manifest_oku()
    kalan = math.inf
    if gunluk:
        kalan = max(0, ayar["gunluk_en_fazla"] - bugun_uretilen_dil(m, dil, bugun))
    sonuc = []
    icerik = haberler()
    takma = takma_adlar(ICERIK.parent.parent)
    oyunlar = {h["id"]: sk.haber_oyunu(h, takma) for h in icerik}
    bekleyen_oyunlar = set()
    for hid, diller in m["videolar"].items():
        oyun = oyunlar.get(hid)
        if diller.get(dil, {}).get("beklet"):
            continue  # yayına çıkmayacak video oyun aralığını başlatmaz
        if oyun and sk.oyun_beklemede(diller.get(dil, {}).get("uretildi"), simdi, sk.oyun_bekleme_saati(ayarlar, oyun)):
            bekleyen_oyunlar.add(oyun)

    esik = uretim_esigi(ayarlar)
    baslangic = (ayar.get("gemini") or {}).get("baslangic")  # her dilde ve hangi ses okursa okusun geçerli
    # GTA VI ilk sırada. Her grupta daha yüksek hype, eşitlikte daha yeni haber öne geçer.
    for h in sorted(icerik, key=lambda x: (sk.gta_mi(x), sk.video_hype(x, esik), x.get("tarih", ""), x["id"]), reverse=True):
        if len(sonuc) >= kalan:
            break
        kayit = m["videolar"].get(h["id"], {}).get(dil, {})
        if not video_sirasinda(h, dil, ayarlar, None if kayit.get("beklet") else baslangic, bugun, arsiv=arsiv):
            continue
        try:
            senaryo = senaryo_oku(h["id"], dil)
            senaryo_hazirla(senaryo, h, dil)
        except SenaryoHatasi as e:
            print(f"geçersiz senaryo atlandı: {h['id']}-{dil}: {e.hatalar[0]}", file=sys.stderr)
            continue
        try:
            girdi = video_hf.tema_girdisi(h, senaryo, icerik) if motor == "hyperframes" else None
        except video_hf.TemaHatasi as e:
            print(f"geçersiz tema atlandı: {h['id']}-{dil}: {e}", file=sys.stderr)
            continue
        gecerli = hazir_anahtarlar(ayarli_seslendirici(ayar, dil, h["id"]), h, dil, senaryo,
                                   video_hf.anahtar_eki(girdi) if girdi else None)
        if kayit.get("anahtar") not in gecerli or yeniden_yapilacak(kayit, gecerli[0]):
            if (oyun := oyunlar[h["id"]]) in bekleyen_oyunlar:
                print(f"oyun aralığı dolmadı, atlandı: {h['id']}-{dil} ({h['oyun']})", file=sys.stderr)
                continue
            sonuc.append(h["id"])
            cikti(h["id"])
            if oyun and sk.oyun_bekleme_saati(ayarlar, oyun):
                bekleyen_oyunlar.add(oyun)
    return sonuc


def kapak_yenile(haber_id: str | None = None, dil: str | None = None, yukle: bool = False, cikti=print) -> list[Path]:
    """Manifestteki hazır videoların kapak fotoğraflarını oyun görseli odaklı yeni afişle yeniden çizer.
    Medya sunucusunda eski dosyaların üstüne yazma kapalı olabildiği ve CDN önbelleği temizlensin diye
    içerik özetli yeni dosya adı (<taban>-kapak-<ozet6>.jpg) üretir; --yukle ile yükleyip manifesti günceller."""
    ayar = video_ayari()
    icerik = haberler()
    haber_map = {h["id"]: h for h in icerik if isinstance(h, dict) and h.get("id")}
    m = manifest_oku()
    CIKTI.mkdir(parents=True, exist_ok=True)
    uretilen: list[Path] = []
    degisiklikler: list[tuple[str, str, str]] = []
    for hid, diller in sorted((m.get("videolar") or {}).items()):
        if haber_id and hid != haber_id:
            continue
        haber = haber_map.get(hid)
        if not haber:
            cikti(f"atlandı (haber yok): {hid}")
            continue
        for d, kayit in sorted((diller or {}).items()):
            if dil and d != dil:
                continue
            kapak_ad = (kayit or {}).get("kapak")
            if not kapak_ad:
                continue
            senaryo, baslik, vurgu = None, "", []
            try:
                senaryo = senaryo_oku(hid, d)
                hazir = senaryo_hazirla(senaryo, haber, d)
                bas_veri = (hazir["sahneler"][0].get("veri") or {}) if hazir.get("sahneler") else {}
                baslik = bas_veri.get("baslik") or ""
                vurgu = bas_veri.get("vurgu") or []
            except SenaryoHatasi:
                baslik = ((haber.get("diller") or {}).get(d) or {}).get("baslik") or haber.get("oyun", "")
            girdi = video_hf.tema_girdisi(haber, senaryo, icerik)
            foto = video_hf.foto_hazirla(hid, GECICI / "gorsel", GECICI / "kapak-foto" / f"{hid}.jpg", cikti,
                                         haber=haber, dikey_tercih=True)
            tema = video_hf.tema_sec(haber, girdi, foto)
            tur_et = TUR_ETIKET.get(d, TUR_ETIKET["en"]).get(haber.get("tur"), "")
            gecici = GECICI / "kapak-yenile" / f"{hid}-{d}.jpg"
            video_hf.kapak_ciz(
                gecici,
                foto=foto,
                baslik=baslik or haber.get("oyun", ""),
                vurgu=vurgu,
                tur_etiket=tur_et,
                oyun=haber.get("oyun", ""),
                palet=tema["palet"],
                dil=d,
            )
            ozet = hashlib.sha256(gecici.read_bytes()).hexdigest()[:6]
            kok = re.sub(r"-kapak(?:-[0-9a-f]{6})?\.jpg$", "", kapak_ad)
            yeni_ad = f"{kok}-kapak-{ozet}.jpg"
            if yeni_ad == kapak_ad:
                cikti(f"atlandı (güncel): {yeni_ad}")
                continue
            hedef = CIKTI / yeni_ad
            shutil.copyfile(gecici, hedef)
            uretilen.append(hedef)
            degisiklikler.append((hid, d, yeni_ad))
            cikti(f"kapak: {yeni_ad} (görsel={'var' if foto else 'yok'})")
    if yukle and uretilen:
        yukle_dosyalar(uretilen, ayar["yukleme_hedefi"], cikti)
    if degisiklikler:
        m = manifest_oku()
        for hid, d, yeni_ad in degisiklikler:
            if hid in m.get("videolar", {}) and d in m["videolar"][hid]:
                m["videolar"][hid][d] = {**m["videolar"][hid][d], "kapak": yeni_ad}
        manifest_yaz(m)
    return uretilen


def klon_iste(haber_id: str, dil: str, cikti=print, motor: str = "hyperframes") -> str | None:
    """Videonun anlatımını klon ses kuyruğuna önceden bırakır (üretim sırası gelene kadar sunucu sesi hazırlasın).
    Klon o dilde kapalıysa ya da video zaten hazırsa hiçbir şey yapmaz."""
    ayar = video_ayari()
    sesci = ayarli_seslendirici(ayar, dil, haber_id)
    if not isinstance(sesci, KlonSes):
        return None
    icerik = haberler()
    haber = haber_bul(haber_id, icerik)
    senaryo = senaryo_oku(haber_id, dil)
    hazir = senaryo_hazirla(senaryo, haber, dil)
    try:
        girdi = video_hf.tema_girdisi(haber, senaryo, icerik) if motor == "hyperframes" else None
    except video_hf.TemaHatasi as e:
        raise UretimHatasi(str(e)) from e
    mevcut = manifest_oku()["videolar"].get(haber_id, {}).get(dil) or {}
    if mevcut.get("anahtar") in hazir_anahtarlar(sesci, haber, dil, senaryo,
                                                 video_hf.anahtar_eki(girdi) if girdi else None):
        return None
    kimlik = sesci.iste(hazir["tts"], GECICI / "klon")
    cikti(f"klon ses istendi: {haber_id} {dil} ({kimlik})")
    return kimlik


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser(description="CTRL+A GAME haber videosu")
    alt = p.add_subparsers(dest="komut", required=True)
    for ad in ("dogrula", "uret"):
        a = alt.add_parser(ad)
        a.add_argument("--id", required=True)
        a.add_argument("--dil", default="tr")
        if ad == "uret":
            a.add_argument("--ses", choices=sorted(SESLENDIRICILER))
            a.add_argument("--yukle", action="store_true")
            a.add_argument("--zorla", action="store_true", help="aynı anahtarlı hazır video olsa da yeniden üret")
            a.add_argument("--motor", choices=MOTORLAR, default="hyperframes",
                           help="çizim motoru (varsayılan hyperframes; remotion eski yol)")
            a.add_argument("--onizleme", metavar="KLASOR",
                           help="çıktıyı bu klasöre yaz; manifest ve yükleme atlanır (yerel deneme)")
            a.add_argument("--tema", choices=video_hf.PAKETLER, help="tema paketini zorla (yalnız --onizleme ile)")
    b = alt.add_parser("bekleyenler")
    b.add_argument("--dil", default="tr")
    b.add_argument("--gunluk", action="store_true", help="video.gunluk_en_fazla sınırını uygula")
    b.add_argument("--arsiv", action="store_true", help="kalıcı türdeki eski haberlerin geçerli senaryolarını da listele")
    b.add_argument("--motor", choices=MOTORLAR, default="hyperframes")
    sy = alt.add_parser("ses-yollari", help="dillerin videolarının gittiği ses hizmetleri (gemini, vlk, azure, edge, bekliyor)")
    sy.add_argument("--diller", required=True, help="boşlukla ayrılmış diller")
    ki = alt.add_parser("klon-iste", help="anlatımı klon ses kuyruğuna önceden bırak (klon o dilde açıksa)")
    ki.add_argument("--id", required=True)
    ki.add_argument("--dil", default="tr")
    k = alt.add_parser("kapak-yenile")
    k.add_argument("--id", default=None, help="yalnız bu haberin kapaklarını yenile")
    k.add_argument("--dil", default=None, help="yalnız bu dilin kapaklarını yenile")
    k.add_argument("--yukle", action="store_true", help="yenilenen kapakları medya sunucusuna yükle")
    a = p.parse_args(argv)
    try:
        if a.komut == "dogrula":
            return dogrula(a.id, a.dil)
        if a.komut == "ses-yollari":
            print(*ses_yollari(video_ayari(), a.diller.split()))
            return 0
        if a.komut == "bekleyenler":
            bekleyenler(a.dil, a.gunluk, motor=a.motor, arsiv=a.arsiv)
            return 0
        if a.komut == "kapak-yenile":
            kapak_yenile(a.id, a.dil, a.yukle)
            return 0
        if a.komut == "klon-iste":
            klon_iste(a.id, a.dil)
            return 0
        uret(a.id, a.dil, a.ses, a.yukle, a.zorla, motor=a.motor, onizleme=Path(a.onizleme) if a.onizleme else None,
             tema_paketi=a.tema)
        return 0
    except SenaryoHatasi as e:
        for h in e.hatalar:
            print(f"hata: {h}", file=sys.stderr)
        return 1
    except SesErtelendi as e:
        print(f"uyarı: {e}", file=sys.stderr)
        return 3
    except UretimHatasi as e:
        print(f"hata: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
