#!/usr/bin/env python3
"""CTRL+A GAME site derleyici (7 dil, düz statik HTML).

Üretir:  ana sayfa, oyun haberleri (liste + haber sayfaları + RSS), indirimler, ücretsiz oyunlar,
         söylentiler, çıkış takvimi, GTA VI dosyası, 404, arama dizini (ara-<dil>.json), sitemap.xml.
Elle yazılmış sayfaların (GTA rehberleri, hakkında, gizlilik) <main> içeriği korunur; yalnız ortak
kabuk (üst menü, alt bilgi, head etiketleri) yeniden basılır.

Kullanım:   python tools/sosyal_derle.py     (sitenin tamamı + paylaşım kartları; Pillow gerekir)
            python tools/site_derle.py       (yalnız HTML/JSON; Pillow gerekmez, GitHub Actions bunu çalıştırır)
Ortam:      SITE_BUGUN=2026-11-20          derleme gününü değiştirir (test için)
            SITE_DENEME_VERI=<klasör>       söylenti/takvim yalnız bu klasörden, indirim/ücretsiz varsa buradan okunur
Aynı gün aynı veriyle ikinci çalıştırma hiçbir dosyayı değiştirmez.
"""
from __future__ import annotations

import hashlib
import html
import json
import math
import os
import pathlib
import re
import sys
import unicodedata
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, timezone
from urllib.parse import quote
from xml.sax.saxutils import escape as xml_kacis

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from indirim_cek import aktif_epic, editor_epic, gercek_epic  # noqa: E402
import oyun_tema as ot  # noqa: E402
import site_oyun as so  # noqa: E402
import sosyal_derle as sd  # noqa: E402
import video_site as vs  # noqa: E402
from site_metin import (AY_KISA, DIL_AD, ESLER, ETIKET_KLASOR, GTA_ALT_SAYI, GTA_HEDEF, GTA_SAYFALAR, GTA_SERI,  # noqa: E402
                        GTA_TARIH, GTA_UST, KONU_METIN, KONU_TURLERI, MARKA, PLATFORMLAR, SAYFA, T, TEK_TR, say)

KOK, SITE, DILLER, M, e = sd.KOK, sd.SITE, sd.DILLER, sd.M, sd.e
TRT = timezone(timedelta(hours=3))
NBSP = " "
BOLUM_NO = {"ana": 0, "haber": 1, "oyunlar": 2, "indirim": 3, "ucretsiz": 4, "takvim": 5, "rehberler": 6, "soylenti": 7, "gta": 8}
NAV = ("haber", "oyunlar", "indirim", "ucretsiz", "takvim", "rehberler", "soylenti")
NAV_GRUP = ("indirim", "ucretsiz")  # üst menüde "Fırsatlar" altında
from diller import HREFLANG, HTML_LANG, KAYIT, alan
TEKIL = alan('tekil')
SEMBOL = {"USD": "$", "TRY": "₺", "EUR": "€", "GBP": "£"}
GUVEN = ("dusuk", "orta", "yuksek")
DURUM = ("dogrulanmadi", "dogrulandi", "yalanlandi")
SLUG = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
KONU_ESIK = 3
KONU_SERIT_ADET = 12

GA = ("<script async src=\"https://www.googletagmanager.com/gtag/js?id=G-67FMKX5E05\"></script>\n"
      "<script>window.dataLayer=window.dataLayer||[];function gtag(){dataLayer.push(arguments);}"
      "gtag('js',new Date());gtag('config','G-67FMKX5E05');</script>\n")
TEMA_JS = ("<script>(function(d){d.className='js';try{var t=localStorage.getItem('cag-tema'),g=localStorage.getItem('cag-gorunum')}catch(e){}"
           "if(t!=='acik'&&t!=='koyu')t='koyu';"
           "d.setAttribute('data-tema',t);if(g==='liste')d.setAttribute('data-gor','liste')})(document.documentElement)</script>\n")

SVG = '<svg class="ikon" viewBox="0 0 24 24" aria-hidden="true" focusable="false">'
IK_ARA = SVG + '<circle cx="10.5" cy="10.5" r="6.5" fill="none" stroke="currentColor" stroke-width="2"/><path d="m15.5 15.5 5 5" stroke="currentColor" stroke-width="2" stroke-linecap="round"/></svg>'
IK_TEMA = SVG + '<circle cx="12" cy="12" r="8" fill="none" stroke="currentColor" stroke-width="2"/><path d="M12 4a8 8 0 0 1 0 16z" fill="currentColor"/></svg>'
IK_DIL = SVG + '<circle cx="12" cy="12" r="8.5" fill="none" stroke="currentColor" stroke-width="1.8"/><path d="M3.5 12h17M12 3.5c2.6 2.4 3.6 5.3 3.6 8.5s-1 6.1-3.6 8.5c-2.6-2.4-3.6-5.3-3.6-8.5s1-6.1 3.6-8.5z" fill="none" stroke="currentColor" stroke-width="1.8"/></svg>'
IK = {
    "ana": SVG + '<path d="M4 11.5 12 5l8 6.5V20h-5.5v-5h-5v5H4z" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round"/></svg>',
    "haber": SVG + '<rect x="4" y="5" width="16" height="14" rx="2" fill="none" stroke="currentColor" stroke-width="1.8"/><path d="M8 9.5h8M8 13h8M8 16.5h5" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/></svg>',
    "indirim": SVG + '<path d="M4 12.5V5h7.5l8.5 8.5-7.5 7.5z" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round"/><circle cx="8.5" cy="9.5" r="1.6" fill="currentColor"/></svg>',
    "takvim": SVG + '<rect x="4" y="6" width="16" height="14" rx="2" fill="none" stroke="currentColor" stroke-width="1.8"/><path d="M4 10.5h16M9 3.5v4M15 3.5v4" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/></svg>',
    "menu": SVG + '<path d="M4.5 7h15M4.5 12h15M4.5 17h15" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/></svg>',
    "oyunlar": SVG + '<path d="M7.5 8h9a4 4 0 0 1 3.9 4.9l-.9 3.6a2.2 2.2 0 0 1-3.8.9L14 15.5h-4l-1.7 1.9a2.2 2.2 0 0 1-3.8-.9l-.9-3.6A4 4 0 0 1 7.5 8z" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round"/><path d="M8.5 10.5v3M7 12h3" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/><circle cx="15.8" cy="11.2" r="1.1" fill="currentColor"/></svg>',
    "rehberler": SVG + '<path d="M12 6.5C10 5 7.5 4.5 4.5 5v13c3-.5 5.5 0 7.5 1.5 2-1.5 4.5-2 7.5-1.5V5c-3-.5-5.5 0-7.5 1.5zM12 6.5v13" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round"/></svg>',
}

UYARILAR: list[str] = []
BUGUN = date.today()
SIMDI = datetime.now(TRT)
EPIC_SIMDI = SIMDI
URETILEN: dict[str, dict] = {}
GORSEL: dict[str, dict] = {}  # haber id -> {"url", "kaynak", "en", "boy"} (data/gorseller.json, tools/gorsel_cek.py yazar)
OYUN_GORSEL: dict[str, dict[str, dict]] = {"takvim": {}, "oyun": {}}  # data/oyun_gorselleri.json
MANIFEST: dict[str, list] = {}
VIDEO: dict = {}  # data/videolar.json (tools/video_uret.py yazar); yoksa boş: site videosuz derlenir
ESKI_HARITA: dict[str, str] = {}
SURUM: dict[str, str] = {}
SABIT: dict[str, dict] = {}


@dataclass
class Konu:
    ad: str
    cesit: str
    haberler: list[dict] = field(default_factory=list)


def uyar(metin: str) -> None:
    UYARILAR.append(metin)


# ---------------------------------------------------------------- küçük yardımcılar
def u(yol: str) -> str:
    """Site içi bağlantı: index.html → klasör adresi."""
    if yol == "index.html":
        return "/"
    if yol.endswith("/index.html"):
        return "/" + quote(yol[: -len("index.html")])
    return "/" + quote(yol)


def tam(yol: str) -> str:
    return SITE + u(yol)


def norm(s: str) -> str:
    s = str(s).lower().replace("ı", "i")
    s = unicodedata.normalize("NFD", s)
    s = "".join(c for c in s if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9\u3400-\u9fff]+", " ", s).strip()


def slug(s: str) -> str:
    return norm(s).replace(" ", "-")


def ham_anahtar(ad: str) -> str:
    s = slug(re.sub(r"\([^)]*\)", " ", str(ad)))
    if s.startswith("grand-theft-auto-"):
        s = "gta-" + s[len("grand-theft-auto-"):]
    return s


def oyun_anahtar(ad: str) -> str:
    """Takip ve süzgeç anahtarı: oyunlar.json'daki bir oyunun bütün adları tek anahtara iner."""
    return so.takip_anahtar(ad)


def gom(veri) -> str:
    """Sayfaya gömülecek JSON (</script> kaçışlı)."""
    return json.dumps(veri, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")


def ld_etiket(veri: dict) -> str:
    return f'<script type="application/ld+json">{gom(veri)}</script>\n'


def yayinci() -> dict:
    return {"@type": "Organization", "name": MARKA, "url": f"{SITE}/",
            "logo": {"@type": "ImageObject", "url": tam("yayinci-logo.png"), "width": 256, "height": 256}}


def sayfa_ld(dil: str, yol: str, ad: str, aciklama: str, *, tur: str = "CollectionPage",
             ust: tuple[tuple[str, str], ...] = (), ogeler: list[str] | None = None) -> str:
    ld = {"@context": "https://schema.org", "@type": tur, "url": tam(yol), "name": ad,
          "description": aciklama, "inLanguage": HTML_LANG[dil]}
    if ogeler is not None:
        ld["mainEntity"] = {"@type": "ItemList",
                            "itemListElement": [{"@type": "ListItem", "position": i, "url": adres}
                                                for i, adres in enumerate(ogeler, 1)]}
    return ld_etiket(ld) + so.iz_ld([(T[dil]["nav"]["ana"], SAYFA["ana"][dil]), *ust, (ad, None)])


def zaman_al(s) -> datetime | None:
    try:
        z = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
    except ValueError:
        return None
    return z if z.tzinfo else z.replace(tzinfo=timezone.utc)


def iso_gun(s) -> bool:
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(s or "")):
        return False
    try:
        date.fromisoformat(s)
    except ValueError:
        return False
    return True


def https(s) -> bool:
    return isinstance(s, str) and s.startswith("https://")


def tarih(dil: str, iso: str) -> str:
    return sd.tarih_yaz(dil, iso)


def zaman_etiketi(dil: str, iso: str) -> str:
    return f'<time datetime="{iso}">{tarih(dil, iso)}</time>'


def ay_baslik(dil: str, iso: str) -> str:
    y, a = int(iso[:4]), int(iso[5:7])
    ad = sd.AY[dil][a - 1]
    return f"{ad[:1].upper()}{ad[1:]} {y}"


def fiyat(dil: str, n: float, para: str = "USD") -> str:
    s = SEMBOL.get(para, para)
    tam_, kes = f"{float(n):.2f}".split(".")
    t = int(tam_)
    if dil in ("en", "zh"):
        return f"{s}{t:,}.{kes}"
    if dil == "tr":
        g = f"{t:,}".replace(",", ".")
    elif dil == "fr":
        g = f"{t:,}".replace(",", " ")
    else:
        g = f"{t:,}".replace(",", ".") if t >= 10000 else str(t)
    return f"{g},{kes}{NBSP}{s}"


def yuzde(dil: str, n: float) -> str:
    n = int(math.floor(float(n) + 0.5))
    if dil == "tr":
        return f"−%{n}"
    if dil in ("en", "zh", "nl"):
        return f"−{n}%"
    return f"−{n}{NBSP}%"


def birim(dil: str, n: int, i: int) -> str:
    return f"{n} {TEKIL[dil][i] if n == 1 else T[dil]['birim'][i]}"


def kalan_gun(dil: str, hedef: date) -> str:
    g = (hedef - BUGUN).days
    if g < 0:
        return T[dil]["cikti"]
    if g == 0:
        return T[dil]["bugun"]
    return birim(dil, g, 0)


def kalan_zaman(dil: str, hedef: datetime, simdi=None) -> str:
    sn = int((hedef - (simdi or SIMDI)).total_seconds())
    if sn <= 0:
        return T[dil]["gecti"]
    g, s = sn // 86400, (sn % 86400) // 3600
    if g >= 2:
        return birim(dil, g, 0)
    if g == 1:
        return f"{birim(dil, 1, 0)} {birim(dil, s, 1)}"
    return birim(dil, max(s, 1), 1)


def utc_yaz(dil: str, z: datetime) -> str:
    z = z.astimezone(timezone.utc)
    return f"{tarih(dil, z.date().isoformat())}, {z:%H:%M} UTC"


# ---------------------------------------------------------------- veri
def _json(ad: str, yalniz_deneme: bool):
    deneme = os.environ.get("SITE_DENEME_VERI")
    adaylar = [pathlib.Path(deneme) / ad] if deneme else []
    if not deneme or not yalniz_deneme:
        adaylar.append(KOK / "data" / ad)
    for y in adaylar:
        if y.exists():
            try:
                metin = y.read_text(encoding="utf-8").strip()
                return json.loads(metin) if metin else None
            except (OSError, ValueError) as h:
                uyar(f"{y.name} okunamadı ({h}); boş sayıldı.")
                return None
    return None


def _liste(v, *anahtarlar) -> list:
    if isinstance(v, list):
        return v
    if isinstance(v, dict):
        for k in anahtarlar:
            if isinstance(v.get(k), list):
                return v[k]
    return []


def gorseller_yukle() -> dict[str, dict]:
    """Haber görselleri: yalnız https adres, kaynak adı ve ölçülmüş boyutu (>= 600 px; Steam kartı >= 460) olan kayıt kullanılır."""
    v = _json("gorseller.json", False)
    if v is None:
        return {}
    if not isinstance(v, dict):
        uyar("gorseller.json: nesne değil; görseller kullanılmadı.")
        return {}
    sonuc = {}
    for k, g in v.items():
        if (isinstance(g, dict) and https(g.get("url")) and str(g.get("kaynak") or "").strip()
                and isinstance(g.get("en"), int) and isinstance(g.get("boy"), int)
                and g["en"] >= (460 if g["kaynak"] == "Steam" else 600) and g["boy"] > 0):  # Steam kart görseli 460 px
            sonuc[k] = g
        elif isinstance(g, dict) and g.get("kilit") and not g.get("url"):
            continue  # elle "bu haberin kaynak görseli yanlış" işareti: kart oyunun resmî görseline düşer
        else:
            uyar(f"gorseller.json {k}: eksik/geçersiz kayıt; kapak kullanılacak.")
    return sonuc


def oyun_gorselleri_yukle() -> dict[str, dict[str, dict]]:
    """Takvim ve oyun kartı/merkezi görselleri (data/oyun_gorselleri.json); yoksa boş sözlük döner."""
    sonuc: dict[str, dict[str, dict]] = {"takvim": {}, "oyun": {}}
    v = _json("oyun_gorselleri.json", False)
    if v is None:
        return sonuc
    if not isinstance(v, dict):
        uyar("oyun_gorselleri.json: nesne değil; oyun görselleri kullanılmadı.")
        return sonuc
    for bolum in ("takvim", "oyun"):
        alt = v.get(bolum)
        if alt is None:
            continue
        if not isinstance(alt, dict):
            uyar(f"oyun_gorselleri.json.{bolum}: nesne değil; atlandı.")
            continue
        for k, g in alt.items():
            if not isinstance(g, dict):
                continue
            url = g.get("url")
            kaynak = str(g.get("kaynak") or "").strip()
            en = g.get("en") if isinstance(g.get("en"), int) and g.get("en", 0) > 0 else 616
            boy = g.get("boy") if isinstance(g.get("boy"), int) and g.get("boy", 0) > 0 else 353
            genis = g.get("genis") if https(g.get("genis")) else ""
            if https(url) and kaynak:
                sonuc[bolum][str(k)] = {"url": url, "genis": genis, "kaynak": kaynak, "en": en, "boy": boy}
            else:
                uyar(f"oyun_gorselleri.json {bolum}.{k}: eksik/geçersiz kayıt; kapak kullanılacak.")
    return sonuc


def soylentiler_yukle() -> list[dict]:
    sonuc, gorulen = [], set()
    for i, x in enumerate(_liste(_json("soylentiler.json", True), "soylentiler", "ogeler")):
        if not isinstance(x, dict):
            uyar(f"soylentiler.json #{i}: nesne değil; atlandı.")
            continue
        k, sorun = x.get("id"), []
        if not (isinstance(k, str) and SLUG.fullmatch(k)) or k in gorulen:
            sorun.append("id")
        if not iso_gun(x.get("tarih")):
            sorun.append("tarih")
        if not str(x.get("oyun") or "").strip():
            sorun.append("oyun")
        if x.get("guven") not in GUVEN:
            sorun.append("guven")
        if x.get("durum") not in DURUM:
            sorun.append("durum")
        ks = [s for s in x.get("kaynaklar") or [] if isinstance(s, dict) and https(s.get("url")) and s.get("ad")]
        if not ks:
            sorun.append("kaynaklar")
        dl = {d: t for d, t in (x.get("diller") or {}).items()
              if d in DILLER and isinstance(t, dict) and str(t.get("baslik") or "").strip() and str(t.get("ozet") or "").strip()}
        if not dl:
            sorun.append("diller")
        if sorun:
            uyar(f"soylentiler.json #{i} ({k}): {', '.join(sorun)} geçersiz; atlandı.")
            continue
        gorulen.add(k)
        pl = [str(p) for p in x.get("platform") or [] if str(p).strip()]
        sonuc.append({**x, "kaynaklar": ks, "diller": dl, "platform": pl})
    sonuc.sort(key=lambda x: (x["tarih"], x["id"]), reverse=True)
    return sonuc


