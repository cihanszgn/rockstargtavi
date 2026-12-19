"""Salt okunur anahtar kontrolü (GitHub Actions "Anahtar kontrolu" iş akışı çalıştırır).

Ne yapar: Instagram TR anahtarının izin adlarını, iki YouTube hesabının (ctrl-agame = tr, Komixi = klip) kapsam adlarını
ve anahtarın gerçekte bağlı olduğu kanalı gösterir; kanalı `sosyal/marka-kimlik.json` içindeki ayrı ayarlanmış kimlikle
karşılaştırır. Hiçbir şey yazmaz, silmez, paylaşmaz: istek katmanı yalnız GET'e (ve Google OAuth yenilemesinin POST'una)
izin verir. Anahtar değerleri çıktıya asla yazılmaz (hata metni anahtarı yansıtsa bile maskelenir).
Komixi Instagram kullanmaz; IG_KLIP_* anahtarlarına dokunulmaz.

Çıkış kodu: 0 = sorun yok (kimlik ayarlanmamışsa da 0, ne yapılacağı yazılır); 1 = ayarlı kimlik tutmadı.
"""
from __future__ import annotations

import json
import os
import pathlib
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from typing import Callable

KOK = pathlib.Path(__file__).resolve().parents[1]
KIMLIK_YOLU = KOK / "sosyal" / "marka-kimlik.json"
TOKEN_URL = "https://oauth2.googleapis.com/token"
GRAPH = "https://graph.facebook.com/v27.0/"
YT_HESAPLARI = (("tr", "ctrl-agame"), ("klip", "Komixi"))
# Değeri bilinmeyen (başka hesaptan, hata metninden yansıyan) anahtar biçimleri de maskelenir.
ANAHTAR_BICIMI = re.compile(r"(?:ya29\.|EAA|IGAA|1//|GOCSPX-)[A-Za-z0-9._\-/]{4,}")

Istek = Callable[..., dict]


class SaltOkunurIhlali(RuntimeError):
    """Anahtar kontrolü yazma isteği göndermeye kalktı (kod hatası; istek ağa gitmedi)."""


def salt_okunur(istek: Istek) -> Istek:
    """Yalnız GET ve OAuth yenileme POST'unu geçiren bekçi."""
    def bekci(yontem, url, veri=None, basliklar=None):
        if yontem != "GET" and not (yontem == "POST" and url == TOKEN_URL):
            raise SaltOkunurIhlali(f"salt okunur kontrol {yontem} {url.split('?')[0]} istedi")
        return istek(yontem, url, veri, basliklar)
    return bekci


def urllib_istek(yontem, url, veri=None, basliklar=None) -> dict:
    """Gerçek ağ katmanı: JSON yanıtı ya da {"_hata": "HTTP kod: ileti"} döndürür."""
    try:
        govde = urllib.parse.urlencode(veri).encode() if veri else None
        req = urllib.request.Request(url, data=govde, headers=basliklar or {}, method=yontem)
        with urllib.request.urlopen(req, timeout=30) as y:
            return json.load(y)
    except urllib.error.HTTPError as h:
        metin = h.read().decode("utf-8", "replace")
        try:
            hata = json.loads(metin).get("error")
        except (ValueError, AttributeError):
            hata = None
        if isinstance(hata, dict):
            hata = hata.get("message")
        return {"_hata": f"HTTP {h.code}: {hata or 'ayrinti yok'}"}
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as u:
        return {"_hata": f"baglanti hatasi: {getattr(u, 'reason', u)}"}


class _Maskeleyici:
    """Bilinen sır değerlerini (ve yenilemede dönen erişim anahtarlarını) çıktıdan *** ile siler."""

    def __init__(self, yaz: Callable[[str], None], sirlar: list[str]):
        self._yaz = yaz
        self._gizli: set[str] = {s for s in sirlar if s and len(s) >= 8}

    def ekle(self, s: str) -> None:
        if s and len(s) >= 8:
            self._gizli.add(s)

    def __call__(self, *parca) -> None:
        metin = " ".join(str(p) for p in parca)
        for s in sorted(self._gizli, key=len, reverse=True):
            metin = metin.replace(s, "***")
        self._yaz(ANAHTAR_BICIMI.sub("***", metin))


