#!/usr/bin/env python3
"""Sosyal paylaşım: data/icerik.json'daki yeni haberleri X, Reddit, Instagram (görsel + Reels) ve YouTube Shorts'a gönderir.

Tek hesap, çok dil: ayardaki `hesap_esleme.<platform>.<dil>` yabancı dilin hangi hesaptan çıkacağını söyler
(şimdi hepsi TR hesabı: IG_TR_*, YT_TR_*). Dilin kendi anahtarları girilirse o dil kendi hesabına döner. Yabancı dil
yalnız `ortak_hesap_bicimleri` (reel, short) ile çıkar; günlük sınır hesap başınadır, Türkçe payı `ana_dil_en_az`,
yabancı dil sırası `hesap_dil_sirasi` ile döner. Hesap anahtarları yoksa o hesap atlanır ("anahtar yok, atlandı"
diye çıktıda görünür); anahtarlar eklenince paylaşım kod değişmeden başlar.
Anahtarlar ortam değişkeninden okunur (GitHub Actions: her sır adıyla env olarak verilir).
Görsel gönderi her haberde, Reels ve Shorts yalnız hype puanı sosyal/ayarlar.json video.hype_esigi_reel (Reels) /
video.hype_esigi_short (Shorts) eşiğine ulaşan haberde gider; o ayar yoksa video.hype_esigi kullanılır (puanı
olmayan eski haberde: manifestte video varsa gider).
tercih_saat (Türkiye saati) dışındaki aday paylaşılmaz, sıradaki çalışmaya kalır; GTA VI ve hype puanı
ACIL_HYPE (9) ve üstü son dakika haberleri pencereye bakılmadan yayınlanır.

  python tools/sosyal_yayinla.py --dry-run     # ne paylaşılacağını gösterir, hiçbir ağ çağrısı yapmaz, dosya yazmaz;
                                               # anahtarı olmayan hesap "anahtar yok, atlandı" diye listelenir
  python tools/sosyal_yayinla.py --dry-run --anahtarsiz-goster   # anahtarı olmayan hesapların planını da göster
  python tools/sosyal_yayinla.py               # gerçekten paylaşır, sosyal/gonderilenler.json'a yazar
  python tools/sosyal_yayinla.py --selftest    # OAuth imzası, kayıt göçü, metin sınırları sınanır (ağ yok)

Çift paylaşım koruması: kayıt anahtarı  <konu ya da id>|<dil>|<platform>|<biçim>  (biçim: gorsel | reel | short).
Her paylaşımdan ÖNCE kayda "niyet" yazılır, kimlikler (Instagram kapsayıcı, YouTube yükleme oturumu) gelir gelmez
kaydedilir, iş bitince "tamam" olur. Yanıtı kaybolan (zaman aşımı) paylaşım bir sonraki çalışmada platformdan
sorgulanıp tamamlanır; sorgulanamıyorsa "elle_bak" işaretlenir ve ASLA kendiliğinden yeniden denenmez.

Gerekli sırlar (DIL = hesap dili; şimdi yalnız TR gerekir, EN/ES/FR yalnız ayrı hesap açılırsa):
  X_DIL_API_KEY, X_DIL_API_SECRET, X_DIL_ACCESS_TOKEN, X_DIL_ACCESS_SECRET
  REDDIT_DIL_CLIENT_ID, REDDIT_DIL_CLIENT_SECRET, REDDIT_DIL_USERNAME, REDDIT_DIL_PASSWORD
  IG_DIL_USER_ID, IG_DIL_TOKEN                      (görsel ve Reels için aynı hesap)
  YT_DIL_CLIENT_ID, YT_DIL_CLIENT_SECRET, YT_DIL_REFRESH_TOKEN
Klip/derleme (yayıncı klipleri) AYRI hesaba gider: DIL yerine KLIP (YT_KLIP_CLIENT_ID, YT_KLIP_CLIENT_SECRET,
YT_KLIP_REFRESH_TOKEN; Instagram açılırsa IG_KLIP_USER_ID, IG_KLIP_TOKEN). Bu sırlar yoksa klip hiçbir hesaba gitmez.
Yalnız Python standart kütüphanesi kullanılır.
"""
from __future__ import annotations

import argparse
import base64
import copy
import functools
from collections import Counter
import hashlib
import hmac
import http.client
import ipaddress
import json
import os
import pathlib
import re
import secrets
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta, timezone

KOK = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(KOK))
sys.path.insert(0, str(KOK / "tools"))
from sosyal_derle import DILLER, GORUNEN, KLASOR, M, SITE, kart_ad, kaynak_adi  # noqa: E402
import video_site as vs  # noqa: E402
import sosyal_kuyruk as sk  # noqa: E402
import sosyal_etiket as se  # noqa: E402
import klip_sosyal as ks  # noqa: E402
import klip_kanit_oku as ko  # noqa: E402
import bm_depo  # noqa: E402
import panel_komut  # noqa: E402
import yt_private_session as yps  # noqa: E402
import komixi_local_private_policy as local_private  # noqa: E402
import komixi_local_origin as local_origin  # noqa: E402
from oyun_adi import takma_adlar  # noqa: E402
from panel_icerik import haberler as elle_haberler  # noqa: E402

KAYIT = KOK / "sosyal" / "gonderilenler.json"
AYAR = KOK / "sosyal" / "ayarlar.json"
ICERIK = KOK / "data" / "icerik.json"
UA = "rockstargtavi-sosyal/1.0"
IG_ETIKET_SINIRI = 5  # Instagram Aralık 2025'ten beri gönderi/Reel başına en çok 5 hashtag kabul eder
YT_ACIKLAMA_ETIKET = 3  # açıklamadaki ilk 3 hashtag başlığın üstünde görünür
BICIMLER = ("gorsel", "reel", "short")
VIDEO_BEKLEME = timedelta(hours=24)  # yeni haberin videosu bu sürede gelmezse Instagram'a görseli çıkar (Cio, 2026-12-25)
ISTANBUL = timezone(timedelta(hours=3))
ACIL_HYPE = 9  # son dakika eşiği: GTA VI ya da bu puan ve üstü tercih saat penceresine bakılmadan yayınlanır
MAX_VIDEO_BAYT = 256 * 1024 * 1024
# Derleme (16:9, ~11 dk) 300-420 MB görüldü; YouTube yüklemesi baytları bellekte tutar (Actions 7 GB RAM): tavan yalnız derlemede 512 MB.
MAX_DERLEME_BAYT = 512 * 1024 * 1024
KLIP_TURLERI = ks.KLIP_TURLERI
KLIP_SINIR_VARSAYILAN = {"instagram_reel": 2, "youtube": 2}
# Klip/derleme AYRI hesaba gider: sır öneki YT_KLIP_* / IG_KLIP_*. Bu sırlar yoksa klip hiçbir hesaba gitmez
# (haber hesaplarına, CTRL+A GAME kanalına ya da başka dilin hesabına ASLA düşmez). "klip" bir dil değil, hesap adıdır.
KLIP_HESABI = "klip"
KLIP_ICERIK_DILI = "tr"  # klip metni onay anında saklanır, yalnız Türkçe
YT_KATEGORILER = ("20", "24")

from diller import alan, HREFLANG
METIN = alan('paylasim')


class PaylasimHatasi(Exception):
    """kesin=True: sunucu isteği açıkça reddetti (4xx), hiçbir şey yayımlanmadı, yeniden denenebilir.
    kesin=False: sonuç bilinmiyor (zaman aşımı, bağlantı kopması, 5xx); paylaşım yapılmış olabilir."""

    def __init__(self, mesaj: str, kesin: bool = False, kota: bool = False):
        super().__init__(mesaj)
        self.kesin = kesin
        self.kota = kota  # kota/yetki sorunu (YouTube günlük kotası, yetki reddi): hata değil "sonra denenir" durumu


def kota_mi(kod: int, metin: str) -> bool:
    """YouTube kota ya da yetki reddi mi? (403/401 ve gövdede kota/yetki işareti.) Başka 4xx'ler bunu ETKİLEMEZ."""
    m = (metin or "").lower()
    if kod == 400:
        return "invalid_grant" in m or "unauthorized_client" in m  # yenileme anahtarı iptal/süresi dolmuş
    if kod not in (401, 403):
        return False
    return any(a in m for a in ("quotaexceeded", "uploadlimitexceeded", "ratelimitexceeded", "dailylimitexceeded",
                                "insufficientpermissions", "forbidden", "invalid_grant", "unauthorized_client",
                                "autherror", "invalid credentials", "youtubesignuprequired", "channelsuspended"))


ENGEL_MOLA_SAAT = (6, 12, 24)  # art arda engelde mola uzar; başarılı paylaşımda sıfırlanır
_META_ENGEL = re.compile(r'"error_subcode"\s*:\s*(2207051|5258005|2207042)\b|request limit reached', re.I)


def meta_engel_mi(metin: str) -> bool:
    """Instagram/Meta hesabı ya da uygulamayı geçici kısıtladı mı? (eylem engellendi 2207051, API erişimi engellendi 5258005,
    yayın sınırı 2207042, istek sınırı.) Bu bizim hatamız değil: saat başı yeniden denemek engeli uzatır, mola verilir."""
    return bool(_META_ENGEL.search(metin or ""))


def engel_oku(yol: pathlib.Path) -> dict:
    try:
        v = json.loads(yol.read_text(encoding="utf-8"))
        return v if isinstance(v, dict) else {}
    except (OSError, ValueError):
        return {}


def engel_yaz(yol: pathlib.Path, engel: dict) -> None:
    yol.write_text(json.dumps(engel, ensure_ascii=False, indent=1, sort_keys=True) + "\n", encoding="utf-8")


def engel_mola_ver(engel: dict, yol: pathlib.Path, anahtar: str, simdi: datetime, neden: str) -> int:
    """Hesabı molaya alır (art arda engelde 6/12/24 saat), dosyaya yazar ve mola saatini döndürür."""
    sayi = int((engel.get(anahtar) or {}).get("sayi", 0)) + 1
    saat = ENGEL_MOLA_SAAT[min(sayi, len(ENGEL_MOLA_SAAT)) - 1]
    engel[anahtar] = {"bitis": (simdi + timedelta(hours=saat)).isoformat(timespec="seconds"), "sayi": sayi,
                      "son": simdi.isoformat(timespec="seconds"), "neden": neden[-260:]}
    engel_yaz(yol, engel)
    return saat


def engel_molada_mi(engel: dict, anahtar: str, simdi: datetime) -> str:
    """Mola sürüyorsa bitiş zamanını (ISO), sürmüyorsa boş metin döndürür. Bozuk kayıt mola sayılmaz."""
    try:
        bitis = (engel.get(anahtar) or {}).get("bitis") or ""
        return bitis if bitis and simdi < datetime.fromisoformat(bitis) else ""
    except (TypeError, ValueError, AttributeError):
        return ""


# ---------------------------------------------------------------- HTTP (testte yerine sahte Ag konur)
class Ag:
    def istek(self, method: str, url: str, *, veri=None, json_govde=None, basliklar=None, zaman=30, private=False):
        basliklar = {"User-Agent": UA, **(basliklar or {})}
        govde = None
        if json_govde is not None:
            govde = json.dumps(json_govde).encode()
            basliklar["Content-Type"] = "application/json"
        elif veri is not None:
            govde = urllib.parse.urlencode(veri).encode()
            basliklar["Content-Type"] = "application/x-www-form-urlencoded"
        req = urllib.request.Request(url, data=govde, headers=basliklar, method=method)
        try:
            with (urllib.request.build_opener(ks.YonlendirmeYok).open if private else urllib.request.urlopen)(req, timeout=zaman) as r:
                ham = r.read().decode("utf-8", "replace")
                return r.status, (json.loads(ham) if ham.strip().startswith(("{", "[")) else ham)
        except urllib.error.HTTPError as h:
            ham = h.read().decode("utf-8", "replace")
            if private:raise PaylasimHatasi(f"private API HTTP {h.code}",kesin=400<=h.code<500,kota=kota_mi(h.code,ham)) from None
            raise PaylasimHatasi(f"{method} {url.split('?')[0]} → HTTP {h.code}: {ham[:400]}", kesin=400 <= h.code < 500,
                                 kota=kota_mi(h.code, ham)) from None
        except (urllib.error.URLError, TimeoutError, OSError) as u:
            if private:raise PaylasimHatasi("private API transport uncertain") from None
            raise PaylasimHatasi(f"{method} {url.split('?')[0]} → bağlantı hatası: {getattr(u, 'reason', u)}") from None

    def ham(self, method: str, url: str, *, govde: bytes | None = None, basliklar=None, zaman=300, private=False):
        """Başlıkları da döndürür; 308 (yükleme sürüyor) hata sayılmaz. -> (durum, {küçük harfli başlıklar}, metin)"""
        req = urllib.request.Request(url, data=govde, headers={"User-Agent": UA, **(basliklar or {})}, method=method)
        try:
            with (urllib.request.build_opener(ks.YonlendirmeYok).open if private else urllib.request.urlopen)(req, timeout=zaman) as r:
                return r.status, {k.lower(): v for k, v in r.headers.items()}, r.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as h:
            metin = h.read().decode("utf-8", "replace")
            if h.code == 308 and (not private or method=="PUT"):
                return 308, {k.lower(): v for k, v in h.headers.items()}, "" if private else metin
            if private:raise PaylasimHatasi(f"private API HTTP {h.code}",kesin=400<=h.code<500 and h.code!=404,kota=kota_mi(h.code,metin)) from None
            raise PaylasimHatasi(f"{method} {url.split('?')[0]} → HTTP {h.code}: {metin[:400]}", kesin=400 <= h.code < 500 and h.code != 404,
                                 kota=kota_mi(h.code, metin)) from None
        except (urllib.error.URLError, TimeoutError, OSError) as u:
            if private:raise PaylasimHatasi("private API transport uncertain") from None
            raise PaylasimHatasi(f"{method} {url.split('?')[0]} → bağlantı hatası: {getattr(u, 'reason', u)}") from None

    def indir(self, url: str, azami: int | None = None) -> bytes:
        azami = azami or MAX_VIDEO_BAYT
        req = urllib.request.Request(url, headers={"User-Agent": UA})
        try:
            jpeg = azami == ks.JPEG_SINIR and re.search(r"/kesit-[0-9a-f]{64}\.jpg$", url)
            ac = urllib.request.build_opener(ks.YonlendirmeYok).open if jpeg else urllib.request.urlopen
            with ac(req, timeout=120) as r:
                if jpeg and r.status != 200:
                    raise PaylasimHatasi("Görsel alınamadı.")
                veri = r.read(azami + 1)
        except (urllib.error.URLError, TimeoutError, OSError) as u:
            raise PaylasimHatasi(f"video indirilemedi ({url}): {getattr(u, 'reason', u)}", kesin=True) from None
        if len(veri) > azami:
            raise PaylasimHatasi(f"video çok büyük: {url}", kesin=True)
        return veri

    def yayinda_mi(self, url: str) -> bool:
        try:
            req = urllib.request.Request(url, method="HEAD", headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=20) as r:
                return r.status == 200
        except Exception:
            return False

    def uyku(self, sn: float) -> None:
        time.sleep(sn)


def istek(*a, **k):
    """Eski çağıranlar (sosyal_kurulum.py) için."""
    return Ag().istek(*a, **k)


def yayinda_mi(url: str) -> bool:
    return Ag().yayinda_mi(url)


# ---------------------------------------------------------------- X (OAuth 1.0a)
def _pct(s) -> str:
    return urllib.parse.quote(str(s), safe="-._~")


def oauth1_baslik(method, url, ck, cs, tk, ts, params=None, nonce=None, zaman=None) -> str:
    oauth = {
        "oauth_consumer_key": ck,
        "oauth_nonce": nonce or secrets.token_hex(16),
        "oauth_signature_method": "HMAC-SHA1",
        "oauth_timestamp": str(zaman or int(time.time())),
        "oauth_token": tk,
        "oauth_version": "1.0",
    }
    tum = sorted((_pct(k), _pct(v)) for k, v in {**(params or {}), **oauth}.items())
    param_str = "&".join(f"{k}={v}" for k, v in tum)
    taban = "&".join([method.upper(), _pct(url), _pct(param_str)])
    anahtar = f"{_pct(cs)}&{_pct(ts)}"
    imza = base64.b64encode(hmac.new(anahtar.encode(), taban.encode(), hashlib.sha1).digest()).decode()
    oauth["oauth_signature"] = imza
    return "OAuth " + ", ".join(f'{_pct(k)}="{_pct(v)}"' for k, v in sorted(oauth.items()))


def x_metin(dil, x, link, mod) -> str:
    t = {k: emojisiz(v) if isinstance(v, str) else v for k, v in x["diller"][dil].items()}
    etiket = " ".join(t.get("etiketler", [])[:3])
    son = (f"{METIN[dil]['devam']} {link}" if mod == "gonderide" else METIN[dil]["profil"])
    sabit = 23 if mod == "gonderide" else 0  # X her bağlantıyı 23 karakter sayar

    def uzunluk(s):
        return len(s) - (len(link) - sabit if mod == "gonderide" else 0)

    for govde in (f"{t['baslik']}\n\n{t['ozet']}", t["baslik"]):
        metin = f"{govde}\n\n{son}" + (f"\n{etiket}" if etiket else "")
        if uzunluk(metin) <= 280:
            return metin
        metin = f"{govde}\n\n{son}"
        if uzunluk(metin) <= 280:
            return metin
    kalan = 280 - uzunluk(f"\n\n{son}") - 1
    return f"{t['baslik'][:kalan]}…\n\n{son}"


def x_paylas(ag, sir, dil, x, link, mod) -> dict:
    url = "https://api.x.com/2/tweets"
    bas = oauth1_baslik("POST", url, sir["API_KEY"], sir["API_SECRET"], sir["ACCESS_TOKEN"], sir["ACCESS_SECRET"])
    _, cevap = ag.istek("POST", url, json_govde={"text": x_metin(dil, x, link, mod)}, basliklar={"Authorization": bas})
    pid = cevap.get("data", {}).get("id") if isinstance(cevap, dict) else None
    if not pid:
        raise PaylasimHatasi(f"X beklenmeyen yanıt: {str(cevap)[:300]}")
    return {"kimlik": pid, "url": f"https://x.com/i/web/status/{pid}"}


# ---------------------------------------------------------------- Reddit
def reddit_paylas(ag, sir, dil, x, link, ayar) -> dict:
    kullanici = sir["USERNAME"]
    ua = {"User-Agent": f"web:rockstargtavi-sosyal:1.0 (by /u/{kullanici})"}
    kimlik = base64.b64encode(f"{sir['CLIENT_ID']}:{sir['CLIENT_SECRET']}".encode()).decode()
    _, tok = ag.istek(
        "POST", "https://www.reddit.com/api/v1/access_token",
        veri={"grant_type": "password", "username": kullanici, "password": sir["PASSWORD"]},
        basliklar={**ua, "Authorization": f"Basic {kimlik}"},
    )
    if not isinstance(tok, dict) or "access_token" not in tok:
        raise PaylasimHatasi(f"Reddit giriş başarısız: {str(tok)[:300]}", kesin=True)
    topluluk = (ayar.get("reddit_topluluk") or {}).get(dil) or f"u_{kullanici}"
    _, cevap = ag.istek(
        "POST", "https://oauth.reddit.com/api/submit",
        veri={"api_type": "json", "kind": "link", "sr": topluluk, "title": emojisiz(x["diller"][dil]["baslik"])[:300],
              "url": link, "resubmit": "true", "sendreplies": "false"},
        basliklar={**ua, "Authorization": f"bearer {tok['access_token']}"},
    )
    j = (cevap or {}).get("json", {}) if isinstance(cevap, dict) else {}
    if j.get("errors"):
        raise PaylasimHatasi(f"Reddit gönderim hatası: {j['errors']}", kesin=True)
    d = j.get("data", {})
    return {"kimlik": d.get("name") or d.get("id"), "url": d.get("url")}


# ---------------------------------------------------------------- Instagram (görsel + Reels)
def emojisiz(metin):
    # Şablonlarda emoji yok; kaynak başlık/özetteki emojiler de aktarılmaz.
    return re.sub(r'[\U0001F000-\U0001FAFF\u2600-\u27BF\uFE0F\u200D\u20E3]', '', metin)


def ig_icerik_dilleri(dil, ayar):
    secim = (ayar or {}).get('hesaplar', {}).get(dil, {}).get('instagram_icerik') or {}
    ana = secim.get('ana') or dil
    ikinci = secim.get('ikinci')
    return ana, ikinci if ikinci != ana else None


def cumle_kisalt(metin, sinir):
    """Sığan son tam cümlede durur; sığan cümle yoksa gövdeyi kaldırır."""
    metin = metin.strip()
    if len(metin) <= sinir:
        return metin
    bitisler = [m.end() for m in re.finditer(r'[.!?](?=\s|$)|[。！？]', metin)
                if m.end() <= sinir]
    return metin[:bitisler[-1]] if bitisler else ''


# Yorum çağrısı: haber türüne göre gerçek, tartışmaya açık tek soru (etkileşim Shorts/Reels önerisini besler).
# Uydurma bilgi ya da kasıtlı hata içermez; soru okurun tercihine dairdir.
YORUM_SORUSU = {
    "guncelleme": {"tr": "Bu güncelleme yeterli mi, yoksa hâlâ eksik mi? Yorumlara yaz.",
                   "en": "Is this update enough, or is something still missing? Tell us in the comments.",
                   "es": "¿Basta con esta actualización o todavía falta algo? Cuéntalo en los comentarios.",
                   "fr": "Cette mise à jour suffit-elle, ou manque-t-il encore quelque chose ? Dis-le en commentaire.",
                   "de": "Reicht dieses Update oder fehlt noch etwas? Schreib es in die Kommentare.",
                   "nl": "Is deze update genoeg, of ontbreekt er nog iets? Laat het weten in de reacties.",
                   "zh": "这次更新够了吗，还是仍有不足？欢迎在评论区留言。"},
    "cikis": {"tr": "İlk gün alır mısın, yoksa indirimi mi beklersin? Yorumlara yaz.",
              "en": "Day-one buy, or waiting for a sale? Tell us in the comments.",
              "es": "¿Lo compras el primer día o esperas una oferta? Cuéntalo en los comentarios.",
              "fr": "Achat dès le premier jour ou attente d'une promo ? Dis-le en commentaire.",
              "de": "Kauf am ersten Tag oder lieber auf einen Sale warten? Schreib es in die Kommentare.",
              "nl": "Koop je hem op dag één of wacht je op een aanbieding? Laat het weten in de reacties.",
              "zh": "首发就买，还是等打折？欢迎在评论区留言。"},
    "ucretsiz": {"tr": "Kütüphanene ekledin mi, yoksa pas mı geçiyorsun? Yorumlara yaz.",
                 "en": "Claiming it, or skipping this one? Tell us in the comments.",
                 "es": "¿Lo reclamas o lo dejas pasar? Cuéntalo en los comentarios.",
                 "fr": "Tu le récupères ou tu passes ton tour ? Dis-le en commentaire.",
                 "de": "Holst du es dir oder lässt du es aus? Schreib es in die Kommentare.",
                 "nl": "Claim je hem of sla je deze over? Laat het weten in de reacties.",
                 "zh": "你领了吗，还是这次跳过？欢迎在评论区留言。"},
    "indirim": {"tr": "Bu fiyata alınır mı, yoksa daha da düşer mi? Yorumlara yaz.",
                "en": "Worth it at this price, or will it drop further? Tell us in the comments.",
                "es": "¿Merece la pena a este precio o bajará más? Cuéntalo en los comentarios.",
                "fr": "Ça vaut le coup à ce prix, ou ça baissera encore ? Dis-le en commentaire.",
                "de": "Lohnt es sich zu diesem Preis oder wird es noch günstiger? Schreib es in die Kommentare.",
                "nl": "Is het deze prijs waard, of zakt hij nog verder? Laat het weten in de reacties.",
                "zh": "这个价格值得入手吗，还是会再降？欢迎在评论区留言。"},
    "haber": {"tr": "Sence bu oyuncular için iyi haber mi, kötü haber mi? Yorumlara yaz.",
              "en": "Good news or bad news for players? Tell us in the comments.",
              "es": "¿Buena o mala noticia para los jugadores? Cuéntalo en los comentarios.",
              "fr": "Bonne ou mauvaise nouvelle pour les joueurs ? Dis-le en commentaire.",
              "de": "Gute oder schlechte Nachricht für Spieler? Schreib es in die Kommentare.",
              "nl": "Goed of slecht nieuws voor spelers? Laat het weten in de reacties.",
              "zh": "这对玩家来说是好消息还是坏消息？欢迎在评论区留言。"},
}