def takvim_yukle() -> list[dict]:
    sonuc, gorulen = [], set()
    for i, x in enumerate(_liste(_json("takvim.json", True), "takvim", "oyunlar", "ogeler")):
        if not isinstance(x, dict):
            uyar(f"takvim.json #{i}: nesne değil; atlandı.")
            continue
        k, sorun = x.get("id"), []
        if not (isinstance(k, str) and SLUG.fullmatch(k)) or k in gorulen:
            sorun.append("id")
        if not str(x.get("oyun") or "").strip():
            sorun.append("oyun")
        if x.get("tarih") is not None and not iso_gun(x.get("tarih")):
            sorun.append("tarih")
        kay = x.get("kaynak")
        if not (isinstance(kay, dict) and https(kay.get("url")) and kay.get("ad")):
            sorun.append("kaynak")
        if sorun:
            uyar(f"takvim.json #{i} ({k}): {', '.join(sorun)} geçersiz; atlandı.")
            continue
        gorulen.add(k)
        pl = [str(p) for p in x.get("platform") or [] if str(p).strip()]
        sonuc.append({**x, "tarih": x.get("tarih") or None, "platform": pl,
                      "tur": x.get("tur") if isinstance(x.get("tur"), dict) else {},
                      "pencere": x.get("pencere") if isinstance(x.get("pencere"), dict) else {}})
    sonuc.sort(key=lambda x: (x["tarih"] is None, x["tarih"] or "", x["oyun"].lower()))
    return sonuc


# A cached Epic $0 row can outlive a verified dated promotion. Filter recent identities and
# exact old deal IDs when their source snapshot is stale, without hiding unrelated permanent free games.
EPIC_TEKRAR_GECMIS_SAAT = 48


def epic_cs_ids(mag):
    return {str(m["id"]) for m in mag if isinstance(m, dict) and m.get("id") and
            str(m.get("ad") or "").strip().lower() == "epic games store"}


def epic_cs_tekrar(f, epic_ids, adlar, eski_idler=()):
    try:
        return (str(f.get("storeID")) in epic_ids and
                (norm(f.get("title", "")) in adlar or str(f.get("dealID")) in eski_idler) and
                float(f.get("salePrice")) <= .001)
    except (TypeError, ValueError):
        return False


def epic_tekrar_kimlikleri(simdi, v=None, site=None, ind=None):
    v = _json("ucretsiz.json", False) if v is None else v
    site = _json("epic-site.json", False) if site is None else site
    ind = _json("indirimler.json", False) if ind is None else ind
    v, ind = (k if isinstance(k, dict) else {} for k in (v, ind))
    editor, _ = editor_epic(simdi, gecmis_saat=None)
    rows = [x for k in (v, site) if isinstance(k, dict) for x in (k.get("epic") or [])] + editor
    bitisler = {}
    for x in rows:
        if not isinstance(x, dict) or x.get("durum") != "simdi" or not gercek_epic(x.get("baslik"), x.get("slug")):
            continue
        bas, bit = zaman_al(x.get("baslangic")), zaman_al(x.get("bitis"))
        if bas and bit and bas < bit and bas <= simdi:
            ad = norm(x["baslik"])
            bitisler[ad] = max(bitisler.get(ad, bit), bit)
    adlar = {ad for ad, bit in bitisler.items() if simdi < bit + timedelta(hours=EPIC_TEKRAR_GECMIS_SAAT)}
    epic_ids = epic_cs_ids(ind.get("magazalar") or [])
    eski_idler = set()
    for ls, t in ((v.get("cheapshark") or [], zaman_al(v.get("cheapshark_guncel"))),
                  (ind.get("firsatlar") or [], zaman_al(ind.get("guncel")))):
        for f in ls:
            if not isinstance(f, dict) or not f.get("dealID"):
                continue
            bit = bitisler.get(norm(f.get("title", "")))
            # A legacy unknown-date list also cannot demonstrate an expired giveaway was refreshed.
            if bit and (t is None or t <= bit) and epic_cs_tekrar(f, epic_ids, bitisler):
                eski_idler.add(str(f["dealID"]))
    return adlar, eski_idler


def indirim_yukle() -> dict:
    v = _json("indirimler.json", False)
    v = v if isinstance(v, dict) else {}
    mag = [{"id": str(m["id"]), "ad": str(m["ad"]), "ikon": str(m.get("ikon") or "")}
           for m in v.get("magazalar") or [] if isinstance(m, dict) and m.get("id") and m.get("ad")]
    izin = {m["id"] for m in mag}
    epic_ids = epic_cs_ids(mag)
    epic_adlar, epic_eski_idler = epic_tekrar_kimlikleri(EPIC_SIMDI, ind=v)
    fl = []
    for f in v.get("firsatlar") or []:
        try:
            if str(f["storeID"]) not in izin or epic_cs_tekrar(f, epic_ids, epic_adlar, epic_eski_idler) or not f.get("dealID") or not str(f.get("title") or "").strip():
                continue
            x = {"dealID": str(f["dealID"]), "gameID": str(f.get("gameID") or ""), "title": str(f["title"]).strip(),
                 "storeID": str(f["storeID"]), "salePrice": float(f["salePrice"]), "normalPrice": float(f["normalPrice"]),
                 "savings": float(f.get("savings") or 0), "thumb": str(f.get("thumb") or "")}
            if f.get("enDusuk") is not None:
                x["enDusuk"] = float(f["enDusuk"])
            fl.append(x)
        except (KeyError, TypeError, ValueError):
            continue
    return {"guncel": str(v.get("guncel") or ""), "magazalar": mag, "firsatlar": fl, "epic": sorted(epic_adlar), "epic_eski_deal": sorted(epic_eski_idler)}


def ucretsiz_yukle(ind=None, simdi=None) -> dict:
    v = _json("ucretsiz.json", False)
    v = v if isinstance(v, dict) else {}
    simdi = simdi or EPIC_SIMDI
    site = _json("epic-site.json", False)
    site = site if isinstance(site, dict) else {}
    # Prefer a source with a verified active identity. If both know the current game, choose the
    # newer independently dated snapshot (undated legacy does not override a dated one).
    def kaynak_sirasi(k):
        rows = k.get("epic") or []
        return (any(aktif_epic(x, simdi) for x in rows),
                zaman_al(k.get("epic_guncel")) or datetime.min.replace(tzinfo=timezone.utc))
    kaynak = max((v, site), key=kaynak_sirasi)
    epic = []
    for x in kaynak.get("epic") or []:
        if not isinstance(x, dict) or not str(x.get("baslik") or "").strip():
            continue
        bas, bit = zaman_al(x.get("baslangic")), zaman_al(x.get("bitis"))
        if not bas or not bit or bas >= bit or bit <= simdi:
            continue
        if aktif_epic(x, simdi):
            durum = "simdi"
        elif bas > simdi and x.get("durum") == "yakinda":
            durum = "yakinda"
        else:
            continue  # time passing cannot turn a teaser or unverified identity into a real promotion
        try:
            normal = float(x.get("normal") or 0)
        except (TypeError, ValueError):
            normal = 0.0
        epic.append({"baslik": str(x["baslik"]).strip(), "slug": str(x.get("slug") or ""), "resim": str(x.get("resim") or ""),
                     "baslangic": bas.astimezone(timezone.utc).isoformat().replace("+00:00", "Z"),
                     "bitis": bit.astimezone(timezone.utc).isoformat().replace("+00:00", "Z"),
                     "durum": durum, "normal": normal, "para": str(x.get("para") or "")})
    epic.sort(key=lambda x: (x["durum"] != "simdi", x["baslangic"], x["baslik"]))
    ind = ind or indirim_yukle()
    epic_ids = epic_cs_ids(ind["magazalar"])
    ham_ind = _json("indirimler.json", False)
    ham_ind = ham_ind if isinstance(ham_ind, dict) and ham_ind.get("magazalar") else ind
    epic_adlar, epic_eski_idler = epic_tekrar_kimlikleri(simdi, v, site, ham_ind)
    cs = []
    for f in v.get("cheapshark") or []:
        try:
            if not f.get("dealID") or epic_cs_tekrar(f, epic_ids, epic_adlar, epic_eski_idler):
                continue
            cs.append({"dealID": str(f["dealID"]), "gameID": str(f.get("gameID") or ""), "title": str(f["title"]).strip(),
                       "storeID": str(f["storeID"]), "salePrice": float(f["salePrice"]), "normalPrice": float(f["normalPrice"]),
                       "savings": float(f.get("savings") or 0), "thumb": str(f.get("thumb") or "")})
        except (KeyError, TypeError, ValueError):
            continue
    # Legacy timestamp cannot prove either source was refreshed. New writes track them independently.
    return {"guncel": str(v.get("cheapshark_guncel") or ""), "epic_guncel": str(kaynak.get("epic_guncel") or ""),
            "epic": epic, "cheapshark": cs, "epic_adlari": sorted(epic_adlar), "epic_eski_deal": sorted(epic_eski_idler)}


# ---------------------------------------------------------------- eski (elle yazılmış) sayfalar
SONEK = re.compile(r"\s*\|\s*(?:GTA VI (?:Türkçe )?Rehber|GTA VI Guide|Guía de GTA VI|Guide GTA VI|CTRL\+A GAME)\s*$")


def eski_oku(yol: str) -> dict | None:
    if yol in SABIT:
        b = SABIT[yol]
        return {'yol': yol, 'baslik': b['baslik'], 'aciklama': b['aciklama'],
                'tip': 'website', 'ld': '', 'main': b['main']}
    p = KOK / yol
    if not p.exists():
        uyar(f"{yol} bulunamadı; atlandı.")
        return None
    t = p.read_text(encoding="utf-8")
    bas = t.split("</head>", 1)[0]
    bas = re.sub(r"<!-- dizin-ld:basla -->.*?<!-- dizin-ld:bitir -->", "", bas, flags=re.S)
    m = re.search(r'<main id="main"[^>]*>(.*)</main>', t, re.S)
    b = re.search(r"<title>(.*?)</title>", bas, re.S)
    if not m or not b:
        uyar(f"{yol}: <title> veya <main id=\"main\"> yok; atlandı.")
        return None
    baslik = html.unescape(b.group(1).strip())
    while True:
        y = SONEK.sub("", baslik)
        if y == baslik:
            break
        baslik = y
    a = re.search(r'<meta name="description" content="([^"]*)"', bas)
    tip = re.search(r'<meta property="og:type" content="([^"]*)"', bas)
    return {"yol": yol, "baslik": baslik, "aciklama": html.unescape(a.group(1)) if a else "",
            "tip": tip.group(1) if tip else "website",
            "ld": "".join(s + "\n" for s in re.findall(r'<script type="application/ld\+json">.*?</script>', bas, re.S)),
            "main": m.group(1)}


def isaret(metin: str, ad: str, yeni: str) -> str:
    bas, son = f"<!-- {ad}:basla -->", f"<!-- {ad}:bitir -->"
    if bas not in metin:
        return metin
    return re.sub(re.escape(bas) + r".*?" + re.escape(son), lambda _: f"{bas}\n{yeni}{son}", metin, count=1, flags=re.S)


def gta_cikti() -> bool:
    return BUGUN >= date.fromisoformat(GTA_TARIH)


def geri_sayim(dil: str, kucuk: bool = False) -> str:
    t, g = T[dil], GTA_UST[dil]
    gun = max((date.fromisoformat(GTA_TARIH) - BUGUN).days, 0)
    b = t["birim"]
    ogeler = [("g", str(gun), b[0], ""), ("s", "00", b[1], " js-only"), ("d", "00", b[2], " js-only"), ("sn", "00", b[3], " js-only")]
    ic = "".join(f'<span class="gs-birim{c}"><b class="tus" data-b="{k}">{v}</b><span>{ad}</span></span>' for k, v, ad, c in ogeler)
    return (f'<div class="geri-sayim{" gs-kucuk" if kucuk else ""}" data-geri-sayim data-hedef="{GTA_HEDEF[dil]}" role="timer" '
            f'aria-label="{e(t["sayac_aria"])}" data-bitti="{e(g["cikti"] + " " + g["cikti_alt"])}">{ic}</div>')


def gta_ust(dil: str) -> str:
    g = GTA_UST[dil]
    if gta_cikti():
        return (f'<section class="gta-ust cikti-durum"><div class="wrap">\n<h1>{e(g["h1_cikti"])}</h1>\n'
                f'<p class="gta-giris">{g["p_cikti"]}</p>\n'
                f'<p class="cikti-blok"><span class="tus tus-genis">{e(g["cikti"])}</span> {e(g["cikti_alt"])}</p>\n</div></section>\n')
    return (f'<section class="gta-ust"><div class="wrap">\n'
            f'<h1 data-cikti-h1="{e(g["h1_cikti"])}">{e(g["h1"])}</h1>\n'
            f'<p class="gta-giris" data-cikti-p="{e(g["p_cikti"])}">{g["p"]}</p>\n'
            f'{geri_sayim(dil)}\n<p class="not gs-not">{e(g["not"])}</p>\n</div></section>\n')


def gta_haberleri(dil: str, adet: int = 5) -> str:
    yol = sd.GTA_HABER[dil]
    p = KOK / yol
    if not p.exists():
        return ""
    t = p.read_text(encoding="utf-8")
    m = re.search(r'<main id="main"[^>]*>(.*)</main>', t, re.S)
    ogeler = re.findall(r'<li id="([^"]+)"><time>(.*?)</time><strong>(.*?)</strong>(.*?)</li>', m.group(1) if m else "", re.S)
    satir = []
    for oid, zmn, baslik, govde in ogeler[:adet]:
        kay = re.search(r'<p class="src">.*?</p>', govde, re.S)
        # elle yazılmış listede "Kaynak <a" ve "Kaynak: <a" karışık; tek biçime getir
        kay_html = re.sub(r'^(<p class="src">)([^<:]+?)\s*(<a)', r'\1\2: \3', kay.group(0)) if kay else ""
        satir.append(f'<li class="satir"><p class="meta"><time>{zmn}</time></p><h3 class="satir-baslik"><a href="{u(yol)}#{oid}">{baslik}</a></h3>'
                     + kay_html + "</li>\n")
    if not satir:
        return ""
    t_ = T[dil]
    return (f'<section class="gta-haber"><div class="wrap">\n<h2>{e(t_["gta_son"])}</h2>\n<ul class="satirlar panel">\n'
            + "".join(satir) + f'</ul>\n<p class="devam"><a class="dugme" href="{u(yol)}">{e(t_["gta_tum"])}</a></p>\n</div></section>\n')


def gta_dizin(dil: str, yol: str) -> str:
    ogeler = "".join(f'<li><a href="{u(p)}"><b>{e(ad)}</b><span>{e(ac)}</span></a></li>\n'
                     for p, ad, ac in GTA_SAYFALAR[dil] if p != yol)
    return (f'<section class="gta-dizin"><div class="wrap">\n<h2>{e(T[dil]["gta_dizin"])}</h2>\n'
            f'<ul class="dizin">\n{ogeler}</ul>\n</div></section>\n')


# ---------------------------------------------------------------- kabuk
def js_metin(dil: str) -> dict:
    t = T[dil]
    anahtarlar = ("takip_et", "takipte", "takip_birak", "kopyalandi", "kapat", "kisayollar", "k_ara", "k_yardim", "k_bolum",
                  "k_tema", "k_kapat", "palet_yer", "palet_bos", "palet_hizli", "palet_ipucu", "tur_ara", "ara_aria", "birim",
                  "gecti", "bugun", "cikti", "canli", "hata_canli", "yukleniyor", "daha", "rozet_dusuk", "bos_filtre",
                  "bilgi_yok", "ics_bos", "son_haber", "cikis_tarihi", "simdi", "yakinda", "bitise", "baslangica", "bitis",
                  "baslangic", "menu", "nav_aria", "takip_baslik", "tema_aria", "radar")
    d = {k: t[k] for k in anahtarlar}
    d["tekil"] = TEKIL[dil]
    d["kaynak"] = M[dil]["kaynak"]
    d["ucretsiz"] = M[dil]["tur"]["ucretsiz"]
    d["bolumler"] = [[BOLUM_NO[b], t["nav"][b], u(SAYFA[b][dil])] for b in ("ana",) + NAV]
    return d


def dil_menusu(dil: str, hedefler: dict[str, str]) -> str:
    ogeler = "".join(
        f'<li><a href="{u(hedefler[d])}" hreflang="{HREFLANG[d]}" lang="{HTML_LANG[d]}"{" aria-current=\"true\"" if d == dil else ""}>'
        f'<span class="dil-kod" aria-hidden="true">{d.upper()}</span>{DIL_AD[d]}</a></li>'
        for d in DILLER)
    return (f'<details class="dil"><summary>{IK_DIL}<span class="gizli">{e(T[dil]["dil_aria"])}: {DIL_AD[dil]}</span>'
            f'<span aria-hidden="true">{dil.upper()}</span></summary><ul class="dil-liste">{ogeler}</ul></details>')


def logo(dil: str) -> str:
    return (f'<a class="logo" href="{u(SAYFA["ana"][dil])}" aria-label="{MARKA}, {e(T[dil]["nav"]["ana"])}">'
            '<kbd class="tus">Ctrl</kbd><span class="logo-arti" aria-hidden="true">+</span><kbd class="tus">A</kbd>'
            '<span class="logo-ad">GAME</span></a>')


