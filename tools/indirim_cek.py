#!/usr/bin/env python3
"""İndirim ve ücretsiz oyun anlık görüntüsü.

CheapShark (ücretsiz, anahtarsız) ve Epic Games Store'un haftalık ücretsiz oyun
listesinden veriyi çeker, sitenin canlı veri alamadığında kullandığı iki dosyayı yazar:

  data/indirimler.json   güncel fırsatlar + izinli mağaza listesi
  data/ucretsiz.json     Epic'in bu haftaki ve gelecek haftaki ücretsiz oyunları + CheapShark'ta 0 $ olanlar

Kullanım:  python tools/indirim_cek.py
Yalnız Python standart kütüphanesi kullanılır (GitHub Actions'ta da çalışır: .github/workflows/indirim.yml).
Bir kaynak hata verirse o dosyanın eski hâli korunur, çıkış kodu 1 olur.
"""
from __future__ import annotations

import json
import pathlib
import re
import sys
import time
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

KOK = pathlib.Path(__file__).resolve().parent.parent
VERI = KOK / "data"
UA = "ctrl-agame-indirim/1.0"
CS = "https://www.cheapshark.com"
CS_API = CS + "/api/1.0"
EPIC = "https://store-site-backend-static.ak.epicgames.com/freeGamesPromotions?locale=en-US&country=TR&allowCountries=TR"

# Yalnız resmî / yetkili dijital mağazalar. CheapShark'ın mağaza adlarıyla eşleşir (küçük harf).
# Gri pazar anahtar satıcıları bu listeye eklenmez.
IZINLI = {
    "steam", "gamersgate", "greenmangaming", "gog", "humble store", "fanatical", "wingamestore",
    "gamebillet", "voidu", "epic games store", "gamesplanet", "gamesload", "2game", "indiegala",
    "blizzard shop", "dlgamer", "noctre", "dreamgame", "allyouplay", "uplay", "ubisoft store",
    "origin", "ea app", "gamestop", "amazon", "razer game store", "battle.net",
}

ALANLAR = ("dealID", "gameID", "title", "storeID", "salePrice", "normalPrice", "savings",
           "metacriticScore", "steamRatingText", "steamRatingPercent", "steamAppID", "releaseDate",
           "dealRating", "thumb")


def getir(url: str, deneme: int = 3):
    hata = None
    for i in range(deneme):
        try:
            istek = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
            with urllib.request.urlopen(istek, timeout=30) as yanit:
                return json.loads(yanit.read().decode("utf-8"))
        except Exception as h:  # ağ hatası, 429, bozuk JSON
            hata = h
            time.sleep(2 + 3 * i)
    raise RuntimeError(f"{url}: {hata}")


def yaz(yol: pathlib.Path, veri: dict) -> None:
    yol.parent.mkdir(parents=True, exist_ok=True)
    metin = json.dumps(veri, ensure_ascii=False, indent=1) + "\n"
    yol.write_text(metin, encoding="utf-8", newline="\n")


def sade(f: dict) -> dict:
    x = {k: f.get(k) for k in ALANLAR}
    for k in ("salePrice", "normalPrice", "savings", "dealRating"):
        try:
            x[k] = round(float(x[k] or 0), 2)
        except ValueError:
            x[k] = 0.0
    for k in ("metacriticScore", "steamRatingPercent", "releaseDate"):
        try:
            x[k] = int(x[k] or 0)
        except ValueError:
            x[k] = 0
    return x


def magazalar() -> list[dict]:
    liste = []
    for m in getir(CS_API + "/stores"):
        ad = str(m.get("storeName", "")).strip()
        if str(m.get("isActive")) != "1" or ad.lower() not in IZINLI:
            continue
        ikon = (m.get("images") or {}).get("icon", "")
        liste.append({"id": str(m["storeID"]), "ad": ad, "ikon": (CS + ikon) if ikon.startswith("/") else ikon})
    if not liste:
        raise RuntimeError("izinli aktif mağaza bulunamadı")
    return liste