def yorum_sorusu(dil, x) -> str:
    """Yalnız haber gönderilerinde; tür tanınmıyorsa genel haber sorusu, dil yoksa boş."""
    if x.get("sosyal_tur", "haber") != "haber":
        return ""
    return (YORUM_SORUSU.get(x.get("tur")) or YORUM_SORUSU["haber"]).get(dil, "")


IG_METIN_OZETI = 700 # Instagram açıklamasına haber metninden eklenecek en çok karakter


def ig_aciklama(dil, x, ayar=None) -> str:
    if x.get('sosyal_tur') in KLIP_TURLERI:
        return emojisiz(x['diller'][dil]['ig_aciklama'])[:2200]  # klip metni onay anında saklanmış ve onaylanmıştır
    if (ayar or {}).get('hesaplar', {}).get(dil, {}).get('instagram_icerik'):
        ana, ikinci = ig_icerik_dilleri(dil, ayar)
        diller = [d for d in (ana, ikinci) if d and d in x['diller']]
        basliklar = [emojisiz(x['diller'][d]['baslik']) for d in diller]
        govdeler = [emojisiz(x['diller'][d].get('ozet') or x['diller'][d].get('metin') or '').strip()
                    for d in diller]
        # İkinci dil kısa özet olarak kalır; ana dil gerektiğinde tam metni kullanabilir.
        if len(govdeler) == 2:
            govdeler[1] = cumle_kisalt(govdeler[1], 500)
        tags = se.hashtagler(ana, x, IG_ETIKET_SINIRI)  # ana dil esas; Instagram toplam 5 hashtag kabul eder
        kay = emojisiz(', '.join(kaynak_adi(ana, s['ad']) for s in x['kaynaklar']))[:240]
        cagri = f"{METIN[ana]['devam']} {paylasim_linki(ana, x, 'instagram')}"

        def birlestir():
            bolumler = [b + (f'\n\n{g}' if g else '') for b, g in zip(basliklar, govdeler)]
            return ('\n\n---\n\n'.join(bolumler) + f"\n\n{M[ana]['kaynak']}: {kay}\n{cagri}"
                    + ('\n\n' + ' '.join(tags) if tags else ''))

        for i in reversed(range(len(govdeler))):
            fazla = len(birlestir()) - 2200
            if fazla <= 0:
                break
            govdeler[i] = cumle_kisalt(govdeler[i], max(0, len(govdeler[i]) - fazla))
        while len(birlestir()) > 2200 and tags:
            tags.pop()
        if len(birlestir()) > 2200:
            raise PaylasimHatasi('Instagram başlıkları ve bağlantı çağrısı 2200 karaktere sığmıyor', kesin=True)
        return birlestir()
    # İçerik ayarı olmayan hesaplarda eski açıklama aynen korunur.
    t = x["diller"][dil]
    kay = ", ".join(kaynak_adi(dil, s["ad"]) for s in x["kaynaklar"])
    etiket = " ".join(etiketler(dil, x))
    son = f"\n\n{M[dil]['kaynak']}: {kay[:240]}\n{METIN[dil]['devam']} {paylasim_linki(dil, x, 'instagram')}\n\n{etiket}"
    bas = t['baslik'][:300]
    # Açıklama haberi tek başına anlatmalı: özetin ardından haber metninin sığan ilk cümleleri gelir.
    ozet = (t.get('ozet') or '').strip()
    metin = (t.get('metin') or '').strip()
    ek = cumle_kisalt(metin, IG_METIN_OZETI) if metin and metin != ozet else ''
    govde = '\n\n'.join(b for b in (ozet, ek) if b)
    soru = yorum_sorusu(dil, x)
    if soru:
        son = f"\n\n{soru}{son}"
    yer =max(0, 2200 - len(bas) - len(son) - 2)
    if len(govde) > yer:
        govde = cumle_kisalt(govde, yer) or ozet[:yer]
    return emojisiz(f"{bas}\n\n{govde}{son}")


def etiketler(dil, x):
    """Instagram için keşif etiketleri (en çok 5): oyun adı, yazar, platform, konu, genel (sosyal_etiket)."""
    return se.hashtagler(dil, x, IG_ETIKET_SINIRI)


def ig_video_adresi(v: dict) -> str:
    return v.get("mp4_1080") or v["mp4_720"]


def kesit_video_sha(video: dict) -> str | None:
    """Eski kayıtlar dahil hash adlı kesit adresinden onay özetini okur."""
    adres = urllib.parse.urlsplit(ig_video_adresi(video))
    es = re.search(r"/kesit-([0-9a-f]{64})\.mp4$", adres.path)
    sha = video.get("sha256") or (es.group(1) if es else None)
    if sha and (adres.scheme != "https" or not es or es.group(1) != sha):
        raise PaylasimHatasi("Video adresi onaylanan sürümün değişmez adresi değil.", kesin=True)
    return sha


def kesit_bayt_denetle(video: dict, bayt: bytes) -> None:
    sha = kesit_video_sha(video)
    if sha and hashlib.sha256(bayt).hexdigest() != sha:
        raise PaylasimHatasi("Video onaylanan sürümle aynı değil; paylaşılmadı.", kesin=True)


def ig_sunucu(token: str) -> str:
    """Meta'nın yeni uygulamalardaki "Unified login" yolu EAA ile başlayan anahtar verir ve graph.facebook.com
    üzerinden çalışır; eski Instagram girişi anahtarları (IG...) graph.instagram.com ister (denendi 2026-11-16)."""
    return "graph.facebook.com" if str(token).startswith("EAA") else "graph.instagram.com"


def ig_durum(ag, sir, surum, kid) -> str:
    _, d = ag.istek("GET", f"https://{ig_sunucu(sir['TOKEN'])}/{surum}/{kid}?" + urllib.parse.urlencode({"fields": "status_code", "access_token": sir["TOKEN"]}))
    kod = d.get("status_code") if isinstance(d, dict) else None
    if not kod:
        raise PaylasimHatasi(f"Instagram durum yanıtı anlaşılmadı: {str(d)[:200]}")
    return kod


def ig_bekle(ag, sir, surum, kid, deneme=12, aralik=5) -> str:
    """Kapsayıcı FINISHED (ya da zaten PUBLISHED) olana dek bekler. Hazır olmadan yayımlamaya izin vermez."""
    for i in range(deneme):
        kod = ig_durum(ag, sir, surum, kid)
        if kod in ("FINISHED", "PUBLISHED"):
            return kod
        if kod in ("ERROR", "EXPIRED"):
            raise PaylasimHatasi(f"Instagram medyayı işleyemedi ({kod}): {kid}", kesin=True)
        if i < deneme - 1:
            ag.uyku(aralik)
    raise PaylasimHatasi(f"Instagram kapsayıcı süre içinde hazır olmadı (FINISHED değil): {kid}")


def ig_yayimla(ag, sir, surum, kid) -> dict:
    taban = f"https://{ig_sunucu(sir['TOKEN'])}/{surum}/{sir['USER_ID']}"
    kod, yay = ag.istek("POST", f"{taban}/media_publish", veri={"creation_id": kid, "access_token": sir["TOKEN"]})
    mid = yay.get("id") if isinstance(yay, dict) else None
    if kod not in (200, 201) or not mid:
        raise PaylasimHatasi(f"Instagram yayımlanamadı: {str(yay)[:300]}")
    return {"kimlik": mid, "url": ig_baglanti(ag, sir, surum, mid)}


def ig_baglanti(ag, sir, surum, mid) -> str | None:
    """Yayımlanan gönderinin kalıcı bağlantısı; alınamazsa None (paylaşım zaten yapıldı, hata sayılmaz)."""
    try:
        _, d = ag.istek("GET", f"https://{ig_sunucu(sir['TOKEN'])}/{surum}/{mid}?" + urllib.parse.urlencode({"fields": "permalink", "access_token": sir["TOKEN"]}))
        p = d.get("permalink") if isinstance(d, dict) else None
        return p if isinstance(p, str) and p.startswith("https://") else None
    except PaylasimHatasi:
        return None


def ig_paylas(ag, sir, dil, x, ayar, ara, video=None, *, once=None, yayin_once=None, onay=None) -> dict:
    surum = ayar.get("instagram_api_surumu", "v27.0")
    taban = f"https://{ig_sunucu(sir['TOKEN'])}/{surum}/{sir['USER_ID']}"
    if video:
        medya = ig_video_adresi(video)
        veri = {"media_type": "REELS", "video_url": medya, "cover_url": video["kapak"], "share_to_feed": "true"}
    else:
        medya = f"{SITE}/{kart_ad(x['id'], ig_icerik_dilleri(dil, ayar)[0], 'ig')}"
        veri = {"image_url": medya}
    if not ag.yayinda_mi(medya):
        raise PaylasimHatasi(f"Instagram medyası yayında değil: {medya}", kesin=True)
    if video and kesit_video_sha(video):
        # Meta URL'yi kendisi indirir. Hash adlı adresi ve bize gelen baytları burada doğrularız;
        # Meta'nın daha sonra aldığı baytların özetini API vermediği için doğrulayamayız.
        kesit_bayt_denetle(video, ag.indir(medya))
    veri.update({"caption": onay["aciklama"] if onay is not None else ig_aciklama(dil, x, ayar), "access_token": sir["TOKEN"]})
    if once:
        once()
    _, kap = ag.istek("POST", f"{taban}/media", veri=veri)
    kid = kap.get("id") if isinstance(kap, dict) else None
    if not kid:
        raise PaylasimHatasi(f"Instagram kapsayıcı oluşmadı: {str(kap)[:300]}")
    ara(kapsayici=kid)  # yayımlamadan önce kaydedilir; yanıt kaybolursa sonraki çalışma buradan devam eder
    ig_bekle(ag, sir, surum, kid, deneme=24 if video else 12, aralik=10 if video else 5)
    if yayin_once:
        yayin_once()
    return ig_yayimla(ag, sir, surum, kid)


# ---------------------------------------------------------------- YouTube Shorts
YT_UST = "https://www.googleapis.com/upload/youtube/v3/videos"
YT_GIZLILIK = ("private", "unlisted", "public")


def yt_baslik(dil, x) -> str:
    b = emojisiz(re.sub(r"[<>]", "", x["diller"][dil]["baslik"])).strip()
    b = b if len(b) <= 100 else b[:99].rstrip() + "…"
    if x.get("sosyal_tur") not in KLIP_TURLERI and "#" not in b:
        oyun = se.oyun_etiketleri(x)
        if oyun and len(b) + 1 + len(oyun[0]) <= 100:
            b = f"{b} {oyun[0]}"  # sığmazsa eklenmez, başlık kısaltılmaz
    return b


def yt_aciklama(dil, x, link) -> str:
    if x.get("sosyal_tur") in KLIP_TURLERI:
        metin = x["diller"][dil]["yt_aciklama"]
        if x["sosyal_tur"] == "klip":
            metin = (metin + " #Shorts").strip()  # dikey klip Shorts; derleme normal video (#Shorts yok)
        return emojisiz(re.sub(r"[<>]", "", metin))[:4900]
    t = x["diller"][dil]
    kay = ", ".join(kaynak_adi(dil, s["ad"]) for s in x["kaynaklar"])
    etiket = " ".join(se.hashtagler(dil, x, YT_ACIKLAMA_ETIKET))
    soru = yorum_sorusu(dil, x)
    metin = (f"{t['ozet']}\n\n" + (f"{soru}\n\n" if soru else "")
             + f"{METIN[dil]['devam']} {link}\n{M[dil]['kaynak']}: {kay}\n\n{etiket} #Shorts").strip()
    return emojisiz(re.sub(r"[<>]", "", metin))[:4900]


def yt_etiketler(dil, x) -> list:
    if x.get("sosyal_tur") not in KLIP_TURLERI:
        return se.yt_anahtar_kelimeler(dil, x)
    sonuc, toplam = [], 0
    for e in x["diller"][dil].get("etiketler", []):
        e = re.sub(r"[<>,#]", "", e).strip()
        if e and toplam + len(e) + 1 <= 400:
            sonuc.append(e)
            toplam += len(e) + 1
    return sonuc


def yt_govde(dil, x, link, ayar, *, onay=None) -> dict:
    gizlilik = (ayar.get("youtube") or {}).get("gizlilik", "private")
    if gizlilik not in YT_GIZLILIK:
        gizlilik = "private"
    if x.get("sosyal_tur") in KLIP_TURLERI:
        # Gerçek yayın kesiti: yapay medya değil. Kategori ayardan (20 Oyun, 24 Eğlence); yerelleştirme yok (yalnız Türkçe).
        kat = str((ayar.get("klip") or {}).get("youtube_kategori", "20"))
        fields = ({"title": onay["baslik"], "description": onay["aciklama"], "tags": onay["etiketler"]}
                  if onay is not None else
                  {"title": yt_baslik(dil, x), "description": yt_aciklama(dil, x, link), "tags": yt_etiketler(dil, x)})
        return {
            "snippet": {**fields,
                        "categoryId": kat if kat in YT_KATEGORILER else "20",
                        "defaultLanguage": HREFLANG[dil], "defaultAudioLanguage": HREFLANG[dil]},
            # Otomatik onaylı klip HER ZAMAN gizli yüklenir (ortak `youtube.gizlilik` ayarından bağımsız); Cio Studio'dan açar.
            "status": {"privacyStatus": "private" if x.get("otomatik_gizli") else gizlilik,
                       "selfDeclaredMadeForKids": False, "containsSyntheticMedia": False},
        }
    return {
        "snippet": {"title": yt_baslik(dil, x), "description": yt_aciklama(dil, x, link), "tags": yt_etiketler(dil, x),
                    "categoryId": "20", "defaultLanguage": HREFLANG[dil], "defaultAudioLanguage": HREFLANG[dil]},
        "localizations": {HREFLANG[d]: {"title": yt_baslik(d, x), "description": yt_aciklama(d, x, paylasim_linki(d, x, "youtube"))}
                          for d in DILLER if d != dil and x.get("diller", {}).get(d, {}).get("baslik") and x["diller"][d].get("ozet")},
        "status": {"privacyStatus": gizlilik, "selfDeclaredMadeForKids": False, "containsSyntheticMedia": True},
    }


def yt_erisim(ag, sir, *, private=False) -> str:
    _, c = ag.istek("POST", "https://oauth2.googleapis.com/token",
                    veri={"client_id": sir["CLIENT_ID"], "client_secret": sir["CLIENT_SECRET"],
                          "refresh_token": sir["REFRESH_TOKEN"], "grant_type": "refresh_token"},
                    **({"private":True} if private else {}))
    tok = c.get("access_token") if isinstance(c, dict) else None
    if not tok:
        if private:raise PaylasimHatasi("private authorization unavailable",kesin=True,kota=True)
        raise PaylasimHatasi(f"YouTube erişim anahtarı alınamadı: {str(c)[:200]}", kesin=True, kota=True)
    return tok


def komixi_temizlik_dogrula(ag, sir, rec, simdi, *, expected_channel=None) -> bool:
    """Only a new, completed automatic private upload; status check failure never reopens it."""
    import komixi_yukleme_temizlik as kt
    if (not isinstance(rec, dict) or rec.get("temizlik_adayi") is not True
            or rec.get("temizlik_kaniti") or rec.get("durum") != "tamam"
            or rec.get("hesap") != KLIP_HESABI or rec.get("gizli") is not True
            or rec.get("sosyal_tur") != "klip" or rec.get("platform") != "youtube"
            or rec.get("bicim") != "short" or not sir):
        return False
    vid = rec.get("kimlik")
    if not isinstance(vid, str) or not re.fullmatch(r"[A-Za-z0-9_-]{11}", vid):
        return False
    try:
        if expected_channel is None:
            import sosyal_olcum as so
            expected_channel=so.yt_kanal_bagi(json.loads((KOK/"sosyal"/"marka-kimlik.json").read_text(encoding="utf-8")),KLIP_HESABI)
        if not isinstance(expected_channel,str) or not re.fullmatch(r"UC[A-Za-z0-9_-]+",expected_channel):
            return False
        tok = yt_erisim(ag, sir,private=True)
        _, response = ag.istek("GET", "https://www.googleapis.com/youtube/v3/videos?part=status,snippet&id=" + vid,
                               basliklar={"Authorization": f"Bearer {tok}"}, zaman=30,private=True)
        receipt = kt.youtube_receipt(rec, response, simdi, expected_channel=expected_channel)
    except (PaylasimHatasi, OSError, ValueError, TypeError):
        return False
    if receipt is None:
        return False
    rec["temizlik_kaniti"] = receipt
    return True


def yt_private_owner_verified(ag, sir, rec, vid, simdi, *, expected_channel=None):
    """Verify exact recovered or fresh private processed owner-channel video; unknown holds intent."""
    if not isinstance(vid,str) or not re.fullmatch(r"[A-Za-z0-9_-]{11}",vid):
        return False
    probe={**rec,"durum":"tamam","kimlik":vid,"url":f"https://www.youtube.com/shorts/{vid}",
           "temizlik_adayi":True}
    probe.pop("temizlik_kaniti",None)
    # Verification-only temporary row; no cleanup permission is stored here.
    return komixi_temizlik_dogrula(ag,sir,probe,simdi,expected_channel=expected_channel)


def _yt_sonuc(durum, metin, *, acik=False) -> dict:
    try:
        d = json.loads(metin)
    except ValueError:
        d = {}
    vid = d.get("id") if isinstance(d, dict) else None
    if acik and (not vid or (d.get("status") or {}).get("privacyStatus") != "public"):
        raise PaylasimHatasi("YouTube herkese açık yayın durumunu doğrulamadı.")
    if durum in (200, 201) and vid:
        return {"kimlik": vid, "url": f"https://www.youtube.com/shorts/{vid}"}
    raise PaylasimHatasi(f"YouTube yükleme yanıtı anlaşılmadı (HTTP {durum}): {metin[:200]}")


def yt_yukle(ag, oturum, bayt: bytes, baslangic: int = 0, *, acik=False, private=False) -> dict:
    toplam = len(bayt)
    govde = bayt[baslangic:]
    bas = {"Content-Type": "video/mp4", "Content-Length": str(len(govde))}
    if baslangic:
        bas["Content-Range"] = f"bytes {baslangic}-{toplam - 1}/{toplam}"
    durum, _, metin = ag.ham("PUT", oturum, govde=govde, basliklar=bas,**({"private":True} if private else {}))
    return _yt_sonuc(durum, metin, acik=acik)


def yt_oturum_sorgu(ag, oturum, toplam: int, *, private=False):
    """Yükleme oturumuna nerede kaldığını sorar. -> ('bitti', sonuc) | ('surmekte', alinan_bayt)"""
    durum, bas, metin = ag.ham("PUT", oturum, govde=b"", basliklar={"Content-Length": "0", "Content-Range": f"bytes */{toplam}"}, zaman=60,
                               **({"private":True} if private else {}))
    if durum in (200, 201):
        return "bitti", _yt_sonuc(durum, metin)
    if durum == 308:
        raw = bas.get("range")
        if private:
            if bas.get("location"):raise PaylasimHatasi("private session redirect uncertain")
            m = re.fullmatch(r"bytes=0-([0-9]+)",raw) if isinstance(raw,str) else None
            if not m or len(m.group(1))>18 or int(m.group(1))+1>=toplam:
                raise PaylasimHatasi("private session range uncertain")
        else:
            m = re.search(r"bytes=0-(\d+)",raw or "")
        return "surmekte", (int(m.group(1)) + 1 if m else 0)
    raise PaylasimHatasi(f"YouTube oturum sorgusu anlaşılmadı (HTTP {durum})")


def _yt_oturum(ag, rec):
    """Niyet kaydındaki yükleme oturumunun durumu (v4 X5). -> (okuyucunun beklediği durum, bittiyse YouTube sonucu | None)

    Oturum ya da boyut kayıtta yoksa ağa gidilmez: 'yok'. Anlaşılmayan her yanıt 'bilinmiyor'dur (ne gönderim ne bırakma).
    """
    private = rec.get("gizli") is True and rec.get("sosyal_tur") == "klip"
    oturum, boyut = rec.get("oturum"), rec.get("boyut")
    if private and rec.get("oturum_ref") is not None:
        try: oturum = yps.load(rec["oturum_ref"], rec)
        except yps.SessionHold: return "bilinmiyor", None
    if not (isinstance(oturum, str) and oturum and type(boyut) is int and boyut > 0):
        return ("bilinmiyor" if private else "yok"), None
    if private and not yps._valid_location(oturum):
        return "bilinmiyor", None
    try:
        durum, s = yt_oturum_sorgu(ag, oturum, boyut, private=True) if private else yt_oturum_sorgu(ag, oturum, boyut)
    except PaylasimHatasi as h:
        # A vanished private session does not prove that its final PUT never completed.
        return ("yok" if not private and ("HTTP 404" in str(h) or "HTTP 410" in str(h)) else "bilinmiyor"), None
    if durum == "surmekte":
        if private:
            # An original worker may still be transferring. Never abandon and reopen from a partial status.
            return "bilinmiyor", None
        return "eksik", None
    return {"durum": "tamam", "url": s["url"]}, s


def yt_oturum_durumu(ag, rec):
    return _yt_oturum(ag, rec)[0]


_OKU = object()                                     # uzlastir: anahtar verilmediyse kendisi okur


def _buyuk_durum():
    """True/False; anahtar okunamaz ya da belirsizse None (klip için ne eski ne yeni yol: bekle)."""
    b_ayar = ks.buyuk_ayar()
    return None if b_ayar is None else ks._buyuk_mod(b_ayar)


def _klip_yukle(klip_yolu, hatalar: list) -> dict:
    """Büyük modda katı okuma hata verirse tur klipsiz sürer ve hata listeye yazılır; dosyaya dokunulmaz."""
    try:
        return ks.yukle(klip_yolu)
    except ko.ManifestBozuk as h:
        hatalar.append(f"klipler.json okunamadı (büyük mod), klip işlenmedi: {h}")
        return ks.bos_manifest()


def buyuk_eylem(klip_yolu, oge_id, rec, oturum_durumu) -> ko.Eylem:
    """Taze kayıt ve taze anahtarla okuyucunun gönderim kararı. Manifest okunamıyorsa BEKLE."""
    try:
        oge = ks.yukle_siki(klip_yolu)["ogeler"].get(oge_id)
    except ko.ManifestBozuk:
        return ko.Eylem("BEKLE", "manifest_okunamadi", None, None)
    return ko.gonderim_karari(oge, rec, oturum_durumu, ks.buyuk_ayar(), ks.buyuk_simdi())


def _aday_onayli(klip_yolu, x: dict, niyet: dict) -> bool:
    """v4 B06: gidecek aday metni, taze kayıttaki ve niyetteki onaylı metin sürümüyle aynı mı."""
    try:
        oge = ks.yukle_siki(klip_yolu)["ogeler"][x["id"]]
        return (ko._metin_ozeti(oge.get("metin")) == niyet.get("metin_ozeti")
                and ks.aday_uret(x["id"], oge)["diller"] == x.get("diller"))
    except (ko.ManifestBozuk, KeyError, TypeError, AttributeError):
        return False