def _gun(saniye) -> str:
    if not saniye:
        return "suresiz"
    t = datetime.fromtimestamp(int(saniye), timezone.utc)
    return f"{t:%Y-%m-%d} ({(t - datetime.now(timezone.utc)).days} gun kaldi)"


def kimlikleri_oku(yol: pathlib.Path) -> dict[str, str]:
    """hesap (tr|klip) -> ayarlı YouTube kanal kimliği ('' = ayarlanmamış)."""
    try:
        d = json.loads(pathlib.Path(yol).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    h = d.get("hesaplar") if isinstance(d, dict) else None
    if not isinstance(h, dict):
        return {}
    return {k: str((v or {}).get("youtube_kanal_kimligi") or "").strip() for k, v in h.items() if isinstance(v, dict)}


def _instagram(ortam, al, yaz) -> None:
    yaz("== Instagram TR ==")
    ig = ortam.get("IG_TR_TOKEN", "")
    kim = ortam.get("IG_TR_USER_ID", "")
    if not ig:
        yaz("anahtar yok")
        return
    if not ig.startswith("EAA"):
        yaz("tur: Instagram girisli (IGAA)")
        d = al("GET", "https://graph.instagram.com/me?" + urllib.parse.urlencode(
            {"fields": "user_id,username,account_type", "access_token": ig}))
        yaz("sorgulanamadi: " + d["_hata"] if "_hata" in d else f"hesap: {d.get('username')} ({d.get('account_type')})")
        yaz("izin listesi: bu anahtar turunde sorulamiyor")
        return
    yaz("tur: Facebook girisli (EAA)")
    d = al("GET", "https://graph.facebook.com/debug_token?" + urllib.parse.urlencode({"input_token": ig, "access_token": ig}))
    v = d.get("data") if isinstance(d.get("data"), dict) else {}
    if "_hata" in d or not v:
        yaz("bitis tarihi sorulamadi:", d.get("_hata") or "bos yanit")
    else:
        yaz("gecerli:", v.get("is_valid"))
        yaz("anahtar turu:", v.get("type"))
        yaz("bitis:", _gun(v.get("expires_at")))
        yaz("veri erisimi bitis:", _gun(v.get("data_access_expires_at")))

    def dene(ad, yol, **alan):
        y = al("GET", GRAPH + yol + "?" + urllib.parse.urlencode({**alan, "access_token": ig}))
        if not isinstance(y, dict):
            y = {"data": y}
        yaz(f"{ad}:", "yok -> " + y["_hata"] if "_hata" in y else "var")
        return y

    ben = dene("anahtar gecerli", "me", fields="id", metadata="1")
    ust = ben.get("metadata")
    yaz("anahtar sahibi turu:", ust.get("type", "bilinmiyor") if isinstance(ust, dict) else "bilinmiyor")
    if kim:
        dene("hesap bilgisi okuma", kim, fields="username,followers_count,media_count")
        m = dene("gonderileri okuma", kim + "/media", fields="id,comments_count", limit="1")
        ilk = ((m.get("data") or [{}])[0] or {}).get("id") if isinstance(m.get("data"), list) else None
        if ilk:
            dene("yorumlari okuma", ilk + "/comments", fields="id", limit="1")
            dene("gonderi istatistigi", ilk + "/insights", metric="reach")
        dene("hesap istatistigi", kim + "/insights", metric="reach", period="day")
        dene("gunluk yayin hakki", kim + "/content_publishing_limit", fields="quota_usage,config")
    izin = al("GET", GRAPH + "me/permissions?" + urllib.parse.urlencode({"access_token": ig}))
    if "_hata" in izin:
        yaz("izin listesi alinamadi:", izin["_hata"])
        return
    yaz("izinler (ad: durum):")
    for i in izin.get("data") or []:
        if isinstance(i, dict):
            yaz(f"  {i.get('permission')}: {i.get('status')}")
    verildi = any(isinstance(i, dict) and i.get("permission") == "instagram_manage_contents"
                  and i.get("status") == "granted" for i in izin.get("data") or [])
    yaz("gonderi silme izni (instagram_manage_contents):", "var" if verildi else "yok")


def _youtube(ortam, al, yaz, hesap, marka, beklenen) -> bool:
    """True = sorun yok; False = ayarlı kimlik tutmadı."""
    yaz(f"== YouTube {marka} ({hesap}) ==")
    on = f"YT_{hesap.upper()}_"
    sir = {a: (ortam.get(on + a) or "").strip() for a in ("CLIENT_ID", "CLIENT_SECRET", "REFRESH_TOKEN")}
    if not all(sir.values()):
        yaz("anahtar yok")
        return True
    t = al("POST", TOKEN_URL, {"client_id": sir["CLIENT_ID"], "client_secret": sir["CLIENT_SECRET"],
                               "refresh_token": sir["REFRESH_TOKEN"], "grant_type": "refresh_token"})
    if "_hata" in t or not t.get("access_token"):
        yaz("yenilenemedi:", t.get("_hata") or "erisim anahtari donmedi")
        return not beklenen
    izinler = sorted(s.rsplit("/", 1)[-1] for s in str(t.get("scope", "")).split())
    yaz("yenileme calisiyor: evet")
    yaz("izinler:", ", ".join(izinler))
    yaz("kanal yonetimi (force-ssl):", "var" if "youtube.force-ssl" in izinler else "yok")
    k = al("GET", "https://www.googleapis.com/youtube/v3/channels?part=id,snippet&mine=true",
           None, {"Authorization": "Bearer " + t["access_token"]})
    ogeler = k.get("items") if isinstance(k.get("items"), list) else []
    if "_hata" in k or len(ogeler) != 1:
        yaz("bagli kanal okunamadi:", k.get("_hata") or f"{len(ogeler)} kanal dondu")
        return not beklenen
    kid = str(ogeler[0].get("id") or "")
    ad = str((ogeler[0].get("snippet") or {}).get("title") or "")
    yaz(f"bagli kanal: {kid} ({ad})")
    if not beklenen:
        yaz(f"kanal kimligi ayarlanmamış: yukaridaki kimlik dogruysa sosyal/marka-kimlik.json icinde "
            f"hesaplar.{hesap}.youtube_kanal_kimligi alanina yazin; yazilana dek bu hesapta duzenleme kapali kalir")
        return True
    if kid == beklenen:
        yaz("marka kimligi: eşleşiyor")
        return True
    yaz(f"marka kimligi: EŞLEŞMİYOR (beklenen {beklenen}); bu anahtar yanlis kanala bagli, duzenleme yapilmaz")
    return False


def calistir(ortam: dict, istek: Istek, kimlik_yolu: pathlib.Path, yaz: Callable[[str], None]) -> int:
    maske = _Maskeleyici(yaz, [v for k, v in ortam.items() if "TOKEN" in k or "SECRET" in k])
    bekci = salt_okunur(istek)

    def al(yontem, url, veri=None, basliklar=None):
        d = bekci(yontem, url, veri, basliklar)
        d = d if isinstance(d, dict) else {"data": d}
        if "_hata" in d and ("googleapis.com" in url or url == TOKEN_URL):
            kod = re.search(r"HTTP (\d{3})", str(d["_hata"]))
            d = {"_hata": "YouTube isteği başarısız" + (f" (HTTP {kod.group(1)})" if kod else "")}
        if url == TOKEN_URL:
            maske.ekle(str(d.get("access_token") or ""))
        return d

    _instagram(ortam, al, maske)
    kimlik = kimlikleri_oku(kimlik_yolu)
    tamam = True
    for hesap, marka in YT_HESAPLARI:
        tamam = _youtube(ortam, al, maske, hesap, marka, kimlik.get(hesap, "")) and tamam
    return 0 if tamam else 1


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    return calistir(dict(os.environ), urllib_istek, KIMLIK_YOLU, lambda m: print(m, flush=True))


if __name__ == "__main__":
    raise SystemExit(main())