def en_dusukler(oyunlar: list[str]) -> dict[str, float]:
    sonuc = {}
    for i in range(0, len(oyunlar), 25):
        parca = oyunlar[i:i + 25]
        veri = getir(CS_API + "/games?ids=" + ",".join(parca))
        for gid, bilgi in (veri or {}).items():
            try:
                sonuc[gid] = round(float(bilgi["cheapestPriceEver"]["price"]), 2)
            except (KeyError, TypeError, ValueError):
                pass
        time.sleep(1)
    return sonuc


def firsatlar(izinli: list[str], **ek) -> list[dict]:
    q = {"storeID": ",".join(izinli), "pageSize": "60", **ek}
    ham = getir(CS_API + "/deals?" + urllib.parse.urlencode(q))
    gorulen, liste = set(), []
    for f in ham:
        if str(f.get("storeID")) not in izinli or f.get("gameID") in gorulen:
            continue
        gorulen.add(f.get("gameID"))
        liste.append(sade(f))
    return liste


def zaman_al(s):
    try:
        z = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
        return z if z.tzinfo else None
    except ValueError:
        return None


def iso(z):
    return z.astimezone(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def gercek_epic(baslik, slug):
    return (isinstance(baslik, str) and bool(baslik.strip()) and
            not re.match(r"^mystery\s+game\b", baslik.strip(), re.I) and
            isinstance(slug, str) and re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", slug) is not None)


def aktif_epic(oyun, simdi):
    if not isinstance(oyun, dict):
        return False
    bas = zaman_al(oyun.get("baslangic"))
    bit = zaman_al(oyun.get("bitis"))
    return (oyun.get("durum") == "simdi" and gercek_epic(oyun.get("baslik"), oyun.get("slug"))
            and bas is not None and bit is not None and bas <= simdi < bit)


def epic_ucretsiz(simdi=None, *, site=False) -> list[dict]:
    veri = getir(EPIC)
    ogeler = (((veri.get("data") or {}).get("Catalog") or {}).get("searchStore") or {}).get("elements") or []
    if site and (not isinstance(ogeler, list) or not ogeler or veri.get('errors')):
        raise RuntimeError('Epic TR yanıtı boş veya eksik')
    simdi = simdi or datetime.now(timezone.utc)
    sonuc = []
    for o in ogeler:
        promo = o.get("promotions") or {}
        for durum, anahtar in (("simdi", "promotionalOffers"), ("yakinda", "upcomingPromotionalOffers")):
            for grup in promo.get(anahtar) or []:
                for teklif in grup.get("promotionalOffers") or []:
                    if (teklif.get("discountSetting") or {}).get("discountPercentage") != 0:
                        continue
                    bas, bit = teklif.get("startDate"), teklif.get("endDate")
                    if not bas or not bit:
                        continue
                    if durum == "simdi" and not (datetime.fromisoformat(bas.replace("Z", "+00:00")) <= simdi < datetime.fromisoformat(bit.replace("Z", "+00:00"))):
                        continue
                    slug = o.get("productSlug") or ""
                    for kume in (o.get("catalogNs") or {}).get("mappings") or [], o.get("offerMappings") or []:
                        for e in kume:
                            if e.get("pageSlug") and (not slug or slug == "[]"):
                                slug = e["pageSlug"]
                    if slug in ("", "[]"):
                        slug = ""
                    resimler = {r.get("type"): r.get("url") for r in o.get("keyImages") or []}
                    resim = next((resimler[t] for t in ("OfferImageWide", "DieselStoreFrontWide", "Thumbnail", "OfferImageTall") if resimler.get(t)), "")
                    fiyat = (o.get("price") or {}).get("totalPrice") or {}
                    sonuc.append({
                        "baslik": o.get("title", "").strip(),
                        "slug": slug.split("/")[0],
                        "resim": resim,
                        "baslangic": bas,
                        "bitis": bit,
                        "durum": durum,
                        "normal": round((fiyat.get("originalPrice") or 0) / 100, 2),
                        "para": fiyat.get("currencyCode", ""),
                    })
    sonuc.sort(key=lambda x: (x["durum"] != "simdi", x["baslangic"], x["baslik"]))
    return sonuc


def editor_epic(simdi, dosya=None, *, gecmis_saat=0):
    """Reuse only structured TR official-API evidence, never generated article prose."""
    yol = dosya or VERI / "icerik.json"
    try:
        haberler = json.loads(yol.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return [], ""
    if not isinstance(haberler, list):
        return [], ""
    sonuc, zaman = {}, None
    for h in haberler:
        if not isinstance(h, dict) or h.get("tur") != "ucretsiz":
            continue
        auto = h.get("otomasyon")
        k = auto.get("resmi_veri") if isinstance(auto, dict) else None
        if not isinstance(k, dict) or (k.get("api_url") != EPIC or k.get("ulke") != "TR" or
                k.get("ucretsiz") is not True or k.get("indirim_yuzdesi") != 100):
            continue
        try:
            url = urllib.parse.urlparse(str(k.get("magaza_url") or ""))
        except ValueError:
            continue
        m = re.fullmatch(r"/(?:(?:[a-z]{2}(?:-[A-Z]{2})?)/)?p/([a-z0-9]+(?:-[a-z0-9]+)*)/?", url.path)
        if (url.scheme != "https" or url.netloc != "store.epicgames.com" or not m or
                not gercek_epic(k.get("oyun"), m[1])):
            continue
        bas, bit, al = (zaman_al(k.get(a)) for a in ("baslangic", "bitis", "alinma_zamani"))
        if (not bas or not bit or not al or not bas <= al < bit or al > simdi or
                (gecmis_saat is not None and simdi >= bit + timedelta(hours=gecmis_saat))):
            continue
        sozluk = {"baslik": k["oyun"].strip(), "slug": m[1], "resim": "", "normal": 0.0, "para": "TRY",
                  "baslangic": iso(bas), "bitis": iso(bit), "durum": "simdi"}
        sonuc[m[1], bas, bit] = sozluk
        zaman = max(zaman, al) if zaman else al
    return sorted(sonuc.values(), key=lambda x: (x["baslangic"], x["slug"])), iso(zaman) if zaman else ""


def epic_yenile(eski, simdi, *, editor_once=False):
    """Primary pass asks the API for full inventory and cover/price. On the second pass, reuse already checked
    official editorial evidence before retrying the same external API. Never overwrite with a teaser/empty/error."""
    def editor_kayitlari(yeni=()):
        kayit, al = editor_epic(simdi)
        if not kayit:
            return None
        # Prior still-active overlapping promotions remain valid; prefer existing cover/price for the same offer.
        mevcut = [x for x in (eski.get("epic") or []) if aktif_epic(x, simdi)]
        birlesik = {(x["slug"], zaman_al(x["baslangic"]), zaman_al(x["bitis"])): x for x in kayit}
        for x in mevcut:
            birlesik[(x["slug"], zaman_al(x["baslangic"]), zaman_al(x["bitis"]))] = x
        yakinda = [x for x in (yeni or eski.get("epic", []))
                   if isinstance(x, dict) and x.get("durum") == "yakinda" and
                   (zaman_al(x.get("baslangic")) or simdi) > simdi]
        return list(birlesik.values()) + yakinda, al, "editor"

    if editor_once:
        bulunan = editor_kayitlari()
        if bulunan is not None:
            return bulunan
    hata = ""
    try:
        yeni = epic_ucretsiz(simdi, site=True)
        if any(aktif_epic(x, simdi) for x in yeni):
            return yeni, iso(simdi), "api"
        hata = "gerçek etkin Epic TR oyunu bulunamadı"
    except Exception as h:
        hata = str(h)
        yeni = []
    # A first-pass API outage can also use an already verified editorial record.
    bulunan = editor_kayitlari(yeni)
    if bulunan is not None:
        return bulunan
    print("Epic doğrulanamadı, son doğrulanan kayıt korunuyor:", hata)
    return None, None, None


def site_epic_yaz(eski, epic, guncel):
    if epic is None:
        return False
    yeni = {"epic": epic, "epic_guncel": guncel}
    if yeni != eski:
        yaz(VERI / "epic-site.json", yeni)
        return True
    return False


def ucretsiz_yaz(eski, epic, bedava, zaman):
    # Daily legacy document is still consumed by sosyal_kuyruk.py. Preserve the previous data and
    # legacy guncel semantics, adding only independent source times for the site renderer.
    if epic is None and bedava is None:
        return False
    yeni = {"guncel": zaman, "epic": epic if epic is not None else eski.get("epic", []),
            "cheapshark": bedava if bedava is not None else eski.get("cheapshark", []),
            "epic_guncel": zaman if epic is not None else eski.get("epic_guncel", ""),
            "cheapshark_guncel": zaman if bedava is not None else eski.get("cheapshark_guncel", "")}
    if yeni != eski:
        yaz(VERI / "ucretsiz.json", yeni)
        return True
    return False


def read_snapshot(yol):
    return json.loads(yol.read_text(encoding="utf-8")) if yol.exists() else {}


def main(argv=None) -> int:
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--epic-only", action="store_true")
    parser.add_argument("--if-needed", action="store_true")
    args = parser.parse_args(argv)
    simdi = datetime.now(timezone.utc)
    zaman = iso(simdi)
    eski = read_snapshot(VERI / "ucretsiz.json")
    if args.epic_only:
        # Website-only snapshot is deliberately separate: the existing social producer consumes ucretsiz.json.
        site_eski = read_snapshot(VERI / "epic-site.json")
        referans = site_eski or eski
        mevcut = [x for x in referans.get("epic", []) if isinstance(x, dict)]
        belirsiz = any(not aktif_epic(x, simdi) and (zaman_al(x.get("baslangic")) or simdi) <= simdi <
                       (zaman_al(x.get("bitis")) or simdi) for x in mevcut)
        if args.if_needed and not belirsiz and any(aktif_epic(x, simdi) for x in mevcut):
            print("Epic TR: mevcut doğrulanmış oyun henüz etkin; ikinci API isteği gerekmez.")
            return 0
        epic, al, kaynak = epic_yenile(referans, simdi, editor_once=args.if_needed)
        if epic is None:
            return 1
        site_epic_yaz(site_eski, epic, al)
        print(f"Epic TR: {len(epic)} kayıt ({kaynak}, {al})")
        return 0

    # Existing daily workflow: preserve its behaviour for social consumers.
    hata = 0
    try:
        mag = magazalar()
        izinli = [m["id"] for m in mag]
        liste = firsatlar(izinli, sortBy="Deal Rating", onSale="1")
        dusuk = en_dusukler([f["gameID"] for f in liste])
        for f in liste:
            if f["gameID"] in dusuk:
                f["enDusuk"] = dusuk[f["gameID"]]
        bedava = firsatlar(izinli, upperPrice="0")
        yaz(VERI / "indirimler.json", {"guncel": zaman, "kaynak": CS, "magazalar": mag, "firsatlar": liste})
        print(f"indirimler.json: {len(liste)} fırsat, {len(mag)} mağaza")
    except Exception as h:
        print("CheapShark alınamadı:", h)
        bedava, hata = None, 1
    try:
        epic = epic_ucretsiz()
    except Exception as h:
        print("Epic alınamadı:", h)
        epic, hata = None, 1
    if ucretsiz_yaz(eski, epic, bedava, zaman):
        print(f"ucretsiz.json: Epic {len(epic or eski.get('epic', []))}, CheapShark {len(bedava or eski.get('cheapshark', []))}")
    return hata


if __name__ == "__main__":
    sys.exit(main())