def _bagli(manifest: dict, oge_id: str, niyet: dict) -> bool:
    """v4 B07: kayıttaki YouTube bağlantısı bu onay nesline mi ait? Etiketsiz (eski) bağlantı yalnız ilk nesilde sayılır."""
    oge = (manifest.get("ogeler") or {}).get(oge_id) or {}
    n = (oge.get("buyuk") if isinstance(oge.get("buyuk"), dict) else {}).get("baglanti_nesil")
    return bool(oge.get("youtube")) and (n == niyet["onay_nesil"] if n is not None else niyet["onay_nesil"] == 1)


def _buyuk_bagla(klip_yolu, rec: dict, url: str, simdi: datetime):
    """v4 B07: bağlantı yalnız niyetteki onay kimliği kayıtta duruyorsa, aynı kilit içinde yazılır. Dönüş (bağlandı, uyarı):
    (True, None) bağlandı; (False, metin) yükleme sahipsiz kaldı; (False, None) yazılamadı, kayıt açık kalır, sonraki tur sorgular."""
    import klip_manifest as km
    if km.baglanti_yaz(klip_yolu, rec["id"], "youtube", url, niyet={a: rec.get(a) for a in ko.niyet_kimligi({})}):
        rec.pop("bekleyen_url", None)
        return True, None
    e = buyuk_eylem(klip_yolu, rec["id"], rec, {"durum": "tamam", "url": url})
    if e.tur == "SAHIPSIZ":
        rec.pop("bekleyen_url", None)
        return False, _sahipsiz(klip_yolu, rec, e, simdi)
    rec["bekleyen_url"] = url   # B08: yükleme bitti; sonraki tur oturumu sorgulamadan, yeniden yüklemeden bu adresi bağlar
    return False, None


SAHIPLIK_BEKLE_SN = 5.0


def _private_pending(row):
    return (isinstance(row,dict) and row.get("durum") in ("niyet","elle_bak") and row.get("gizli") is True
            and row.get("platform")=="youtube" and row.get("hesap",row.get("dil"))==KLIP_HESABI)


def _sahiplen(kayit_yolu: pathlib.Path, kayit: dict, anahtarlar, rec: dict, *, local_authority=None, simdi=None) -> bool:
    """v4 B09: büyük hat niyeti kayıt kilidi altında, diskteki taze kayda karşı alınır (karşılaştır-yaz): karar verilen
    kayıt diskte değişmişse başka gönderici onayı almıştır, onun kaydı benimsenir ve gönderilmez; kilit ya da okuma sorunu
    da gönderimi durdurur (kapalı kalır)."""
    try:
        with bm_depo.kilit(bm_depo.kilit_yolu(kayit_yolu), SAHIPLIK_BEKLE_SN):
            try:
                taze = json.loads(kayit_yolu.read_text(encoding="utf-8")) if kayit_yolu.exists() else {}
            except (OSError, ValueError):
                return False
            alinmis = [a for a in anahtarlar if not isinstance(taze, dict) or taze.get(a) != kayit.get(a)]
            if alinmis:
                kayit.update({a: taze[a] for a in alinmis if isinstance(taze, dict) and a in taze})
                return False
            if any(isinstance(taze.get(a), dict) and taze[a].get("sahipsiz_kaydi") for a in anahtarlar):
                return False
            if (rec.get("gizli") is True and rec.get("platform")=="youtube" and rec.get("hesap")==KLIP_HESABI
                    and local_private.blocks(taze,rec.get("id"),local_authority,simdi or datetime.now(timezone.utc))):
                kayit.update(taze)
                return False
            kayit.update(taze)
            kayit[anahtarlar[0]] = rec
            kayit_yaz(kayit_yolu, kayit)   # yazılamazsa hata yükselir: oturum açılmaz (eski davranış)
            return True
    except bm_depo.KilitAlinamadi:
        return False


def _sahipsiz(klip_yolu, rec: dict, eylem, simdi: datetime) -> str:
    """Yüklenmiş ama hiçbir geçerli onaya bağlanamayan video: bağlantı yazılmaz, kayda ve manifeste not düşülür."""
    rec.update(durum="sahipsiz", url=eylem.url, **{"not": eylem.neden})
    rec["sahipsiz_kaydi"] = {"url": eylem.url, "onay_nesil": rec.get("onay_nesil"),
                             "medya_sha256": rec.get("medya_sha256"), "zaman": simdi.isoformat(timespec="seconds")}
    if ks.sahipsiz_yaz(klip_yolu, rec["id"], rec["sahipsiz_kaydi"]):
        rec.pop("sahipsiz_kaydi")   # B08: yazılamazsa kayıtta kalır, uzlastir yazılana dek yeniden dener
    return f"{rec['id']}: yüklenen video sahipsiz kaldı ({eylem.neden}); bağlanmadı, YouTube Studio'dan silin: {eylem.url}"


def yt_url_duzelt(sonuc: dict, tur) -> dict:
    """Derleme normal videodur: /shorts/ yerine /watch?v= adresi."""
    if tur == "derleme" and sonuc.get("kimlik"):
        sonuc = {**sonuc, "url": f"https://www.youtube.com/watch?v={sonuc['kimlik']}"}
    return sonuc


YT_KAPAK_ONARIM_AZAMI = 4  # her saatlik turda en çok bu kadar eksik dikey kapak onarılır
YT_DIKEY_KAPAK ="https://i.ytimg.com/vi/{}/sardefault.jpg"  # yalnız dikey özel kapak işlendiyse 200 döner


def yt_kapak(ag, tok, video_kimlik, kapak_adresi) -> str | None:
    """Video küçük resmi (en iyi çaba: kanal doğrulanmamışsa ya da Shorts reddederse video yine yayında kalır). -> not | None"""
    try:
        resim = ag.indir(kapak_adresi)
        durum, _, metin = ag.ham("POST", f"https://www.googleapis.com/upload/youtube/v3/thumbnails/set?videoId={video_kimlik}",
                                 govde=resim, basliklar={"Authorization": f"Bearer {tok}", "Content-Type": "image/jpeg"}, zaman=120)
        return None if durum in (200, 201) else f"küçük resim yüklenmedi (HTTP {durum}): {metin[:200]}"
    except PaylasimHatasi as h:
        return f"küçük resim yüklenmedi: {str(h)[:320]}"


def yt_paylas(ag, sir, dil, x, link, ayar, ara, video, *, bayt=None, tok=None, once=None, onay=None, izin=None,
              private_required=False, private_intent=None, expected_channel=None,final_only_post=None) -> dict:
    tur = x.get("sosyal_tur")
    private = private_required or x.get("otomatik_gizli") is True
    payload = yt_govde(dil, x, link, ayar, onay=onay)
    if private:
        status = payload.get("status")
        explicit = x.get("otomatik_gizli") is True if tur in KLIP_TURLERI else (ayar.get("youtube") or {}).get("gizlilik") == "private"
        if (not explicit or once is not None or not isinstance(status,dict)
                or status.get("privacyStatus") != "private" or "publishAt" in status
                or not yps.ready()):
            raise PaylasimHatasi("private upload metadata or protected session storage unavailable", kesin=True)
        try:
            yps.binding(private_intent)
            if private_intent["id"]!=x.get("id"):raise yps.SessionHold("private intent mismatch")
        except yps.SessionHold: raise PaylasimHatasi("private upload intent not bound", kesin=True) from None
    medya = ig_video_adresi(video)
    if not ag.yayinda_mi(medya):
        raise PaylasimHatasi(f"YouTube videosu yayında değil: {medya}", kesin=True)
    if bayt is None:
        bayt = ag.indir(medya, MAX_DERLEME_BAYT) if tur == "derleme" else ag.indir(medya)
    def denetle():
        if tur == "klip" and not (izin() if izin else _buyuk_durum() is False):
            raise PaylasimHatasi("klip gonderimi bekliyor: anahtar/onay degisti")
    denetle()
    kesit_bayt_denetle(video, bayt)
    if private and (len(bayt)!=private_intent["boyut"] or hashlib.sha256(bayt).hexdigest()!=private_intent["medya_sha256"]):
        raise PaylasimHatasi("private media identity mismatch", kesin=True)
    tok = tok or yt_erisim(ag, sir,private=True) if private else (tok or yt_erisim(ag,sir))
    if expected_channel is not None:
        if not private or expected_channel!=local_origin.CHANNEL:
            raise PaylasimHatasi("private local owner mismatch",kesin=True)
        _, reply=ag.istek("GET","https://www.googleapis.com/youtube/v3/channels?part=id&mine=true",
                          basliklar={"Authorization":f"Bearer {tok}"},zaman=30,private=True)
        if not isinstance(reply,dict) or [q.get("id") for q in reply.get("items",[]) if isinstance(q,dict)]!=[expected_channel]:
            raise PaylasimHatasi("private local owner mismatch",kesin=True)
    denetle()
    parca = "snippet,status" if tur in KLIP_TURLERI else "snippet,status,localizations"
    if once:
        once()
    query = f"{YT_UST}?uploadType=resumable&part={parca}" + ("&notifySubscribers=false" if private else "")
    if final_only_post is not None:
        if not private or not callable(final_only_post) or final_only_post() is not True:raise PaylasimHatasi("exact final-only POST authority unavailable")
    durum, bas, metin = ag.ham(
        "POST", query,
        govde=json.dumps(payload).encode(),
        basliklar={"Authorization": f"Bearer {tok}", "Content-Type": "application/json; charset=UTF-8",
                   "X-Upload-Content-Type": "video/mp4", "X-Upload-Content-Length": str(len(bayt))}, zaman=60,
        **({"private":True} if private else {}))
    if private and durum not in (200,201):raise PaylasimHatasi("private insert response uncertain")
    oturum = bas.get("location")
    if not oturum or not oturum.startswith("https://"):
        if private: raise PaylasimHatasi("private resumable session response uncertain")
        raise PaylasimHatasi(f"YouTube yükleme oturumu açılamadı (HTTP {durum}): {metin[:200]}", kesin=True)
    if private:
        try: ref = yps.save(oturum, private_intent)
        except yps.SessionHold: raise PaylasimHatasi("private resumable session could not be durably protected") from None
        ara(oturum_ref=ref, boyut=len(bayt))  # Only opaque ref enters tracked ledger, before bytes.
    else:
        ara(oturum=oturum, boyut=len(bayt))
    denetle()
    try:
        sonuc = yt_url_duzelt(yt_yukle(ag, oturum, bayt, acik=once is not None,private=private), tur)
    except PaylasimHatasi:
        if private: raise PaylasimHatasi("private upload result uncertain; reconcile existing session") from None
        raise
    if not private and tur != "klip" and video.get("kapak"):
        kapak_not = yt_kapak(ag, tok, sonuc["kimlik"], video["kapak"])
        if kapak_not:
            sonuc = {**sonuc, "kapak_not": kapak_not}
    return sonuc


# ---------------------------------------------------------------- kayıt modeli
GEREKEN = {
    "x": ("API_KEY", "API_SECRET", "ACCESS_TOKEN", "ACCESS_SECRET"),
    "reddit": ("CLIENT_ID", "CLIENT_SECRET", "USERNAME", "PASSWORD"),
    "instagram": ("USER_ID", "TOKEN"),
    "youtube": ("CLIENT_ID", "CLIENT_SECRET", "REFRESH_TOKEN"),
}
ONEK_SIR = {"x": "X", "reddit": "REDDIT", "instagram": "IG", "youtube": "YT"}
# (platform, biçim, ayarlar.json'daki hesap anahtarı ve günlük sınır adı)
HEDEFLER = (("x", "gorsel", "x"), ("reddit", "gorsel", "reddit"), ("instagram", "reel", "instagram_reel"),
            ("instagram", "gorsel", "instagram"), ("youtube", "short", "youtube"))
VARSAYILAN_SINIR = {"x": 2, "reddit": 2, "instagram": 2, "instagram_reel": 2, "youtube": 2}


def _aralik_icinde_mi(c, saat: int) -> bool:
    if not isinstance(c, dict):
        return False
    bas, son = c.get("bas"), c.get("son")
    if any(isinstance(v, bool) or not isinstance(v, int) or not 0 <= v <= 23 for v in (bas, son)) or bas == son:
        return False
    return bas <= saat < son if bas < son else (saat >= bas or saat < son)


def sessiz_saat_mi(ayar: dict, saat: int) -> bool:
    """video_sessiz_saat_utc {bas, son} (UTC, gece yarısını aşabilir) içinde mi? Ayar yok/geçersizse False."""
    return _aralik_icinde_mi((ayar or {}).get("video_sessiz_saat_utc"), saat)


def klip_sessiz_saat_mi(ayar: dict, saat: int) -> bool:
    """Klip hesabı sessiz saati: klip.sessiz_saat_utc tanımlıysa onu (null/boş=kapalı), yoksa video_sessiz_saat_utc'yi kullanır."""
    k = (ayar or {}).get("klip")
    if isinstance(k, dict) and "sessiz_saat_utc" in k:
        return _aralik_icinde_mi(k.get("sessiz_saat_utc"), saat)
    return sessiz_saat_mi(ayar, saat)


def istanbul_saati(zaman=None) -> int:
    """Tercih saat pencereleri Türkiye saatidir; İstanbul kalıcı UTC+3 (Windows'ta tzdata kurumu gerekmez)."""
    zaman = zaman or datetime.now(timezone.utc)
    if isinstance(zaman, str):
        zaman = datetime.fromisoformat(zaman.replace('Z', '+00:00'))
    if zaman.tzinfo is None:
        zaman = zaman.replace(tzinfo=timezone.utc)
    return zaman.astimezone(timezone(timedelta(hours=3))).hour


def tercih_saat_icinde_mi(ayar: dict, ad: str, saat: int) -> bool:
    """tercih_saat.<sınır adı> = [bas, son] (Türkiye saati; baş ve son dahil, gece yarısını aşabilir).
    Ayar yok ya da bozuksa pencere kapalı sayılır (True): o biçim her saatte paylaşılır."""
    c = (ayar or {}).get("tercih_saat") or {}
    c = c.get(ad) if isinstance(c, dict) else None
    if not isinstance(c, (list, tuple)) or len(c) != 2:
        return True
    bas, son = c
    if any(isinstance(v, bool) or not isinstance(v, int) or not 0 <= v <= 23 for v in (bas, son)) or bas == son:
        return True  # bozuk ya da anlamsız (baş = son) ayar: pencere kapalı
    return bas <= saat <= son if bas <= son else (saat >= bas or saat <= son)


def video_esigi(ayar: dict, bicim: str | None = None) -> int:
    """Video eşiği biçime göre: reel → video.hype_esigi_reel, short → video.hype_esigi_short.
    İkisi de yoksa video.hype_esigi (varsayılan 7); biçim verilmediyse genel eşik döner."""
    v = ayar.get("video") or {}
    alan = {"reel": "hype_esigi_reel", "short": "hype_esigi_short"}.get(bicim)
    deger = v.get(alan) if alan else None
    for adet in (deger, v.get("hype_esigi", 7)):
        if isinstance(adet, (int, float)) and not isinstance(adet, bool):
            return int(adet)
    return 7


def acil_haber_mi(x: dict) -> bool:
    """Son dakika: GTA VI ya da hype puanı ACIL_HYPE ve üstü. Tercih saat penceresine takılmadan yayınlanır."""
    hype = (x.get("otomasyon") or {}).get("hype")
    return sk.gta_mi(x) or (type(hype) is int and hype >= ACIL_HYPE)


def konu_veya_id(x: dict) -> str:
    return x.get("sosyal_anahtar") or (x.get("otomasyon") or {}).get("konu") or x["id"]


def anahtar(x: dict, dil: str, platform: str, bicim: str) -> str:
    return f"{konu_veya_id(x)}|{dil}|{platform}|{bicim}"


def kayit_goc(kayit: dict, veri: list) -> tuple[dict, bool]:
    """Eski kayıt (id|dil|platform) → yeni (konu|dil|platform|gorsel, durum=tamam). Yeni anahtarlar olduğu gibi kalır."""
    konu = {x["id"]: konu_veya_id(x) for x in veri}
    yeni, degisti = {}, False
    for k, v in kayit.items():
        p = k.split("|")
        if len(p) == 3:
            degisti = True
            rec = dict(v)
            rec.setdefault("durum", "tamam")
            rec.setdefault("id", p[0])
            rec.setdefault("dil", p[1])
            rec.setdefault("platform", p[2])
            rec.setdefault("bicim", "gorsel")
            yeni.setdefault(f"{konu.get(p[0], p[0])}|{p[1]}|{p[2]}|gorsel", rec)
        else:
            yeni[k] = v
    # Hesap dilinden başka dilde içerik yayımlamış eski kayıt (dil=tr, icerik_dili=en): kayıt, içeriğin diline taşınır
    # ve hesap alanı yazılır. Böylece Türkçe sürüm o kayıtla engellenmez, İngilizce sürüm de ikinci kez gitmez.
    for k, v in list(yeni.items()):
        p = k.split("|")
        icerik = v.get("icerik_dili")
        if len(p) != 4 or not icerik or icerik == p[1] or v.get("dil", p[1]) != p[1]:
            continue
        yk = f"{p[0]}|{icerik}|{p[2]}|{p[3]}"
        if yk in yeni:
            continue
        rec = dict(v)
        rec.update(dil=icerik, hesap=p[1])
        del yeni[k]
        yeni[yk] = rec
        degisti = True
    return yeni, degisti


def kayit_yaz(yol: pathlib.Path, kayit: dict) -> None:
    yol.parent.mkdir(parents=True, exist_ok=True)
    yol.write_text(json.dumps(kayit, ensure_ascii=False, indent=1, sort_keys=True) + "\n", encoding="utf-8")


def sinir_adi(k: str) -> str:
    _, _, platform, bicim = k.split("|")
    return {"reel": "instagram_reel", "short": "youtube"}.get(bicim, platform)


def kayit_hesabi(k: str, rec: dict) -> str:
    """Kaydın yayınlandığı hesabın dili. Ortak hesaptan çıkan kayıtta `hesap` yazılıdır; yoksa hesap dili = kayıt dili."""
    return rec.get("hesap") or rec.get("dil") or k.split("|")[1]


def _sayilir(v: dict) -> bool:
    return v.get("durum") in ("tamam", "niyet", "elle_bak")


def _zaman_gunu(v: dict) -> str:
    return sk.kayit_zamani(v, once="niyet_zamani")[:10]


HABER_DISI_TURLER = ("takvim", "firsat", "ucretsiz", "rehber", "arsiv")


def bugunku_sayi(kayit: dict, ad: str, hesap: str, gun: str) -> int:
    """Günlük sınır HESAP başınadır: hesap = yayının çıktığı hesabın dili (ortak hesaba giden diller o hesaba yazılır)."""
    return sum(1 for k, v in kayit.items()
               if len(k.split("|")) == 4 and kayit_hesabi(k, v) == hesap and sinir_adi(k) == ad
               and _sayilir(v) and _zaman_gunu(v) == gun)


def bugunku_dil_sayisi(kayit: dict, ad: str, hesap: str, dil: str, gun: str) -> int:
    """Bir hesapta bugün çıkan, içeriği `dil` olan gönderiler (ana dil payı ve dil dönüşümü için)."""
    return sum(1 for k, v in kayit.items()
               if len(k.split("|")) == 4 and kayit_hesabi(k, v) == hesap and sinir_adi(k) == ad
               and (v.get("dil") or k.split("|")[1]) == dil and _sayilir(v) and _zaman_gunu(v) == gun)


def bugunku_tur_sayisi(kayit: dict, ad: str, hesap: str, gun: str, turler, gizli: bool | None = None) -> int:
    """Bugün hesapta çıkan, `sosyal_tur`u `turler` içinde olan gönderiler (klip/derleme günlük sınırı için).
    gizli=None hepsini sayar; False yalnız herkese açık (otomatik gizli yüklemeler HAKKI YEMEZ); True yalnız otomatik gizli."""
    return sum(1 for k, v in kayit.items()
               if len(k.split("|")) == 4 and kayit_hesabi(k, v) == hesap and sinir_adi(k) == ad
               and v.get("sosyal_tur") in turler and _sayilir(v) and _zaman_gunu(v) == gun
               and (gizli is None or bool(v.get("gizli")) == gizli))


def komixi_gun(zaman=None) -> str:
    # İstanbul kalıcı UTC+3; Windows'ta tzdata kurulumu gerektirmez.
    zaman = zaman or datetime.now(timezone.utc)
    if isinstance(zaman, str):
        zaman = datetime.fromisoformat(zaman.replace('Z', '+00:00'))
    if zaman.tzinfo is None:
        zaman = zaman.replace(tzinfo=timezone.utc)
    return zaman.astimezone(timezone(timedelta(hours=3))).date().isoformat()


def komixi_gizli_sayisi(kayit: dict, gun: str) -> int:
    """Komixi'de `gun` İstanbul gününde otomatik gizli yüklenen Shorts sayısı (kayıt zamanı UTC'dir, güne çevrilir)."""
    toplam = 0
    for k, v in kayit.items():
        if (len(k.split('|')) != 4 or kayit_hesabi(k, v) != KLIP_HESABI or sinir_adi(k) != 'youtube'
                or v.get('sosyal_tur') != 'klip' or not _sayilir(v) or not v.get('gizli')):
            continue
        try:
            toplam += komixi_gun(sk.kayit_zamani(v, once='niyet_zamani')) == gun
        except (ValueError, TypeError):
            toplam += 1  # tarihi belirsiz kayıt hakkı yer
    return toplam


def komixi_bugunku_sayi(kayit: dict, gun: str) -> int:
    toplam = 0
    for k, v in kayit.items():
        if (len(k.split('|')) != 4 or kayit_hesabi(k, v) != KLIP_HESABI
                or sinir_adi(k) != 'youtube' or v.get('sosyal_tur') != 'klip' or not _sayilir(v)):
            continue
        try:
            toplam += komixi_gun(sk.kayit_zamani(v, once='niyet_zamani')) == gun
        except (ValueError, TypeError):
            # Tarihi belirsiz başarılı/niyet kaydı varsa yeni yayın açma.
            toplam += 1
    return toplam


def _tam_sayi(v, varsayilan: int) -> int:
    return varsayilan if isinstance(v, bool) or not isinstance(v, int) or v < 0 else v