def kabuk(dil: str, yol: str, baslik: str, aciklama: str, govde: str, *, esler: dict | None = None, bolum: str | None = None,
          tip: str = "website", gorsel: str = "og.png", ek_bas: str = "", tam_baslik: bool = False, gta: bool = False,
          sayfa_turu: str = "", hedefler: dict | None = None, dizinle: bool = True, ana_sinif: str = "",
          gorsel_olcu: tuple[int, int] = (1200, 630)) -> str:
    t = T[dil]
    title = baslik if tam_baslik else f"{baslik} | {MARKA}"
    gorsel_url = gorsel if https(gorsel) else f"{SITE}/{gorsel}"
    bas = [f'<!doctype html>\n<html lang="{HTML_LANG[dil]}" class="no-js">\n<head>\n<meta charset="utf-8">\n'
           '<meta name="viewport" content="width=device-width,initial-scale=1">\n'
           f"<title>{e(title)}</title>\n<meta name=\"description\" content=\"{e(aciklama)}\">\n"]
    if dizinle:
        bas.append('<meta name="robots" content="max-image-preview:large">\n')
        bas.append(f'<link rel="canonical" href="{tam(yol)}">\n')
        if esler and len(esler) > 1:
            bas += [f'<link rel="alternate" hreflang="{HREFLANG[d]}" href="{tam(esler[d])}">\n' for d in DILLER if d in esler]
            bas.append(f'<link rel="alternate" hreflang="x-default" href="{tam(esler.get("en") or esler.get("tr") or esler[dil])}">\n')
    else:
        bas.append('<meta name="robots" content="noindex">\n')
    bas.append(
        f'<meta property="og:title" content="{e(baslik if tam_baslik else title)}">\n'
        f'<meta property="og:description" content="{e(aciklama)}">\n<meta property="og:type" content="{tip}">\n'
        f'<meta property="og:url" content="{tam(yol)}">\n<meta property="og:image" content="{e(gorsel_url)}">\n'
        f'<meta property="og:image:width" content="{gorsel_olcu[0]}">\n<meta property="og:image:height" content="{gorsel_olcu[1]}">\n'
        f'<meta property="og:locale" content="{M[dil]["locale"]}">\n<meta property="og:site_name" content="{MARKA}">\n'
        f'<meta name="twitter:card" content="summary_large_image">\n<meta name="twitter:title" content="{e(title)}">\n'
        f'<meta name="twitter:description" content="{e(aciklama)}">\n<meta name="twitter:image" content="{e(gorsel_url)}">\n'
        f'<link rel="alternate" type="application/rss+xml" title="{e(M[dil]["feed"])}" href="{SITE}/{sd.FEED[dil]}">\n')
    if gta:
        bas.append(f'<link rel="alternate" type="application/rss+xml" title="{e(t["rss_gta"])} | {MARKA}" href="{SITE}{gta_feed(dil)}">\n')
    bas.append(
        '<meta name="theme-color" content="#0B101B" media="(prefers-color-scheme: dark)">\n'
        '<meta name="theme-color" content="#F4F6FA" media="(prefers-color-scheme: light)">\n'
        '<meta name="color-scheme" content="dark light">\n'
        '<link rel="icon" href="/favicon.svg" type="image/svg+xml">\n'
        '<link rel="preload" href="/fonts/archivo.woff2" as="font" type="font/woff2" crossorigin>\n'
        f'<link rel="stylesheet" href="/style.css?v={SURUM["css"]}">\n' + TEMA_JS + GA + ek_bas +
        '<script src="/anma.js" defer></script>\n'
        f'<script src="/site.js?v={SURUM["js"]}" defer></script>\n</head>\n')

    if hedefler is None:
        hedefler = esler or {d: (yol if d == dil else (SAYFA["gta"][d] if gta else SAYFA["ana"][d])) for d in DILLER}
    hedefler = {d: hedefler.get(d) or SAYFA["ana"][d] for d in DILLER}
    nav, grup = [], []
    for b in NAV:
        hedef = SAYFA[b][dil]
        cur = ' aria-current="page"' if hedef == yol else (' aria-current="true"' if b == bolum else "")
        oge = f'<li><a href="{u(hedef)}"{cur}>{e(t["nav"][b])}</a></li>'
        if b in NAV_GRUP:
            grup.append(oge)
            if len(grup) == len(NAV_GRUP):
                acik = ' aria-current="true"' if bolum in NAV_GRUP else ""
                nav.append(f'<li class="nav-grup-li"><details class="nav-grup"><summary{acik}>{e(t["nav_firsat"])}</summary>'
                           f'<ul>{"".join(grup)}</ul></details></li>')
        else:
            nav.append(oge)
    ust = (f'<body data-dil="{dil}" data-sayfa="{sayfa_turu or bolum or "sayfa"}" data-ara="/ara-{dil}.json?v={SURUM["ara-" + dil]}">\n'
           f'<a class="atla" href="#main">{e(t["atla"])}</a>\n'
           f'<header class="ust"><div class="ust-ic">\n{logo(dil)}\n'
           f'<nav class="ana-nav" aria-label="{e(t["nav_aria"])}"><ul>{"".join(nav)}</ul></nav>\n'
           '<div class="ust-arac">'
           f'<button type="button" class="arac-dugme ara-dugme js-only" data-ara-ac aria-keyshortcuts="Control+K /">{IK_ARA}'
           f'<span class="ara-yazi">{e(t["ara"])}</span><span class="kisa" aria-hidden="true"><kbd class="tus" data-mod>Ctrl</kbd><kbd class="tus">K</kbd></span>'
           f'<span class="gizli">{e(t["ara_aria"])}</span></button>'
           f'<button type="button" class="arac-dugme js-only" data-tema-dugme title="{e(t["tema_aria"])}">{IK_TEMA}'
           f'<span class="gizli">{e(t["tema_aria"])}</span></button>'
           f'{dil_menusu(dil, hedefler)}</div>\n</div></header>\n')
    if gta:
        alt_sayfalar = GTA_SAYFALAR[dil][:GTA_ALT_SAYI]
        isaretli = "oyunlar.html" if yol in GTA_SERI else yol
        sekme = "".join(f'<li><a href="{u(p)}"{" aria-current=\"page\"" if p == isaretli else ""}>{e(ad)}</a></li>'
                        for p, ad, _ in alt_sayfalar)
        ust += f'<nav class="dosya-nav" aria-label="{e(t["dosya_aria"])}"><div class="wrap"><ul>{sekme}</ul></div></nav>\n'

    sinif = " ".join(s for s in ("metin-sayfa" if sayfa_turu == "eski" else "", ana_sinif) if s)
    sinif = f' class="{sinif}"' if sinif else ""
    ana = f'<main id="main" tabindex="-1"{sinif}>\n{govde}</main>\n'
    oneriler = {d: {'url': u(esler[d]), 'lang': HTML_LANG[d], 'metin': KAYIT[d]['oneri'],
                    'ac': KAYIT[d]['oneri_link'], 'kapat': T[d]['kapat']}
                for d in DILLER if esler and d in esler}
    ust += f'<script type="application/json" id="cag-dil-onerileri">{gom(oneriler)}</script>\n'

    bolumler = "".join(f'<li><a href="{u(SAYFA[b][dil])}">{e(t["nav"][b])}</a></li>' for b in ("ana",) + NAV)
    gta_l = "".join(f'<li><a href="{u(p)}">{e(ad)}</a></li>' for p, ad, _ in GTA_SAYFALAR[dil])
    site_l = (f'<li><a href="{u(SAYFA["hakkinda"][dil])}">{e(t["hakkinda"])}</a></li>'
              f'<li><a href="{u(SAYFA["gizlilik"][dil])}">{e(t["gizlilik"])}</a></li>'
              + "".join(f'<li><a href="{u(SAYFA["ana"][d])}" hreflang="{HREFLANG[d]}" lang="{HTML_LANG[d]}">{DIL_AD[d]}</a></li>' for d in DILLER if d != dil))
    rss_l = (f'<li><a href="/{sd.FEED[dil]}">{e(t["rss_haber"])}</a></li>'
             f'<li><a href="{gta_feed(dil)}">{e(t["rss_gta"])}</a></li>')
    alt = (f'<footer class="alt" id="site-haritasi"><div class="wrap">\n<div class="alt-ic">\n'
           f'<div class="alt-marka">{logo(dil)}<p>{e(t["hero_p"])}</p></div>\n'
           f'<nav class="alt-kol" aria-label="{e(t["alt_bolumler"])}"><h2>{e(t["alt_bolumler"])}</h2><ul>{bolumler}</ul></nav>\n'
           f'<nav class="alt-kol" aria-label="{e(t["alt_gta"])}"><h2>{e(t["alt_gta"])}</h2><ul>{gta_l}</ul></nav>\n'
           f'<nav class="alt-kol" aria-label="{e(t["alt_site"])}"><h2>{e(t["alt_site"])}</h2><ul>{site_l}</ul></nav>\n'
           f'<div class="alt-kol"><h2>{e(t["alt_rss"])}</h2><ul>{rss_l}</ul></div>\n</div>\n'
           f'<p class="kisayol-notu js-only">{t["kisayol_notu"]}</p>\n'
           f'<p class="marka-notu">{MARKA}. {e(t["marka_notu"])}</p>\n</div></footer>\n')
    alt_nav = []
    for b in ("ana", "haber", "oyunlar", "indirim"):
        hedef = SAYFA[b][dil]
        aktif_firsat = b == "indirim" and bolum in NAV_GRUP
        cur = ' aria-current="page"' if hedef == yol else (' aria-current="true"' if (b == bolum and b != "ana") or aktif_firsat else "")
        etiket = t["nav_firsat"] if b == "indirim" else t["nav"][b]
        alt_nav.append(f'<li><a href="{u(hedef)}"{cur}>{IK[b]}<span>{e(etiket)}</span></a></li>')
    alt_nav.append(f'<li><a href="#site-haritasi" data-cekmece>{IK["menu"]}<span>{e(t["menu"])}</span></a></li>')
    alt += f'<nav class="alt-nav" aria-label="{e(t["alt_nav_aria"])}"><ul>{"".join(alt_nav)}</ul></nav>\n'
    alt += f'<script type="application/json" id="cag-metin">{gom(js_metin(dil))}</script>\n</body>\n</html>\n'
    return "".join(bas) + ust + ana + alt


def gta_feed(dil: str) -> str:
    return "/feed.xml" if dil == "tr" else f"/{dil}/feed.xml"


# ---------------------------------------------------------------- ortak parçalar
def cip_oyun(ad: str, dil: str = "") -> str:
    """Oyun çipi; dil verilir ve oyun oyunlar.json'da varsa oyun sayfasına bağlanır."""
    return so.cip(dil, ad)


def cip_tur(dil: str, tur: str) -> str:
    return f'<span class="cip cip-tur cip-{tur}">{e(M[dil]["tur"].get(tur, tur))}</span>'


def pl_metin(pl: list, dil: str = "tr") -> str:
    """Platformlar: her biri kendi renginde küçük çip (logo yok, yalnız renk ve yazı)."""
    if not pl:
        return ""
    return '<span class="pl">' + "".join(f'<span class="pl-cip pl-{slug(p)}">{e(so.pl_ad(dil, p))}</span>' for p in pl) + "</span>"


def pl_attr(pl: list) -> str:
    return " ".join(slug(p) for p in pl)


def takip_dugme(dil: str, ad: str) -> str:
    return (f'<button type="button" class="takip js-only" data-takip="{oyun_anahtar(ad)}" data-ad="{e(ad)}" aria-pressed="false">'
            f'<span class="takip-isaret" aria-hidden="true"></span><span data-takip-yazi>{e(T[dil]["takip_et"])}</span></button>')


def sayfa_bas(dil: str, bolum: str | None, h1: str, giris: str = "", ek: str = "") -> str:
    tus = f'<kbd class="tus tus-bolum" aria-hidden="true">{BOLUM_NO[bolum]}</kbd>' if bolum else ""
    return (f'<header class="sayfa-bas"><div class="wrap">\n'
            f'<div class="sb-satir">{tus}<h1>{e(h1)}</h1></div>\n'
            + (f'<p class="giris">{giris}</p>\n' if giris else "") + ek + '</div></header>\n')


def sz_ac(dil: str) -> str:
    """Dar ekranda süzgeç formunu açıp kapatan düğme (yalnız JS açıkken; form JS'siz zaten gizli)."""
    return (f'<button type="button" class="sz-ac js-only" aria-expanded="false" aria-controls="suzgec-form">'
            '<svg class="ikon" viewBox="0 0 24 24" aria-hidden="true"><path d="M4 6h16M7 12h10M10 18h4" stroke="currentColor" '
            f'stroke-width="2" stroke-linecap="round" fill="none"/></svg><span>{e(T[dil]["f_ac"])}</span>'
            '<b class="sz-say" data-sz-say hidden></b></button>')


def suzgec(dil: str, gruplar: list, ad: str, *, arama: bool = True, takipli: bool = True, ek: str = "") -> str:
    t = T[dil]
    h = [sz_ac(dil), f'<form class="suzgec js-only" id="suzgec-form" data-suzgec novalidate aria-label="{e(t["f_ara"])}">']
    if arama:
        h.append(f'<label class="sz-ara"><span>{e(t["f_ara"])}</span><input type="search" data-arama '
                 f'placeholder="{e(t["f_ara_yer"])}" autocomplete="off" spellcheck="false"></label>')
    for alan, baslik, secenek in gruplar:
        if not secenek:
            continue
        h.append(f'<fieldset class="sz-grup"><legend>{e(baslik)}</legend><div class="sz-dugmeler">'
                 f'<button type="button" data-alan="{alan}" data-deger="" aria-pressed="true">{e(t["f_tumu"])}</button>')
        for s in secenek:  # (değer, etiket) ya da (değer, etiket, adet): adet verilirse yanında gösterilir, 0 da olsa
            adet = (f' data-adet="{s[2]}"', f'<b class="sz-adet">{s[2]}</b>') if len(s) > 2 else ("", "")
            h.append(f'<button type="button" data-alan="{alan}" data-deger="{s[0]}"{adet[0]} aria-pressed="false">{e(s[1])}{adet[1]}</button>')
        h.append("</div></fieldset>")
    if takipli:
        h.append(f'<label class="sz-onay"><input type="checkbox" data-takipli><span>{e(t["f_takip"])}</span></label>')
    h.append(ek)
    h.append(f'<button type="button" class="metin-dugme" data-temizle hidden>{e(t["f_temizle"])}</button></form>')
    bir, cok = say(dil, 1, ad), say(dil, 2, ad).replace("2", "{n}", 1)
    h.append(f'<p class="sonuc js-only" data-sonuc aria-live="polite" data-bir="{e(bir)}" data-cok="{e(cok)}"></p>')
    return "".join(h)


def bos_kutu(metin: str, filtre: str = "", yon: tuple[str, str] | None = None, sifir: str = "") -> str:
    """Boş liste kutusu; yon=(adres, yazı) verilirse okuru gidebileceği yere yönlendirir.
    sifir: adedi 0 olan bir süzgeç seçeneği seçilince gösterilecek açıklama (site.js değiştirir)."""
    if filtre:
        ek = f' data-sifir="{e(sifir)}"' if sifir else ""
        return f'<p class="bos" data-bos{ek} hidden>{e(filtre)}</p>'
    ek = f' <a href="{u(yon[0])}">{e(yon[1])}</a>' if yon else ""
    return f'<p class="bos">{e(metin)}{ek}</p>'


def platform_secenek(ogeler: list, dil: str = "tr") -> list:
    var = {slug(p) for x in ogeler for p in x.get("platform") or []}
    return [(slug(p), so.pl_ad(dil, p)) for p in so.PL_SIRA if slug(p) in var]


# ---------------------------------------------------------------- görsel ve üretilmiş kapak
def kapak_tema(oyun: str) -> tuple[str, dict, str]:
    """(sınıflar, tema, kısa ad): merkezi olan oyunda oyunun teması, olmayanda kimlikten türeyen renk kovası + düzen."""
    o = so.oyun_bul(oyun)
    if o and o.get("tema"):
        return f"t-{o['id']} d-{o['tema']['duzen']}", o["tema"], o["kisa"]
    t = ot.genel_tema(ham_anahtar(oyun) or "oyun")
    kisa = re.sub(r"\s*\([^)]*\)", "", str(oyun)).strip() or str(oyun)
    return f"tv-{t['kova']} tm-{t['duzen']} d-{t['duzen']}", t, kisa


def kapak_html(dil: str, oyun: str, *, ek: str, alt: str = "", gorsel: dict | None = None, rozet: str = "",
               sinif: str = "", video: dict | None = None, yukleme: str = "lazy") -> str:
    """Kart görseli: altta üretilmiş kapak (her zaman), varsa üstünde kaynağın görseli.
    Görsel yüklenemezse site.js onu kaldırır ve kapak görünür."""
    ts, t, kisa = kapak_tema(oyun)
    img = ""
    if gorsel:
        fp = ' fetchpriority="high"' if yukleme == "eager" else ""
        img = (f'<img class="kg-img" src="{e(gorsel["url"])}" alt="{e(alt)}" width="{gorsel["en"]}" height="{gorsel["boy"]}" '
               f'loading="{yukleme}"{fp} decoding="async" referrerpolicy="no-referrer">'
               f'<span class="kg-not">{e(T[dil]["gorsel_not"])}: {e(gorsel["kaynak"])}</span>')
    kimlik = re.sub(r"[^a-z0-9-]", "", ek.lower())
    if video:  # video yalnız veri olarak taşınır; site.js görünür olunca yükler
        return (f'<div class="kg {ts}{sinif} kg-videolu"{vs.kart_nitelik(video)}>{ot.kapak(t, e(kisa), ek=kimlik)}{img}{rozet}'
                f'{vs.kart_arac(dil, video)}</div>')
    return f'<div class="kg {ts}{sinif}">{ot.kapak(t, e(kisa), ek=kimlik)}{img}{rozet}</div>'