def klip_ayari(ayar: dict) -> dict:
    k = ayar.get("klip") or {}
    ara = k.get("en_az_ara_saat", 0)
    min_konusma = _tam_sayi(k.get("otomatik_min_konusma_puani"), 4)
    gizli_gunluk = _tam_sayi(k.get("gizli_gunluk_en_fazla"), 6)
    juri = k.get("juri_min_puan", 4)
    juri = juri if type(juri) in (int, float) and 0 <= juri <= 10 else 4
    acik_youtube = _tam_sayi({**KLIP_SINIR_VARSAYILAN, **(k.get("gunluk_en_fazla") or {})}.get("youtube"), 2)
    return {"gunluk_en_fazla": {**KLIP_SINIR_VARSAYILAN, **(k.get("gunluk_en_fazla") or {})},
            "derleme_gunluk_en_fazla": int(k.get("derleme_gunluk_en_fazla", 1)),
            # Otomatik gizli yükleme (Cio onayı beklemeden, YouTube'a `private`): ana anahtar `klip.otomatik_gizli`;
            # Kapalıyken otomatik onaylı klip gitmez. 2026-12-07 (Cio): günde en çok 6 gizli; açık+gizli toplamı
            # `komixi_gunluk_toplam` (yoksa gizli + açık YouTube hakkı). YouTube videos.insert kotası günde 100 yükleme.
            "otomatik_gizli": k.get("otomatik_gizli") is True,
            "gizli_gunluk_en_fazla": gizli_gunluk,
            "komixi_gunluk_toplam": _tam_sayi(k.get("komixi_gunluk_toplam"), gizli_gunluk + acik_youtube),
            # Komik an jürisi: geçerli (kanıtlı) oyların medyanı bu puanın altındaysa klip reddedilir (0–10).
            "juri_min_puan": juri,
            # Otomatik onay yalnız son N saatte kesilmiş klibe verilir (0: sınırsız). Birikmiş eski klipler otomatik akışa girmez.
            "otomatik_taze_saat": _tam_sayi(k.get("otomatik_taze_saat"), 24),
            # Günlük tavana takılıp kuyruğa alınan klip bu kadar gün tazelik sınırına takılmadan bekler (0: kuyruk kapalı).
            "otomatik_kuyruk_gun": _tam_sayi(k.get("otomatik_kuyruk_gun"), 3),
            # İçerik puanı zorunlu (0–10). İçerik puanı 9 ve üstüyse sohbet eşiği aranmaz.
            "otomatik_min_konusma_puani": min_konusma if min_konusma <= 10 else 4,
            # 0 = sohbet (chat tepkisi) kapısı kapalı; 2026-12-07 (Cio): jürinin 4+ dediği klibi chat sessizliği düşürmez.
            "otomatik_min_sohbet_puani": _tam_sayi(k.get("otomatik_min_sohbet_puani"), 0),
            # Videoda (konuşmada) küfür geçen klip otomatik akışa girsin mi (2026-11-25, Cio: "küfürde sıkıntı yok").
            # Paylaşım METNİNDEKİ (başlık/açıklama) küfür her durumda engellenir (onayla_bir).
            "otomatik_kufurlu_izin": k.get("otomatik_kufurlu_izin") is True,
            # Bir günde aynı yayıncıdan otomatik onaylanan en çok klip (0: sınırsız).
            "otomatik_yayinci_basina": _tam_sayi(k.get("otomatik_yayinci_basina"), 6),
            "gizli_calisma_basina_en_fazla": _tam_sayi(k.get("gizli_calisma_basina_en_fazla"), gizli_gunluk),
            "en_az_ara_saat": 0 if isinstance(ara, bool) or not isinstance(ara, (int, float)) or ara <= 0 else float(ara),
            # Hangi platforma klip gitsin: YouTube açık, Instagram varsayılan kapalı (açılsa da ayrı IG_KLIP_* sırrı ister).
            "platformlar": {"youtube": bool(k.get("youtube", True)), "instagram_reel": bool(k.get("instagram", False))}}


def video_baglanti_yaz(manifest_yolu, klip_yolu, tur, oge_id, dil, alan, url) -> bool:
    if tur in KLIP_TURLERI:
        return ks.baglanti_yaz(klip_yolu, oge_id, alan, url)
    return vs.baglanti_yaz(manifest_yolu, oge_id, dil, alan, url)


def son_gonderi(kayit: dict, hesap: str, ad: str, gizli_haric: bool = False) -> tuple[str, str | None, str | None]:
    """Hesabın bu sınır adındaki en son gönderisi -> (zaman, içerik dili, konu). Yoksa ("", None, None).
    gizli_haric=True: otomatik gizli yüklemeler sayılmaz (herkese açık paylaşımın `en_az_ara_saat` aralığını bozmasın)."""
    en = ("", None, None)
    for k, v in kayit.items():
        p = k.split("|")
        if len(p) != 4 or kayit_hesabi(k, v) != hesap or sinir_adi(k) != ad or not _sayilir(v):
            continue
        if gizli_haric and v.get("gizli"):
            continue
        z = sk.kayit_zamani(v)
        if z >= en[0]:
            en = (z, v.get("dil") or p[1], p[0])
    return en


def son_platform_gonderisi(kayit: dict, hesap: str, platform: str) -> str:
    """Hesabın bu platformdaki (biçimden bağımsız: görsel veya Reels) en son gönderi zamanı."""
    en = ""
    for k, v in kayit.items():
        p = k.split("|")
        if len(p) != 4 or kayit_hesabi(k, v) != hesap or p[2] != platform or not _sayilir(v):
            continue
        z = sk.kayit_zamani(v)
        if z >= en:
            en = z
    return en


def hesapta_konu_var_mi(kayit: dict, hesap: str, platform: str, x: dict) -> bool:
    """Aynı haber/konu bu hesapta ve platformda herhangi bir biçimde (görsel veya Reel) daha önce paylaşıldı mı?"""
    konu = konu_veya_id(x)
    xid = x.get("id")
    for k, v in kayit.items():
        p = k.split("|")
        if len(p) != 4 or kayit_hesabi(k, v) != hesap or p[2] != platform or not _sayilir(v):
            continue
        if p[0] == konu or (xid and (p[0] == xid or v.get("id") == xid)):
            return True
    return False


def ayni_konu_yakin(zaman_, simdi: datetime, ayar: dict) -> bool:
    """Son gönderi `ayni_konu_ara_saat` saatten yeni mi? (Eşikten sonra aynı haberin başka dil sürümü yeniden serbest.)"""
    saat = float((ayar or {}).get("ayni_konu_ara_saat", 0) or 0)
    dt = sk.zaman(zaman_) if zaman_ else None
    return bool(saat and dt and timedelta(0) <= simdi - dt < timedelta(hours=saat))


def yakin_oyun_gonderileri(kayit, veri, ayar, simdi, takma):
    """Hesap/platform/oyun başına yakın tarihli haber videolarının haber ve konu kimlikleri."""
    haberler = {x["id"]: x for x in veri}
    konular = {konu_veya_id(x): x for x in veri}
    gonderiler = {}
    for k, rec in kayit.items():
        p = k.split("|")
        if (len(p) != 4 or p[3] not in ("reel", "short") or not _sayilir(rec)
                or rec.get("sosyal_tur", "haber") not in ("haber", "arsiv")):
            continue
        konu, _, platform, _ = p
        hid = rec.get("id")
        haber = haberler.get(hid or konu) or (konular.get(konu) if not hid else None)
        if not haber or not (oyun := sk.haber_oyunu(haber, takma)):
            continue
        saat = sk.oyun_bekleme_saati(ayar, oyun)
        if sk.oyun_beklemede(sk.kayit_zamani(rec), simdi, saat):
            gonderiler.setdefault((kayit_hesabi(k, rec), platform, oyun), set()).add((haber["id"], konu))
    return gonderiler


def son_gonderi_yakin(zaman_, simdi: datetime, saat) -> bool:
    """Son gönderi `saat` saatten yeni mi? (Aynı hesapta art arda video basmayı önler.)"""
    if isinstance(saat, bool) or not isinstance(saat, (int, float)) or saat <= 0:
        return False
    dt = sk.zaman(zaman_) if zaman_ else None
    return bool(dt and timedelta(0) <= simdi - dt < timedelta(hours=float(saat)))


def dil_sirasi(ayar, kuyruk, kayit, simdi, hesap, platform, uyeler, son_dil) -> list[str]:
    """Hesabın bu çalışmada deneyeceği içerik dilleri, sırayla.
    1) çıkışa yakın GTA VI önceliği bekleyen diller öne; 2) ana dil ile yabancı diller dönüşümlü (son gönderi ana dilse
    yabancı önce, değilse ana dil önce); 3) yabancılar kendi içinde en uzun süredir gönderisi olmayandan başlar."""
    yabanci_sira = [d for d in (ayar.get("hesap_dil_sirasi") or DILLER) if d in uyeler and d != hesap]
    yabanci_sira += [d for d in DILLER if d in uyeler and d != hesap and d not in yabanci_sira]
    en_son = {}
    for k, v in kayit.items():
        p = k.split("|")
        if len(p) == 4 and kayit_hesabi(k, v) == hesap and _sayilir(v) and p[2] == platform:
            d = v.get("dil") or p[1]
            en_son[d] = max(en_son.get(d, ""), sk.kayit_zamani(v))
    yabanci = sorted(yabanci_sira, key=lambda d: (en_son.get(d, ""), yabanci_sira.index(d)))
    ana = [hesap] if hesap in uyeler else []
    sira = (yabanci + ana) if son_dil == hesap else (ana + yabanci)
    gta = [d for d in sira if sk.gta_bekliyor(kuyruk, d, platform, kayit, simdi)]
    return gta + [d for d in sira if d not in gta]


def sirlari_oku(ortam=None) -> dict:
    ortam = os.environ if ortam is None else ortam
    tum = {}
    ham = ortam.get("SOSYAL_SIRLAR")
    if ham:
        try:
            tum.update({k: v for k, v in json.loads(ham).items() if isinstance(v, str)})
        except json.JSONDecodeError:
            print("Uyarı: SOSYAL_SIRLAR okunamadı.")
    for k, v in ortam.items():
        if k.startswith(("X_", "REDDIT_", "IG_", "YT_")):
            tum.setdefault(k, v)
    return tum


def hesap_sirri(tum, platform, dil):
    on = f"{ONEK_SIR[platform]}_{dil.upper()}_"
    sir = {a: (tum.get(on + a) or "").strip() for a in GEREKEN[platform]}
    return sir if all(sir.values()) else None


def hesap_coz(ayar, tum, platform, dil):
    """İçerik dilinin yayınlanacağı hesap -> (hesap dili, anahtarlar | None).
    Dilin kendi anahtarları varsa kendi hesabı; yoksa ayardaki `hesap_esleme.<platform>.<dil>` ortak hesabı
    (ileride bir dile ayrı hesap açılıp anahtarları girilirse o dil kendiliğinden kendi hesabına döner)."""
    sir = hesap_sirri(tum, platform, dil)
    if sir:
        return dil, sir
    hesap = (((ayar or {}).get("hesap_esleme") or {}).get(platform) or {}).get(dil) or dil
    return hesap, hesap_sirri(tum, platform, hesap)


def eksik_sirlar(tum, platform, dil) -> list[str]:
    """Hesabın eksik ortam değişkeni adları (yalnız ad; değer yok)."""
    on = f"{ONEK_SIR[platform]}_{dil.upper()}_"
    return [on + a for a in GEREKEN[platform] if not (tum.get(on + a) or "").strip()]


def video_hakki(x: dict, ayar: dict, bicim: str | None = None) -> bool:
    """Reels/Shorts yalnız hype puanı biçimin eşiğine ulaşan haberde; puanı olmayan eski haberde manifestte video yeter."""
    hype = (x.get("otomasyon") or {}).get("hype")
    if hype is None:
        return True
    esik = video_esigi(ayar, bicim)
    return type(hype) is int and hype >= esik


def videosuz_karar(x: dict, ayar: dict, simdi: datetime) -> str:
    """Videosu hazır olmayan Reels'lik haber Instagram'da ne yapar (Cio, 2026-12-25)?
    "çıkmaz": video başlangıcından (video.gemini.baslangic) önce eklendi, videosu hiç yapılmayacak; görseli de arşivi de
    çıkmaz. Başlangıçta zaten paylaşım yaşını geçmiş haber bekletilenlerden değildir, arşivden eskisi gibi çıkar.
    "görsel": yeni haberin videosu VIDEO_BEKLEME içinde gelmedi. "bekle": video hâlâ beklenir."""
    baslangic = sk.zaman(((ayar.get("video") or {}).get("gemini") or {}).get("baslangic"))
    try:
        gun = date.fromisoformat(str(x.get("tarih", "")))
    except ValueError:
        return "bekle"
    if baslangic is None:
        return "bekle"
    if not sk.baslangictan_sonra(x, baslangic):
        yas = (baslangic.astimezone(ISTANBUL).date() - gun).days
        return "çıkmaz" if yas <= ayar.get("en_eski_gun", 3) else "bekle"
    return "görsel" if simdi - sk.eklenme_ani(x) >= VIDEO_BEKLEME else "bekle"


def paylasim_linki(dil, x, platform) -> str:
    q = urllib.parse.urlencode({"utm_source": platform, "utm_medium": "social", "utm_campaign": "oyun-haberleri"})
    return sayfa_adresi(dil, x) + f"?{q}"


def sayfa_adresi(dil, x):
    return f"{SITE}/" + x.get("sayfalar", {}).get(dil, f"{KLASOR[dil]}/{x['id']}.html")


# ---------------------------------------------------------------- yarım kalan paylaşımları uzlaştır
def _tamamla(rec: dict, sonuc: dict, simdi: datetime) -> None:
    rec.update(durum="tamam", zaman=simdi.isoformat(timespec="seconds"), **sonuc)


def uzlastir(ag, kayit, tum, ayar, manifest_yolu, kaydet, simdi, klip_yolu=None, engel=None, engel_yolu=None,
             cikti=print, buyuk=_OKU, hold_komixi=False) -> list:
    """Önceki çalışmadan kalan "niyet" kayıtlarını platformdan sorgulayıp tamamlar ya da elle_bak yapar.
    Hiçbir koşulda yeniden paylaşım denemez (yalnız zaten yaratılmış kapsayıcı/oturum devam ettirilir)."""
    mesajlar = []
    buyuk = _buyuk_durum() if buyuk is _OKU else buyuk
    for k, rec in list(kayit.items()):
        if hold_komixi and rec.get("sosyal_tur") in KLIP_TURLERI:continue
        if buyuk and rec.get("durum") == "sahipsiz" and isinstance(rec.get("sahipsiz_kaydi"), dict) and klip_yolu is not None:
            if ks.sahipsiz_yaz(klip_yolu, rec["id"], rec["sahipsiz_kaydi"]):
                rec.pop("sahipsiz_kaydi")
                kaydet()
        if buyuk is None and rec.get("sosyal_tur") == "klip":
            continue  # v4 B01: anahtar belirsiz; yarım klip oturumuna ne bayt gider ne sorgu yapılır, kayıt da temizlenmez
        if (buyuk and rec.get("sosyal_tur") == "klip" and rec.get("platform") == "youtube"
                and not rec.get("panel_komut")):
            # v4 (anahtar açık): büyük hattın kendi gizli YouTube kaydı. Ana dalın temizliği buna uygulanmaz.
            if rec.get("durum") != "niyet":
                if (rec.get("temizlik_adayi") is True and not rec.get("temizlik_kaniti")
                        and _buyuk_durum() is True
                        and komixi_temizlik_dogrula(ag, hesap_sirri(tum, "youtube", KLIP_HESABI), rec, simdi)):
                    kaydet()
                continue
            if _buyuk_durum() is not True:
                continue  # F3-06: the run snapshot picks the mode; touching a half-open session also needs a live ON
            # v4 X5: yarım oturuma asla bayt gönderilmez; karar okuyucunundur (bırak / bağla / sahipsiz / bekle).
            bekleyen = rec.get("bekleyen_url")   # B08: yüklemesi bitmiş, bağlantısı yazılamamış; oturum yeniden sorgulanmaz
            durum, s = ({"durum": "tamam", "url": bekleyen}, None) if isinstance(bekleyen, str) else _yt_oturum(ag, rec)
            if isinstance(durum,dict) and durum.get("durum")=="tamam":
                match=re.fullmatch(r"https://www.youtube.com/shorts/([A-Za-z0-9_-]{11})",str(durum.get("url") or ""))
                vid=(s or {}).get("kimlik") or (match.group(1) if match else None)
                if not match or vid != match.group(1) or not yt_private_owner_verified(
                        ag, hesap_sirri(tum,"youtube",KLIP_HESABI), rec,vid,simdi):
                    # Keep exact existing intent and URL for later status reads, never create another upload.
                    if match: rec["bekleyen_url"]=durum["url"]; kaydet()
                    continue
            e = buyuk_eylem(klip_yolu, rec.get("id"), rec, durum)
            if e.tur == "BIRAK":
                rec.update(durum="birakildi", **{"not": e.neden})
                kaydet()
            elif e.tur == "BAGLA":
                bagli, uyari = _buyuk_bagla(klip_yolu, rec, e.url, simdi)
                if bagli:
                    kimlik=(s or {}).get("kimlik")
                    if not kimlik:
                        match=re.fullmatch(r"https://www.youtube.com/shorts/([A-Za-z0-9_-]{11})",str(e.url or ""))
                        kimlik=match.group(1) if match else None
                    _tamamla(rec, {"kimlik": kimlik, "url": e.url}, simdi)
                elif uyari:
                    mesajlar.append(uyari)
                kaydet()
            elif e.tur == "SAHIPSIZ":
                mesajlar.append(_sahipsiz(klip_yolu, rec, e, simdi))
                kaydet()
            continue
        if _private_pending(rec):
            # OFF or unknown mode does not erase protected recovery metadata or legacy raw handles.
            # Unresolved old private rows stay held until authoritative reconciliation.
            continue
        if (rec.get("panel_komut") or rec.get("sosyal_tur") in KLIP_TURLERI
                or str(rec.get("id", "")).startswith("kesit-") or rec.get("gizli")
                or rec.get("hesap", rec.get("dil")) == KLIP_HESABI or "|klip|" in k):
            # No private upload, retry, container publication or resumable PUT from a prior run.
            for field in ("oturum", "medya_url", "kapsayici", "boyut", "metin", "hata", "error"):
                if field in rec:
                    rec.pop(field)
                    kaydet()
            if rec.get("durum") == "niyet":
                rec.update(durum="elle_bak", asama="belirsiz")
                rec["not"] = "Yarım kalan işlem var. Hesabı ve onaylanan sürümü kontrol edin."
                kaydet()
                mesajlar.append("Yarım kalan klip yayını için hesabı kontrol edin.")
            continue
        if rec.get("durum") != "niyet":
            continue
        platform, bicim, dil = rec.get("platform"), rec.get("bicim"), rec.get("dil")
        sir = hesap_sirri(tum, platform, kayit_hesabi(k, rec)) if platform in ONEK_SIR else None

        def elle(neden):
            rec.update(durum="elle_bak", **{"not": neden})
            kaydet()
            mesajlar.append(f"ELLE BAK {k}: {neden}")

        if platform == "instagram" and rec.get("kapsayici"):
            if not sir:
                continue
            ek = f"instagram|{kayit_hesabi(k, rec)}"
            if engel is not None and engel_molada_mi(engel, ek, simdi):
                continue  # mola sürerken platforma hiç gidilmez; kayıt "niyet" olarak bekler
            surum = ayar.get("instagram_api_surumu", "v27.0")
            try:
                kod = ig_durum(ag, sir, surum, rec["kapsayici"])
                if kod == "PUBLISHED":
                    _tamamla(rec, {"kimlik": None, "url": None, "not": "kapsayıcı PUBLISHED çıktı; kimlik bilinmiyor"}, simdi)
                elif kod == "FINISHED":
                    _tamamla(rec, ig_yayimla(ag, sir, surum, rec["kapsayici"]), simdi)
                elif kod in ("ERROR", "EXPIRED"):
                    if rec.get("engel"):
                        # 2026-11-24 ölçümü (MOUSE): Instagram media_publish 2207051 döndürse de gönderiyi yayımlayıp
                        # 6-12 saat sonra kapsayıcıyı EXPIRED/ERROR gösterebiliyor. Kayıt silinirse aynı haber ikinci
                        # kez atılır! Tekrarı önlemek için kapatılır; asla yeniden denenmez.
                        _tamamla(rec, {"kimlik": None, "url": None,
                                       "not": f"Instagram engeli sonrası kapsayıcı {kod}; yayımlanmış olabileceğinden yeniden denenmedi"}, simdi)
                        rec.pop("engel", None)
                        kaydet()
                        cikti(f"::warning::Instagram kapsayıcı {kod} ({rec.get('id')}): engelde yayımlanmış olabileceğinden yeniden denenmedi")
                    else:
                        elle(f"Instagram kapsayıcı {kod}; yayımlanmadı, kontrol edip gerekirse kaydı silin")
                    continue
                else:
                    ilk = datetime.fromisoformat(rec["niyet_zamani"])
                    if simdi - ilk > timedelta(hours=24):
                        elle("Instagram kapsayıcı 24 saatten uzun işleniyor")
                    continue
            except PaylasimHatasi as h:
                if engel is not None and engel_yolu is not None and meta_engel_mi(str(h)):
                    saat = engel_mola_ver(engel, engel_yolu, ek, simdi, str(h))
                    cikti(f"::warning::Instagram engeli sürüyor; {saat} saat mola verildi, gönderi bekliyor ({rec.get('id')})")
                else:
                    mesajlar.append(f"Uzlaştırma bekliyor {k}: {h}")
                continue
            rec.pop("engel", None)
            kaydet()
            if engel is not None and engel_yolu is not None and engel.pop(ek, None) is not None:
                engel_yaz(engel_yolu, engel)
            if bicim == "reel" and rec.get("url"):
                video_baglanti_yaz(manifest_yolu, klip_yolu, rec.get("sosyal_tur"), rec["id"], rec.get('icerik_dili', dil), "instagram", rec["url"])
        elif platform == "youtube" and rec.get("oturum") and rec.get("boyut"):
            try:
                klip_mi = rec.get("sosyal_tur") in KLIP_TURLERI
                if rec.get("medya_url"):
                    video = {"mp4_1080": rec["medya_url"]}  # panelden yüklenen kesit: kendi genel medya adresi
                elif klip_mi:
                    video = ks.bul(ks.yukle(klip_yolu), rec["id"])
                else:
                    video = vs.bul(vs.yukle(manifest_yolu), rec["id"], dil)
                durum, s = yt_oturum_sorgu(ag, rec["oturum"], rec["boyut"])
                if durum == "surmekte":
                    if not video:
                        elle("YouTube yüklemesi yarım ama video manifestte yok")
                        continue
                    bayt = ag.indir(ig_video_adresi(video), MAX_DERLEME_BAYT) if rec.get("sosyal_tur") == "derleme" else ag.indir(ig_video_adresi(video))
                    if str(rec.get("id", "")).startswith("kesit-"):
                        # Eski defterlerde SHA alanı yok: yalnız hash adlı URL'den geri kazanılır.
                        es = re.search(r"/kesit-([0-9a-f]{64})\.mp4$", urllib.parse.urlsplit(ig_video_adresi(video)).path)
                        sha = rec.get("video_sha256") or (es.group(1) if es else None)
                        if not sha or hashlib.sha256(bayt).hexdigest() != sha:
                            elle("YouTube yüklemesi yarım ve video onaylanan sürümle aynı değil; panelden kontrol et")
                            continue
                    if len(bayt) != rec["boyut"]:
                        elle("YouTube yüklemesi yarım ve video dosyası değişmiş")
                        continue
                    s = yt_yukle(ag, rec["oturum"], bayt, s)
                s = yt_url_duzelt(s, rec.get("sosyal_tur"))
            except PaylasimHatasi as h:
                if "HTTP 404" in str(h) or "HTTP 410" in str(h):
                    elle("YouTube yükleme oturumu bulunamadı (süresi dolmuş olabilir); YouTube Studio'da kontrol edin")
                else:
                    mesajlar.append(f"Uzlaştırma bekliyor {k}: {h}")
                continue
            _tamamla(rec, s, simdi)
            kaydet()
            video_baglanti_yaz(manifest_yolu, klip_yolu, rec.get("sosyal_tur"), rec["id"], dil, "youtube", s["url"])
        else:
            elle("yanıt kaybolmuş olabilir ve platformdan doğrulanamıyor; platformda gönderiye bakın, yoksa kaydı silin")
    return mesajlar


# ---------------------------------------------------------------- akış
def _tek_gonderici(fn):
    @functools.wraps(fn)
    def calis(*args, **kwargs):
        # F3-07: the switch is read once; the whole run (and its lock decision) uses this one snapshot.
        # F3-06: an unreadable switch (None) holds clips only; news still goes out, under the sender lock.
        durum = kwargs["buyuk_anlik"] = _buyuk_durum()
        if durum is False or kwargs.get("dry_run"):
            return fn(*args, **kwargs)
        # OS lock survives the entire upload/reconciliation; process death releases it.
        # A recovering sender can never take an upload from a live owner.
        yol = pathlib.Path(str(kwargs["kayit_yolu"]) + ".gonderici.lock")
        try:
            with bm_depo.kilit(yol, 0.05):
                if kwargs.get("local_authority") is None:return fn(*args, **kwargs)
                # Attestation only during this actual process-held exclusive sender lock.
                live=[True]
                kwargs["local_lease"]=lambda: live[0]
                try:return fn(*args, **kwargs)
                finally:live[0]=False
        except bm_depo.KilitAlinamadi:
            return 0, ["gonderici halen etkin; kurtarma bekliyor"], []
    return calis


@_tek_gonderici
def calistir(ayar: dict, veri: list, *, kayit_yolu: pathlib.Path, manifest_yolu: pathlib.Path, tum: dict, ag, dry_run: bool,
            bugun: date, simdi: datetime, cikti=print, anahtarsiz_goster: bool = False,
            kuyruk=None, bellek=None, secildi=None, klip_yolu=None, gizli_yuklenen: list | None = None,
            klip_yalniz: set | None = None, buyuk_anlik=None, zamanlanmis=False, local_authority=None, local_publisher=None, local_activation=None, local_lease=None,local_final_only=None) -> tuple[int, list, list]:
    ham = json.loads(kayit_yolu.read_text(encoding="utf-8")) if kayit_yolu.exists() else {}
    kayit, goc = kayit_goc(ham, veri) if bellek is None else (bellek, False)
    # Kütüphane çağıran eski istemciler yalnız verdikleri haberleri işler.
    # CLI ve derleyici ortak kuyruk üreticisini açıkça kullanır.
    kuyruk = kuyruk if kuyruk is not None else sk.adaylar(veri, kayit_yolu.parent.parent, ayar, bugun, simdi)
    manifest = vs.yukle(manifest_yolu)
    # Klip/derleme: Cio'nun onayladığı ve medya sunucusuna yüklenmiş olanlar yalnız AYRI klip hesabına gider
    # (YT_KLIP_* / IG_KLIP_*); onay/yükleme olmadıkça aday çıkmaz. Haber hesapları klip görmez.
    klip_yolu = pathlib.Path(klip_yolu) if klip_yolu else kayit_yolu.parent.parent / "data" / "klipler.json"
    klip_hatalari = []
    buyuk = buyuk_anlik                             # `_tek_gonderici`in tek okuması (F3-07)
    if buyuk is None and not dry_run:
        klip_hatalari.append("buyuk model anahtari okunamadi; gonderim bekliyor")
    klip_manifest = _klip_yukle(klip_yolu, klip_hatalari)
    # No live authority in the legacy scheduler (ana dal 5f1590a48d). Gerçek turda aday yalnız büyük hat açıkken çıkar;
    # o zaman da aşağıda yalnız okuyucunun YENI_NIYET verdiği klip gizli YouTube'a gider.
    klipler = ks.adaylar(klip_manifest, ayar) if (dry_run or buyuk) else []
    kayar = klip_ayari(ayar)
    sender_mode, sender_epoch=local_origin.sender_mode(ayar)
    if sender_mode!="hosted" and local_authority is None:klipler=[]
    if local_authority is not None:
        if not isinstance(local_authority,local_private.LocalAuthority) or dry_run or not buyuk or goc or sender_mode!="windows-local" or sender_epoch!=local_authority.epoch or not isinstance(local_publisher,local_origin.OriginPublisher) or local_publisher.authority!=local_authority:
            raise PaylasimHatasi("local origin authority unavailable")
        if not callable(local_lease) or local_lease() is not True or not isinstance(local_activation,dict):
            raise PaylasimHatasi("local activation or exclusive lease missing")
        from komixi_sender_attestation import _key
        _key(local_activation) # protected pin/expiry and exact existing signer BEFORE any send
        from klip_coverage import is_reserved_recovery_id
        if is_reserved_recovery_id(local_authority.candidate_id)!=(local_final_only is not None):raise PaylasimHatasi("reserved recovery requires exact final-only context")
        local_publisher.verify()
        yps.require_local_owner_storage()
        kuyruk=[] # never send unrelated news from this local sender
        if not isinstance(local_authority,local_private.LocalAuthority) or not local_authority.valid(local_authority.candidate_id) or not zamanlanmis:
            raise PaylasimHatasi("local exclusive private authority invalid")
        klipler=[x for x in klipler if x.get("id")==local_authority.candidate_id]
    if zamanlanmis:
        # The scheduled v4 sender uses the locked switch snapshot and private limits for every approved clip.
        # Legacy automation remains retired. Explicit ID filters (including an empty set) retain their meaning.
        klipler = [{**x, "otomatik_gizli": True} for x in klipler if buyuk and x["sosyal_tur"] == "klip"]
        if buyuk:
            kayar["otomatik_gizli"] = True
    elif klip_yalniz is not None:
        klipler = [{**x, "otomatik_gizli": False} for x in klipler if x["id"] in klip_yalniz]
    gun = simdi.strftime("%Y-%m-%d")
    hatalar, atlanan, gonderilen = klip_hatalari, [], 0
    # Platform engeli molası (sosyal/engel.json): denemede okunmaz/yazılmaz, yalnız gerçek turda geçerlidir.
    engel_yolu = kayit_yolu.parent / "engel.json"
    engel = {} if dry_run else engel_oku(engel_yolu)

    onceki_kayit = copy.deepcopy(kayit)
    def kaydet():
        if not dry_run:
            if buyuk is False:
                kayit_yaz(kayit_yolu, kayit)
            else:
                with bm_depo.kilit(bm_depo.kilit_yolu(kayit_yolu), SAHIPLIK_BEKLE_SN):
                    taze = json.loads(kayit_yolu.read_text(encoding="utf-8")) if kayit_yolu.exists() else {}
                    for ad in set(onceki_kayit) | set(kayit):
                        if onceki_kayit.get(ad) == kayit.get(ad):
                            continue
                        if taze.get(ad) not in (onceki_kayit.get(ad), kayit.get(ad)):
                            raise PaylasimHatasi("kayit sahipligi degisti")
                        if ad in kayit:
                            taze[ad] = kayit[ad]
                        else:
                            taze.pop(ad, None)
                    kayit_yaz(kayit_yolu, taze)
                    kayit.update(taze)
                    onceki_kayit.clear()
                    onceki_kayit.update(copy.deepcopy(kayit))

    if goc:
        kaydet()
    if not dry_run:
        onceki = {k for k, r in kayit.items() if r.get('durum') == 'niyet'}
        if local_authority is None:
            hatalar += uzlastir(ag, kayit, tum, ayar, manifest_yolu, kaydet, simdi, klip_yolu, engel, engel_yolu, cikti,
                                buyuk=buyuk,hold_komixi=sender_mode!="hosted")
        manifest = vs.yukle(manifest_yolu)
        klip_manifest = _klip_yukle(klip_yolu, [] if klip_hatalari else hatalar)
    else:
        onceki = set()
    kullanilan = {(kayit_hesabi(k, kayit[k]), k.split('|')[2]) for k in onceki if k in kayit and kayit[k].get('durum') == 'tamam'}
    esik = video_esigi(ayar)
    video_kuyrugu = sorted(kuyruk, key=lambda x: (panel_komut.panel_onceligi(x), sk.video_hype(x, esik), x.get("tarih", "")),
                           reverse=True)  # panelin "öne al / sona at" düzeltmesi önce gelir
    takma, oyun_gonderileri = {}, {}
    if sk.oyun_bekleme_saati(ayar, "") or sk.oyun_bekleme_saati(ayar, sk.GTA_ID):
        takma = takma_adlar(kayit_yolu.parent.parent)
        oyun_gonderileri = yakin_oyun_gonderileri(kayit, veri, ayar, simdi, takma)

    def oyun_engelli(x, hesap, platform) -> bool:
        """Aynı oyunun BAŞKA bir haberi bu hesap/platformda yakın zamanda video olarak çıktı mı?"""
        oncekiler = oyun_gonderileri.get((hesap, platform, sk.haber_oyunu(x, takma)), ())
        return any(hid != x["id"] and konu != konu_veya_id(x) for hid, konu in oncekiler)

    ortak_bicim = tuple(ayar.get("ortak_hesap_bicimleri") or BICIMLER)
    hesap_hatasi: set = set()
    for platform, bicim, ad in HEDEFLER:
        # Hesap başına grup: kendi anahtarı olan dil kendi hesabına, olmayan dil ayardaki ortak hesaba gider.
        gruplar: dict[str, list[str]] = {}
        for dil in DILLER:
            if not ayar["hesaplar"].get(dil, {}).get(ad):
                continue
            hesap, sir = hesap_coz(ayar, tum, platform, dil)
            if hesap != dil and bicim not in ortak_bicim:
                continue  # başka dilin hesabından yalnız ayarda izinli biçimler (Reels/Shorts) çıkar
            if not sir and not (dry_run and anahtarsiz_goster):
                atlanan.append(f"{ad}/{dil}")
                if dry_run:
                    cikti(f"[DENEME] {ad}/{dil}: anahtar yok, atlandı ({', '.join(eksik_sirlar(tum, platform, hesap))})")
                continue
            gruplar.setdefault(hesap, []).append(dil)
        if gruplar and bicim in ("reel", "short") and sessiz_saat_mi(ayar, simdi.hour):
            cikti(f"{ad}: sessiz saat (UTC {simdi.hour}), Reels/Shorts bu çalışmada yayınlanmaz; sıradaki çalışmaya kalır")
            continue  # niyet kaydı yazılmaz
        # Tercih saat penceresi (Türkiye saati): dışındaki aday bekler; son dakika (GTA VI / hype >= ACIL_HYPE) çıkar.
        pencere = tercih_saat_icinde_mi(ayar, ad, istanbul_saati(simdi))
        if gruplar and bicim in ("reel", "short") and not pencere:
            cikti(f"{ad}: tercih saat penceresi dışında (Türkiye {istanbul_saati(simdi)}:00), adaylar sıradaki çalışmaya kalır "
                  f"(GTA VI ve hype >= {ACIL_HYPE} haberi hariç)")
        for hesap, uyeler in gruplar.items():
            sir = hesap_sirri(tum, platform, hesap)
            if (hesap, platform) in kullanilan:
                continue
            mola = engel_molada_mi(engel, f"{platform}|{hesap}", simdi)
            if mola:
                cikti(f"{ad}/{hesap}: platform engeli molası ({mola} zamanına kadar), bu çalışmada denenmez")
                continue
            sinir = (ayar.get("gunluk_en_fazla") or {}).get(ad, VARSAYILAN_SINIR[ad])
            hak = min(1, ayar.get("calisma_basina_en_fazla", 1), sinir - bugunku_sayi(kayit, ad, hesap, gun))
            if hak <= 0:
                continue
            ortak = any(d != hesap for d in uyeler)
            en_az = int((ayar.get("ana_dil_en_az") or {}).get(ad, 0)) if ortak and hesap in uyeler else 0
            son_z, son_d, son_konu = son_gonderi(kayit, hesap, ad)
            if platform == "instagram" and ayar.get("instagram_en_az_ara_saat"):
                son_ig = son_platform_gonderisi(kayit, hesap, "instagram")
                if son_gonderi_yakin(son_ig, simdi, ayar.get("instagram_en_az_ara_saat")):
                    cikti(f"{ad}/{hesap}: son Instagram gönderisinden bu yana {ayar['instagram_en_az_ara_saat']} saat dolmadı, sıradaki çalışmaya kalır")
                    continue
            if bicim in ("reel", "short") and son_gonderi_yakin(son_z, simdi, ayar.get("video_en_az_ara_saat")):
                cikti(f"{ad}/{hesap}: son videodan bu yana {ayar['video_en_az_ara_saat']} saat dolmadı, sıradaki çalışmaya kalır")
                continue
            yasak_konu = son_konu if ortak and ayni_konu_yakin(son_z, simdi, ayar) else None
            # Haber dışı (dolgu) içeriğin hesap başına günlük payı; ayarda yoksa sınır uygulanmaz.
            hd_sinir = (ayar.get("haber_disi_gunluk_en_fazla") or {}).get(ad)
            haber_disi_doldu = (hd_sinir is not None and
                                bugunku_tur_sayisi(kayit, ad, hesap, gun, HABER_DISI_TURLER) >= int(hd_sinir))

            def adaylari(dil, hesap=hesap, platform=platform, bicim=bicim, yasak_konu=yasak_konu, ad=ad, uyeler=uyeler,
                         haber_disi_doldu=haber_disi_doldu, pencere=pencere):
                icerik_dili = ig_icerik_dilleri(dil, ayar)[0] if platform == 'instagram' else dil
                global_ig = platform == 'instagram' and bool(ayar['hesaplar'][dil].get('instagram_icerik'))
                ig_tek = platform == 'instagram' and bool(ayar.get('instagram_tek_gonderi'))
                ig_haber_reel = (platform == 'instagram' and bicim == 'gorsel'
                                 and bool(ayar.get('instagram_haber_yalniz_reel'))
                                 and bool(ayar['hesaplar'].get(dil, {}).get('instagram_reel')))
                aday_kuyrugu = kuyruk if bicim == "gorsel" else video_kuyrugu
                for x in sk.oncelikli(aday_kuyrugu, dil, platform, kayit, simdi):
                    if x.get('sosyal_tur') in KLIP_TURLERI:
                        continue  # klip/derleme haber hesaplarına gitmez; ayrı klip hesabı geçişinde işlenir
                    if not sk.uygun(x, dil, platform, kayit, simdi):
                        continue
                    if bicim != "gorsel" and not pencere and not acil_haber_mi(x):
                        continue  # tercih saat penceresi dışında: aday sıradaki çalışmaya kalır (son dakika hariç)
                    if x.get('sosyal_tur', 'haber') != 'haber' and haber_disi_doldu:
                        continue  # dolgu içerik (rehber, arşiv, takvim, fırsat) günlük payını doldurdu; haberler sınırsız sürer
                    if icerik_dili not in x.get('diller', {}):
                        continue  # Ana içerik dilinden hesap diline düşülmez.
                    k = anahtar(x, dil, platform, bicim)
                    if k in kayit:
                        continue
                    if ig_tek and hesapta_konu_var_mi(kayit, hesap, 'instagram', x):
                        continue  # Aynı haber Instagram'da (görsel veya Reels) ikinci kez paylaşılmaz.
                    if (ig_haber_reel and x.get('sosyal_tur', 'haber') in ('haber', 'arsiv')
                            and video_hakki(x, ayar, "reel")):
                        # Hazır videosu olan haber Reels'ini bekler; videosuz kalanın kararı videosuz_karar'da.
                        karar = "bekle" if vs.bul(manifest, x["id"], icerik_dili) else videosuz_karar(x, ayar, simdi)
                        if karar == "çıkmaz":
                            continue
                        if karar == "bekle" and x.get('sosyal_tur', 'haber') == 'haber' and not oyun_engelli(x, hesap, platform):
                            continue  # Video adayı haber statik görsel kart olarak atılmaz; videosu hazır olunca Reels çıkar.
                            # Aynı oyun aralığına takılan haberin Reels'i çıkmayacağı için o haber görselini alır.
                    if global_ig and any(p.split('|')[1:3] == [dil, platform] and
                                         (p.split('|')[0] == konu_veya_id(x) or
                                          (x.get('sosyal_tur', 'haber') in ('haber', 'arsiv') and
                                           (p.split('|')[0] == x['id'] or r.get('id') == x['id'])))
                                         for p, r in kayit.items()):
                        continue  # Eski TR gönderisi başka dil/biçimle yeniden paylaşılmaz.
                    if yasak_konu and konu_veya_id(x) == yasak_konu:
                        continue  # aynı haberin başka dil sürümü art arda gitmez; araya başka içerik girer
                    video = None
                    if bicim != "gorsel":
                        if not video_hakki(x, ayar, bicim):
                            continue  # hype puanı eşiğin altında: bu haber yalnız görsel gönderi alır
                        video = vs.bul(manifest, x["id"], icerik_dili)
                        if not video:
                            continue  # bu haber/dil için video henüz yok
                        if video.get("instagram" if bicim == "reel" else "youtube"):
                            continue  # manifest bu videonun bu platforma çıktığını söylüyor
                        if oyun_engelli(x, hesap, platform):
                            continue  # aynı oyunun başka haberi yakın zamanda çıktı; aday sonraki çalışmaya kalır
                    yield x, k, video, icerik_dili

            toplam = bugunku_sayi(kayit, ad, hesap, gun)
            serbest_saat = int(ayar.get("ana_dil_payi_serbest_saat", 24))
            for dil in dil_sirasi(ayar, kuyruk, kayit, simdi, hesap, platform, uyeler, son_d):
                if hak <= 0 or (hesap, ad) in hesap_hatasi:
                    break
                if dil != hesap and en_az:
                    eksik = max(0, en_az - bugunku_dil_sayisi(kayit, ad, hesap, hesap, gun))
                    if eksik and sinir - toplam - eksik <= 0 and (simdi.hour < serbest_saat or next(adaylari(hesap), None) is not None):
                        continue  # kalan haklar o günkü ana dil payına ayrılmış (serbest saatten sonra yalnız ana dilde aday varsa)
                for x, k, video, icerik_dili in adaylari(dil):
                    if hak <= 0:
                        break
                    link = paylasim_linki(icerik_dili, x, platform)
                    sayfa = sayfa_adresi(icerik_dili, x)
                    if dry_run:
                        cikti(f"\n[DENEME] {ad}/{dil}  {x['id']}" + (f"  (hesap: {hesap})" if hesap != dil else "")
                              + ("" if sir else "  (hesap şifresi yok, gerçekte atlanır)"))
                        if platform == "x":
                            cikti(x_metin(dil, x, link, ayar.get("x_baglanti", "gonderide")))
                        elif platform == "reddit":
                            cikti(f"başlık: {x['diller'][dil]['baslik']}\nbağlantı: {link}")
                        elif bicim == "reel":
                            cikti(f"video: {ig_video_adresi(video)}\nkapak: {video['kapak']}\n{ig_aciklama(dil, x, ayar)}")
                        elif bicim == "short":
                            g = yt_govde(dil, x, link, ayar)
                            cikti('yerelleştirme gövdesi: ' + json.dumps(g, ensure_ascii=False, sort_keys=True))
                            cikti(f"video: {ig_video_adresi(video)}\nbaşlık: {g['snippet']['title']}\ngizlilik: {g['status']['privacyStatus']}\n{g['snippet']['description']}")
                        else:
                            cikti(f"görsel: {SITE}/{kart_ad(x['id'], icerik_dili, 'ig')}\n{ig_aciklama(dil, x, ayar)}")
                        rec = {"id": x['id'], "sosyal_tur": x.get('sosyal_tur', 'haber'), "dil": dil,
                               "platform": platform, "bicim": bicim, "durum": "tamam", "zaman": simdi.isoformat()}
                        if hesap != dil:
                            rec['hesap'] = hesap
                        if platform == 'instagram':
                            rec['icerik_dili'] = icerik_dili
                        kayit[k] = rec
                        kullanilan.add((hesap, platform))
                        if secildi:
                            secildi(k, rec)
                        hak -= 1
                        toplam += 1
                        continue
                    if not ag.yayinda_mi(sayfa):
                        cikti(f"Bekliyor (sayfa henüz yayında değil): {sayfa}")
                        continue
                    rec = {"id": x["id"], "dil": dil, "platform": platform, "bicim": bicim, "durum": "niyet",
                           "sosyal_tur": x.get('sosyal_tur', 'haber'),
                           "niyet_zamani": simdi.isoformat(timespec="seconds")}
                    if hesap != dil:
                        rec['hesap'] = hesap
                    if platform == 'instagram':
                        rec['icerik_dili'] = icerik_dili
                    kayit[k] = rec
                    kullanilan.add((hesap, platform))
                    kaydet()  # çağrıdan ÖNCE: çökse bile bir sonraki çalışma çift paylaşmaz

                    def ara(rec=rec, **alan):
                        rec.update(alan)
                        kaydet()
                    try:
                        if platform == "x":
                            sonuc = x_paylas(ag, sir, dil, x, link, ayar.get("x_baglanti", "gonderide"))
                        elif platform == "reddit":
                            sonuc = reddit_paylas(ag, sir, dil, x, link, ayar)
                        elif platform == "instagram":
                            sonuc = ig_paylas(ag, sir, dil, x, ayar, ara, video)
                        else:
                            sonuc = yt_paylas(ag, sir, dil, x, link, ayar, ara, video)
                    except PaylasimHatasi as h:
                        ig_engel = platform == "instagram" and h.kesin and meta_engel_mi(str(h))
                        if ig_engel and rec.get("kapsayici"):
                            # Instagram "engellendi" derken gönderiyi yine de yayımlayabiliyor (2026-11-23, Dawn of War IV):
                            # kayıt silinmez, "niyet" kalır; mola bitince kapsayıcı sorgulanır, yeni gönderi AÇILMAZ.
                            rec["engel"] = True
                            kaydet()
                        elif h.kesin:
                            del kayit[k]  # sunucu açıkça reddetti, yayımlanmadı: sonra yeniden denenir
                            kaydet()
                        if ig_engel:
                            # Platform kısıtı hata DEĞİL: tur kırmızıya düşmez (e-posta yağmaz), mola verilir; gönderi kuyrukta kalır.
                            saat = engel_mola_ver(engel, engel_yolu, f"{platform}|{hesap}", simdi, str(h))
                            cikti(f"::warning::Instagram ({hesap}) paylaşımı platformca engellendi; {saat} saat mola verildi, "
                                  f"gönderi kuyrukta bekliyor ({x['id']}): {str(h)[:300]}")
                        else:
                            hatalar.append(f"{ad}/{dil} {x['id']}: {h}" + ("" if h.kesin else "  [sonuç belirsiz; sonraki çalışmada platformdan sorgulanır]"))
                        hesap_hatasi.add((hesap, ad))
                        break  # bu hesapta sorun var; diğer hesaplara geç
                    _tamamla(rec, sonuc, simdi)
                    kaydet()
                    if engel.pop(f"{platform}|{hesap}", None) is not None:
                        engel_yaz(engel_yolu, engel)  # paylaşım geçti: engel bitti, mola sayacı sıfırlanır
                    if bicim in ("reel", "short") and sonuc.get("url"):
                        video_baglanti_yaz(manifest_yolu, klip_yolu, x.get('sosyal_tur'), x["id"], icerik_dili,
                                           "instagram" if bicim == "reel" else "youtube", sonuc["url"])
                    cikti(f"Paylaşıldı: {ad}/{dil} {x['id']} {sonuc.get('url') or sonuc.get('kimlik')}")
                    gonderilen += 1
                    kullanilan.add((hesap, platform))
                    hak -= 1
                    toplam += 1

    # ---- Klip/derleme: yalnız AYRI klip hesabına (YT_KLIP_* / IG_KLIP_*). Sır yoksa hiçbir yere gitmez.
    # Haber hesaplarının günlük hakkını/sırasını yemez, onlardan etkilenmez ("haber varken haber" klip hesabında yoktur).
    for platform, bicim, ad in HEDEFLER:
        if bicim == "gorsel" or not klipler:
            continue
        if not kayar["platformlar"].get(ad):
            if dry_run:
                cikti(f"[DENEME] {ad}/{KLIP_HESABI}: klip için kapalı (ayarlar.json klip.{'youtube' if platform == 'youtube' else 'instagram'}), atlandı")
            continue
        sir = hesap_sirri(tum, platform, KLIP_HESABI)
        if not sir and not (dry_run and anahtarsiz_goster):
            atlanan.append(f"{ad}/{KLIP_HESABI}")
            if dry_run:
                cikti(f"[DENEME] {ad}/{KLIP_HESABI}: klip hesabı anahtarı yok, klipler HİÇBİR hesaba gitmez "
                      f"({', '.join(eksik_sirlar(tum, platform, KLIP_HESABI))})")
            continue
        # Herkese açık (Cio'nun elle onayladığı) klip: eski kurallar AYNEN (sessiz saat, en az ara, günlük sınır).
        acik_hak = min(1, ayar.get("calisma_basina_en_fazla", 1))
        if (KLIP_HESABI, platform) in kullanilan:
            acik_hak = 0
        elif klip_sessiz_saat_mi(ayar, simdi.hour):
            cikti(f"{ad}/{KLIP_HESABI}: sessiz saat (UTC {simdi.hour}), klip bu çalışmada yayınlanmaz; sıradaki çalışmaya kalır")
            acik_hak = 0
        else:
            son_z, _, _ = son_gonderi(kayit, KLIP_HESABI, ad, gizli_haric=True)
            if son_gonderi_yakin(son_z, simdi, kayar["en_az_ara_saat"]):
                cikti(f"{ad}/{KLIP_HESABI}: son klipten bu yana {kayar['en_az_ara_saat']} saat dolmadı, sıradaki çalışmaya kalır")
                acik_hak = 0
        # Otomatik gizli: yalnız YouTube Shorts/private, sessiz saate takılmaz; kendi alt sınırı ve açık/gizli ortak 2 sınırı var.
        # Ana anahtar kapalıysa bu adaylar hiçbir yere gitmez.
        gizli_hak = 0
        if kayar["otomatik_gizli"] and bicim == "short":
            gizli_hak = max(0, min(kayar["gizli_calisma_basina_en_fazla"], kayar["gizli_gunluk_en_fazla"]
                                   - komixi_gizli_sayisi(kayit, komixi_gun(simdi))))
        if acik_hak <= 0 and gizli_hak <= 0:
            continue
        for x in klipler:
            if (KLIP_HESABI, ad) in hesap_hatasi or (acik_hak <= 0 and gizli_hak <= 0):
                break
            tur = x["sosyal_tur"]
            if (tur == 'klip' and platform == 'youtube'
                    and komixi_bugunku_sayi(kayit, komixi_gun(simdi)) >= kayar["komixi_gunluk_toplam"]):
                cikti(f'Komixi: İstanbul gününde {kayar["komixi_gunluk_toplam"]} Shorts sınırı doldu; kalanlar kuyrukta.')
                continue
            gizli_aday = bool(x.get("otomatik_gizli"))
            if gizli_aday and gizli_hak <= 0:
                continue
            if not gizli_aday and acik_hak <= 0:
                continue
            if tur == "derleme" and platform != "youtube":
                continue  # derleme yalnız YouTube'a (normal video) gider
            if not gizli_aday:
                sinir_k = kayar["derleme_gunluk_en_fazla"] if tur == "derleme" else kayar["gunluk_en_fazla"].get(ad, KLIP_SINIR_VARSAYILAN.get(ad, 2))
                if bugunku_tur_sayisi(kayit, ad, KLIP_HESABI, gun, (tur,), gizli=False) >= sinir_k:
                    continue  # klip/derleme için klip hesabında ayrı günlük sınır (gizliler sayılmaz)
            k = anahtar(x, KLIP_HESABI, platform, bicim)
            niyet = None
            if buyuk is None and tur == "klip":
                continue  # v4 B01: anahtar belirsiz; klip ne eski (açık) ne yeni yoldan gider
            if buyuk and tur == "klip" and not dry_run:
                # v4 X5: yeni gönderime yalnız okuyucu karar verir; yazılacak kimlik de onun verdiği sözlüktür.
                if platform != "youtube" or anahtar(x, KLIP_ICERIK_DILI, platform, bicim) in kayit:
                    continue
                # Any unresolved private intent may already consume today's upload quota.
                # Reconcile it first; never open another session on an uncertain result.
                if local_private.blocks(kayit,x["id"],local_authority,simdi):
                    continue
                e = buyuk_eylem(klip_yolu, x["id"], kayit.get(k), "bilinmiyor")
                if (e.neden in ("tamamlandi", "sahipsiz_kopya") and not kayit[k].get("bekleyen_url")
                        and not (ks.bul(klip_manifest, x["id"]) or {}).get("youtube")):
                    cikti(f"UYARI: {x['id']}: bu dosya daha önce YouTube'a yüklendi ama klipte bağlantısı yok; otomatik onay ikinci "
                          "kopya yüklemez. Yeniden yüklenecekse klibi elle onaylayın.")
                if e.tur != "YENI_NIYET":
                    continue  # B06: aday metni niyetteki onaylı sürüm değilse gönderim ertelenir
                niyet = e.niyet
            elif k in kayit or anahtar(x, KLIP_ICERIK_DILI, platform, bicim) in kayit:
                continue  # eskiden CTRL+A GAME hesabına gitmişse yeniden paylaşılmaz
            video = ks.bul(klip_manifest, x["id"])
            if not video or (_bagli(klip_manifest, x["id"], niyet) if niyet is not None
                             else video.get("instagram" if bicim == "reel" else "youtube")):
                continue
            if (video.get("hesap") or KLIP_HESABI) != KLIP_HESABI:
                continue  # manifest başka bir hesap yazıyorsa klip hesabına gönderilmez (yalnız "klip" ya da boş)
            if (x.get("platformlar") or {}).get("instagram" if bicim == "reel" else "youtube") is False:
                continue  # onay panelinde bu platform kapatılmış
            d = KLIP_ICERIK_DILI
            if dry_run:
                cikti(f"\n[DENEME] {ad}/{KLIP_HESABI}  {x['id']}  (hesap: {KLIP_HESABI})  [{tur}]" + ("  [otomatik gizli]" if gizli_aday else "")
                      + ("" if sir else "  (hesap şifresi yok, gerçekte atlanır)"))
                if bicim == "reel":
                    cikti(f"video: {ig_video_adresi(video)}\nkapak: {video['kapak']}\n{ig_aciklama(d, x, ayar)}")
                else:
                    g = yt_govde(d, x, "", ayar)
                    cikti("klip gövdesi: " + json.dumps(g, ensure_ascii=False, sort_keys=True))
                    cikti(f"video: {ig_video_adresi(video)}\nbaşlık: {g['snippet']['title']}\ngizlilik: {g['status']['privacyStatus']}\n{g['snippet']['description']}")
                rec = {"id": x["id"], "sosyal_tur": tur, "dil": KLIP_HESABI, "hesap": KLIP_HESABI,
                       "platform": platform, "bicim": bicim, "durum": "tamam", "zaman": simdi.isoformat()}
                if gizli_aday:
                    rec["gizli"] = True
                kayit[k] = rec
                if gizli_aday:
                    gizli_hak -= 1
                else:
                    kullanilan.add((KLIP_HESABI, platform))
                    acik_hak -= 1
                if secildi:
                    secildi(k, rec)
                continue
            if niyet is None:
                continue  # ana dal 5f1590a48d: eski zamanlayıcı yolu hiçbir klibi yüklemez (anahtar kapalı = ana dal)
            if local_authority is not None and (not gizli_aday or type(niyet.get("boyut")) is not int or not 0<niyet["boyut"]<=16*1024*1024):
                continue # bounded temporary archive route, no local media fallback
            # v4 X4: gidecek baytlar onaylanan baytlar mı, niyet yazılmadan ve oturum açılmadan önce doğrulanır.
            try:
                bayt = ag.indir(ig_video_adresi(video))
            except PaylasimHatasi as h:
                hatalar.append(f"{ad}/{KLIP_HESABI} {x['id']}: video indirilemedi, gönderilmedi: {h}")
                continue
            if hashlib.sha256(bayt).hexdigest() != niyet["medya_sha256"] or len(bayt) != niyet["boyut"]:
                hatalar.append(f"{ad}/{KLIP_HESABI} {x['id']}: medya sunucusundaki video onaylanan baytlarla aynı değil; gönderilmedi")
                continue
            if buyuk_eylem(klip_yolu, x["id"], kayit.get(k), "bilinmiyor").niyet != niyet or not _aday_onayli(klip_yolu, x, niyet):
                continue  # B06: indirme sırasında onay değişti; oturum açılmaz, sonraki tur yeni sürümle
            rec = {"id": x["id"], "dil": KLIP_HESABI, "hesap": KLIP_HESABI, "platform": platform, "bicim": bicim,
                   "durum": "niyet", "sosyal_tur": tur, "niyet_zamani": simdi.isoformat(timespec="seconds")}
            rec.update(niyet)
            if gizli_aday:
                rec["temizlik_adayi"] = True
            if local_final_only is not None:
                if local_authority is None or x['id']!=local_authority.candidate_id:raise PaylasimHatasi("exact final-only sender authority")
                local_final_only.begin(local_lease)
            if not _sahiplen(kayit_yolu, kayit, [k, anahtar(x, KLIP_ICERIK_DILI, platform, bicim)], rec,local_authority=local_authority,simdi=simdi):
                continue   # B09: aynı onayı başka gönderici aldı (ya da kayıt kilitli/okunamadı); yan etki yok
            kayit[k] = rec
            if not gizli_aday:
                kullanilan.add((KLIP_HESABI, platform))
            kaydet()  # çağrıdan ÖNCE: çökse bile bir sonraki çalışma çift paylaşmaz

            if local_authority is not None:
                local_publisher.claim(rec,simdi)
            def ara(rec=rec, **alan):
                rec.update(alan)
                kaydet()
                if local_authority is not None:local_publisher.update(rec)
            def izin_local():
                if local_authority is not None:local_publisher.confirm(rec)
                return buyuk_eylem(klip_yolu, x["id"], None, "bilinmiyor").niyet == niyet
            try:
                sonuc = yt_paylas(ag, sir, d, {**x, "otomatik_gizli": True}, "", ayar, ara, video, bayt=bayt,
                                  izin=izin_local,
                                  private_required=True, private_intent=rec,expected_channel=local_origin.CHANNEL if local_authority is not None else None,**({"final_only_post":lambda:local_final_only.post(local_lease,local_publisher,rec)} if local_final_only is not None else {}))
            except PaylasimHatasi as h:
                if h.kesin and local_authority is None:
                    del kayit[k]  # sunucu açıkça reddetti, yayımlanmadı: sonra yeniden denenir
                    kaydet()
                if gizli_aday and h.kota and h.kesin and local_authority is None:
                    # Kota/yetki sorunu hata DEĞİL: tur kırmızıya düşmez, kalıcı hata yazılmaz; klip sonraki çalışmada yeniden denenir.
                    cikti(f"UYARI {ad}/{KLIP_HESABI} {x['id']}: YouTube kota/yetki sorunu, otomatik gizli yükleme sonraki çalışmaya kaldı: {str(h)[:300]}")
                else:
                    hatalar.append(f"{ad}/{KLIP_HESABI} {x['id']}: {h}" + ("" if h.kesin else "  [sonuç belirsiz; sonraki çalışmada platformdan sorgulanır]"))
                hesap_hatasi.add((KLIP_HESABI, ad))
                break
            # v4 X5: yükleme sürerken onay/anahtar değişmiş olabilir; bağlamadan önce taze kayıtla yeniden sorulur.
            if not yt_private_owner_verified(ag,sir,rec,sonuc.get("kimlik"),simdi,expected_channel=local_origin.CHANNEL if local_authority is not None else None):
                rec["bekleyen_url"]=sonuc.get("url")
                kaydet()
                if local_authority is not None:local_publisher.update(rec)
                break  # processed/private status pending; do not spend another private slot
            e = buyuk_eylem(klip_yolu, x["id"], rec, {"durum": "tamam", "url": sonuc.get("url")})
            if e.tur == "SAHIPSIZ":
                hatalar.append(f"{ad}/{KLIP_HESABI} " + _sahipsiz(klip_yolu, rec, e, simdi))
                kaydet()
                continue
            if e.tur != "BAGLA":
                rec["bekleyen_url"] = sonuc.get("url")
                kaydet()
                hatalar.append(f"{ad}/{KLIP_HESABI} {x['id']}: yükleme bitti ama bağlanamadı ({e.neden}); sonraki çalışmada sorgulanır")
                continue
            bagli, uyari = _buyuk_bagla(klip_yolu, rec, e.url, simdi)
            if not bagli:
                kaydet()
                hatalar.append(f"{ad}/{KLIP_HESABI} " + (uyari or f"{x['id']}: yükleme bitti, bağlantı yazılamadı; sonraki çalışmada sorgulanır"))
                continue
            _tamamla(rec, sonuc, simdi)
            if local_authority is None:kaydet()
            if komixi_temizlik_dogrula(ag, sir, rec, simdi,expected_channel=local_origin.CHANNEL if local_authority is not None else None):
                if local_authority is None:kaydet()
            if local_authority is not None:
                local_publisher.update(rec)
                kaydet()
                from komixi_sender_attestation import persist_processed
                if persist_processed(rec,authority=local_authority,activation=local_activation,lease=local_lease,fresh_origin=local_publisher.fresh_origin) is not True:
                    raise PaylasimHatasi("protected local sender archive receipt missing")
            cikti(f"Paylaşıldı: {ad}/{KLIP_HESABI} {x['id']} {sonuc.get('url') or sonuc.get('kimlik')}" + (" [gizli]" if gizli_aday else ""))
            gonderilen += 1
            if gizli_aday:
                gizli_hak -= 1
                if gizli_yuklenen is not None:
                    gizli_yuklenen.append({"id": x["id"], "baslik": x["diller"][KLIP_ICERIK_DILI]["baslik"], "kimlik": sonuc.get("kimlik"),
                                           **({"tek_oy": True} if x.get("tek_oy") else {})})
            else:
                acik_hak -= 1
    return gonderilen, hatalar, atlanan