def tur_rozet(dil: str, tur: str) -> str:
    return f'<span class="kg-tur tur-{tur}">{e(M[dil]["tur"].get(tur, tur))}</span>'


def damga(dil: str, durum: str) -> str:
    # aynı bilgi kartın meta satırındaki durum çipinde metin olarak var; damga görsel tekrar
    return f'<span class="kg-damga damga-{durum}" aria-hidden="true">{e(T[dil]["durum"][durum])}</span>'


def dogrulanmamis_mi(x: dict) -> bool:
    return (x.get("otomasyon") or {}).get("dogrulanmamis") is True


def iddia_rozet(dil: str, x: dict) -> str:
    """Tek güvenilir kaynaklı, resmî teyidi olmayan haber: makine okunur otomasyon.dogrulanmamis bayrağı görünür etikete döner."""
    if not dogrulanmamis_mi(x):
        return ""
    return f'<span class="rozet-yeni rozet-iddia">{e(T[dil]["iddia"])}</span>'


def yeni_rozet(dil: str, iso: str) -> str:
    """Bugün eklenen habere SON 24 SAAT, son üç güne YENİ."""
    fark = (BUGUN - date.fromisoformat(iso)).days
    if fark == 0:
        return f'<span class="rozet-yeni rozet-24">{e(T[dil]["son24"])}</span>'
    if 0 < fark <= 3:
        return f'<span class="rozet-yeni">{e(T[dil]["yeni"])}</span>'
    return ""


# ---------------------------------------------------------------- haber parçaları
def haber_url(dil: str, x: dict) -> str:
    return f"/{sd.KLASOR[dil]}/{x['id']}.html"


def haber_kart(dil: str, x: dict, *, h: str = "h3", oge: bool = False, one: bool = False, ozet: bool = True, on_ek: str = "") -> str:
    """Görselli haber kartı (ızgara); one=True öne çıkan geniş kart (görselin üstünde başlık)."""
    t, pl = x["diller"][dil], x.get("platform") or []
    attr = ""
    if oge:
        attr = (f' id="{x["id"]}" data-oge data-tur="{x["tur"]}" data-platform="{pl_attr(pl)}" data-oyun="{oyun_anahtar(x["oyun"])}"'
                f' data-ara="{e(norm(" ".join([t["baslik"], t["ozet"], x["oyun"], " ".join(pl)])))}"')
    kap = kapak_html(dil, x["oyun"], ek=f"{on_ek}h-{x['id']}", alt=t["baslik"], gorsel=haber_gorseli(x),
                     rozet=tur_rozet(dil, x["tur"]), sinif=" kg-genis" if one else "", video=vs.bul(VIDEO, x["id"], dil))
    return (f'<li class="hk tur-{x["tur"]}{" hk-one" if one else ""}"{attr}>{kap}<div class="hk-govde">'
            f'<p class="meta">{zaman_etiketi(dil, x["tarih"])}{yeni_rozet(dil, x["tarih"])}{iddia_rozet(dil, x)}{cip_oyun(x["oyun"], dil)}{pl_metin(pl, dil)}</p>'
            f'<{h} class="hk-baslik"><a href="{haber_url(dil, x)}">{e(t["baslik"])}</a></{h}>'
            + (f'<p class="ozet">{e(t["ozet"])}</p>' if ozet else "")
            + f'<p class="kaynak-satir">{e(M[dil]["kaynak"])}: {e(x["kaynaklar"][0]["ad"])}</p></div></li>\n')


def haber_satir(dil: str, x: dict, *, h: str = "h3", ozet: bool = True, oge: bool = False, sinif: str = "") -> str:
    t, pl = x["diller"][dil], x.get("platform") or []
    attr = ""
    if oge:
        attr = (f' id="{x["id"]}" data-oge data-tur="{x["tur"]}" data-platform="{pl_attr(pl)}" data-oyun="{oyun_anahtar(x["oyun"])}"'
                f' data-ara="{e(norm(" ".join([t["baslik"], t["ozet"], x["oyun"], " ".join(pl)])))}"')
    return (f'<li class="satir haber-satir{sinif}"{attr}>'
            f'<p class="meta">{zaman_etiketi(dil, x["tarih"])}{cip_oyun(x["oyun"], dil)}{cip_tur(dil, x["tur"])}{pl_metin(pl, dil)}</p>'
            f'<{h} class="satir-baslik"><a href="{haber_url(dil, x)}">{e(t["baslik"])}</a></{h}>'
            + (f'<p class="ozet">{e(t["ozet"])}</p>' if ozet else "")
            + f'<p class="kaynak-satir">{e(M[dil]["kaynak"])}: {e(x["kaynaklar"][0]["ad"])}</p></li>\n')


def haber_manset_kucuk(dil: str, x: dict, *, on_ek: str = "m") -> str:
    """Ana sayfa manşet yan sütunu: küçük 16:9 görsel + tür/oyun/tarih + başlık."""
    t = x["diller"][dil]
    kap = kapak_html(dil, x["oyun"], ek=f"{on_ek}-{x['id']}", alt=t["baslik"], gorsel=haber_gorseli(x), sinif=" kg-kucuk")
    return (f'<li class="mk tur-{x["tur"]}">'
            f'<a class="mk-gorsel" href="{haber_url(dil, x)}" tabindex="-1" aria-hidden="true">{kap}</a>'
            f'<div class="mk-govde">'
            f'<p class="meta">{cip_tur(dil, x["tur"])}{cip_oyun(x["oyun"], dil)}{zaman_etiketi(dil, x["tarih"])}</p>'
            f'<h3 class="mk-baslik"><a href="{haber_url(dil, x)}">{e(t["baslik"])}</a></h3>'
            f'</div></li>\n')


def haber_akis_satir(dil: str, x: dict, *, on_ek: str = "a") -> str:
    """Editoryal akış satırı: solda 16:9 görsel, sağda tarih/oyun/platform + başlık + tek satır özet + kaynak."""
    t, pl = x["diller"][dil], x.get("platform") or []
    vid = vs.bul(VIDEO, x["id"], dil)
    kap = kapak_html(dil, x["oyun"], ek=f"{on_ek}-{x['id']}", alt=t["baslik"], gorsel=haber_gorseli(x),
                     rozet=tur_rozet(dil, x["tur"]), sinif=" kg-akis", video=vid)
    gorsel = f'<div class="akis-gorsel">{kap}</div>' if vid else f'<a class="akis-gorsel" href="{haber_url(dil, x)}" tabindex="-1" aria-hidden="true">{kap}</a>'
    return (f'<li class="akis-satir tur-{x["tur"]}">'
            f'{gorsel}'
            f'<div class="akis-govde">'
            f'<p class="meta">{zaman_etiketi(dil, x["tarih"])}{yeni_rozet(dil, x["tarih"])}{iddia_rozet(dil, x)}{cip_oyun(x["oyun"], dil)}{pl_metin(pl, dil)}</p>'
            f'<h3 class="akis-baslik"><a href="{haber_url(dil, x)}">{e(t["baslik"])}</a></h3>'
            f'<p class="akis-ozet">{e(t["ozet"])}</p>'
            f'<p class="kaynak-satir">{e(M[dil]["kaynak"])}: {e(x["kaynaklar"][0]["ad"])}</p>'
            f'</div></li>\n')


def firsat_sekme(dil: str, aktif: str) -> str:
    """Fırsatlar alt sekmeleri: İndirimler / Ücretsiz arası tek tık geçiş."""
    t = T[dil]
    og = "".join(
        f'<li><a href="{u(SAYFA[b][dil])}"{" aria-current=\"page\"" if b == aktif else ""}>{e(t["nav"][b])}</a></li>'
        for b in NAV_GRUP)
    return f'<nav class="alt-sekme" aria-label="{e(t["nav_firsat"])}"><ul>{og}</ul></nav>\n'


# ---------------------------------------------------------------- indirim parçaları
def magaza_haritasi(ind: dict) -> dict:
    return {m["id"]: m for m in ind["magazalar"]}


def firsat_satir(dil: str, f: dict, mag: dict) -> str:
    m = mag.get(f["storeID"], {"ad": "", "ikon": ""})
    dusuk = "enDusuk" in f and f["salePrice"] <= f["enDusuk"] + 0.005
    resim = (f'<img class="f-resim" src="{e(f["thumb"])}" width="120" height="45" alt="" loading="lazy" decoding="async" referrerpolicy="no-referrer">'
             if f.get("thumb") else '<span class="f-resim" aria-hidden="true"></span>')
    ikon = (f'<img class="f-ikon" src="{e(m["ikon"])}" width="16" height="16" alt="" loading="lazy" decoding="async" referrerpolicy="no-referrer">'
            if m.get("ikon") else "")
    bedava = f["salePrice"] <= 0.001
    fiyat_ic = (f'<strong>{e(M[dil]["tur"]["ucretsiz"])}</strong>' if bedava else f'<strong>{fiyat(dil, f["salePrice"])}</strong>')
    return (f'<li class="firsat">{resim}<div class="f-bilgi">'
            f'<a class="f-ad" href="https://www.cheapshark.com/redirect?dealID={e(f["dealID"])}" rel="noopener nofollow">{e(f["title"])}</a>'
            f'<span class="f-alt"><span class="f-magaza">{ikon}{e(m["ad"])}</span>'
            + (f'<span class="rozet">{e(T[dil]["rozet_dusuk"])}</span>' if dusuk else "")
            + f'</span></div><div class="f-fiyat">'
            + (f'<span class="f-yuzde">{yuzde(dil, f["savings"])}</span>' if f["savings"] >= 1 else "")
            + (f'<del>{fiyat(dil, f["normalPrice"])}</del>' if f["normalPrice"] > f["salePrice"] else "")
            + fiyat_ic + "</div></li>\n")


def epic_resim(r: str) -> str:
    return r + ("&" if "?" in r else "?") + "h=270&w=480&resize=1" if r else ""


EPIC_BEKLIYOR = {
    "tr": "Türkiye için güncel Epic oyunu henüz doğrulanmadı. Resmî mağazayı kontrol edin.",
    "en": "The current Epic offer for Türkiye is not yet verified. Check the official store.",
    "es": "La oferta actual de Epic para Turquía aún no está verificada. Consulta la tienda oficial.",
    "fr": "L'offre Epic actuelle pour la Turquie n'est pas encore vérifiée. Consultez la boutique officielle.",
    "de": "Das aktuelle Epic-Angebot für die Türkei ist noch nicht bestätigt. Prüfe den offiziellen Store.",
    "nl": "Het huidige Epic-aanbod voor Turkije is nog niet bevestigd. Bekijk de officiële winkel.",
    "zh": "土耳其区当前 Epic 优惠尚未确认，请查看官方商店。",
}


CS_BEKLIYOR = {
    "tr": "Canlı fiyatlar alınamazsa son listenin doğrulanmış güncelleme tarihi bilinmiyor.",
    "en": "If live prices are unavailable, the last verified snapshot date is unknown.",
    "es": "Si no hay precios en directo, se desconoce la fecha de la última lista verificada.",
    "fr": "Si les prix en direct sont indisponibles, la date du dernier relevé vérifié est inconnue.",
    "de": "Falls Livepreise fehlen, ist das Datum der letzten bestätigten Liste unbekannt.",
    "nl": "Als liveprijzen niet beschikbaar zijn, is de datum van de laatst geverifieerde lijst onbekend.",
    "zh": "若无法获取实时价格，则最近一次已验证列表的日期未知。",
}


def epic_bos(dil, aktif):
    return (f'<p class="bos" data-epic-bos{" hidden" if aktif else ""}>{e(EPIC_BEKLIYOR[dil])} '
            f'<a class="dugme" href="https://store.epicgames.com/free-games" rel="noopener">{e(T[dil]["epic_ac"])}</a></p>\n')


def epic_oge(dil: str, x: dict, h: str = "h3") -> str:
    t = T[dil]
    href = f"https://store.epicgames.com/p/{x['slug']}" if x.get("slug") else "https://store.epicgames.com/free-games"
    simdi = x["durum"] == "simdi"
    hedef = x["bitis"] if simdi else x["baslangic"]
    hz = zaman_al(hedef)
    img = (f'<img class="u-resim" src="{e(epic_resim(x["resim"]))}" width="480" height="270" alt="" loading="lazy" decoding="async" referrerpolicy="no-referrer">'
           if x.get("resim") else '<span class="u-resim" aria-hidden="true"></span>')
    # Epic fiyatı mağazanın bölgesine göre gelir (şu an TRY). ₺ yalnız Türkçe sayfada, açıklamalı gösterilir;
    # USD her dilde gösterilebilir; başka para birimi gösterilmez (₺ ile USD asla karışmaz).
    para = str(x.get("para") or "").upper()
    normal = ""
    if x.get("normal") and (para == "USD" or (para == "TRY" and dil == "tr")):
        et = t["epic_tr_normal"] if para == "TRY" else t["normal_fiyat"]
        normal = f'<p class="u-normal">{e(et)} <del>{fiyat(dil, x["normal"], para)}</del></p>'
    return (f'<li class="ucretsiz" data-epic data-bas="{x["baslangic"]}" data-bit="{x["bitis"]}" data-durum="{x["durum"]}">{img}'
            f'<div class="u-bilgi"><p class="meta"><span class="cip {"cip-ucretsiz" if simdi else "cip-yakinda"}" data-durum-yazi>'
            f'{e(t["simdi"] if simdi else t["yakinda"])}</span><span class="cip cip-oyun">Epic Games Store · TR</span></p>'
            f'<{h} class="u-ad">{e(x["baslik"])}</{h}>'
            f'<p class="u-kalan"><span data-kalan-etiket>{e(t["bitise"] if simdi else t["baslangica"])}</span> '
            f'<span class="kalan" data-kalan data-hedef="{hedef}" data-gecti="{e(t["gecti"])}">{e(kalan_zaman(dil, hz, EPIC_SIMDI.replace(minute=0, second=0, microsecond=0)))}</span></p>'
            f'<p class="u-saat"><span data-saat-etiket>{e(t["bitis"] if simdi else t["baslangic"])}</span>: '
            f'<time datetime="{hedef}" data-yerel>{utc_yaz(dil, hz)}</time></p>{normal}'
            f'<p><a class="dugme" href="{e(href)}" rel="noopener">{e(t["epic_ac"])}</a></p></div></li>\n')


# ---------------------------------------------------------------- söylenti / takvim parçaları
def guven_olcer(dil: str, g: str) -> str:
    return (f'<span class="guven guven-{g}"><span class="g-cubuk" aria-hidden="true"><i></i><i></i><i></i></span>'
            f'{e(T[dil]["guven"][g])}</span>')


def durum_cip(dil: str, d: str) -> str:
    return f'<span class="durum-cip durum-{d}">{e(T[dil]["durum"][d])}</span>'


def soylenti_url(dil: str, s: dict) -> str:
    return f'{u(SAYFA["soylenti"][dil])}#{s["id"]}'


def resmi_kaynak(s: dict) -> tuple[dict, bool]:
    """Doğrulanan söylentinin kaynağı: adında resmî/official geçen ilk kaynak (True);
    yoksa doğrulamayı getiren en son kaynak (False, "doğrulayan kaynak" diye etiketlenir)."""
    for k in s["kaynaklar"]:
        if re.search(r"\b(resm|official|officiel|oficial)", norm(k["ad"])):
            return k, True
    return s["kaynaklar"][-1], False


def resmi_link(dil: str, s: dict) -> str:
    if s["durum"] != "dogrulandi":
        return ""
    k, resmi = resmi_kaynak(s)
    et = T[dil]["resmi_kaynak" if resmi else "dogrulayan_kaynak"]
    return (f'<p class="s-resmi"><a href="{e(k["url"])}" rel="noopener nofollow">'
            f'<span class="s-resmi-et">{e(et)}</span> {e(k["ad"])}</a></p>')


def soylenti_kapak(dil: str, s: dict, on_ek: str) -> str:
    """Söylentide kaynak görseli kullanılmaz: oyunun doğrulanmış resmî görseli (yoksa üretilmiş kapak) + durum damgası."""
    return kapak_html(dil, s["oyun"], ek=f"{on_ek}-{s['id']}", alt=s["diller"][dil]["baslik"], gorsel=oyun_gorsel(s["oyun"]),
                      rozet=damga(dil, s["durum"]), sinif=" kg-soylenti")


def soylenti_kisa(dil: str, s: dict, kapak: bool = True) -> str:
    dl = s["diller"][dil]
    return (f'<li class="soylenti-kisa sd-{s["durum"]}">{soylenti_kapak(dil, s, "r") if kapak else ""}<div class="sk-govde">'
            f'<p class="meta">{cip_oyun(s["oyun"], dil)}{durum_cip(dil, s["durum"])}</p>'
            f'<h3 class="satir-baslik"><a href="{soylenti_url(dil, s)}">{e(dl["baslik"])}</a></h3>'
            f'<p class="ozet">{e(dl["ozet"])}</p>{resmi_link(dil, s)}{guven_olcer(dil, s["guven"])}</div></li>\n')