def paylasilacak_diller(ayar: dict, tum: dict | None = None) -> list[str]:
    """Ayarda açık hesapların içerik dilleri. `tum` verilirse yalnız anahtarı (kendi ya da ortak hesabı) tam olanlar kalır.
    --sayfa-bekle adımı sır görmez (env'de anahtar yok), bu yüzden orada yalnız ayara bakılır:
    anahtar sonradan eklenince bekleme de kod değişmeden o dili kapsar."""
    ortak = tuple(ayar.get("ortak_hesap_bicimleri") or BICIMLER)
    diller = set()
    for d in DILLER:
        for platform, bicim, ad in HEDEFLER:
            if not ayar['hesaplar'].get(d, {}).get(ad):
                continue
            if tum is None:
                hesap, sir = d, True
                if bicim not in ortak and ((ayar.get("hesap_esleme") or {}).get(platform) or {}).get(d, d) != d:
                    continue
            else:
                hesap, sir = hesap_coz(ayar, tum, platform, d)
                if hesap != d and bicim not in ortak:
                    continue
            if sir:
                diller.add(ig_icerik_dilleri(d, ayar)[0] if platform == 'instagram' else d)
    return [d for d in DILLER if d in diller]


def sayfa_bekle(ag, veri=None, deneme=40, aralik=15, diller=None) -> int:
    """GitHub Pages dağıtımı bitince en yeni haberin sayfası 200 verir; paylaşılacak her dilin sayfası beklenir
    (diller verilmezse hepsi, boş liste verilirse beklenecek bir şey yoktur). Süre dolarsa da 0 döner:
    asıl iş her haber için sayfayı yine kendisi sınar, hazır olmayanı sonraki çalışmaya bırakır."""
    veri = veri if veri is not None else elle_haberler(KOK, json.loads(ICERIK.read_text(encoding="utf-8")))
    diller = list(DILLER if diller is None else diller)
    if not veri or not diller:
        return 0
    x = max(veri, key=lambda y: (y["tarih"], y["id"]))
    bekleyen = {d: f"{SITE}/{KLASOR[d]}/{x['id']}.html" for d in diller}
    for i in range(deneme):
        for d, url in list(bekleyen.items()):
            if ag.yayinda_mi(url):
                print(f"Sayfa yayında: {url}")
                del bekleyen[d]
        if not bekleyen:
            return 0
        if i < deneme - 1:
            ag.uyku(aralik)
    print("Uyarı: sayfa 10 dakikada açılmadı, devam ediliyor: " + ", ".join(bekleyen.values()))
    return 0


def benzet(ayar, veri, kayit, manifest_yolu, baslangic, saat, *, kok=KOK, cikti=print):
    """TR hesap yeteneklerini taklit eder; sır okumaz, ağa çıkmaz, kayıt yazmaz.

    Aynı yayın seçicisi ve gerçek kayıt/kota kullanılır. Videolar üretilmiş varsayılmaz.
    """
    bellek, _ = kayit_goc(copy.deepcopy(kayit), veri)
    tum = {f'{on}_TR_{ad}': 'BENZETIM' for on, adlar in (('IG', GEREKEN['instagram']), ('YT', GEREKEN['youtube'])) for ad in adlar}
    secimler = []
    cikti("BENZETİM: yalnız TR Instagram/YouTube anahtarları taklit edilir (ayardaki ortak hesap eşlemesiyle diğer diller de TR hesabından çıkar); ağ/model/yazma yok. Kota UTC gününe göre.")
    for i in range(saat):
        simdi = baslangic + timedelta(hours=i)
        aday = sk.adaylar(veri, kok, ayar, simdi.date(), simdi)
        secilen = []

        def secildi(k, r):
            secilen.append({**r, 'anahtar': k, 'saat': i})

        calistir(ayar, veri, kayit_yolu=kok / 'sosyal/gonderilenler.json', manifest_yolu=manifest_yolu,
                 tum=tum, ag=None, dry_run=True, bugun=simdi.date(), simdi=simdi,
                 kuyruk=aday, bellek=bellek, secildi=secildi, cikti=lambda *_: None)
        for r in secilen:
            cikti(f"{simdi.isoformat(timespec='minutes')} dil={r['dil']} platform={r['platform']} "
                  f"biçim={r['bicim']} tür={r['sosyal_tur']} id={r['id']}")
        for p in ('instagram', 'youtube'):
            if not any(r['platform'] == p for r in secilen):
                cikti(f"{simdi.isoformat(timespec='minutes')} dil=tr platform={p} tür=BOŞ id=- (uygun içerik/video veya günlük hak yok)")
        secimler.extend(secilen)
    sayilar = Counter(r['sosyal_tur'] for r in secimler)
    ig_saat = len({r['saat'] for r in secimler if r['platform'] == 'instagram'})
    cikti(f"ÖZET: Instagram {ig_saat}/{saat} saat; türler=" + json.dumps(dict(sayilar), ensure_ascii=False, sort_keys=True))
    return secimler


def _manifest_kapak(manifest: dict, haber_id: str, dil: str) -> str | None:
    """Manifestten haber/dil için kapak URL'si (zaten yayında olan video `beklet` olsa bile okur)."""
    if not manifest:
        return None
    taban = manifest.get("taban")
    v = ((manifest.get("videolar") or {}).get(haber_id) or {}).get(dil)
    if not (isinstance(taban, str) and taban.startswith("https://") and isinstance(v, dict)):
        return None
    ad = vs._dosya(v, "kapak")
    if not ad:
        return None
    return (taban if taban.endswith("/") else taban + "/") + ad


def yt_kapaklari_guncelle(*, kayit_yolu: pathlib.Path, manifest_yolu: pathlib.Path, tum: dict, ag,
                          dry_run: bool = False, yalniz_id: set[str] | None = None, yalniz_eksik: bool = False,
                          azami: int | None = None, cikti=print) -> dict:
    """Yayınlanmış haber YouTube Shorts videolarının kapaklarını silmeden, yalnızca thumbnails.set ile günceller.

    yalniz_eksik: yalnız dikey kapağı (sardefault.jpg) YouTube'da oluşmamış videolar. Yüklemenin hemen ardından
    yapılan thumbnails.set, video henüz Short olarak işlenmediği için yalnız yatay küçük resmi günceller; kanalın
    Shorts sekmesi o zaman videodan rastgele bir kare gösterir. İşlendikten sonra yeniden ayarlamak dikey kapağı üretir.
    azami: bir turda en çok kaç kapak (YouTube kısa sürede çok kapak yüklemeyi HTTP 429 ile keser)."""
    kayit = json.loads(kayit_yolu.read_text(encoding="utf-8")) if kayit_yolu.exists() else {}
    manifest = vs.yukle(manifest_yolu)
    hedefler = []
    for k, rec in sorted(kayit.items()):
        if rec.get("durum") != "tamam" or rec.get("platform") != "youtube" or rec.get("bicim") != "short":
            continue
        if rec.get("sosyal_tur") in KLIP_TURLERI:
            continue
        vid = rec.get("kimlik")
        hid = rec.get("id")
        dil = rec.get("dil") or (k.split("|")[1] if len(k.split("|")) == 4 else None)
        if not (vid and hid and dil):
            continue
        if yalniz_id and hid not in yalniz_id and vid not in yalniz_id:
            continue
        kapak = _manifest_kapak(manifest, hid, dil)
        hesap = kayit_hesabi(k, rec)
        hedefler.append((str(rec.get("zaman") or ""), hesap, hid, dil, vid, kapak))
    if yalniz_eksik:
        # En yeni önce; kapaksız kayıt ve dikey kapağı zaten olan video sessizce geçilir.
        hedefler = [h for h in sorted(hedefler, reverse=True) if h[5]]
        if not dry_run:
            hedefler = [h for h in hedefler if not ag.yayinda_mi(YT_DIKEY_KAPAK.format(h[4]))]
    if azami is not None:
        hedefler = hedefler[:azami]
    hedefler = [h[1:] for h in hedefler]

    ozet = {"guncellenen": 0, "hatali": 0, "atlanan": 0, "detay": []}
    if not hedefler:
        cikti("Güncellenecek yayınlanmış YouTube Shorts bulunamadı.")
        return ozet

    tok_onbellek: dict[str, str | None] = {}
    for hesap, hid, dil, vid, kapak in hedefler:
        if not kapak:
            ozet["atlanan"] += 1
            ozet["detay"].append({"id": hid, "dil": dil, "kimlik": vid, "durum": "atlandi", "not": "manifestte kapak yok"})
            cikti(f"ATLANDI {hid} ({dil}) [{vid}]: manifestte kapak yok")
            continue
        sir = hesap_sirri(tum, "youtube", hesap)
        if dry_run:
            ozet["guncellenen"] += 1
            ozet["detay"].append({"id": hid, "dil": dil, "kimlik": vid, "durum": "deneme", "kapak": kapak})
            cikti(f"[DENEME] {hid} ({dil}) [{vid}] (hesap: {hesap}) <- {kapak}" + ("" if sir else " (anahtar yok)"))
            continue
        if not sir:
            ozet["atlanan"] += 1
            ozet["detay"].append({"id": hid, "dil": dil, "kimlik": vid, "durum": "atlandi", "not": f"youtube/{hesap} anahtarı yok"})
            cikti(f"ATLANDI {hid} ({dil}) [{vid}]: youtube/{hesap} anahtarı yok ({', '.join(eksik_sirlar(tum, 'youtube', hesap))})")
            continue
        if hesap not in tok_onbellek:
            try:
                tok_onbellek[hesap] = yt_erisim(ag, sir)
            except PaylasimHatasi as h:
                tok_onbellek[hesap] = None
                cikti(f"HATA youtube/{hesap} erişim anahtarı alınamadı: {h}")
        tok = tok_onbellek[hesap]
        if not tok:
            ozet["hatali"] += 1
            ozet["detay"].append({"id": hid, "dil": dil, "kimlik": vid, "durum": "hata", "not": "erişim anahtarı alınamadı"})
            continue
        if not ag.yayinda_mi(kapak):
            ozet["hatali"] += 1
            ozet["detay"].append({"id": hid, "dil": dil, "kimlik": vid, "durum": "hata", "not": f"kapak yayında değil: {kapak}"})
            cikti(f"HATA {hid} ({dil}) [{vid}]: kapak yayında değil ({kapak})")
            continue
        hata_not = yt_kapak(ag, tok, vid, kapak)
        if hata_not:
            ozet["hatali"] += 1
            ozet["detay"].append({"id": hid, "dil": dil, "kimlik": vid, "durum": "hata", "not": hata_not})
            cikti(f"HATA {hid} ({dil}) [{vid}]: {hata_not}")
        else:
            ozet["guncellenen"] += 1
            ozet["detay"].append({"id": hid, "dil": dil, "kimlik": vid, "durum": "tamam", "kapak": kapak})
            cikti(f"GÜNCELLENDİ {hid} ({dil}) [{vid}] <- {kapak}")
    cikti(f"YouTube kapak güncellemesi bitti: {ozet['guncellenen']} güncellendi, {ozet['hatali']} hatalı, {ozet['atlanan']} atlandı.")
    return ozet


YAYIN_KOMUT_TURLERI = ("yayin_guncelle", "yayin_geri_al")


def yayin_komutu_mu(k: dict) -> bool:
    return k.get("tur") in YAYIN_KOMUT_TURLERI


def yayin_komutu_yurut(k: dict, *, dry_run: bool, simdi):
    """E1: yayındaki ctrl-agame YouTube videosunun metnini güncelle / geri al. Yalnız TR YouTube sırrı, yalnız gerekirse okunur."""
    import yayin_duzenle  # döngüsel içe aktarmayı önlemek için burada
    return yayin_duzenle.komut_yurut(k, kok=KOK, ag=Ag(), dry_run=dry_run, simdi=simdi,
                                     sir_al=lambda: hesap_sirri(sirlari_oku(), "youtube", "tr"))


def main(argv=None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dry-run", "--kuru", action="store_true", help="ağ çağrısı ve dosya yazma olmadan ne paylaşılacağını göster")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--panel-yayin-kontrol", action="store_true", help="yalnız özel panel ve hesap bağlantılarını doğrula")
    ap.add_argument("--saat-benzet", type=int, metavar="SAAT", help="--kuru ile ardışık saatleri bellekte taklit et (TR hesapları, sır okunmaz)")
    ap.add_argument("--baslangic", help="benzetim başlangıcı ISO tarih-saat (varsayılan şimdiki UTC saat)")
    ap.add_argument("--anahtarsiz-goster", action="store_true",
                    help="--dry-run ile: anahtarı olmayan hesapların planını da göster (önizleme)")
    ap.add_argument("--klip-manifest", metavar="YOL",
                    help="klip onay manifesti (varsayılan data/klipler.json); deneme için geçici kopya verilebilir")
    ap.add_argument("--sayfa-bekle", action="store_true", help="en yeni haberin sayfası yayında olana dek bekle (en çok 10 dk); sabit uyku yerine")
    ap.add_argument("--yt-kapak-guncelle", action="store_true",
                    help="yayınlanmış haber YouTube Shorts kapaklarını silmeden manifestteki güncel kapakla değiştir")
    ap.add_argument("--yt-sil", metavar="KIMLIK", help="tek bir YouTube videosunu kalıcı olarak sil (yalnız elle; geri alınamaz)")
    ap.add_argument("--yt-hesap", default="tr", help="--yt-sil için hesap (varsayılan tr)")
    ap.add_argument("--yt-id", help="--yt-kapak-guncelle için virgülle ayrılmış haber ya da YouTube video kimliği süzgeci")
    a = ap.parse_args(argv)
    if a.panel_yayin_kontrol:
        if len(sys.argv[1:] if argv is None else argv) != 1:
            ap.error("--panel-yayin-kontrol yalnız tek başına çalışır")
        try:
            ok = panel_yayin_hazir(json.loads(AYAR.read_text(encoding="utf8")), sirlari_oku(), Ag())
        except (OSError, ValueError):
            ok = False
        print("Panel yayın bağlantısı doğrulandı." if ok else "Panel yayın bağlantısı doğrulanamadı.")
        return 0 if ok else 1
    if a.selftest:
        return selftest()
    if a.yt_sil:
        # Silme yalnız tek başına çalışır: deneme/kapak/bekleme/süzgeçle birlikte gelirse sır okunmadan reddedilir
        # (eski hata: deneme + yt_sil gerçek DELETE gönderiyordu).
        birlikte = [ad for ad, deger in (("--dry-run", a.dry_run), ("--yt-kapak-guncelle", a.yt_kapak_guncelle),
                                          ("--sayfa-bekle", a.sayfa_bekle), ("--yt-id", a.yt_id),
                                          ("--saat-benzet", a.saat_benzet is not None), ("--baslangic", a.baslangic),
                                          ("--anahtarsiz-goster", a.anahtarsiz_goster),
                                          ("--klip-manifest", a.klip_manifest)) if deger]
        if birlikte:
            ap.error(f"--yt-sil başka seçenekle birlikte kullanılamaz ({', '.join(birlikte)}); hiçbir şey silinmedi")
        if not re.fullmatch(r"[A-Za-z0-9_-]{11}", a.yt_sil):
            ap.error("--yt-sil için 11 karakterlik tek bir YouTube video kimliği gerekir")
        sir = hesap_sirri(sirlari_oku(), "youtube", a.yt_hesap)
        if not sir:
            print(f"youtube/{a.yt_hesap} anahtarı yok; silinmedi.")
            return 1
        ag = Ag()
        try:
            durum, _, metin = ag.ham("DELETE", f"https://www.googleapis.com/youtube/v3/videos?id={a.yt_sil}",
                                     basliklar={"Authorization": f"Bearer {yt_erisim(ag, sir)}"}, zaman=60)
        except PaylasimHatasi as h:
            print(f"SİLİNEMEDİ {a.yt_sil}: {h}")
            return 1
        print(f"SİLİNDİ {a.yt_sil} (HTTP {durum})" if durum == 204 else f"SİLİNEMEDİ {a.yt_sil} (HTTP {durum}): {metin[:200]}")
        return 0 if durum == 204 else 1
    if a.yt_kapak_guncelle:
        suzgec = {s.strip() for s in a.yt_id.split(",") if s.strip()} if a.yt_id else None
        ozet = yt_kapaklari_guncelle(kayit_yolu=KAYIT, manifest_yolu=vs.MANIFEST_YOLU, tum=sirlari_oku(),
                                     ag=Ag(), dry_run=a.dry_run, yalniz_id=suzgec)
        return 0 if ozet["hatali"] == 0 else 1
    if a.saat_benzet is not None and (not a.dry_run or not 1 <= a.saat_benzet <= 168):
        ap.error('--saat-benzet için --kuru ve 1–168 saat gerekir')
    if a.baslangic and a.saat_benzet is None:
        ap.error('--baslangic yalnız --saat-benzet ile kullanılır')
    ayar = json.loads(AYAR.read_text(encoding="utf-8"))
    if a.saat_benzet is not None:
        veri = elle_haberler(KOK, json.loads(ICERIK.read_text(encoding='utf-8')))
        kayit = json.loads(KAYIT.read_text(encoding='utf-8')) if KAYIT.exists() else {}
        simdi = sk.zaman(a.baslangic) if a.baslangic else datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)
        if simdi is None:
            ap.error('geçersiz --baslangic')
        secimler = benzet(ayar, veri, kayit, vs.MANIFEST_YOLU, simdi, a.saat_benzet)
        return 0 if len({r['saat'] for r in secimler if r['platform'] == 'instagram'}) == a.saat_benzet else 1
    if a.sayfa_bekle:
        return sayfa_bekle(Ag(), diller=paylasilacak_diller(ayar))
    veri = elle_haberler(KOK, json.loads(ICERIK.read_text(encoding="utf-8")))
    simdi = datetime.now(timezone.utc)
    kuyruk = sk.adaylar(veri, KOK, ayar, simdi.date(), simdi)
    # İçerik panelinin "Şimdi paylaş" komutları normal turdan önce, kendi gevşetilmiş ayarıyla işlenir.
    komut_hatalari: list = []
    klip_yolu = pathlib.Path(a.klip_manifest) if a.klip_manifest else None

    def iptal_denetle(kid):
        hedefler = panel_komut.uzak_iptal_hedefleri(KOK)
        return None if hedefler is None else kid in hedefler

    hazir = None

    def yurut(k):
        nonlocal hazir
        if yayin_komutu_mu(k):
            durum, ayrinti = yayin_komutu_yurut(k, dry_run=a.dry_run, simdi=datetime.now(timezone.utc))
            if durum in ("hata", "elle_bak"):
                komut_hatalari.append(f"yayın düzenleme {k['oge']}: {ayrinti.get('ileti', '')}")
            return durum, ayrinti
        if k.get("tur") in ("komixi_paylas", "kesit_paylas"):
            from defter_gonder import Rezervasyon
            if not a.dry_run:
                if hazir is None:
                    hazir = (os.getenv("PANEL_YAYIN_ETKIN") == "1"
                             and panel_yayin_hazir(ayar, sirlari_oku(), Ag()))
                if not hazir:
                    return "bekle", "Özel panel bağlantısı veya yayın hesapları doğrulanamadı."
            save = None if a.dry_run else Rezervasyon(KOK, k)
        if k.get("tur") == "komixi_paylas":
            return komixi_paylas(k, ayar, veri, kayit_yolu=KAYIT, manifest_yolu=vs.MANIFEST_YOLU, tum=sirlari_oku(),
                                 ag=Ag(), dry_run=a.dry_run, simdi=simdi, hatalar=komut_hatalari, klip_yolu=klip_yolu,
                                 iptal_denetle=None if a.dry_run else iptal_denetle, rezervasyon=save)
        if k.get("tur") == "kesit_paylas":
            if "gorseller" in k:
                if os.getenv("PANEL_IG_GORSEL_V1") != "1":
                    return "bekle", "Görsel yayını etkin değil."
                if "metin" in k:
                    return "atlandi", "Görsel onayı özel bağlantıdan alınmalı."
            m_yol = klip_yolu or KOK / "data" / "klipler.json"
            taban = ks.yukle(m_yol).get("taban") if m_yol.exists() else None
            if "metin" not in k:
                metin = panel_metni(k) if not a.dry_run else None
                if not metin:
                    return "bekle", "Onaylanan metin alınamadı. Panel bağlantısını kontrol edin."
                k = {**k, "metin": metin}
            durum, ayrinti = kesit_paylas(k, ayar, kayit_yolu=KAYIT, tum=sirlari_oku(), ag=Ag(), dry_run=a.dry_run,
                                          simdi=simdi, taban=taban or ks.TABAN_VARSAYILAN,
                                          iptal_denetle=None if a.dry_run else iptal_denetle, rezervasyon=save)
            if durum == "hata":
                komut_hatalari.append(f"kesit {k['oge']}: {ayrinti}")
            return durum, ayrinti
        if not a.dry_run and os.getenv("PANEL_YAYIN_ETKIN") != "1":
            return "atlandi", "Panelden sosyal paylaşım kapalı; komut atlandı."
        return panel_paylas(k, ayar, veri, kuyruk, kayit_yolu=KAYIT, manifest_yolu=vs.MANIFEST_YOLU, tum=sirlari_oku(),
                            ag=Ag(), dry_run=a.dry_run, simdi=simdi, hatalar=komut_hatalari)
    panel_komut.komutlari_isle(KOK / "sosyal", simdi, yurut, dry_run=a.dry_run)
    gizli_yuklenen: list = []
    gonderilen, hatalar, atlanan = calistir(ayar, veri, kayit_yolu=KAYIT, manifest_yolu=vs.MANIFEST_YOLU, tum=sirlari_oku(), ag=Ag(),
                                            dry_run=a.dry_run, bugun=simdi.date(), simdi=simdi,
                                            anahtarsiz_goster=a.anahtarsiz_goster, kuyruk=kuyruk,
                                            klip_yolu=pathlib.Path(a.klip_manifest) if a.klip_manifest else None,
                                            gizli_yuklenen=gizli_yuklenen, zamanlanmis=True)
    if atlanan and not a.dry_run:
        print("Anahtar yok, atlandı: " + ", ".join(atlanan))
    print(f"Bitti: {gonderilen} gönderi.")
    if gizli_yuklenen and not a.dry_run:
        klip_bildirimi_gonder(gizli_yuklenen)  # tur sonunda tek mesaj; hata turu düşürmez
    if not a.dry_run:
        # Önceki turlarda yüklenip dikey kapağı oluşmamış Shorts'ları onar (en iyi çaba; paylaşım sonucunu etkilemez).
        try:
            yt_kapaklari_guncelle(kayit_yolu=KAYIT, manifest_yolu=vs.MANIFEST_YOLU, tum=sirlari_oku(), ag=Ag(),
                                  yalniz_eksik=True, azami=YT_KAPAK_ONARIM_AZAMI)
        except Exception as h:  # noqa: BLE001 - kapak onarımı paylaşım turunu düşürmemeli
            print(f"Kapak onarımı atlandı: {h}")
    hatalar = komut_hatalari + hatalar
    if hatalar:
        print("HATALAR:\n  " + "\n  ".join(hatalar))
        return 1
    return 0


def panel_paylas(komut: dict, ayar: dict, veri: list, kuyruk: list, *, kayit_yolu, manifest_yolu, tum, ag,
                 dry_run: bool, simdi: datetime, hatalar: list | None = None, cikti=print) -> tuple[str, str]:
    """Panelin "Şimdi paylaş" komutu: tek öğeyi tek hedefe (dil + platform) normal paylaşım yoluyla gönderir.
    Saat penceresi ve aralık kuralları gevşer; günlük sınır, gönderi defteri (aynı gönderi iki kez gitmez),
    platform engeli molası ve sayfa-yayında denetimi aynen geçerlidir. -> (durum, ayrıntı)"""
    ad, dil = komut["ad"], komut["dil"]
    platform, bicim = panel_komut.HEDEF[ad]
    x = next((o for o in kuyruk if o.get("id") == komut["oge"]), None)
    if x is None:
        return "atlandi", "Öğe artık kuyrukta değil (yayımlanmış, iptal edilmiş, ertelenmiş ya da süresi geçmiş)."
    if x.get("sosyal_tur") in KLIP_TURLERI:
        return "atlandi", "Klip/derleme panelin bu ekranından paylaşılmaz."
    if not (ayar.get("hesaplar") or {}).get(dil, {}).get(ad):
        return "atlandi", f"{ad}/{dil} hesabı ayarlarda kapalı."
    ham = json.loads(kayit_yolu.read_text(encoding="utf-8")) if kayit_yolu.exists() else {}
    if anahtar(x, dil, platform, bicim) in ham:
        return "atlandi", "Bu öğe bu hesapta zaten paylaşılmış (gönderi defterinde kayıtlı)."
    satirlar: list[str] = []

    def yaz(s=""):
        satirlar.append(str(s))
        cikti(s)
    gonderilen, h, atlanan = calistir(panel_komut.paylas_ayari(ayar, dil, ad), veri, kayit_yolu=kayit_yolu,
                                      manifest_yolu=manifest_yolu, tum=tum, ag=ag, dry_run=dry_run, bugun=simdi.date(),
                                      simdi=simdi, cikti=yaz, kuyruk=[x])
    if h:
        if hatalar is not None:
            hatalar.extend(h)
        return "hata", h[0][:300]
    if gonderilen or (dry_run and any(s.startswith(("[DENEME]", "\n[DENEME]")) and x["id"] in s for s in satirlar)):
        return "tamam", ("Denemede seçildi (gönderilmedi)." if dry_run else
                         next((s for s in satirlar if s.startswith("Paylaşıldı:")), "Paylaşıldı."))
    if atlanan:
        return "atlandi", "Hesap anahtarı yok: " + ", ".join(atlanan)
    neden = next((s for s in reversed(satirlar) if s.strip()), "")
    return "atlandi", (neden or "Uygun değil: günlük sınır dolu, video hazır değil ya da sayfa henüz yayında değil.")[:300]


SHORTS_AZAMI_SN = 180   # YouTube Shorts üst sınırı (3 dk); daha uzun klip Short olarak paylaşılmaz


def komixi_ayari(ayar: dict, simdi_mi: bool) -> dict:
    """Komixi paylaşım komutu için ayar kopyası: haber hesapları kapalı, yalnız klip hesabının YouTube Shorts'u.
    ``simdi_mi``: sessiz saat, en az ara ve açık günlük sınır atlanır; Komixi günlük toplam tavanı (YouTube
    yükleme kotası ve hesap güvenliği) her durumda kalır."""
    a = copy.deepcopy(ayar)
    for h in (a.get("hesaplar") or {}).values():
        if isinstance(h, dict):
            for p in list(h):
                h[p] = False
    k = dict(a.get("klip") or {})
    k.update(youtube=True, instagram=False, otomatik_gizli=False)
    if simdi_mi:
        k["sessiz_saat_utc"] = None
        k["en_az_ara_saat"] = 0
        k["gunluk_en_fazla"] = {**(k.get("gunluk_en_fazla") or {}), "youtube": 99}
    a["klip"] = k
    # Panelden paylaşılan Komixi klibi her zaman HERKESE AÇIK Short'tur (ortak youtube.gizlilik ayarından bağımsız).
    a["youtube"] = {**(a.get("youtube") if isinstance(a.get("youtube"), dict) else {}), "gizlilik": "public"}
    a["calisma_basina_en_fazla"] = max(1, int(a.get("calisma_basina_en_fazla") or 1))
    t = dict(a.get("turler") or {})
    t.update(klip=True, derleme=False)
    a["turler"] = t
    return a


def komixi_surum_denetle(komut: dict, oge: dict) -> tuple[str, str] | None:
    """Yalnız Cio'nun onayladığı sürüm gider: bilgisayar hazırlığı onayı bu komuta bağlar (``onay.panel_komut``),
    metin özeti komutun dondurduğu özetle aynı olmalı; video özetinin yüklenen dosyayla aynılığını ``ks.bul`` denetler.
    -> None (gönderilebilir) ya da (durum, ayrıntı)."""
    onay = oge.get("onay") if isinstance(oge.get("onay"), dict) else {}
    bagli = onay.get("panel_komut")
    if bagli != komut["id"]:
        if bagli:
            return "atlandi", "Bu klip için daha yeni bir Paylaş komutu var; bu komut geçersiz sayıldı."
        onay_an, komut_an = _iso_zaman(onay.get("zaman")), _iso_zaman(komut.get("olusturma"))
        if onay_an and komut_an and onay_an >= komut_an:
            return "atlandi", ("Klip onaydan sonra değişti (başka yoldan yeniden onaylandı); onaylanan sürüm bu değil. "
                               "Panelde yeni hâlini görüp yeniden Paylaş'a bas.")
        return "bekle", "Klip henüz paylaşıma hazır değil: bilgisayar onaylanan sürümü denetleyip yükleyince gönderilir."
    if onay.get("metin_ozeti") != komut["metin_ozeti"]:
        return "atlandi", ("Başlık/açıklama onaylanan sürümden farklı; paylaşılmadı. "
                           "Panelde yazıyı kontrol edip yeniden Paylaş'a bas.")
    if (not komut.get('video_sha256') or onay.get('video_sha256') != komut['video_sha256']
            or (oge.get('yayinda') or {}).get('video_sha256') != komut['video_sha256']):
        return 'atlandi', "Video onaylanan sürümden farklı; paylaşılmadı. Klibi izleyip yeniden Paylaş'a bas."
    return None


def _iso_zaman(deger):
    try:
        z = datetime.fromisoformat(str(deger))
    except ValueError:
        return None
    return z if z.tzinfo else z.replace(tzinfo=timezone.utc)


def komixi_paylas(komut: dict, ayar: dict, veri: list, *, kayit_yolu, manifest_yolu, tum, ag, dry_run: bool,
                  simdi: datetime, hatalar: list | None = None, klip_yolu=None, cikti=print,
                  iptal_denetle=None, rezervasyon=None) -> tuple[str, str | dict]:
    """Panelin Komixi "Paylaş / Zamanla / Şimdi paylaş" komutu: TEK klibi klip hesabına HERKESE AÇIK YouTube Short
    olarak gönderir (normal klip geçişiyle: gönderi defteri, niyet kaydı, video bağlantısı aynen).
    -> (durum, ayrıntı); ``bekle`` = sessiz saat ya da sınır yüzünden bu tur gitmedi, sonraki turda yeniden denenir."""
    if local_origin.sender_mode(ayar)[0]!="hosted":return "bekle","Local exclusive Komixi hold."
    if not (ayar.get("klip") or {}).get("youtube", True):
        return "atlandi", "Komixi YouTube paylaşımı ayarlarda kapalı."
    if not (komut.get("imza") and komut.get("metin_ozeti") and komut.get('video_sha256')):
        # Onay anında hangi sürümün görüldüğü bilinmiyor: tahminle gönderilmez.
        return "atlandi", ("Bu komut eski biçimde (onaylanan sürüm bilgisi yok); güvenlik için paylaşılmadı. "
                           "Panelde klibi açıp yeniden Paylaş'a bas.")
    klip_yolu = pathlib.Path(klip_yolu) if klip_yolu else kayit_yolu.parent.parent / "data" / "klipler.json"
    manifest = ks.yukle(klip_yolu)
    oge = (manifest.get("ogeler") or {}).get(komut["oge"])
    if not isinstance(oge, dict) or oge.get("tur") != "klip":
        return "atlandi", "Klip bulunamadı ya da Komixi klibi değil."
    video = ks.bul(manifest, komut["oge"])
    if video is None:
        # PC ajanı (panel_ajan.py, paylas_hazirla) onayı ve medya yüklemesini bitirene dek komut bekler; süresi dolarsa düşer.
        return "bekle", "Klip henüz paylaşıma hazır değil: bilgisayar onayı ve medya yüklemesini bitirince gönderilir."
    if video.get("youtube") and not komut.get("tekrar"):
        return "atlandi", "Bu klip YouTube’da zaten var."
    surum_red = komixi_surum_denetle(komut, oge)
    if surum_red:
        return surum_red
    if video["sure"] > SHORTS_AZAMI_SN:
        return "atlandi", f"Klip {video['sure']:.0f} sn; YouTube Shorts en çok {SHORTS_AZAMI_SN} sn olabilir."
    aday = {**ks.aday_uret(komut["oge"], oge), "otomatik_gizli": False}
    if ((video.get("hesap") or KLIP_HESABI) != KLIP_HESABI or not aday["platformlar"]["youtube"]
            or ks.metin_ozeti(ks.aday_metni(oge)) != komut["metin_ozeti"]):
        return "atlandi", "Klip hesabı veya onaylanan metin değişti."
    return _panel_yayin(komut, ayar, aday, video, kayit_yolu, tum, ag, dry_run, simdi, iptal_denetle,
                        rezervasyon, ks.aday_metni(oge), klip_yolu)


def _panel_oku(kid):
    """Direct verified TLS only. Check the connected peer before transmitting authorization."""
    if os.getenv("PANEL_YAYIN_ETKIN") not in ("1", "kontrol"):
        return None
    token = os.getenv("PANEL_YAYIN_OKUMA", "")
    url = re.fullmatch(r"https://([a-z0-9-]+\.[a-z0-9-]+\.ts\.net):8448/?", os.getenv("PANEL_YAYIN_ADRESI", ""))
    if (not url or not re.fullmatch(r"[!-~]{32,512}", token)
            or not isinstance(kid, str) or not re.fullmatch(r"hazir|[0-9a-f]{32}", kid)):
        return None
    if kid != "hazir" and os.getenv("PANEL_YAYIN_ETKIN") != "1":
        return None
    conn = http.client.HTTPSConnection(url[1], 8448, timeout=15)
    try:
        conn.connect()
        conn.auto_open = False
        peer = ipaddress.ip_address(conn.sock.getpeername()[0])
        if not any(peer in ipaddress.ip_network(n) for n in ("100.64.0.0/10", "fd7a:115c:a1e0::/48")):
            return None
        conn.request("GET", "/ajan/kesit/yayin/" + kid, headers={"Authorization": "Bearer " + token})
        resp = conn.getresponse()
        if resp.status != 200:
            return None
        data = resp.read(65537)
        return json.loads(data) if len(data) <= 65536 else None
    finally:
        conn.close()


def panel_metni(k):
    try:
        value = _panel_oku(k["id"])
        if isinstance(value, dict) and ks.metin_ozeti(value) == k["metin_ozeti"]:
            return value
    except (OSError, http.client.HTTPException, ValueError, KeyError, TypeError, RecursionError):
        pass
    return None