def soylenti_tam(dil: str, s: dict) -> str:
    t, dl, pl = T[dil], s["diller"][dil], s.get("platform") or []
    ara = norm(" ".join([dl["baslik"], dl["ozet"], s["oyun"], " ".join(pl)]))
    metin = "".join(f"<p>{e(p.strip())}</p>" for p in re.split(r"\n\s*\n", str(dl.get("metin") or "")) if p.strip())
    neden = (f'<details class="neden"><summary>{e(t["neden"])}</summary><p>{e(dl["guven_nedeni"])}</p></details>'
             if str(dl.get("guven_nedeni") or "").strip() else "")
    kay = "".join(f'<li><a href="{e(k["url"])}" rel="noopener nofollow">{e(k["ad"])}</a>'
                  + (f' {zaman_etiketi(dil, k["tarih"])}' if iso_gun(k.get("tarih")) else "") + "</li>" for k in s["kaynaklar"])
    return (f'<article class="soylenti sd-{s["durum"]}" id="{s["id"]}" data-oge data-guven="{s["guven"]}" data-durum="{s["durum"]}" '
            f'data-platform="{pl_attr(pl)}" data-oyun="{oyun_anahtar(s["oyun"])}" data-ara="{e(ara)}">\n'
            f'{soylenti_kapak(dil, s, "s")}<div class="s-icerik">\n'
            f'<p class="meta">{zaman_etiketi(dil, s["tarih"])}{cip_oyun(s["oyun"], dil)}{durum_cip(dil, s["durum"])}{pl_metin(pl, dil)}</p>\n'
            f'<h2>{e(dl["baslik"])}</h2>\n{guven_olcer(dil, s["guven"])}\n<p class="ozet">{e(dl["ozet"])}</p>\n{resmi_link(dil, s)}{metin}\n{neden}\n'
            f'<div class="s-alt"><div class="s-kaynak"><h3>{e(t["iddia_kaynak"])}</h3><ul>{kay}</ul></div>{takip_dugme(dil, s["oyun"])}</div>\n'
            '</div></article>\n')


def takvim_url(dil: str, c: dict) -> str:
    return f'{u(SAYFA["takvim"][dil])}#{c["id"]}'


def oyun_gorsel(ad_veya_id: str) -> dict | None:
    """Oyunun data/oyun_gorselleri.json içindeki kaydı (oyun id ya da oyun adı üzerinden)."""
    if not ad_veya_id:
        return None
    og = OYUN_GORSEL.get("oyun") or {}
    if ad_veya_id in og:
        return og[ad_veya_id]
    oid = so.oyun_id(ad_veya_id)
    if oid and oid in og:
        return og[oid]
    return None


def haber_gorseli(x: dict) -> dict | None:
    """Haberin kendi görseli; yoksa (ya da kilitli-yok işaretliyse) oyununun doğrulanmış resmî görseli; o da yoksa None (kapak)."""
    return GORSEL.get(x["id"]) or oyun_gorsel(x.get("oyun") or "")


def takvim_gorsel(c: dict) -> dict | None:
    """Takvim öğesinin görseli: önce takvim.<id>, yoksa eşleşen oyun.<id>."""
    tg = OYUN_GORSEL.get("takvim") or {}
    if c.get("id") in tg:
        return tg[c["id"]]
    return oyun_gorsel(c.get("oyun") or "")


def cikis_satir(dil: str, c: dict, *, oge: bool = True, h: str = "h3", arac: bool = True, kapak: bool = True, one: bool = False) -> str:
    t, pl = T[dil], c.get("platform") or []
    tur = str((c.get("tur") or {}).get(dil) or "")
    if c.get("tarih"):
        d = date.fromisoformat(c["tarih"])
        tus = f'<time class="tarih-tus" datetime="{c["tarih"]}"><b>{d.day}</b><span>{AY_KISA[dil][d.month - 1]}</span></time>'
        kalan = f'<span class="kalan" data-kalan data-hedef="{c["tarih"]}" data-gecti="{e(t["cikti"])}">{e(kalan_gun(dil, d))}</span>'
    else:
        tus = '<span class="tarih-tus belirsiz" aria-hidden="true"><b>?</b></span>'
        pencere = str((c.get("pencere") or {}).get(dil) or "")
        kalan = f'<span class="kalan belirsiz">{e(pencere)}</span>' if pencere else ""
    attr = ""
    if oge:
        ara = norm(" ".join([c["oyun"], tur, " ".join(pl), str(c.get("gelistirici") or ""), str(c.get("yayinci") or "")]))
        attr = f' id="{c["id"]}" data-oge data-platform="{pl_attr(pl)}" data-oyun="{oyun_anahtar(c["oyun"])}" data-ara="{e(ara)}"'
    kim = []
    if c.get("gelistirici"):
        kim.append(f'<span>{e(t["gelistirici"])}: {e(c["gelistirici"])}</span>')
    if c.get("yayinci") and c.get("yayinci") != c.get("gelistirici"):
        kim.append(f'<span>{e(t["yayinci"])}: {e(c["yayinci"])}</span>')
    kim.append(f'<span>{e(M[dil]["kaynak"])}: <a href="{e(c["kaynak"]["url"])}" rel="noopener">{e(c["kaynak"]["ad"])}</a></span>')
    cipler = (f'<span class="cip">{e(tur)}</span>' if tur else "") + "".join(f'<span class="cip cip-pl pl-{slug(p)}">{e(p)}</span>' for p in pl)
    araclar = ""
    if arac:
        ics = (f'<button type="button" class="metin-dugme js-only" data-ics data-id="{c["id"]}" data-ad="{e(c["oyun"])}" '
               f'data-tarih="{c["tarih"]}" data-url="{tam(SAYFA["takvim"][dil])}#{c["id"]}">{e(t["ics"])}</button>' if c.get("tarih") else "")
        araclar = f'<div class="c-arac">{takip_dugme(dil, c["oyun"])}{ics}</div>'
    gor = takvim_gorsel(c) if kapak else None
    kg = kapak_html(dil, c["oyun"], ek=f"c-{c['id']}", alt=c["oyun"], gorsel=gor) if kapak else ""
    ek_sinif = (" cikis-kg" if kapak else "") + (" cikis-one" if one else "")
    gorsel = f'<div class="c-gorsel">{kg}{tus}</div>' if kapak else tus
    return (f'<li class="cikis{ek_sinif}"{attr}>{gorsel}<div class="c-govde">'
            f'<{h} class="cikis-adi">{so.oyun_adi_html(dil, c["oyun"])}</{h}>'
            f'<p class="c-zaman">{kalan}</p><p class="c-cip">{cipler}</p>'
            f'<p class="c-kim">{"".join(kim)}</p></div>'
            + (f'<div class="c-sag">{araclar}</div>' if araclar else "") + '</li>\n')


# ---------------------------------------------------------------- sayfalar
def ana_sayfa(dil: str, veri: list, ind: dict, ucr: dict, soy: list, tak: list) -> str:
    t = T[dil]
    soy_d = [s for s in soy if dil in s["diller"]]
    yakin = [c for c in tak if c.get("tarih") and date.fromisoformat(c["tarih"]) >= BUGUN]
    simdi_epic = [x for x in ucr["epic"] if x["durum"] == "simdi"]
    ucretsiz_say = len(simdi_epic) + len(ucr["cheapshark"])
    hafta_haber = sum(1 for x in veri if (BUGUN - date.fromisoformat(x["tarih"])).days <= 6)
    hafta_cikis = sum(1 for c in yakin if (date.fromisoformat(c["tarih"]) - BUGUN).days <= 7)

    gundem = ""
    if veri:
        og = "".join(f'<li><span class="gd-tarih">{zaman_etiketi(dil, x["tarih"])}</span>'
                     f'<a href="{haber_url(dil, x)}">{e(x["diller"][dil]["baslik"])}</a></li>' for x in veri[:8])
        og2 = re.sub(r'<a href="', '<a tabindex="-1" href="', og)
        gundem = (f'<section class="gundem" aria-labelledby="b-gundem"><div class="wrap gundem-ic">\n'
                  f'<h2 class="gundem-bas" id="b-gundem">{e(t["gundem"])}</h2>'
                  f'<div class="gundem-pencere"><div class="gundem-serit"><ul class="gundem-liste">{og}</ul>'
                  f'<ul class="gundem-liste gundem-kopya js-only" aria-hidden="true">{og2}</ul></div></div>'
                  f'<button type="button" class="gundem-dugme js-only" data-dur="{e(t["gundem_dur"])}" '
                  f'data-bas="{e(t["gundem_bas"])}" aria-label="{e(t["gundem_dur"])}">'
                  '<svg class="ikon" viewBox="0 0 24 24" aria-hidden="true"><path class="gd-dur" d="M8 5v14M16 5v14" stroke="currentColor" '
                  'stroke-width="3" stroke-linecap="round"/><path class="gd-bas" d="M8 5l11 7-11 7z" fill="currentColor"/></svg></button>'
                  '\n</div></section>\n')

    vitrin_ust = (f'<section class="vitrin-ust"><div class="wrap vitrin-ic">\n'
                  f'<div class="vitrin-bas"><h1><span class="secim">{e(t["hero_h1"])}</span></h1>'
                  f'<p class="vitrin-p">{e(t["hero_p"])}</p></div>\n'
                  f'<div class="durum-cubugu" role="group" aria-label="{e(t["hafta"])}">'
                  f'<a href="{u(SAYFA["haber"][dil])}"><b>{hafta_haber}</b><span>{e(t["hafta_haber"])}</span></a>'
                  f'<a href="{u(SAYFA["takvim"][dil])}"><b>{hafta_cikis}</b><span>{e(t["hafta_cikis"])}</span></a>'
                  f'<a href="{u(SAYFA["ucretsiz"][dil])}"><b data-epic-sayi data-diger="{len(ucr["cheapshark"])}">{ucretsiz_say}</b><span>{e(t["hafta_ucretsiz"])}</span></a></div>\n'
                  '</div></section>\n')

    if veri:
        v0 = veri[0]
        dl0, pl0 = v0["diller"][dil], v0.get("platform") or []
        vid0 = vs.bul(VIDEO, v0["id"], dil)
        kap0 = kapak_html(dil, v0["oyun"], ek=f"m0-{v0['id']}", alt=dl0["baslik"], gorsel=haber_gorseli(v0),
                          rozet=tur_rozet(dil, v0["tur"]), sinif=" kg-genis", video=vid0, yukleme="eager")
        gorsel0 = f'<div class="manset-gorsel">{kap0}</div>' if vid0 else f'<a class="manset-gorsel" href="{haber_url(dil, v0)}" tabindex="-1" aria-hidden="true">{kap0}</a>'
        ana_kart = (f'<article class="manset-ana tur-{v0["tur"]}">'
                    f'{gorsel0}'
                    f'<div class="manset-govde">'
                    f'<p class="meta">{zaman_etiketi(dil, v0["tarih"])}{yeni_rozet(dil, v0["tarih"])}{iddia_rozet(dil, v0)}{cip_oyun(v0["oyun"], dil)}{pl_metin(pl0, dil)}</p>'
                    f'<h2 class="manset-baslik"><a href="{haber_url(dil, v0)}">{e(dl0["baslik"])}</a></h2>'
                    f'<p class="manset-ozet">{e(dl0["ozet"])}</p>'
                    f'<p class="kaynak-satir">{e(M[dil]["kaynak"])}: {e(v0["kaynaklar"][0]["ad"])}</p>'
                    f'</div></article>\n')
        yan_kartlar = "".join(haber_manset_kucuk(dil, x, on_ek="m") for x in veri[1:5])
        yan_blok = (f'<div class="manset-yan">'
                    f'<div class="manset-yan-bas"><h2 id="b-manset">{e(t["manset"])}</h2>'
                    f'<a class="panel-link" href="{u(SAYFA["haber"][dil])}">{e(t["tum_haberler"])}</a></div>\n'
                    f'<ul class="manset-liste">\n{yan_kartlar}</ul></div>\n') if yan_kartlar else ""
        manset_aria = 'aria-labelledby="b-manset"' if yan_blok else f'aria-label="{e(t["manset"])}"'
        manset = f'<section class="manset" {manset_aria}><div class="wrap manset-izgara">\n{ana_kart}{yan_blok}</div></section>\n'
    else:
        manset = ""

    takip = (f'<section class="blok takip-blok" id="takip" hidden><div class="wrap">\n<h2>{e(t["takip_baslik"])}</h2>\n'
             '<ul class="takip-liste" data-takip-liste></ul>\n</div></section>\n')

    akis_veri = veri[5:17] if len(veri) > 5 else (veri[1:] or veri)
    if akis_veri:
        haber_ic = '<ul class="haber-akis">\n' + "".join(haber_akis_satir(dil, x, on_ek="a") for x in akis_veri) + "</ul>\n"
        haber_devam = f'<p class="akis-devam"><a class="dugme" href="{u(SAYFA["haber"][dil])}">{e(t["tum_haberler"])} →</a></p>\n'
    else:
        haber_ic, haber_devam = bos_kutu(t["bos_haber"]), ""
    haberler = (f'<section class="akis-bolum" id="haberler" aria-labelledby="b-haber">\n'
                f'<div class="bolum-bas"><h2 id="b-haber">{e(t["son_haberler"])}</h2>'
                f'<a class="panel-link" href="{u(SAYFA["haber"][dil])}">{e(t["tum_haberler"])}</a></div>\n'
                f'{haber_ic}{haber_devam}</section>\n')

    yan_oyun = ""
    if so.OYUNLAR:
        skor = so.skorlar(dil, veri, soy, tak)
        top5 = sorted(so.OYUNLAR, key=lambda o: (-skor.get(o["id"], 0), norm(o["ad"])))[:5]
        satirlar = "".join(
            f'<li class="ys-oge t-{o["id"]}"><span class="ys-no" aria-hidden="true">{i:02d}</span>'
            f'<a href="{u(so.hub_yol(dil, o["id"]))}"><b>{e(o["ad"])}</b><span>{e(o["tur"][dil])}</span></a></li>\n'
            for i, o in enumerate(top5, 1))
        yan_oyun = (f'<section class="panel blok-panel yan-sirali" aria-labelledby="b-yan-oyun">\n'
                    f'<div class="panel-bas"><h2 id="b-yan-oyun">{e(t["populer"])}</h2>'
                    f'<a class="panel-link" href="{u(SAYFA["oyunlar"][dil])}">{e(t["o_tum"])}</a></div>\n'
                    f'<ol class="ys-liste">\n{satirlar}</ol>\n</section>\n')

    yan_tak = ""
    if yakin:
        t_satir = []
        for c in yakin[:5]:
            d_obj = date.fromisoformat(c["tarih"])
            pl_k = ", ".join(so.pl_ad(dil, p) for p in (c.get("platform") or [])[:3])
            t_satir.append(
                f'<li class="yt-oge"><time class="yt-tarih" datetime="{c["tarih"]}"><b>{d_obj.day}</b>'
                f'<span>{AY_KISA[dil][d_obj.month - 1]}</span></time>'
                f'<div class="yt-bilgi"><span class="yt-ad">{so.oyun_adi_html(dil, c["oyun"])}</span>'
                f'<span class="yt-alt"><span class="kalan" data-kalan data-hedef="{c["tarih"]}" data-gecti="{e(t["cikti"])}">'
                f'{e(kalan_gun(dil, d_obj))}</span>' + (f' · {e(pl_k)}' if pl_k else "") + '</span></div></li>\n')
        yan_tak = (f'<section class="panel blok-panel yan-takvim" aria-labelledby="b-yan-takvim">\n'
                   f'<div class="panel-bas"><h2 id="b-yan-takvim">{e(t["yaklasan"])}</h2>'
                   f'<a class="panel-link" href="{u(SAYFA["takvim"][dil])}">{e(t["tum_takvim"])}</a></div>\n'
                   f'<ul class="yt-liste">\n{"".join(t_satir)}</ul>\n</section>\n')

    mag = magaza_haritasi(ind)
    if ind["firsatlar"]:
        f_ic = (f'<ul class="firsatlar kompakt" data-firsat-liste>\n' + "".join(firsat_satir(dil, f, mag) for f in ind["firsatlar"][:5]) + "</ul>\n")
    else:
        f_ic = '<ul class="firsatlar kompakt" data-firsat-liste></ul>\n'
    f_bos = f'<p class="bos" data-firsat-bos{"" if not ind["firsatlar"] else " hidden"}>{e(t["bos_firsat"])}</p>\n'
    f_durum = (f'<p class="durum-satir" data-firsat-durum aria-live="polite">'
               f'{e(t["durum_statik"].format(tarih=tarih(dil, ind["guncel"][:10]))) if iso_gun(ind["guncel"][:10]) else ""}</p>\n')
    mini = {"guncel": ind["guncel"], "magazalar": ind["magazalar"], "firsatlar": ind["firsatlar"][:12],
            "epic": ind.get("epic", []), "epic_eski_deal": ind.get("epic_eski_deal", [])}
    firsatlar = (f'<section class="panel blok-panel" id="firsatlar" aria-labelledby="b-firsat" data-firsat="mini" data-boyut="5">\n'
                 f'<div class="panel-bas"><h2 id="b-firsat">{e(t["firsat_baslik"])}</h2>'
                 f'<a class="panel-link" href="{u(SAYFA["indirim"][dil])}">{e(t["tum_firsatlar"])}</a></div>\n'
                 f'{f_ic}{f_bos}{f_durum}<script type="application/json" id="indirim-veri">{gom(mini)}</script>\n</section>\n')

    # All active cards are shown so the homepage counter remains correct as each expires.
    kartlar = simdi_epic + [x for x in ucr["epic"] if x["durum"] == "yakinda"][:2]
    u_ic = ('<ul class="ucretsiz-liste kompakt">\n' + "".join(epic_oge(dil, x) for x in kartlar) + "</ul>\n") if kartlar else ""
    u_ic += epic_bos(dil, simdi_epic)
    ucretsiz = (f'<section class="panel blok-panel" id="ucretsiz" aria-labelledby="b-ucretsiz">\n'
                f'<div class="panel-bas"><h2 id="b-ucretsiz">{e(t["ucretsiz_baslik"])}</h2>'
                f'<a class="panel-link" href="{u(SAYFA["ucretsiz"][dil])}">{e(t["tum_ucretsiz"])}</a></div>\n{u_ic}</section>\n')

    if soy_d:
        # radar: her durumdan en yenisi (doğrulanan/yalanlanan da görünsün), eksik kalırsa en yenilerle üçe tamamlanır
        sec = [s for s in (next((s for s in soy_d if s["durum"] == d), None) for d in DURUM) if s]
        sec += [s for s in soy_d if s not in sec][:max(0, 3 - len(sec))]
        sec = [s for s in soy_d if s in sec][:3]
        r_ic = '<ul class="radar-liste">\n' + "".join(soylenti_kisa(dil, s) for s in sec) + "</ul>\n"
    else:
        r_ic = bos_kutu(t["bos_soylenti"])
    radar = (f'<section class="blok radar" id="radar" aria-labelledby="b-radar"><div class="wrap">\n'
             f'<div class="blok-bas"><h2 id="b-radar">{e(t["radar"])}</h2><p>{e(t["radar_not"])}</p>'
             f'<a class="panel-link" href="{u(SAYFA["soylenti"][dil])}">{e(t["tum_soylenti"])}</a></div>\n{r_ic}</div></section>\n')

    if yakin:
        y_ic = ('<ul class="takvim-liste ikili takvim-izgara">\n'
                + "".join(cikis_satir(dil, c, oge=False, one=(i == 0)) for i, c in enumerate(yakin[:6])) + "</ul>\n")
    else:
        y_ic = bos_kutu(t["bos_takvim"])
    yaklasan = (f'<section class="blok bant-ton" id="yaklasan" aria-labelledby="b-yaklasan"><div class="wrap">\n'
                f'<div class="blok-bas"><h2 id="b-yaklasan">{e(t["yaklasan"])}</h2>'
                f'<a class="panel-link" href="{u(SAYFA["takvim"][dil])}">{e(t["tum_takvim"])}</a></div>\n{y_ic}'
                f'<p class="takip-ipucu js-only" data-takip-ipucu hidden><span class="takip-isaret" aria-hidden="true"></span>'
                f'<span>{t["takip_bos"]}</span></p>\n</div></section>\n')

    takip_veri = takip_verisi(dil, veri, soy_d, tak)
    govde = (gundem + vitrin_ust + manset + takip
             + '<div class="wrap ana-izgara">\n' + haberler
             + '<aside class="yan-kol">\n' + yan_oyun + yan_tak + firsatlar + ucretsiz + '</aside>\n</div>\n'
             + so.populer_serit(dil, veri, soy, tak) + radar + yaklasan
             + f'<script type="application/json" id="takip-veri">{gom(takip_veri)}</script>\n')
    ld = {"@context": "https://schema.org", "@type": "WebSite", "name": MARKA, "url": f"{SITE}/", "inLanguage": dil}
    org = {"@context": "https://schema.org", **yayinci()}
    return kabuk(dil, SAYFA["ana"][dil], t["ana_title"], t["ana_desc"], govde, esler=SAYFA["ana"], bolum="ana",
                 tam_baslik=True, sayfa_turu="ana",
                 ek_bas=ld_etiket(ld) + ld_etiket(org) + so.bas_ek())