def _hesap_dogrula(ayar, ag, p, sir, frozen):
    if p == "youtube":
        token = yt_erisim(ag, sir)
        code, data = ag.istek("GET", "https://www.googleapis.com/youtube/v3/channels?part=id&mine=true",
                              basliklar={"Authorization":"Bearer " + token})
        if code != 200 or [i["id"] for i in data["items"]] != [frozen] or data.get("nextPageToken"):
            raise ValueError()
        return token
    if p != "instagram" or sir["USER_ID"] != frozen:
        raise ValueError()
    host = ig_sunucu(sir["TOKEN"])
    surum = ayar.get("instagram_api_surumu", "v27.0")
    if not re.fullmatch(r"v[0-9]+\.[0-9]+", surum):
        raise ValueError()
    url = "https://" + host + "/" + surum + "/me?fields=id"
    code, data = ag.istek("GET", url, basliklar={"Authorization":"Bearer " + sir["TOKEN"]})
    if code != 200 or data.get("id") != frozen:
        raise ValueError()
    return sir["TOKEN"]


def panel_yayin_hazir(ayar, tum, ag):
    """Read-only preflight. Never log account or transport details."""
    from panel import dogrula as dg
    try:
        targets = dg.yayin_hedefleri(ayar)
        ready = _panel_oku("hazir")
        if not isinstance(ready, dict) or type(ready.get("surum")) is not int:
            return False
        if os.getenv("PANEL_IG_GORSEL_V1") == "1" and ready.get("ig_gorsel_v1") is not True:
            return False
        if ready.get("ig_gorsel_v1") is True:
            ready = {key: val for key, val in ready.items() if key != "ig_gorsel_v1"}
        if ready != {"surum": 1, "hedef_ozeti": dg.yayin_hedef_ozeti(ayar)}:
            return False
        for hesap, bindings in targets.items():
            for p, expected in bindings.items():
                sir = hesap_sirri(tum, p, hesap)
                if not sir or not _hesap_dogrula(ayar, ag, p, sir, expected):
                    return False
        return True
    except Exception:
        return False


KESIT_PLATFORM = {"youtube": ("youtube", "short", "youtube"), "instagram": ("instagram", "reel", "instagram_reel")}


def kesit_paylas(komut: dict, ayar: dict, *, kayit_yolu: pathlib.Path, tum: dict, ag, dry_run: bool, simdi: datetime,
                 taban: str = ks.TABAN_VARSAYILAN, iptal_denetle=None, cikti=print, rezervasyon=None) -> tuple[str, str | dict]:
    """Faz D: panelden yüklenip Cio'nun onayladığı kesit (``kesit_paylas`` komutu). Metin özel bağlantıdan alınır; video
    bilgisayarın genel medya dizinine yüklediği ``kesit-<sha256>.mp4``'tür ve özeti onaylanan sürümle aynı olmalıdır.
    Komixi -> klip hesabı, yalnız YouTube Shorts; ctrl-agame -> TR hesapları, YouTube Shorts ve/veya Instagram Reels.
    Gönderi defterinde kaydı (niyet/tamam) olan hedef ikinci kez yüklenmez: GH yeniden koşusu ve çift basış güvenli.
    -> (durum, ayrıntı); ``bekle`` = medya henüz yayında değil, sessiz saat ya da günlük sınır."""
    kanal, platformlar = komut.get("kanal"), list(komut.get("platformlar") or [])
    if kanal == "komixi" and platformlar != ["youtube"]:
        return "atlandi", "Komixi klibi yalnız YouTube Shorts olarak paylaşılır."
    if kanal not in ("komixi", "ctrl-agame") or not platformlar or any(p not in KESIT_PLATFORM for p in platformlar):
        return "atlandi", "Paylaşım hedefi geçersiz."
    metin = komut.get("metin") if isinstance(komut.get("metin"), dict) else {}
    sha = str(komut.get("video_sha256") or "")
    from panel import dogrula as dg
    if (dg.kesit_metin_hatalari(metin, platformlar) or ks.metin_ozeti(metin) != komut.get("metin_ozeti")
            or not re.fullmatch(r"[0-9a-f]{64}", sha)):
        return "atlandi", "Başlık/açıklama onaylanan sürümden farklı; paylaşılmadı. Panelde yeniden Paylaş'a bas."
    x = {"id": komut["oge"], "sosyal_tur": "klip"}
    if "gorseller" in komut or komut.get("ad") in dg.IG_GORSEL_ADLARI:
        if os.getenv("PANEL_IG_GORSEL_V1") != "1":
            return "bekle", "Görsel yayını etkin değil."
        if dg.komut_hatasi(komut, yeni=True) or not re.fullmatch(r"https://[A-Za-z0-9.-]+/(?:[A-Za-z0-9_-]+/)*", taban):
            return "atlandi", "Görsel onayı geçersiz."
        video = {"gorseller": [f"{taban}kesit-{s}.jpg" for s in komut["gorseller"]]}
    else:
        video = {"mp4_1080": f"{taban}kesit-{sha}.mp4", "sha256": sha}
    if komut.get("poster"):
        video["kapak"] = f"{taban}kesit-{komut['poster']}"
    return _panel_yayin(komut, ayar, x, video, kayit_yolu, tum, ag, dry_run, simdi, iptal_denetle, rezervasyon, metin)


def _rezervasyon_oncesi_iptal(denetle, kid):
    try:
        iptal = denetle(kid)
    except Exception:
        iptal = None
    if iptal is False:
        return None
    if iptal is True:
        return "iptal", "Panelden iptal edildi; paylaşılmadı."
    return "bekle", "İptal durumu denetlenemedi; sonraki turda yeniden denenecek."


def _panel_yayin(komut, ayar, x, video, kayit_yolu, tum, ag, dry_run, simdi, iptal_denetle, rezervasyon, metin, klip_yolu=None):
    from panel import dogrula as dg
    if (dg.komut_hatasi(komut, yeni=True) or dg.kesit_metin_hatalari(metin, dg.hedefler(komut))
            or ks.metin_ozeti(metin) != komut["metin_ozeti"]):
        return "atlandi", "Yayın onayı geçersiz."
    kanal = komut.get("kanal", "komixi")
    if kanal=="komixi" and local_origin.sender_mode(ayar)[0]!="hosted":return "bekle","Local exclusive Komixi hold."
    platformlar = dg.hedefler(komut)
    sha = komut["video_sha256"]
    kip = komut.get("kip")
    a = komixi_ayari(ayar, kip == "simdi") if kanal == "komixi" else copy.deepcopy(ayar)
    # Cio'nun bastığı paylaşım her zaman HERKESE AÇIK gider (otomatik gizli yükleme yok).
    a["youtube"] = {**(a.get("youtube") if isinstance(a.get("youtube"), dict) else {}), "gizlilik": "public"}
    try:
        kayit = json.loads(kayit_yolu.read_text(encoding="utf-8")) if kayit_yolu.exists() else {}
        dg.hedef_dogrula(komut, ayar)
        dg.yayin_kontrol(komut, [], {}, kayit, yurut=True)
        if any(r.get("panel_komut") == komut["id"] for r in kayit.values()):
            return "atlandi", "Bu komut zaten işlendi."
    except dg.Hata as h:
        return "atlandi", str(h)
    except (OSError, ValueError, TypeError, KeyError):
        return "elle_bak", "Gönderi kayıtları okunamadı."
    gun, saat = simdi.date().isoformat(), simdi.hour
    plan = []
    for p in platformlar:
        platform, bicim, sinir = KESIT_PLATFORM[p]
        if "gorseller" in komut:
            bicim, sinir = komut["ad"].removeprefix("instagram_"), "instagram"
        if kanal == "komixi":
            hesap, sir = KLIP_HESABI, hesap_sirri(tum, "youtube", KLIP_HESABI)
        else:
            hesap, sir = KLIP_ICERIK_DILI, hesap_sirri(tum, platform, KLIP_ICERIK_DILI)
        k = anahtar(x, hesap, platform, bicim)
        if k in kayit or komut.get("tekrar"):
            k = k.replace("|", "@" + komut["id"] + "|", 1)
        if k in kayit:
            return "atlandi", "Bu komut zaten işlendi."
        if bicim == "reel" and "kapak" not in video:
            return "atlandi", "Reels için kapak görseli yok; panelde yeniden işle ve Paylaş'a bas."
        if not sir:
            return "atlandi", f"{PLATFORM_ADI.get(p, p)} hesabının anahtarı yok."
        plan.append((p, platform, bicim, sinir, hesap, sir, k))
    if not plan:
        return "atlandi", "Bu video zaten paylaşılmış (gönderi defterinde kayıtlı); ikinci kez yüklenmedi."
    for p, platform, bicim, sinir, hesap, sir, k in plan:
        if kanal == "komixi":
            kurallar = klip_ayari(ayar)
            tavan = kurallar["komixi_gunluk_toplam"]
            if kip != "simdi":
                son, _, _ = son_gonderi(kayit, hesap, sinir, gizli_haric=True)
                if (son_gonderi_yakin(son, simdi, kurallar["en_az_ara_saat"])
                        or bugunku_tur_sayisi(kayit, sinir, hesap, gun, ("klip",), gizli=False)
                        >= kurallar["gunluk_en_fazla"]["youtube"]):
                    return "bekle", "Klip paylaşım aralığı veya günlük sınırı nedeniyle bekliyor."
            if komixi_bugunku_sayi(kayit, komixi_gun(simdi)) >= tavan:
                return "bekle", "Komixi günlük paylaşım tavanı doldu; yarın gönderilecek."
            if kip != "simdi" and klip_sessiz_saat_mi(a, saat):
                return "bekle", "Sessiz saat; sabah gönderilecek."
        else:
            if bugunku_sayi(kayit, sinir, hesap, gun) >= _tam_sayi((a.get("gunluk_en_fazla") or {}).get(sinir), 2):
                return "bekle", f"{PLATFORM_ADI.get(p, p)} günlük sınırı doldu; sonraki gün gönderilecek."
            if kip != "simdi" and sessiz_saat_mi(a, saat):
                return "bekle", "Sessiz saat; sabah gönderilecek."
    if dry_run:
        return "tamam", "Denemede seçildi (gönderilmedi): " + ", ".join(PLATFORM_ADI.get(p[0], p[0]) for p in plan)
    engel = _rezervasyon_oncesi_iptal(iptal_denetle, komut["id"])
    if engel:
        return engel
    if not callable(rezervasyon):
        return "bekle", "Yayın kaydı doğrulanamadı."
    if "gorseller" in komut:
        bayt = None
        try:
            for url, expected in zip(video["gorseller"], komut["gorseller"], strict=True):
                ks.jpeg_dogrula(ag.indir(url, azami=ks.JPEG_SINIR), expected)
        except ValueError:
            return "atlandi", "Görsel onaylanan JPEG ile aynı değil."
        except (PaylasimHatasi, OSError):
            return "bekle", "Görseller henüz hazır değil."
    else:
        medya = ig_video_adresi(video)
        if not medya.startswith("https://") or not ag.yayinda_mi(medya) or (
                "instagram" in platformlar and not ag.yayinda_mi(video["kapak"])):
            return "bekle", "Video henüz hazır değil."
        bayt = ag.indir(medya)
        if hashlib.sha256(bayt).hexdigest() != sha:
            return "atlandi", "Yayındaki video onaylanan sürümle aynı değil."
    hedefler = {}
    for p, platform, bicim, sinir, hesap, sir, key in plan:
        engel = _rezervasyon_oncesi_iptal(iptal_denetle, komut["id"])
        if engel:
            if not hedefler:
                return engel
            break
        durum, kimlik = _hedef_yayin(komut, a, ag, x, video, bayt, p, bicim, hesap, sir, key, simdi,
                                     iptal_denetle, rezervasyon, metin)
        if durum in ("bekle", "iptal"):
            if not hedefler:
                return durum, kimlik
            break  # Önceki hedef tamamlandı. Bütün komut yeniden denenemez.
        hedefler[p] = durum
        if durum != "tamam":
            break
        if klip_yolu and not komut.get("tekrar"):
            ks.baglanti_yaz(klip_yolu, x["id"], p, "https://www.youtube.com/shorts/" + kimlik)
    for p in platformlar:
        hedefler.setdefault(p, "gonderilmedi")
    durumlar = set(hedefler.values())
    durum = next(iter(durumlar)) if len(durumlar) == 1 else "kismi" if "tamam" in durumlar else "elle_bak"
    mesaj = {"tamam":"Yayın doğrulandı.", "kismi":"Bazı hedeflerde yayın tamamlanamadı. Hesapları kontrol edin.",
             "elle_bak":"Yayın sonucu doğrulanamadı. Hesabı kontrol edin.",
             "gonderilmedi":"Yayın gönderilmedi. Hedefi ve onayı kontrol edin."}
    return durum, {"ileti":mesaj[durum], "hedefler":hedefler}


class _GorselDurdur(Exception):
    """Instagram yayın isteğinden önce duruldu."""


def _ig_gorsel_paylas(ag, sir, ayar, urls, shas, caption, ilerle, denetle):
    surum = ayar.get("instagram_api_surumu", "v27.0")
    adres = f"https://{ig_sunucu(sir['TOKEN'])}/{surum}/{sir['USER_ID']}/media"
    items = list(zip(urls, shas, strict=True))
    ids = []

    def tekrar_dogrula(kontrol):
        for url, sha in kontrol:
            try:
                veri = ag.indir(url, azami=ks.JPEG_SINIR)
            except (OSError, http.client.HTTPException, PaylasimHatasi):
                raise _GorselDurdur("denetlenemedi") from None
            ks.jpeg_dogrula(veri, sha)

    def olustur(veri, kontrol):
        denetle()
        ilerle("gorsel_denendi", sira=len(ids) + 1)
        tekrar_dogrula(kontrol)
        denetle()
        code, body = ag.istek("POST", adres, veri={**veri, "access_token": sir["TOKEN"]})
        kid = body.get("id") if isinstance(body, dict) else None
        if (code not in (200, 201) or not isinstance(kid, str) or not re.fullmatch(r"[0-9]{1,30}", kid)
                or kid in ids or ig_bekle(ag, sir, surum, kid) != "FINISHED"):
            raise PaylasimHatasi("Görsel kapsayıcısı doğrulanamadı.")
        ids.append(kid)

    if len(items) == 1:
        olustur({"image_url": urls[0], "caption": caption}, items)
    else:
        for item in items:
            olustur({"image_url": item[0], "is_carousel_item": "true"}, [item])
        olustur({"media_type": "CAROUSEL", "children": ",".join(ids), "caption": caption}, items)
    ilerle("kapsayici")
    denetle()
    ilerle("yayim_denendi")
    tekrar_dogrula(items)
    denetle()
    return ig_yayimla(ag, sir, surum, ids[-1])


def _hedef_yayin(k, ayar, ag, x, video, bayt, p, bicim, hesap, sir, key, simdi, iptal, save, metin):
    """An acknowledged transition is the only authority to mutate a destination."""
    class KayitBelirsiz(Exception):
        pass

    frozen = k["hesaplar"][p]
    tekrar = k.get("tekrar", {})
    rec = dict(id=x["id"], dil=hesap, hesap=hesap, platform=p, bicim=bicim, sosyal_tur="klip",
               sahip=secrets.token_hex(16), hesap_kimligi=frozen, gizlilik="public", panel_komut=k["id"],
               video_sha256=k["video_sha256"], metin_ozeti=k["metin_ozeti"], nesil=tekrar.get("nesil", 1),
               niyet_zamani=simdi.isoformat(timespec="seconds"))
    if tekrar:
        rec["izin"] = tekrar["izin"]
    if k.get("ham_sha256"):
        rec["ham_sha256"] = k["ham_sha256"]

    def ilerle(asama, durum="niyet", **alan):
        yeni = dict(rec, asama=asama, durum=durum, **alan)
        try:
            if save(key, dict(yeni)) is not True:
                raise KayitBelirsiz()
        except Exception:
            raise KayitBelirsiz() from None
        rec.update(yeni)

    def denetle():
        if "gorseller" in k:
            engel = _rezervasyon_oncesi_iptal(iptal, k["id"])
            if engel:
                # This guard is called only before a POST, never after media_publish.
                raise _GorselDurdur(engel[0])
            return
        if iptal(k["id"]) is not False:
            raise PaylasimHatasi("İptal denetimi başarısız.")

    def yayin_once(**_):
        denetle()
        ilerle("yayim_denendi")
        denetle()

    try:
        token = _hesap_dogrula(ayar, ag, p, sir, frozen)
        if "gorseller" in k:
            rec.update(ad=k["ad"], gorseller=list(k["gorseller"]), sira=0)
        elif p == "instagram":
            poster = ag.indir(video["kapak"], azami=10 * 1024 * 1024)
            if not poster or hashlib.sha256(poster).hexdigest() + ".jpg" != k["poster"]:
                return "gonderilmedi", None
            rec["poster"] = k["poster"]
        engel = _rezervasyon_oncesi_iptal(iptal, k["id"])
        if engel:
            return engel
        ilerle("ayrildi")
        if "gorseller" in k:
            sonuc = _ig_gorsel_paylas(ag, sir, ayar, video["gorseller"], rec["gorseller"],
                                      metin["aciklama"], ilerle, denetle)
        elif p == "instagram":
            sonuc = ig_paylas(ag, sir, "tr", x, ayar, lambda **_: ilerle("kapsayici"), video,
                              once=denetle, yayin_once=yayin_once, onay=metin)
        else:
            sonuc = yt_paylas(ag, sir, "tr", x, "", ayar, yayin_once, video, bayt=bayt, tok=token, once=denetle, onay=metin)
        kimlik = sonuc["kimlik"]
        if not re.fullmatch(r"[A-Za-z0-9_-]{11}" if p == "youtube" else r"[0-9]{1,30}", kimlik):
            raise ValueError()
        ilerle("dogrulandi", "tamam", kimlik=kimlik, dogrulandi=True, zaman=simdi.isoformat(timespec="seconds"))
        return "tamam", kimlik
    except _GorselDurdur as stop:
        confirmed = stop.args[0] == "iptal"
        try:
            ilerle("durdu", "gonderilmedi", durdurma="iptal" if confirmed else "denetlenemedi")
        except KayitBelirsiz:
            return "elle_bak", None
        if confirmed:
            return "iptal", "Panelden iptal edildi. Görsel yayımlanmadı."
        return "gonderilmedi", None
    except KayitBelirsiz:
        return "elle_bak", None
    except Exception:
        belirsiz = rec.get("asama") in ("yayim_denendi", "gorsel_denendi")
        durum = "elle_bak" if belirsiz else "gonderilmedi"
        if rec.get("asama"):
            try:
                ilerle("belirsiz" if belirsiz else "durdu", durum)
            except KayitBelirsiz:
                return "elle_bak", None
        return durum, None


PLATFORM_ADI = {"youtube": "YouTube Shorts", "instagram": "Instagram Reels"}


BILDIRIM_SIRRI = "KLIP_BILDIRIM_ADRESI"


def _json_gonder(adres: str, govde: dict, zaman: float = 20) -> int:
    """JSON POST (yalnız standart kütüphane). Adres hata iletisine/loga ASLA yazılmaz. -> HTTP durum kodu; ağ hatasında OSError."""
    req = urllib.request.Request(adres, data=json.dumps(govde).encode("utf-8"), method="POST",
                                 headers={"Content-Type": "application/json", "User-Agent": UA})
    try:
        with urllib.request.urlopen(req, timeout=zaman) as r:
            return r.status
    except urllib.error.HTTPError as h:
        return h.code


def klip_bildirimi_gonder(gizli: list[dict], ortam=None, cikti=print, gonder=None) -> bool:
    """Otomatik gizli yüklenen Shorts için tek Telegram mesajı (n8n webhook, sır KLIP_BILDIRIM_ADRESI).
    Yükleme yoksa mesaj yok; sır yoksa sessizce atlanır; hata turu DÜŞÜRMEZ (uyarı loglanır, adres yazılmaz). -> gönderildi mi"""
    gizli = [g for g in (gizli or []) if g.get("kimlik")]
    if not gizli:
        return False
    adres = ((os.environ if ortam is None else ortam).get(BILDIRIM_SIRRI) or "").strip()
    if not adres.startswith(("http://", "https://")):
        cikti(f"UYARI: Telegram bildirimi atlandı ({BILDIRIM_SIRRI} sırrı yok); {len(gizli)} gizli Shorts yüklendi.")
        return False
    try:
        kod = (gonder or _json_gonder)(adres, {"metin": ks.bildirim_metni(gizli)[:3500]})
    except Exception as h:  # noqa: BLE001 — bildirim hatası turu düşürmez; adres hata metnine sızmasın diye yalnız tür yazılır
        cikti(f"UYARI: Telegram bildirimi gönderilemedi ({type(h).__name__}); {len(gizli)} gizli Shorts yüklendi.")
        return False
    if 200 <= kod < 300:
        cikti(f"KLIP_BILDIRIM: gönderildi ({len(gizli)} gizli Shorts)")
        return True
    cikti(f"UYARI: Telegram bildirimi gönderilemedi (HTTP {kod}); {len(gizli)} gizli Shorts yüklendi.")
    return False


def selftest() -> int:
    # X (Twitter) resmî OAuth 1.0a imza örneği: "Creating a signature" belgesindeki değerler.
    bas = oauth1_baslik(
        "POST", "https://api.twitter.com/1.1/statuses/update.json",
        "xvz1evFS4wEEPTGEFPHBog", "kAcSOqF21Fu85e7zjz7ZN2U4ZRhfV3WpwPAoE3Z7kBw",
        "370773112-GmHxMAgYyLbNEtIKZeRNFsMKPR9EyMZeS9weJAEb", "LswwdoUaIvS8ltyTt5jkRh4J50vUPVVHtR2YPi5kE",
        params={"status": "Hello Ladies + Gentlemen, a signed OAuth request!", "include_entities": "true"},
        nonce="kYjzVBB8Y0ZFabxSWbWovY3uYSQ2pTgmZeNu2VS4cg", zaman=1318622958,
    )
    beklenen = 'oauth_signature="hCtSmYh%2BiHYCEqBWrE7C7hYmtUk%3D"'
    ok = beklenen in bas
    print("OAuth imza testi:", "GEÇTİ" if ok else f"KALDI\n{bas}")
    veri = json.loads(ICERIK.read_text(encoding="utf-8"))
    uzun = 0
    for x in veri:
        for d in DILLER:
            for mod in ("gonderide", "profilde"):
                m = x_metin(d, x, paylasim_linki(d, x, "x"), mod)
                n = len(m) - (len(paylasim_linki(d, x, "x")) - 23 if mod == "gonderide" else 0)
                if n > 280:
                    uzun += 1
                    print("UZUN:", d, x["id"], n)
            g = yt_govde(d, x, paylasim_linki(d, x, "youtube"), {})
            if len(ig_aciklama(d, x)) > 2200 or len(g["snippet"]["title"]) > 100 or len(g["snippet"]["description"].encode()) > 5000:
                uzun += 1
                print("UZUN (IG/YT):", d, x["id"])
    print("Metin uzunluk testi:", "GEÇTİ" if not uzun else f"KALDI ({uzun})")
    # kayıt göçü ve anahtar
    ornek = [{"id": "a-1", "otomasyon": {"konu": "konu-a"}}, {"id": "b-2"}]
    yeni, goc = kayit_goc({"a-1|tr|instagram": {"zaman": "2026-11-14T10:00:00+00:00", "kimlik": "1"},
                           "b-2|en|x|gorsel": {"durum": "tamam"}}, ornek)
    goc_ok = (goc and yeni["konu-a|tr|instagram|gorsel"]["durum"] == "tamam" and "b-2|en|x|gorsel" in yeni
              and anahtar(ornek[0], "tr", "instagram", "reel") == "konu-a|tr|instagram|reel")
    print("Kayıt göçü testi:", "GEÇTİ" if goc_ok else "KALDI")
    return 0 if ok and not uzun and goc_ok else 1


if __name__ == "__main__":
    sys.exit(main())