def takip_verisi(dil: str, veri: list, soy: list, tak: list) -> dict:
    d: dict[str, dict] = {}
    for c in tak:
        o = d.setdefault(oyun_anahtar(c["oyun"]), {"a": c["oyun"]})
        if c.get("tarih"):
            o["t"] = c["tarih"]
        o["u"] = takvim_url(dil, c)
    for x in veri:
        o = d.setdefault(oyun_anahtar(x["oyun"]), {"a": x["oyun"]})
        h = o.setdefault("h", [])
        if len(h) < 2:
            h.append([x["diller"][dil]["baslik"], haber_url(dil, x), x["tarih"]])
    for s in soy:
        o = d.setdefault(oyun_anahtar(s["oyun"]), {"a": s["oyun"]})
        o.setdefault("s", [s["diller"][dil]["baslik"], soylenti_url(dil, s)])
    return d


def etiket_anahtar(ad: str) -> str:
    return norm(ad.casefold()).replace(" ", "")


def etiket_eslemeleri() -> dict[str, str]:
    veri = _json("etiket_esles.json", False)
    if not isinstance(veri, dict):
        return {}
    return {etiket_anahtar(k): v.strip() for k, v in veri.items()
            if isinstance(v, str) and etiket_anahtar(k) and etiket_anahtar(v)}


def haber_etiketleri(dil: str, x: dict, esles: dict) -> list[tuple[str, str, str]]:
    """Her çip için konu anahtarı, görünür ad ve etiket çeşidi."""
    oyun = so.oyun_bul(x["oyun"])
    ad = oyun["ad"] if oyun else x["oyun"]
    ogeler = [(ad, "oyun")]
    ogeler.extend((p, "platform") for p in x.get("platform") or [])
    ogeler.extend((s, "yazar") for s in x["diller"][dil].get("etiketler", []))
    dizi = []
    for ham, cesit in ogeler:
        asil = esles.get(etiket_anahtar(ham), ham)
        anahtar = etiket_anahtar(asil)
        if not anahtar:
            continue
        if cesit == "yazar":
            gorunen = "#" + asil.lstrip("#").replace(" ", "")
        elif cesit == "platform":
            gorunen = so.pl_ad(dil, asil.lstrip("#"))
        else:
            gorunen = ad
        dizi.append((anahtar, gorunen, cesit))
    dizi.append(("tur-" + x["tur"], M[dil]["tur"][x["tur"]], "tur"))
    return list(dict.fromkeys(dizi))


def konulari_topla(dil: str, veri: list, esles: dict) -> dict[str, Konu]:
    konular: dict[str, Konu] = {}
    for x in veri:
        gorulen = set()
        for anahtar, ad, cesit in haber_etiketleri(dil, x, esles):
            if cesit == "tur":
                ad = KONU_TURLERI[dil][x["tur"]]
            konu = konular.setdefault(anahtar, Konu(ad.lstrip("#"), cesit))
            if konu.cesit == "yazar" and cesit != "yazar":
                konu.ad, konu.cesit = ad, cesit
            if anahtar not in gorulen:
                konu.haberler.append(x)
                gorulen.add(anahtar)
    return {k: v for k, v in konular.items() if len(v.haberler) >= KONU_ESIK}


def konu_yol(dil: str, anahtar: str) -> str:
    return f"{ETIKET_KLASOR[dil]}/{anahtar}.html"


def etiket_cipi(ad: str, yol: str | None) -> str:
    if yol:
        return f'<a class="cip cip-etiket" href="{u(yol)}">{e(ad)}</a>'
    return f'<span class="cip cip-etiket">{e(ad)}</span>'


def konu_seridi(dil: str, konular: dict[str, Konu]) -> str:
    if not konular:
        return ""
    sirali = sorted(konular, key=lambda k: (-len(konular[k].haberler), k))
    cipler = " ".join(etiket_cipi(konular[k].ad, konu_yol(dil, k)) for k in sirali[:KONU_SERIT_ADET])
    return (f'<section class="wrap konu-seridi" aria-labelledby="b-konular"><h2 id="b-konular">{e(KONU_METIN[dil][2])}</h2>'
            f'<p class="etiketler">{cipler}</p></section>\n')


def konu_sayfasi(dil: str, konu: Konu, yollar: dict[str, str]) -> str:
    baslik, aciklama, _ = KONU_METIN[dil]
    ad = konu.ad if konu.cesit == "tur" else baslik.format(ad=konu.ad)
    aciklama = aciklama.format(ad=konu.ad)
    oyun = so.oyun_bul(konu.ad)
    if not oyun:
        oyunlar = {so.oyun_id(x["oyun"]) for x in konu.haberler}
        if len(oyunlar) == 1:
            oyun = so.OYUN.get(next(iter(oyunlar)))
    ek = f'<p class="sb-meta">{cip_oyun(oyun["ad"], dil)}</p>\n' if oyun else ""
    kartlar = "".join(haber_kart(dil, x, h="h2") for x in konu.haberler)
    govde = (sayfa_bas(dil, None, ad, e(aciklama), ek)
             + f'<div class="wrap"><ul class="haber-izgara">\n{kartlar}</ul></div>\n')
    yukari = ((M[dil]["hub_h1"], SAYFA["haber"][dil]),)
    ld = sayfa_ld(dil, yollar[dil], ad, aciklama, ust=yukari,
                  ogeler=[SITE + haber_url(dil, x) for x in konu.haberler])
    return kabuk(dil, yollar[dil], ad, aciklama, govde, esler=yollar,
                 bolum="haber", sayfa_turu="konu", ek_bas=ld + so.bas_ek())


def hub_sayfasi(dil: str, veri: list, konular: dict[str, Konu]) -> str:
    t, m = T[dil], M[dil]
    son = veri[0]["tarih"] if veri else BUGUN.isoformat()
    turler = [(k, m["tur"][k]) for k in sd.TUR if any(x["tur"] == k for x in veri)]
    gruplar, sira = {}, []
    for x in veri:
        a = x["tarih"][:7]
        if a not in gruplar:
            gruplar[a] = []
            sira.append(a)
        gruplar[a].append(x)
    # en yeni haber öne çıkan geniş kart, kalanlar ay ay görselli kart ızgarası (görünüm düğmesiyle liste)
    liste = "".join(f'<section class="ay-grup" data-grup><h2>{ay_baslik(dil, a + "-01")}</h2>\n<ul class="haber-izgara hi-hub">\n'
                    + "".join(haber_kart(dil, x, oge=True, one=(x is veri[0])) for x in gruplar[a]) + "</ul></section>\n" for a in sira)
    ek = (f'<p class="not">{e(m["hub_not"])}</p>\n<p class="sb-meta">{e(m["guncel"])}: {zaman_etiketi(dil, son)}'
          f'<a href="/{sd.FEED[dil]}">{e(t["rss_abone"])}</a></p>\n')
    govde = (sayfa_bas(dil, "haber", m["hub_h1"], e(m["hub_aciklama"]), ek)
             + konu_seridi(dil, konular)
             + '<div class="wrap liste-duzen serit-duzen" data-suzgec-kok>\n<aside class="liste-yan serit">'
             + gorunum_dugme(dil)
             + suzgec(dil, [("tur", t["f_tur"], turler), ("platform", t["f_platform"], platform_secenek(veri, dil))], "haber")
             + '</aside>\n<div class="liste-ana">\n' + (liste or bos_kutu(t["bos_haber"]))
             + bos_kutu("", t["bos_filtre"]) + '</div>\n</div>\n')
    yol = SAYFA["haber"][dil]
    ld = sayfa_ld(dil, yol, m["hub_h1"], m["hub_aciklama"], ogeler=[SITE + haber_url(dil, x) for x in veri[:20]])
    return kabuk(dil, yol, m["hub_baslik"], m["hub_aciklama"], govde, esler=SAYFA["haber"], bolum="haber",
                 sayfa_turu="haber", ek_bas=ld + so.bas_ek())


def gorunum_dugme(dil: str) -> str:
    """Izgara / liste görünüm düğmesi (yalnız JS açıkken; tercih localStorage 'cag-gorunum', <html data-gor>)."""
    t = T[dil]
    izgara = ('<svg class="ikon" viewBox="0 0 24 24" aria-hidden="true"><path d="M4 4h7v7H4zM13 4h7v7h-7zM4 13h7v7H4zM13 13h7v7h-7z" '
              'fill="currentColor"/></svg>')
    satir = ('<svg class="ikon" viewBox="0 0 24 24" aria-hidden="true"><path d="M4 5h5v4H4zM11 6h9v2h-9zM4 10.5h5v4H4zM11 11.5h9v2h-9zM4 16h5v4H4zM11 17h9v2h-9z" '
             'fill="currentColor"/></svg>')
    return (f'<div class="gorunum js-only" role="group" aria-label="{e(t["gorunum"])}">'
            f'<button type="button" data-gorunum="izgara" aria-pressed="true">{izgara}<span>{e(t["g_izgara"])}</span></button>'
            f'<button type="button" data-gorunum="liste" aria-pressed="false">{satir}<span>{e(t["g_liste"])}</span></button></div>')


def meta_aciklama(dil: str, ozet: str, metin: str) -> str:
    alt, ust = (55, 78) if dil == "zh" else (110, 155)
    ayir = re.compile(r"(?<=[.!?])\s+|(?<=[。！？])\s*")
    aciklama = " ".join(ozet.split())
    gorulen = [norm(s) for s in ayir.split(aciklama) if norm(s)]
    for cumle in ayir.split(" ".join(metin.split())):
        if len(aciklama) >= alt:
            break
        anahtar = norm(cumle)
        if not anahtar or anahtar in gorulen:
            continue
        if any((anahtar in s or s in anahtar) and min(len(anahtar), len(s)) >= .75 * max(len(anahtar), len(s))
               for s in gorulen):
            continue
        nokta = "" if aciklama.endswith((".", "?", "!", "。", "？", "！")) else ("。" if dil == "zh" else ".")
        ek = nokta + ("" if dil == "zh" else " ")
        yer = ust - len(aciklama) - len(ek)
        if len(cumle) > yer:
            parca = cumle[:yer]
            if dil == "zh":
                sinirlar = list(re.finditer(r"[\s，。！？、；：,.!?;:]", parca))
                if not sinirlar:
                    continue
                parca = parca[:sinirlar[-1].end()]
            elif not cumle[yer].isspace():
                parca = parca.rpartition(" ")[0]
            parca = parca.rstrip(" ,;:–-，、；：")
            if not parca:
                continue
            aciklama += ek + parca
            break
        aciklama += ek + cumle
        gorulen.append(anahtar)
    return aciklama


def saatli_iso(deger) -> datetime | None:
    if not isinstance(deger, str):
        return None
    try:
        dt = datetime.fromisoformat(deger.replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo is not None else None


def haber_yayim(x: dict) -> str:
    eklenme = saatli_iso((x.get("otomasyon") or {}).get("eklenme"))
    if eklenme and eklenme.date().isoformat() == x["tarih"]:
        return eklenme.isoformat()
    return x["tarih"]


def haber_degisim(x: dict, yayim: str) -> str:
    guncelleme = x.get("guncelleme") or (x.get("otomasyon") or {}).get("guncelleme")
    saatli = saatli_iso(guncelleme)
    if saatli:
        return saatli.isoformat()
    return guncelleme if iso_gun(guncelleme) else yayim


def haber_sayfasi(dil: str, x: dict, veri: list, konular: dict[str, Konu] | None = None, esles: dict | None = None) -> str:
    t, m, dl = T[dil], M[dil], x["diller"][dil]
    yollar = {d: f"{sd.KLASOR[d]}/{x['id']}.html" for d in DILLER}
    og = sd.kart_ad(x["id"], dil, "og")
    gor = GORSEL.get(x['id']) or {}
    buyuk_gorsel = gor if gor.get('en', 0) >= 1200 else {}
    paylas_gorsel = buyuk_gorsel.get('url') or og
    paylas_olcu = (buyuk_gorsel['en'], buyuk_gorsel['boy']) if buyuk_gorsel else (1200, 630)
    aciklama = meta_aciklama(dil, dl["ozet"], dl["metin"])
    yayim = haber_yayim(x)
    oyun = so.oyun_bul(x["oyun"])
    oyun_yolu = so.hub_yol(dil, oyun["id"]) if oyun else None
    etiketler = haber_etiketleri(dil, x, esles or {})
    ld = {"@context": "https://schema.org", "@type": "NewsArticle", "headline": dl["baslik"], "description": aciklama,
          "datePublished": yayim, "dateModified": haber_degisim(x, yayim), "inLanguage": dil,
          "image": [paylas_gorsel if https(paylas_gorsel) else f"{SITE}/{paylas_gorsel}"], "mainEntityOfPage": tam(yollar[dil]),
          "author": {"@type": "Organization", "name": MARKA, "url": tam(SAYFA['hakkinda'][dil])},
          "publisher": yayinci(), "keywords": list(dict.fromkeys([x["oyun"], *(ad for _, ad, _ in etiketler)])),
          "about": {"@type": "VideoGame", "name": oyun["ad"] if oyun else x["oyun"],
                    **({"url": tam(oyun_yolu)} if oyun_yolu else {})},
          "articleSection": m["tur"][x["tur"]],
          "isBasedOn": [s["url"] for s in x["kaynaklar"]]}
    iz_ld = [(t["nav"]["ana"], SAYFA["ana"][dil]), (m["hub_h1"], SAYFA["haber"][dil])]
    if oyun_yolu:
        iz_ld.append((oyun["ad"], oyun_yolu))
    iz_ld.append((dl["baslik"], None))
    yon = sd.YONLENDIR % json.dumps({d: "/" + yollar[d] for d in DILLER})
    paragraflar = "".join(f"<p>{e(p.strip())}</p>\n" for p in re.split(r"\n\s*\n", dl["metin"]) if p.strip())
    kaynaklar = "".join(f'<li><a href="{e(s["url"])}" rel="noopener">{e(s["ad"])}</a> {zaman_etiketi(dil, s.get("tarih") or x["tarih"])}</li>'
                        for s in x["kaynaklar"])
    konular = konular or {}
    cipler = []
    gorunen = set()
    for anahtar, ad, cesit in etiketler:
        oyun_cipi = cesit == "oyun" and oyun_yolu is not None
        yol = oyun_yolu if oyun_cipi else (konu_yol(dil, anahtar) if anahtar in konular else None)
        kimlik = (anahtar, yol)
        if kimlik not in gorunen:
            cipler.append(cip_oyun(ad, dil) if oyun_cipi else etiket_cipi(ad, yol))
            gorunen.add(kimlik)
    etiket = " ".join(cipler)
    url = tam(yollar[dil])
    paylas_metin = dl["baslik"]
    x_link = f"https://x.com/intent/post?text={quote(paylas_metin)}&url={quote(url, safe='')}"
    wa_link = f"https://wa.me/?text={quote(paylas_metin + ' ' + url)}"
    k = oyun_anahtar(x["oyun"])
    ilgili = [y for y in veri if y["id"] != x["id"] and oyun_anahtar(y["oyun"]) == k]
    ilgili += [y for y in veri if y["id"] != x["id"] and y not in ilgili and y["tur"] == x["tur"]]
    pl = x.get("platform") or []
    vid = vs.bul(VIDEO, x["id"], dil)
    oyun_link = so.oyun_adi_html(dil, x["oyun"])
    iz = (f'<nav class="o-iz hd-iz" aria-label="Breadcrumb"><ol>'
          f'<li><a href="{u(SAYFA["ana"][dil])}">{e(t["nav"]["ana"])}</a></li>'
          f'<li><a href="{u(SAYFA["haber"][dil])}">{e(t["nav"]["haber"])}</a></li>'
          f'<li>{oyun_link}</li></ol></nav>\n')
    kapak = kapak_html(dil, x["oyun"], ek=f"d-{x['id']}", alt=dl["baslik"], gorsel=haber_gorseli(x),
                       rozet=tur_rozet(dil, x["tur"]), sinif=" kg-genis kg-hero", yukleme="eager")
    ilgili_html = ""
    if ilgili:
        ilgili_html = (f'<section class="ilgili" aria-labelledby="b-ilgili">'
                       f'<div class="bolum-bas"><h2 id="b-ilgili">{e(t["ilgili"])}</h2>'
                       f'<a class="panel-link" href="{u(SAYFA["haber"][dil])}">{e(t["tum_haberler"])}</a></div>\n'
                       '<ul class="haber-izgara hi-ilgili">\n' + "".join(haber_kart(dil, y, ozet=False, on_ek="i") for y in ilgili[:3])
                       + "</ul></section>\n")
    govde = (f'<article class="wrap haber-detay tur-{x["tur"]}"{" data-dogrulanmamis=true" if dogrulanmamis_mi(x) else ""}>\n{iz}'
             f'<header class="hd-bas">'
             f'<p class="meta">{cip_tur(dil, x["tur"])}{cip_oyun(x["oyun"], dil)}{yeni_rozet(dil, x["tarih"])}{iddia_rozet(dil, x)}{pl_metin(pl, dil)}</p>\n'
             f'<h1>{e(dl["baslik"])}</h1>\n'
             f'<p class="giris">{e(dl["ozet"])}</p>\n'
             f'<div class="hd-meta-cubuk">'
             f'<span class="hd-tarih">{zaman_etiketi(dil, x["tarih"])}</span>'
             f'<span class="hd-kaynak">{e(M[dil]["kaynak"])}: <a href="{e(x["kaynaklar"][0]["url"])}" rel="noopener">{e(x["kaynaklar"][0]["ad"])}</a></span>'
             f'<span class="hd-takip js-only">{takip_dugme(dil, x["oyun"])}</span>'
             f'</div></header>\n'
             f'<div class="hd-kapak">{kapak}</div>\n'
             f'<div class="hd-govde{" hd-vid" if vid else ""}">\n'
             f'<div class="metin">\n{paragraflar}</div>\n<aside class="hd-yan">\n{vs.sayfa_oynatici(dil, vid, dl["baslik"]) if vid else ""}'
             f'<section class="kutu kaynak-kutu"><h2>{e(t["kaynaklar_baslik"])}</h2><ul>{kaynaklar}</ul></section>\n'
             f'<section class="kutu"><h2>{e(t["paylas"])}</h2><div class="paylas">'
             f'<button type="button" class="dugme js-only" data-kopyala="{url}">{e(t["kopyala"])}</button>'
             f'<button type="button" class="dugme" data-paylas-web hidden>{e(t["paylas"])}</button>'
             f'<a class="dugme" href="{e(x_link)}" rel="noopener">{e(t["x_paylas"])}</a>'
             f'<a class="dugme" href="{e(wa_link)}" rel="noopener">{e(t["wa_paylas"])}</a></div>'
             f'<p class="paylas-durum" data-paylas-durum aria-live="polite"></p></section>\n'
             + f'<section class="kutu"><h2>{e(t["etiketler"])}</h2><p class="etiketler">{etiket}</p></section>\n'
             + '</aside>\n</div>\n' + ilgili_html + '</article>\n')
    return kabuk(dil, yollar[dil], dl["baslik"], aciklama, govde, esler=yollar, bolum="haber", tip="article",
                 gorsel=paylas_gorsel, gorsel_olcu=paylas_olcu, sayfa_turu="haber-detay",
                 ek_bas=ld_etiket(ld) + so.iz_ld(iz_ld)
                 + (vs.ld_etiket(vs.video_ld(vid, ad=dl["baslik"], aciklama=dl["ozet"], tarih=x["tarih"], dil=dil)) if vid else "")
                 + yon + so.bas_ek())


def indirim_sayfasi(dil: str, ind: dict) -> str:
    t = T[dil]
    mag = magaza_haritasi(ind)
    ops = lambda ls: "".join(f'<option value="{v}">{e(a)}</option>' for v, a in ls)  # noqa: E731
    form = (sz_ac(dil) + f'<form class="suzgec firsat-form js-only" id="suzgec-form" data-firsat-form novalidate aria-label="{e(t["indirim_h1"])}">'
            f'<label class="sz-ara"><span>{e(t["f_oyun"])}</span><input type="search" name="q" placeholder="{e(t["f_ara_yer"])}" autocomplete="off" spellcheck="false"></label>'
            f'<label class="sz-sec"><span>{e(t["f_magaza"])}</span><select name="magaza">{ops([("", t["f_tum_magaza"])] + [(m["id"], m["ad"]) for m in ind["magazalar"]])}</select></label>'
            f'<label class="sz-sec"><span>{e(t["f_fiyat"])}</span><select name="fiyat">{ops([("", t["f_herhangi"])] + [(str(n), fiyat(dil, n).replace(",00", "")) for n in (5, 10, 15, 20, 30, 50)])}</select></label>'
            f'<label class="sz-sec"><span>{e(t["f_indirim"])}</span><select name="indirim">{ops([("", t["f_herhangi"])] + [(str(n), t["en_az"].format(n=n)) for n in (25, 50, 75, 90)])}</select></label>'
            f'<label class="sz-sec"><span>{e(t["f_sirala"])}</span><select name="sira">{ops(list(t["sira"].items()))}</select></label>'
            f'<label class="sz-onay"><input type="checkbox" name="dusuk"><span>{e(t["f_dusuk"])}</span></label></form>')
    durum = (e(t["durum_statik"].format(tarih=tarih(dil, ind["guncel"][:10]))) if iso_gun(ind["guncel"][:10]) else "")
    liste = "".join(firsat_satir(dil, f, mag) for f in ind["firsatlar"])
    govde = (sayfa_bas(dil, "indirim", t["indirim_h1"], e(t["indirim_giris"]), firsat_sekme(dil, "indirim"))
             + '<div class="wrap liste-duzen" data-firsat="tam" data-boyut="60">\n'
             + f'<aside class="liste-yan">{form}</aside>\n<div class="liste-ana">\n'
             + f'<p class="durum-satir" data-firsat-durum aria-live="polite">{durum}</p>\n'
             + f'<ul class="firsatlar panel" data-firsat-liste>\n{liste}</ul>\n'
             + f'<p class="bos" data-firsat-bos{" hidden" if liste else ""}>{e(t["bos_firsat"] if not liste else t["bos_filtre"])}</p>\n'
             + f'<p class="devam js-only"><button type="button" class="dugme" data-firsat-daha hidden>{e(t["daha"])}</button></p>\n'
             + f'<p class="not">{e(t["firsat_not"])} {e(t["usd_not"])}</p>\n</div>\n'
             + f'<script type="application/json" id="indirim-veri">{gom(ind)}</script>\n</div>\n')
    yol = SAYFA["indirim"][dil]
    return kabuk(dil, yol, t["indirim_title"], t["indirim_desc"], govde, esler=SAYFA["indirim"], bolum="indirim",
                 sayfa_turu="indirim", ek_bas=sayfa_ld(dil, yol, t["indirim_h1"], t["indirim_desc"]))


def ucretsiz_sayfasi(dil: str, ucr: dict, ind: dict) -> str:
    t = T[dil]
    mag = magaza_haritasi(ind)
    epic = ('<ul class="ucretsiz-liste">\n' + "".join(epic_oge(dil, x) for x in ucr["epic"]) + "</ul>\n") if ucr["epic"] else ""
    epic += epic_bos(dil, any(x["durum"] == "simdi" for x in ucr["epic"]))
    cs = "".join(firsat_satir(dil, f, mag) for f in ucr["cheapshark"])
    gomu = {"epic": ucr.get("epic_adlari", []), "epic_eski_deal": ucr.get("epic_eski_deal", []), "magazalar": ind["magazalar"], "firsatlar": ucr["cheapshark"],
            "guncel": ucr["guncel"]}
    govde = (sayfa_bas(dil, "ucretsiz", t["ucretsiz_h1"], e(t["ucretsiz_giris"]), firsat_sekme(dil, "ucretsiz"))
             + f'<div class="wrap">\n<section class="blok-ic" aria-labelledby="b-epic"><h2 id="b-epic">{e(t["epic_baslik"])}</h2>\n{epic}</section>\n'
             + f'<section class="blok-ic" aria-labelledby="b-cs" data-firsat="ucretsiz" data-boyut="60"><h2 id="b-cs">{e(t["cs_baslik"])}</h2>\n'
             + f'<ul class="firsatlar panel" data-firsat-liste>\n{cs}</ul>\n'
             + f'<p class="bos" data-firsat-bos{" hidden" if cs else ""}>{e(t["bos_cs"])}</p>\n'
             + f'<p class="durum-satir" data-firsat-durum aria-live="polite">{e(CS_BEKLIYOR[dil]) if not iso_gun(ucr["guncel"][:10]) else ""}</p>\n'
             + f'<script type="application/json" id="indirim-veri">{gom(gomu)}</script>\n</section>\n'
             + f'<p class="not">{e(t["firsat_not"])} {e(t["usd_not"])}</p>\n</div>\n')
    yol = SAYFA["ucretsiz"][dil]
    return kabuk(dil, yol, t["ucretsiz_title"], t["ucretsiz_desc"], govde, esler=SAYFA["ucretsiz"],
                 bolum="ucretsiz", sayfa_turu="ucretsiz", ek_bas=sayfa_ld(dil, yol, t["ucretsiz_h1"], t["ucretsiz_desc"]))


def soylenti_sayfasi(dil: str, soy: list) -> str:
    t = T[dil]
    ogeler = [s for s in soy if dil in s["diller"]]
    uyari = (f'<div class="uyari" role="note"><p><strong>{e(t["uyari_baslik"])}</strong> {e(t["uyari_metin"])}</p></div>\n'
             f'<p class="lejant">{guven_olcer(dil, "dusuk")}{guven_olcer(dil, "orta")}{guven_olcer(dil, "yuksek")}'
             f'<span>{e(t["lejant"])}</span></p>\n')
    # güven ve durum seçenekleri veride olmasa da hep görünür, yanında adedi (0 seçilince açıklamalı boş durum)
    guven = [(g, t["guven_k"][g], sum(1 for s in ogeler if s["guven"] == g)) for g in GUVEN]
    durum = [(d, t["durum"][d], sum(1 for s in ogeler if s["durum"] == d)) for d in DURUM]
    liste = ('<div class="soylenti-liste" data-grup>\n' + "".join(soylenti_tam(dil, s) for s in ogeler) + "</div>\n") if ogeler else bos_kutu(t["bos_soylenti"], yon=(SAYFA["haber"][dil], t["bos_yon"]))
    govde = (sayfa_bas(dil, "soylenti", t["soylenti_h1"], "", uyari)
             + '<div class="wrap liste-duzen" data-suzgec-kok>\n<aside class="liste-yan">'
             + (suzgec(dil, [("guven", t["f_guven"], guven), ("durum", t["f_durum"], durum),
                             ("platform", t["f_platform"], platform_secenek(ogeler, dil))], "soylenti") if ogeler else "")
             + '</aside>\n<div class="liste-ana">\n' + liste + bos_kutu("", t["bos_filtre"], sifir=t["bos_sifir"]) + '</div>\n</div>\n')
    yol = SAYFA["soylenti"][dil]
    return kabuk(dil, yol, t["soylenti_title"], t["soylenti_desc"], govde, esler=SAYFA["soylenti"], bolum="soylenti",
                 sayfa_turu="soylenti", ek_bas=sayfa_ld(dil, yol, t["soylenti_h1"], t["soylenti_desc"]) + so.bas_ek())


def takvim_sayfasi(dil: str, tak: list) -> str:
    t = T[dil]
    sinir = BUGUN - timedelta(days=31)
    tarihli = [c for c in tak if c.get("tarih") and date.fromisoformat(c["tarih"]) >= sinir]
    gecmis = [c for c in tak if c.get("tarih") and date.fromisoformat(c["tarih"]) < sinir]
    belirsiz = [c for c in tak if not c.get("tarih")]
    gruplar, sira = {}, []
    for c in tarihli:
        a = c["tarih"][:7]
        if a not in gruplar:
            gruplar[a] = []
            sira.append(a)
        gruplar[a].append(c)
    bolumler = [f'<section class="ay-grup" data-grup><h2>{ay_baslik(dil, a + "-01")}</h2>\n<ul class="takvim-liste takvim-izgara panel">\n'
                + "".join(cikis_satir(dil, c) for c in gruplar[a]) + "</ul></section>\n" for a in sira]
    if belirsiz:
        bolumler.append(f'<section class="ay-grup" data-grup><h2>{e(t["kesin_degil"])}</h2>\n<ul class="takvim-liste takvim-izgara panel">\n'
                        + "".join(cikis_satir(dil, c) for c in belirsiz) + "</ul></section>\n")
    if gecmis:
        bolumler.append(f'<details class="ay-grup gecmis" data-grup><summary>{e(t["gecmis"])}</summary>\n<ul class="takvim-liste takvim-izgara panel">\n'
                        + "".join(cikis_satir(dil, c) for c in reversed(gecmis)) + "</ul></details>\n")
    ics = f'<button type="button" class="dugme" data-ics-takip>{e(t["ics_takip"])}</button><p class="sz-not" data-ics-durum aria-live="polite"></p>'
    govde = (sayfa_bas(dil, "takvim", t["takvim_h1"], e(t["takvim_giris"]))
             + '<div class="wrap liste-duzen" data-suzgec-kok>\n<aside class="liste-yan">'
             + (suzgec(dil, [("platform", t["f_platform"], platform_secenek(tak, dil))], "cikis", ek=ics) if tak else "")
             + '</aside>\n<div class="liste-ana">\n' + ("".join(bolumler) or bos_kutu(t["bos_takvim"], yon=(SAYFA["haber"][dil], t["bos_yon"])))
             + bos_kutu("", t["bos_filtre"]) + '</div>\n</div>\n')
    yol = SAYFA["takvim"][dil]
    return kabuk(dil, yol, t["takvim_title"], t["takvim_desc"], govde, esler=SAYFA["takvim"], bolum="takvim",
                 sayfa_turu="takvim", ek_bas=sayfa_ld(dil, yol, t["takvim_h1"], t["takvim_desc"]) + so.bas_ek())


def yok_sayfasi(veri: list | None = None) -> str:
    t = T["tr"]
    diger = "".join(f'<p lang="{HTML_LANG[d]}">{e(T[d]["yok_h1"])} <a href="{u(SAYFA["ana"][d])}">{e(T[d]["yok_ana"])}</a></p>\n'
                    for d in DILLER if d != "tr")
    bolumler = "".join(f'<li><a href="{u(SAYFA[b]["tr"])}"><kbd class="tus">{BOLUM_NO[b]}</kbd>{e(t["nav"][b])}</a></li>' for b in NAV)
    # kaybolan ziyaretçiye son haberler: sayfanın altı boş kalmaz
    son = [x for x in (veri or []) if "tr" in x.get("diller", {})][:4]
    son_ic = ""
    if son:
        son_ic = (f'<section class="panel yok-son" aria-labelledby="b-yok-son"><div class="panel-bas">'
                  f'<h2 id="b-yok-son">{e(t["son_haberler"])}</h2>'
                  f'<a class="panel-link" href="{u(SAYFA["haber"]["tr"])}">{e(t["tum_haberler"])}</a></div>\n'
                  f'<ul class="satirlar">\n' + "".join(haber_satir("tr", x, ozet=False) for x in son) + '</ul></section>\n')
    govde = (f'<section class="yok"><div class="wrap">\n<div class="yok-ana">\n<h1><span class="secim">{e(t["yok_h1"])}</span></h1>\n'
             f'<p class="giris">{e(t["yok_p"])}</p>\n'
             f'<p class="yok-arac"><a class="dugme dugme-dolu" href="/">{e(t["yok_ana"])}</a>'
             f'<button type="button" class="dugme js-only" data-ara-ac>{IK_ARA}{e(t["ara"])}</button></p>\n'
             f'<ul class="yok-bolum">{bolumler}</ul>\n<div class="yok-diller">\n{diger}</div>\n</div>\n{son_ic}</div></section>\n')
    return kabuk("tr", "404.html", t["yok_title"], t["yok_p"], govde, bolum=None, sayfa_turu="yok", dizinle=False,
                 hedefler=dict(SAYFA["ana"]))


def eski_sayfa(dil: str, bilgi: dict, esler: dict | None, gta: bool) -> str:
    govde = bilgi["main"]
    yol = bilgi["yol"]
    if yol == SAYFA["gta"][dil]:
        govde = isaret(govde, "gta-ust", gta_ust(dil))
        govde = isaret(govde, "gta-haber", gta_haberleri(dil))
        govde = isaret(govde, "gta-dizin", gta_dizin(dil, yol))
    if not govde.startswith("\n"):
        govde = "\n" + govde
    govde = govde[1:] if govde.startswith("\n") else govde
    bolum = "gta" if gta else None
    ld = bilgi["ld"]
    if not ld:
        ek = sayfa_ld(dil, yol, bilgi["baslik"], bilgi["aciklama"], tur="WebPage")
        ld = f"<!-- dizin-ld:basla -->\n{ek}<!-- dizin-ld:bitir -->\n"
    return kabuk(dil, yol, bilgi["baslik"], bilgi["aciklama"], govde, esler=esler, bolum=bolum, tip=bilgi["tip"],
                 ek_bas=ld, gta=gta, sayfa_turu="eski")


# ---------------------------------------------------------------- arama dizini
def ara_dizini(dil: str, veri: list, soy: list, tak: list, eskiler: list) -> list:
    t = T[dil]
    d = []

    def ekle(baslik, url, tur, oyun="", gun="", ek=""):
        d.append({"t": baslik, "u": url, "k": tur, "o": oyun, "d": gun, "x": norm(" ".join([baslik, oyun, ek]))})

    for b in ("ana",) + NAV:
        ekle(t["nav"][b], u(SAYFA[b][dil]), "sayfa")
    ekle(t["nav"]["gta"], u(SAYFA["gta"][dil]), "gta")
    ekle(t["hakkinda"], u(SAYFA["hakkinda"][dil]), "sayfa")
    ekle(t["gizlilik"], u(SAYFA["gizlilik"][dil]), "sayfa")
    for x in veri:
        dl = x["diller"][dil]
        ekle(dl["baslik"], haber_url(dil, x), "haber", x["oyun"], x["tarih"], dl["ozet"] + " " + " ".join(x.get("platform") or []))
    for c in tak:
        ekle(c["oyun"], takvim_url(dil, c), "takvim", "", c.get("tarih") or "",
             " ".join([str((c.get("tur") or {}).get(dil) or ""), " ".join(c.get("platform") or []), str(c.get("gelistirici") or "")]))
    for s in soy:
        if dil in s["diller"]:
            ekle(s["diller"][dil]["baslik"], soylenti_url(dil, s), "soylenti", s["oyun"], s["tarih"], s["diller"][dil]["ozet"])
    gta_yollar = {p for p, _, _ in GTA_SAYFALAR[dil]} | ({p for p in TEK_TR} if dil == "tr" else set())
    for b in eskiler:
        if b["yol"] in gta_yollar and b["yol"] != SAYFA["gta"][dil]:
            ekle(b["baslik"], u(b["yol"]), "gta", "", "", b["aciklama"])
    for x in so.ara_ekleri(dil):
        ekle(*x)
    return d


# ---------------------------------------------------------------- yazma, manifest, site haritası
def sayfa_yaz(yol: str, metin: str, *, esler: dict | None = None, lastmod: str | None = None, harita: bool = True, video: str = "") -> int:
    if harita:
        if lastmod is None:
            m = re.search(r'<main id="main"[^>]*>(.*)</main>', metin, re.S)
            h = hashlib.sha1((m.group(1) if m else metin).encode("utf-8")).hexdigest()[:12]
            eski = MANIFEST.get(yol)
            if eski and eski[0] == h:
                lastmod = eski[1]
            else:
                lastmod = ESKI_HARITA.get(tam(yol), BUGUN.isoformat()) if (eski is None and ESKI_HARITA.get(tam(yol))) else BUGUN.isoformat()
                MANIFEST[yol] = [h, lastmod]
            MANIFEST[yol] = [h, lastmod]
        URETILEN[yol] = {"esler": esler, "lastmod": lastmod, "video": video}
    return int(sd.yaz(KOK / yol, metin))


def eski_haritayi_oku() -> None:
    p = KOK / "sitemap.xml"
    if p.exists():
        for loc, lm in re.findall(r"<loc>([^<]+)</loc><lastmod>([^<]+)</lastmod>", p.read_text(encoding="utf-8")):
            ESKI_HARITA[loc] = lm


def site_haritasi() -> int:
    sira = sorted(URETILEN, key=lambda y: (y not in SAYFA["ana"].values(), y.count("/"), y))
    satir = []
    for yol in sira:
        b = URETILEN[yol]
        alt = ""
        es = {d: b["esler"][d] for d in DILLER if (b["esler"] or {}).get(d)}
        if len(es) > 1:
            alt = "".join(f'<xhtml:link rel="alternate" hreflang="{HREFLANG[d]}" href="{tam(p)}"/>' for d, p in es.items())
            alt += f'<xhtml:link rel="alternate" hreflang="x-default" href="{tam(es.get("en") or es.get("tr") or next(iter(es.values())))}"/>'
        satir.append(f"  <url><loc>{tam(yol)}</loc><lastmod>{b['lastmod']}</lastmod>{alt}{b.get('video', '')}</url>\n")
    vns = ' xmlns:video="http://www.google.com/schemas/sitemap-video/1.1"' if any(b.get("video") for b in URETILEN.values()) else ""
    xml = ('<?xml version="1.0" encoding="UTF-8"?>\n'
           f'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9" xmlns:xhtml="http://www.w3.org/1999/xhtml"{vns}>\n'
           + "".join(satir) + "</urlset>\n")
    return int(sd.yaz(KOK / "sitemap.xml", xml))


def haber_haritasi(veri: list) -> int:
    # SITE_BUGUN sabitken Türkiye takviminde bugün ve dün, gelecekteki günler hariç.
    dun = BUGUN - timedelta(days=1)
    satirlar = []
    for x in veri:
        if not dun <= date.fromisoformat(x["tarih"]) <= BUGUN:
            continue
        yayim = haber_yayim(x)
        for d in DILLER:
            dl = x["diller"].get(d)
            if not dl:
                continue
            dil = "zh-cn" if d == "zh" else d
            satirlar.append(f"  <url><loc>{SITE}{haber_url(d, x)}</loc><news:news>"
                            f"<news:publication><news:name>{xml_kacis(MARKA)}</news:name>"
                            f"<news:language>{dil}</news:language></news:publication>"
                            f"<news:publication_date>{yayim}</news:publication_date>"
                            f"<news:title>{xml_kacis(dl['baslik'])}</news:title></news:news></url>\n")
    xml = ('<?xml version="1.0" encoding="UTF-8"?>\n'
           '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9" xmlns:news="http://www.google.com/schemas/sitemap-news/0.9">\n'
           + "".join(satirlar) + "</urlset>\n")
    return int(sd.yaz(KOK / "news-sitemap.xml", xml))


def konu_artiklarini_temizle() -> int:
    silinen = 0
    for klasor in ETIKET_KLASOR.values():
        for dosya in (KOK / klasor).glob("*.html"):
            if f"{klasor}/{dosya.name}" in URETILEN:
                continue
            if 'data-sayfa="konu"' in dosya.read_text(encoding="utf-8", errors="replace"):
                dosya.unlink()
                silinen += 1
    return silinen


def surum_al(yol: str) -> str:
    p = KOK / yol
    return hashlib.sha1(p.read_bytes()).hexdigest()[:8] if p.exists() else "0"


# ---------------------------------------------------------------- ana akış
def derle_firsatlar(veri, soy, tak, ind, ucr, mp):
    """Update only the 21 deal-related pages and their existing manifest/sitemap entries."""
    so.bagla(sys.modules[__name__])
    so.yukle()
    degisen = 0
    for d in DILLER:
        SURUM["ara-" + d] = surum_al("ara-" + d + ".json")
        degisen += sayfa_yaz(SAYFA["ana"][d], ana_sayfa(d, veri, ind, ucr, soy, tak), esler=SAYFA["ana"])
        degisen += sayfa_yaz(SAYFA["indirim"][d], indirim_sayfasi(d, ind), esler=SAYFA["indirim"])
        degisen += sayfa_yaz(SAYFA["ucretsiz"][d], ucretsiz_sayfasi(d, ucr, ind), esler=SAYFA["ucretsiz"])
    # Preserve all unrelated sitemap/video entries byte-for-byte, changing only the dates for these pages.
    harita = KOK / "sitemap.xml"
    xml = harita.read_text(encoding="utf-8")
    for yol, bilgi in URETILEN.items():
        pattern = r"(<loc>" + re.escape(tam(yol)) + r"</loc><lastmod>)[^<]+(</lastmod>)"
        xml, n = re.subn(pattern, lambda m: m[1] + bilgi["lastmod"] + m[2], xml)
        if n != 1:
            raise RuntimeError(f"Fırsat sayfasının sitemap kaydı tek değil: {yol}")
    degisen += int(sd.yaz(mp, json.dumps(dict(sorted(MANIFEST.items())), ensure_ascii=False, indent=0) + "\n"))
    degisen += int(sd.yaz(harita, xml))
    return {"sayfa": len(URETILEN), "degisen": degisen, "epic": len(ucr["epic"])}


def derle(veri: list, *, yalniz_firsatlar=False) -> dict:
    if str(pathlib.Path(__file__).resolve().parents[1]) not in sys.path:
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
    from tools import panel_icerik
    veri = panel_icerik.haberler(KOK, veri)
    global BUGUN, SIMDI, EPIC_SIMDI
    s = os.environ.get("SITE_BUGUN")
    BUGUN = date.fromisoformat(s) if s else datetime.now(TRT).date()
    SIMDI = datetime.combine(BUGUN, time(0), TRT)
    # Other daily counters remain deterministic at midnight. Epic promotions change during the day.
    EPIC_SIMDI = zaman_al(os.environ.get("SITE_SIMDI")) or (SIMDI if s else datetime.now(TRT))
    UYARILAR.clear()
    URETILEN.clear()
    MANIFEST.clear()
    ESKI_HARITA.clear()
    SABIT.clear()
    SABIT.update(_json('sabit_sayfalar.json', False) or {})
    mp = KOK / "data" / "sayfalar.json"
    if mp.exists():
        try:
            MANIFEST.update(json.loads(mp.read_text(encoding="utf-8")))
        except ValueError:
            uyar("data/sayfalar.json bozuk; yeniden oluşturuldu.")
    eski_haritayi_oku()

    soy, tak, ind = soylentiler_yukle(), takvim_yukle(), indirim_yukle()
    ucr = ucretsiz_yukle(ind)
    GORSEL.clear()
    GORSEL.update(gorseller_yukle())
    OYUN_GORSEL.clear()
    OYUN_GORSEL.update(oyun_gorselleri_yukle())
    VIDEO.clear()
    VIDEO.update(vs.yukle())
    SURUM["css"], SURUM["js"] = surum_al("style.css"), surum_al("site.js")
    if yalniz_firsatlar:
        return derle_firsatlar(veri, soy, tak, ind, ucr, mp)

    # elle yazılmış sayfalar
    eski_gruplar = []
    for i, grup in enumerate(ESLER):
        gta = i < 5
        bilgiler = {d: eski_oku(grup[d]) for d in DILLER}
        tamam = all(bilgiler.values())
        for d in DILLER:
            if bilgiler[d]:
                eski_gruplar.append((d, bilgiler[d], dict(grup) if tamam else None, gta))
    for yol in TEK_TR:
        b = eski_oku(yol)
        if b:
            eski_gruplar.append(("tr", b, None, True))

    so.bagla(sys.modules[__name__])
    so.yukle()
    esles = etiket_eslemeleri()
    konular = {d: konulari_topla(d, veri, esles) for d in DILLER}
    degisen = so.tema_yaz()
    for d in DILLER:
        dizin = ara_dizini(d, veri, soy, tak, [b for dd, b, _, _ in eski_gruplar if dd == d])
        metin = json.dumps(dizin, ensure_ascii=False, separators=(",", ":")) + "\n"
        degisen += int(sd.yaz(KOK / f"ara-{d}.json", metin))
        SURUM["ara-" + d] = hashlib.sha1(metin.encode("utf-8")).hexdigest()[:8]

    for d in DILLER:
        degisen += sayfa_yaz(SAYFA["ana"][d], ana_sayfa(d, veri, ind, ucr, soy, tak), esler=SAYFA["ana"])
        degisen += sayfa_yaz(SAYFA["haber"][d], hub_sayfasi(d, veri, konular[d]), esler=SAYFA["haber"])
        for x in veri:
            yollar = {dd: f"{sd.KLASOR[dd]}/{x['id']}.html" for dd in DILLER}
            vid = vs.bul(VIDEO, x["id"], d)
            vh = vs.harita_girdisi(vid, ad=x["diller"][d]["baslik"], aciklama=x["diller"][d]["ozet"], tarih=x["tarih"]) if vid else ""
            degisen += sayfa_yaz(yollar[d], haber_sayfasi(d, x, veri, konular[d], esles),
                                 esler=yollar, lastmod=haber_degisim(x, x["tarih"]), video=vh)
        for anahtar, konu in konular[d].items():
            yollar = {dd: konu_yol(dd, anahtar) for dd in DILLER if anahtar in konular[dd]}
            degisen += sayfa_yaz(yollar[d], konu_sayfasi(d, konu, yollar), esler=yollar)
        degisen += sayfa_yaz(SAYFA["indirim"][d], indirim_sayfasi(d, ind), esler=SAYFA["indirim"])
        degisen += sayfa_yaz(SAYFA["ucretsiz"][d], ucretsiz_sayfasi(d, ucr, ind), esler=SAYFA["ucretsiz"])
        degisen += sayfa_yaz(SAYFA["soylenti"][d], soylenti_sayfasi(d, soy), esler=SAYFA["soylenti"])
        degisen += sayfa_yaz(SAYFA["takvim"][d], takvim_sayfasi(d, tak), esler=SAYFA["takvim"])
        degisen += int(sd.yaz(KOK / sd.FEED[d], sd.rss(d, veri)))
        if d not in ('tr', 'en', 'es', 'fr'):
            degisen += int(sd.yaz(KOK / gta_feed(d).lstrip('/'),
                                 sd.rss(d, [x for x in veri if oyun_anahtar(x['oyun']) == 'gta-6'])))
        degisen += so.sayfalari_yaz(d, veri, soy, tak)
    for d, b, esler, gta in eski_gruplar:
        degisen += sayfa_yaz(b["yol"], eski_sayfa(d, b, esler, gta), esler=esler)
    degisen += sayfa_yaz("404.html", yok_sayfasi(veri), harita=False)
    degisen += so.artiklari_temizle(URETILEN)
    degisen += konu_artiklarini_temizle()

    for k in [k for k in MANIFEST if k not in URETILEN]:
        del MANIFEST[k]
    degisen += int(sd.yaz(mp, json.dumps(dict(sorted(MANIFEST.items())), ensure_ascii=False, indent=0) + "\n"))
    degisen += site_haritasi()
    degisen += haber_haritasi(veri)
    for w in UYARILAR:
        print("UYARI:", w)
    return {"sayfa": len(URETILEN) + 1, "degisen": degisen, "soylenti": len(soy), "takvim": len(tak),
            "firsat": len(ind["firsatlar"]), "epic": len(ucr["epic"]), "uyari": len(UYARILAR),
            "oyun": len(so.OYUNLAR), "rehber": len(so.REHBER)}


def main() -> None:
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--firsatlar", action="store_true", help="Yalnız ana sayfa, indirim ve ücretsiz oyun sayfaları")
    args = parser.parse_args()
    sonuc = derle(sd.yukle(), yalniz_firsatlar=args.firsatlar)
    if args.firsatlar:
        print(f"Fırsatlar: {sonuc['sayfa']} sayfa, {sonuc['degisen']} değişiklik, {sonuc['epic']} Epic kartı")
        return
    print(f"Site: {sonuc['sayfa']} sayfa, {sonuc['degisen']} dosya değişti; {sonuc['soylenti']} söylenti, "
          f"{sonuc['takvim']} çıkış, {sonuc['firsat']} fırsat, {sonuc['epic']} Epic oyunu, {sonuc['oyun']} oyun, "
          f"{sonuc['rehber']} rehber, {sonuc['uyari']} uyarı.")


if __name__ == "__main__":
    main()
