"""Komixi Faz C: klip kütüphanesi, PC ajanı (WebSocket), iş kuyruğu, medya deposu, klip düzenleme ve stiller.

Ağır iş (yeniden basma, önizleme, paylaşıma hazırlama) sunucuda YAPILMAZ: Cio'nun bilgisayarındaki
`tools/panel_ajan.py` Tailscale üzerinden dışarı doğru WebSocket açar (/ajan/ws), işleri buradan kiralar,
sonucu (PNG/MP4/kütüphane) HTTP ile geri koyar. Bilgisayar kapalıyken işler sırada bekler.

Güvenlik: ajan yalnız `Authorization: Bearer <anahtar>` ile girer; sunucu anahtarın kendisini değil SHA-256
özetini tutar (.env KOMIXI_AJAN_OZET). Panel sayfaları oturum + CSRF ister; medya yalnız girişli okunur.
Paylaşım hiçbir zaman buradan doğrudan yapılmaz: Cio'nun onayladığı `komixi_paylas` komutu yazıcıyla
kuyruğa girer, GitHub akışı yükler (yazma.onay).
"""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import os
import re
import secrets
import shutil
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from starlette.concurrency import run_in_threadpool
from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse, RedirectResponse, Response
from starlette.routing import Route, WebSocketRoute
from starlette.websockets import WebSocket, WebSocketDisconnect

AGIR = ("temiz_uret", "onizleme", "yeniden_isle", "surum_geri", "paylas_hazirla", "arsivle", "kesit_isle",
        "kesit_hazirla")
HAFIF = ("esitle", "yazi_onizle", "stil_kare", "metin_kaydet", "kaldir", "kurtar", "geri_getir")
IS_TURLERI = AGIR + HAFIF
IS_AD = {"temiz_uret": "Yazısız kesim üretme", "onizleme": "Telefon önizlemesi", "yeniden_isle": "Yazıyı yeniden basma",
         "surum_geri": "Eski sürüme dönme", "paylas_hazirla": "Paylaşıma hazırlama", "arsivle": "Arşive taşıma",
         "esitle": "Kütüphaneyi eşitleme", "yazi_onizle": "Yazı önizleme karesi", "stil_kare": "Stil önizleme karesi",
         "metin_kaydet": "Başlık/açıklama kaydı", "kaldir": "Bekleyenlerden kaldırma", "kurtar": "Elenen klibi kurtarma",
         "geri_getir": "Kaldırılanı geri getirme", "kesit_isle": "Yüklenen kesiti hazırlama",
         "kesit_hazirla": "Kesiti paylaşıma hazırlama"}
IS_DURUM = {"bekliyor": ("Sırada", "notr"), "calisiyor": ("Bilgisayarda çalışıyor", "uyari"), "tamam": ("Bitti", "iyi"),
            "hata": ("Hata", "kotu"), "iptal": ("İptal edildi", "notr")}
KIRA_SN = {True: 20 * 60, False: 3 * 60}       # ağır / hafif iş kirası: ajan bu sürede bitirmezse iş sıraya döner
AZAMI_DENEME = 3
CEVRIMICI_SN = 45                             # ajan 15 sn'de bir durum yollar; 45 sn sessizlik = kapalı
KOTA = int(float(os.environ.get("KOMIXI_MEDYA_KOTA") or 2.0e9))
DISK_TABAN = int(float(os.environ.get("KOMIXI_DISK_TABAN") or 5.0e9))
AZAMI_MEDYA = 200 * 1024 * 1024
AZAMI_KUTUPHANE = 8 * 1024 * 1024
AZAMI_WS_MESAJ = 256 * 1024
SAKLA_IS = 400
# Sonucu bir medya dosyası olan işler: bitti raporunda bu anahtarlar sunucuda var olan bir medya adı taşımalı.
MEDYA_SONUC = {"stil_kare": ("png",), "yazi_onizle": ("png",)}
HATA_BEKLE_SN = 3600  # önbellekli istekte yakın zamanda hata veren iş her sayfa açılışında yeniden kurulmaz
MEDYA_AD = re.compile(r"^[0-9a-f]{64}\.(mp4|jpg|png)$")
KLIP_KIMLIK = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{2,120}$")
RENK = re.compile(r"^#[0-9A-Fa-f]{6}$")
TR = timezone(timedelta(hours=3))
ICERIK = {"mp4": "video/mp4", "jpg": "image/jpeg", "png": "image/png"}
DURUM_AD = {"bekliyor": "Onay bekliyor", "hazir": "Paylaşıma hazır", "yayinda": "Yayında", "elendi": "Elendi",
            "kaldirildi": "Kaldırıldı"}
SIRALAR = {"yeni": "En yeni", "eski": "En eski", "puan": "Jüri puanı", "sure": "Süre"}
SAYFA_BOY = 24


def _simdi() -> float:
    return time.time()


def _iso(t: float | None) -> str:
    return datetime.fromtimestamp(t, timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z") if t else ""


def _yaz_atomik(yol: Path, veri) -> None:
    gecici = yol.with_name(yol.name + f".{secrets.token_hex(4)}.tmp")
    gecici.write_text(json.dumps(veri, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    os.replace(gecici, yol)


def _oku(yol: Path, varsayilan):
    try:
        v = json.loads(yol.read_text(encoding="utf-8"))
        return v if isinstance(v, type(varsayilan)) else varsayilan
    except (OSError, ValueError):
        return varsayilan


def _kisa(v, n: int) -> str:
    return str(v if v is not None else "")[:n]


# ======================================================================= merkez (durum)
class Merkez:
    """Ajan bağlantısı, iş kuyruğu (isler.json), kütüphane (kutuphane.json) ve medya deposu. İş parçacığı güvenli."""

    def __init__(self, kok: Path, ajan_ozet: str = ""):
        self.kok = Path(kok)
        self.medya = self.kok / "medya"
        self.medya.mkdir(parents=True, exist_ok=True)
        ozet = (ajan_ozet or "").strip().lower()
        self.ozet = ozet if re.fullmatch(r"[0-9a-f]{64}", ozet) else ""
        self.ws: WebSocket | None = None
        self.dongu: asyncio.AbstractEventLoop | None = None
        self.son_mesaj = 0.0
        self.baglandi = 0.0
        self.ajan: dict = {}
        self._temizlik_paylas_rez=set()
        self._k = threading.RLock()
        # Ajandan gelen her merhaba/durum mesajı sayılır: kirası dolan iş, ajan hâlâ bağlıyken ondan haber gelmeden
        # yeniden kiralanmaz (uykudan uyanan bilgisayar önce iş isteyip sonra durum yollayabilir).
        self._durum_donem, self._durum_sayac = secrets.token_hex(4), 0
        self._isler: list[dict] = _oku(self.kok / "isler.json", {}).get("isler") or []
        self._kut: dict | None = None
        self._kut_an = -1.0

    # ------------------------------------------------------------------ ajan
    def ajan_acik(self) -> bool:
        return self.ws is not None and _simdi() - self.son_mesaj < CEVRIMICI_SN

    def anahtar_dogru(self, baslik: str | None) -> bool:
        if not self.ozet or not baslik or not baslik.startswith("Bearer "):
            return False
        ozet = hashlib.sha256(baslik[7:].strip().encode("utf-8")).hexdigest()
        return hmac.compare_digest(ozet, self.ozet)

    def ajan_ozeti(self) -> dict:
        d = self.ajan.get("durum") or {}
        with self._k:
            bekleme = next((i["bekleme"] for i in self._isler
                            if i["durum"] == "calisiyor" and i.get("bekleme")), None)
            etkin = next((i["tur"] for i in self._isler if i["durum"] == "calisiyor"), "")
        tur = _kisa(d.get("agir_is") or d.get("hafif_is"), 40) or etkin
        not_ = (f"{bekleme['neden']} sürüyor." if bekleme else
                f"Şu an {IS_AD.get(tur, tur)}." if tur else "Panelden iş bekleniyor.")
        if etkin and not tur.strip() == "":
            if not d.get("agir_is") and not d.get("hafif_is") and not bekleme:
                not_ = "İş bilgisayara iletildi; çalışma durumu henüz doğrulanmadı."
        return {"is_notu": not_, "acik": self.ajan_acik(), "yapilandirildi": bool(self.ozet), "son_gorulme": _iso(self.son_mesaj or None),
                "surum": _kisa(self.ajan.get("surum"), 40), "agir_is": _kisa(d.get("agir_is"), 40),
                "hafif_is": _kisa(d.get("hafif_is"), 40), "disk_bos_gb": d.get("disk_bos_gb")}

    # ------------------------------------------------------------------ işler
    def _kaydet(self) -> None:
        bitmis = [i for i in self._isler if i["durum"] in ("tamam", "hata", "iptal")]
        if len(self._isler) > SAKLA_IS and bitmis:
            at = {i["id"] for i in sorted(bitmis, key=lambda i: i["guncelleme"])[:len(self._isler) - SAKLA_IS]}
            self._isler = [i for i in self._isler if i["id"] not in at]
        _yaz_atomik(self.kok / "isler.json", {"surum": 1, "isler": self._isler})

    def _temizlik_izinleri(self):
        yol = self.kok / "temizlik-izinleri.json"
        if not yol.exists(): return {}
        veri = json.loads(yol.read_text(encoding="utf-8"))
        if not isinstance(veri,dict): raise ValueError("temizlik izinleri bozuk")
        return veri

    def temizlik_donuk(self, kimlik):
        with self._k:
            try: return kimlik in self._temizlik_izinleri()
            except (OSError,ValueError,TypeError): return True

    def temizlik_paylas_onay_al(self, komut):
        """Reserve the same clip under the cleanup lock before async durable queue writing."""
        i=komut.get("oge")
        with self._k:
            o=self.oge(i)
            if i in self._temizlik_paylas_rez or self.temizlik_donuk(i) or not surum_tutuyor(o,komut) or o.get("durum") in ("yayinda","kaldirildi","elendi") or o.get("yerel_medya") is False:
                return False
            self._temizlik_paylas_rez.add(i)
            return True

    def temizlik_paylas_onay_birak(self, komut):
        with self._k:self._temizlik_paylas_rez.discard(komut.get("oge"))

    def temizlik_izni(self, veri: dict, *, queue_clear=None) -> bool:
        """Atomic server-side queue freeze; survives disconnect/crash. Never grant on unknown."""
        if not isinstance(veri,dict) or set(veri)!={"id","video_id","channel_id","media_sha256","generation"}: return False
        i, vid, channel, sha, gen = (veri[k] for k in ("id","video_id","channel_id","media_sha256","generation"))
        if not (isinstance(i,str) and KLIP_KIMLIK.fullmatch(i) and isinstance(vid,str) and re.fullmatch(r"[A-Za-z0-9_-]{11}",vid)
                and isinstance(channel,str) and re.fullmatch(r"UC[A-Za-z0-9_-]+",channel)
                and isinstance(sha,str) and re.fullmatch(r"[0-9a-f]{64}",sha) and type(gen) is int and gen>0): return False
        with self._k:
            if not self.ajan_acik() or "temizlik-drive-v2" not in str(self.ajan.get("surum") or "") or i in self._temizlik_paylas_rez: return False
            if not callable(queue_clear) or queue_clear(i) is not True: return False
            if any(j.get("oge")==i and j.get("durum") in ("bekliyor","calisiyor") for j in self._isler): return False
            o=self.oge(i)
            if not (isinstance(o,dict) and o.get("durum")=="yayinda" and o.get("video_sha256")==sha
                    and o.get("youtube_url")==f"https://www.youtube.com/shorts/{vid}"): return False
            try:
                izin=self._temizlik_izinleri()
                if i in izin: return izin[i]==veri
                izin[i]=dict(veri)
                _yaz_atomik(self.kok / "temizlik-izinleri.json", izin)
            except (OSError,ValueError,TypeError): return False
            return True

    def is_ekle(self, tur: str, veri: dict, kim: str = "", anahtar: str = "", onbellek: bool = False) -> dict:
        """Yeni iş (ya da aynı anahtarla zaten sırada/çalışan iş). onbellek=True: aynı anahtarla biten ve medyası
        duran iş yeniden kullanılır (önizleme kareleri)."""
        if tur not in IS_TURLERI:
            raise ValueError("izin verilmeyen iş türü")
        anahtar = anahtar or f"{tur}:{json.dumps(veri, sort_keys=True, ensure_ascii=False)}"
        with self._k:
            if veri.get("oge") and self.temizlik_donuk(veri["oge"]):
                raise ValueError("Klip gizli yüklendi; yerel medya temizleme korumasında.")
            for i in reversed(self._isler):
                if i["anahtar"] != anahtar:
                    continue
                if i["durum"] in ("bekliyor", "calisiyor"):
                    return i
                if onbellek and i["durum"] == "tamam":
                    adlar = _medya_adlari(i.get("sonuc"))
                    if (adlar or tur not in MEDYA_SONUC) and all(self.medya_yol(a) for a in adlar):
                        return i
                if onbellek and i["durum"] == "hata" and _simdi() - i["guncelleme"] < HATA_BEKLE_SN:
                    return i
                break
            an = _simdi()
            yeni = {"id": secrets.token_hex(12), "tur": tur, "agir": tur in AGIR, "veri": veri, "anahtar": anahtar,
                    "oge": _kisa(veri.get("oge"), 130), "durum": "bekliyor", "kim": _kisa(kim, 80),
                    "olusturma": an, "guncelleme": an, "deneme": 0, "kira": 0.0, "sonuc": None, "hata": ""}
            self._isler.append(yeni)
            self._kaydet()
            return yeni

    def is_bul(self, kimlik: str) -> dict | None:
        with self._k:
            return next((dict(i) for i in self._isler if i["id"] == kimlik), None)

    def kira_tara(self) -> None:
        an = _simdi()
        with self._k:
            degisti = False
            for i in self._isler:
                if i["durum"] == "calisiyor" and i["kira"] < an:
                    degisti = True
                    self._geri_koy(i, "Bilgisayar işi zamanında bitiremedi (kapanmış ya da uykuya geçmiş olabilir).",
                                   kira_doldu=True)
            if degisti:
                self._kaydet()

    def _durum_isareti(self) -> str:
        return f"{self._durum_donem}:{self._durum_sayac}"

    def _durum_geldi(self) -> None:
        with self._k:
            self._durum_sayac += 1

    def _geri_koy(self, i: dict, neden: str, kira_doldu: bool = False, gercek_hata: bool = False) -> None:
        # kira_doldu: iş bilgisayarda hâlâ sürüyor olabilir (uyku); aynı deneme bildirirse geri yazılır
        i["kira_doldu"] = kira_doldu
        i["doldu_isaret"] = self._durum_isareti() if kira_doldu else ""
        if gercek_hata:
            i['hata_sayisi'] = i.get('hata_sayisi', 0) + 1
        if gercek_hata and i['hata_sayisi'] >= AZAMI_DENEME:
            i.update(durum="hata", hata=f"{neden} İş {AZAMI_DENEME} kez hata verdi; yeniden başlatabilirsin.",
                     guncelleme=_simdi())
        else:
            i.update(durum="bekliyor", kira=0.0, guncelleme=_simdi(), hata=neden)

    def is_al(self, agir: bool) -> dict | None:
        """Sıradaki işi kiralar (önce en eski). Paylaşıma hazırlama en öne alınır."""
        self.kira_tara()
        with self._k:
            isaret = self._durum_isareti()
            adaylar = [i for i in self._isler if i["durum"] == "bekliyor" and i["agir"] == agir
                       and not (i.get("kira_doldu") and self.ws is not None and i.get("doldu_isaret") == isaret)]
            if not adaylar:
                return None
            adaylar.sort(key=lambda i: (i["tur"] not in ("paylas_hazirla", "kesit_hazirla"), i["olusturma"]))
            i = adaylar[0]
            i.pop("bekleme", None)
            i.update(durum="calisiyor", deneme=i["deneme"] + 1, kira=_simdi() + KIRA_SN[agir], guncelleme=_simdi(),
                     jeton=secrets.token_hex(8), kira_doldu=False)
            self._kaydet()
            return {"id": i["id"], "tur": i["tur"], "veri": i["veri"], "deneme": i["deneme"], "jeton": i["jeton"]}

    def _kirali(self, kimlik: str, jeton) -> dict | None:
        """Yalnız işin son kirasını alan deneme bitirebilir/hata bildirebilir: kirası dolup sıraya dönen ve yeniden
        verilen işi eski deneme kapatamaz (DA #7)."""
        i = next((x for x in self._isler if x["id"] == kimlik), None)
        if i is None or i["durum"] != "calisiyor" or not isinstance(jeton, str) or not jeton \
                or not secrets.compare_digest(jeton, str(i.get("jeton") or "")):
            return None
        return i

    @staticmethod
    def _calisan_coz(calisan, adet: int) -> dict[str, str]:
        """Ajanın bildirdiği 'id.jeton' listesini {id: jeton} yapar; jetonsuz kayıt hiçbir işe dokunmaz."""
        s = {}
        for x in (calisan or [])[:adet]:
            kimlik, _, jeton = str(x).partition(".")
            if kimlik and jeton:
                s[kimlik] = jeton
        return s

    def is_bitti(self, kimlik: str, sonuc, jeton=None) -> bool:
        with self._k:
            i = self._kirali(kimlik, jeton)
            if i is None:
                return False
            temiz = sonuc if isinstance(sonuc, dict) else {}
            eksik = [k for k in MEDYA_SONUC.get(i["tur"], ())
                     if not (isinstance(temiz.get(k), str) and self.medya_yol(temiz[k]))]
            if eksik:
                i.update(durum="hata", hata="Bilgisayar sonucu bildirdi ama önizleme dosyası sunucuya ulaşmadı.",
                         guncelleme=_simdi())
                self._kaydet()
                return True
            i.update(durum="tamam", sonuc=json.loads(json.dumps(temiz)[:20000]) if len(json.dumps(temiz)) <= 20000 else
                     {"not": "sonuç çok büyük"}, hata="", guncelleme=_simdi())
            self._kaydet()
            return True

    def is_hata(self, kimlik: str, mesaj: str, kalici: bool, jeton=None) -> bool:
        with self._k:
            i = self._kirali(kimlik, jeton)
            if i is None:
                return False
            if kalici:
                i.update(durum="hata", hata=_kisa(mesaj, 500), guncelleme=_simdi())
            else:
                self._geri_koy(i, _kisa(mesaj, 300), gercek_hata=True)
            self._kaydet()
            return True

    def komut_isini_iptal(self, komut_id: str) -> int:
        """Bu paylaşım komutunun henüz başlamamış 'paylaşıma hazırla' işlerini iptal eder. -> iptal edilen sayısı"""
        with self._k:
            n = 0
            for i in self._isler:
                if i["tur"] in ("paylas_hazirla", "kesit_hazirla") and i["durum"] == "bekliyor" \
                        and (i.get("veri") or {}).get("komut") == komut_id:
                    i.update(durum="iptal", guncelleme=_simdi())
                    n += 1
            if n:
                self._kaydet()
            return n

    def is_iptal(self, kimlik: str) -> bool:
        with self._k:
            i = next((x for x in self._isler if x["id"] == kimlik), None)
            if i is None or i["durum"] != "bekliyor":
                return False
            i.update(durum="iptal", guncelleme=_simdi())
            self._kaydet()
            return True

    def yeniden_baglandi(self, calisan: list) -> None:
        """Ajan yeniden başladıysa elinde olmayan 'çalışıyor' işler kirayı beklemeden sıraya döner. Uykudan uyanan
        bilgisayar hâlâ çalıştırdığı bir işi bildirirse (kirası bu arada dolup sıraya dönmüş olsa da) iş ona geri
        yazılır: aynı iş ikinci kez başlamaz."""
        calisan = self._calisan_coz(calisan, 50)
        self._durum_geldi()
        an = _simdi()
        with self._k:
            for i in self._isler:
                i.pop("bekleme", None)
                i.pop("bekleme_biliniyor", None)
                ayni = calisan.get(i["id"]) == i.get("jeton") and bool(i.get("jeton"))
                if i["durum"] == "calisiyor" and not ayni:
                    self._geri_koy(i, "Bilgisayar ajanı yeniden başladı; iş kaldığı yerden yeniden çalışacak.")
                elif ayni:
                    self._uyanan_isi_geri_yaz(i, an)
            self._kaydet()

    @staticmethod
    def _uyanan_isi_geri_yaz(i: dict, an: float) -> bool:
        """Kirası uykuda dolan iş, aynı deneme (aynı jeton) hâlâ elindeyse ona geri yazılır: sıradan ikinci kez
        verilmez, son denemedeyse 'hata' sayılmaz. Gerçek hata ya da biten iş geri alınmaz."""
        if i.get("deneme", 0) > 0 and i.get('kira_doldu') and i['durum'] in ('bekliyor', 'hata'):
            i.update(durum="calisiyor", kira=an + KIRA_SN[i["agir"]], hata="", guncelleme=an, kira_doldu=False)
            return True
        return False

    def kira_uzat(self, calisan: list) -> None:
        """Ajan her durum mesajında elindeki işleri bildirir: bilgisayar açık ve iş sürüyorsa kira dolmaz
        (uzun yazısız kesim üretimi yarıda sıraya dönmez). Bilgisayar susarsa kira dolar, iş sıraya döner."""
        calisan = self._calisan_coz(calisan, 20)
        self._durum_geldi()
        if not calisan:
            return
        an = _simdi()
        with self._k:
            geri = False
            for i in self._isler:
                if not (i.get("jeton") and calisan.get(i["id"]) == i["jeton"]):
                    continue
                if i["durum"] == "calisiyor":
                    i["kira"] = max(i["kira"], an + KIRA_SN[i["agir"]])
                else:                                       # bağlantı kopmadan uyandı: kira bu arada dolmuştu
                    geri = self._uyanan_isi_geri_yaz(i, an) or geri
            if geri:
                self._kaydet()

    def bekleme_guncelle(self, liste: list) -> None:
        """Ajan, kilit beklediği işleri bildirir (örn. günlük klip üretimi sürüyor): panel 'bekliyor' yazar,
        listede olmayan işin bekleme notu silinir. Eski ajan bu alanı göndermez; o zaman hiçbir şey değişmez."""
        bekleyen = {}
        for b in liste[:20]:
            if not isinstance(b, dict) or not isinstance(b.get("id"), str):
                continue
            beri = b.get("beri")
            if type(beri) not in (int, float) or not 0 < beri < 253402290000:
                continue
            neden = _kisa(b.get("neden"), 60) or "Başka bir klip işi"
            bekleyen[b["id"]] = {"beri": float(beri), "neden": neden}
            if b.get("oncelik") is True and neden == "Günlük klip üretimi":
                bekleyen[b["id"]]["oncelik"] = True
        with self._k:
            for i in self._isler:
                if i["durum"] == "calisiyor":
                    i["bekleme_biliniyor"] = True
                if i["durum"] == "calisiyor" and i["id"] in bekleyen:
                    not_ = bekleyen[i["id"]]
                    if i["tur"] != "kesit_isle":
                        not_.pop("oncelik", None)
                    i["bekleme"] = not_
                else:
                    i.pop("bekleme", None)

    def isler(self, oge: str | None = None, adet: int = 30) -> list[dict]:
        with self._k:
            s = [dict(i) for i in self._isler if oge is None or i["oge"] == oge]
        if not self.ajan_acik():
            for i in s:
                if i["durum"] == "calisiyor":
                    i["baglanti_kesik"] = True
                    i.pop("bekleme", None)
        return sorted(s, key=lambda i: -i["olusturma"])[:adet]

    def sira_ozeti(self) -> dict:
        acik = self.ajan_acik()
        with self._k:
            b = sum(1 for i in self._isler if i["durum"] == "bekliyor"
                    or (i["durum"] == "calisiyor" and (not acik or i.get("bekleme"))))
            c = sum(1 for i in self._isler if acik and i["durum"] == "calisiyor" and not i.get("bekleme"))
        return {"bekliyor": b, "calisiyor": c}

    async def uyar(self) -> None:
        ws = self.ws
        if ws is not None:
            try:
                await ws.send_text('{"t":"uyar"}')
            except Exception:  # noqa: BLE001 — ajan kopmuşsa iş sırada bekler
                pass

    # ------------------------------------------------------------------ kütüphane
    def kutuphane_yaz(self, belge: dict) -> None:
        _yaz_atomik(self.kok / "kutuphane.json", belge)
        with self._k:
            self._kut, self._kut_an = None, -1.0

    def kutuphane(self) -> dict | None:
        yol = self.kok / "kutuphane.json"
        try:
            an = yol.stat().st_mtime
        except OSError:
            return None
        with self._k:
            if self._kut is None or an != self._kut_an:
                b = _oku(yol, {})
                self._kut = b if isinstance(b.get("ogeler"), list) else None
                self._kut_an = an
            return self._kut

    def oge(self, kimlik: str) -> dict | None:
        k = self.kutuphane()
        return next((o for o in (k or {}).get("ogeler", []) if o.get("kimlik") == kimlik), None)

    # ------------------------------------------------------------------ medya
    def medya_yol(self, ad) -> Path | None:
        if not isinstance(ad, str) or not MEDYA_AD.match(ad):
            return None
        p = self.medya / ad
        return p if p.is_file() else None

    def kullanim(self) -> dict:
        toplam = sum(f.stat().st_size for f in self.medya.iterdir() if f.is_file())
        cop = self.kok / "cop"
        cop_b = sum(f.stat().st_size for f in cop.rglob("*") if f.is_file()) if cop.is_dir() else 0
        bos = shutil.disk_usage(self.medya).free
        return {"medya": toplam, "kota": KOTA, "disk_bos": bos, "taban": DISK_TABAN, "cop": cop_b,
                "yuzde": min(100, round(100 * toplam / KOTA)) if KOTA else 0}

    def medya_kaydet(self, ad: str, govde: bytes) -> tuple[int, str]:
        if not MEDYA_AD.match(ad or ""):
            return 400, "dosya adı geçersiz"
        if hashlib.sha256(govde).hexdigest() != ad.split(".")[0]:
            return 400, "özet tutmuyor (yarım ya da bozuk yükleme)"
        if self.medya_yol(ad):
            return 200, "zaten var"
        k = self.kullanim()
        if k["medya"] + len(govde) > KOTA:
            self.temizle()
            k = self.kullanim()
        if k["medya"] + len(govde) > KOTA:
            return 507, "Komixi medya kotası dolu"
        if k["disk_bos"] - len(govde) < DISK_TABAN:
            return 507, "sunucu diski 5 GB tabanın altına inerdi"
        gecici = self.medya / f".{secrets.token_hex(6)}.yukleniyor"
        gecici.write_bytes(govde)
        os.replace(gecici, self.medya / ad)
        return 201, "kaydedildi"

    def temizle(self, yas_sn: float = 2 * 86400) -> int:
        """Kütüphanede ve son işlerde adı geçmeyen, 2 günden eski önizleme kopyalarını `cop/<gün>/` klasörüne TAŞIR
        (kalıcı silme yok; çöpü boşaltmak Cio'nun onayıyla elle yapılır). Kota yalnız `medya/` klasörünü sayar."""
        kullanilan = set()
        for o in (self.kutuphane() or {}).get("ogeler", []):
            kullanilan.update(_medya_adlari(o.get("medya")))
            for v in o.get("surumler") or []:
                kullanilan.update(_medya_adlari(v))
        with self._k:
            for i in self._isler:
                kullanilan.update(_medya_adlari(i.get("sonuc")))
        sinir = _simdi() - yas_sn
        hedef = self.kok / "cop" / datetime.now(timezone.utc).strftime("%Y%m%d")
        tasinan = 0
        for f in self.medya.iterdir():
            if f.is_file() and f.name not in kullanilan and f.stat().st_mtime < sinir:
                hedef.mkdir(parents=True, exist_ok=True)
                os.replace(f, hedef / f.name)
                tasinan += 1
        return tasinan


def _medya_adlari(d) -> list[str]:
    if not isinstance(d, dict):
        return []
    s = []
    for v in d.values():
        if isinstance(v, str) and MEDYA_AD.match(v):
            s.append(v)
        elif isinstance(v, dict):
            s.extend(_medya_adlari(v))
    return s


def merkez(app) -> Merkez:
    return app.state.panel.komixi


# ======================================================================= ajan uçları (Bearer)
async def ajan_ws(ws: WebSocket):
    m = merkez(ws.app)
    if not m.anahtar_dogru(ws.headers.get("authorization")):
        await ws.close(code=4401)
        return
    await ws.accept()
    eski = m.ws
    if eski is not None:
        try:
            await eski.close(code=4000)
        except Exception:  # noqa: BLE001
            pass
    m.ws, m.dongu = ws, asyncio.get_running_loop()
    m.baglandi = m.son_mesaj = _simdi()
    try:
        while True:
            metin = await ws.receive_text()
            if len(metin) > AZAMI_WS_MESAJ:
                await ws.close(code=1009)
                break
            try:
                msj = json.loads(metin)
            except ValueError:
                continue
            if not isinstance(msj, dict):
                continue
            m.son_mesaj = _simdi()
            t = msj.get("t")
            if t == "merhaba":
                m.ajan["surum"] = _kisa(msj.get("surum"), 40)
                await run_in_threadpool(m.yeniden_baglandi, msj.get("calisan") if isinstance(msj.get("calisan"), list) else [])
            elif t == "durum":
                d = msj.get("veri") if isinstance(msj.get("veri"), dict) else {}
                m.ajan["durum"] = {"agir_is": _kisa(d.get("agir_is"), 40), "hafif_is": _kisa(d.get("hafif_is"), 40),
                                   "disk_bos_gb": d.get("disk_bos_gb") if isinstance(d.get("disk_bos_gb"), (int, float)) else None}
                if isinstance(d.get("calisan"), list):
                    await run_in_threadpool(m.kira_uzat, d["calisan"])
                if isinstance(d.get("bekleme"), list):
                    await run_in_threadpool(m.bekleme_guncelle, d["bekleme"])
            elif t == "is_iste":
                agir = msj.get("agir") is True
                i = await run_in_threadpool(m.is_al, agir)
                await ws.send_text(json.dumps({"t": "is", "agir": agir, "is": i}, ensure_ascii=False))
            elif t == "is_bitti":
                await run_in_threadpool(m.is_bitti, str(msj.get("id")), msj.get("sonuc"), msj.get("jeton"))
            elif t == "is_hata":
                await run_in_threadpool(m.is_hata, str(msj.get("id")), str(msj.get("mesaj") or "bilinmeyen hata"),
                                        msj.get("kalici") is True, msj.get("jeton"))
    except (WebSocketDisconnect, RuntimeError):
        pass
    finally:
        if m.ws is ws:
            m.ws = None


def _ajan_yetkili(request: Request) -> bool:
    return merkez(request.app).anahtar_dogru(request.headers.get("authorization"))


async def ajan_temizlik_izni(request: Request):
    if not _ajan_yetkili(request):
        return JSONResponse({"tamam":False},401)
    try:
        veri=await request.json()
        if not isinstance(veri,dict): return JSONResponse({"tamam":False},400)
        p=request.app.state.panel
        ok=await run_in_threadpool(merkez(request.app).temizlik_izni,veri,queue_clear=lambda cid:temizlik_kuyruk_bos(p,cid))
        return JSONResponse({"tamam":ok})
    except (OSError,ValueError,TypeError,KeyError):
        return JSONResponse({"tamam":False},409)


async def ajan_kutuphane(request: Request):
    if not _ajan_yetkili(request):
        return JSONResponse({"hata": "yetkisiz"}, 401)
    govde = await request.body()
    if len(govde) > AZAMI_KUTUPHANE:
        return JSONResponse({"hata": "çok büyük"}, 413)
    try:
        b = json.loads(govde)
    except ValueError:
        return JSONResponse({"hata": "JSON değil"}, 400)
    if not (isinstance(b, dict) and isinstance(b.get("ogeler"), list) and isinstance(b.get("sayim"), dict)
            and all(isinstance(o, dict) and KLIP_KIMLIK.match(str(o.get("kimlik", ""))) for o in b["ogeler"])):
        return JSONResponse({"hata": "kütüphane biçimi geçersiz"}, 400)
    b["alindi"] = _iso(_simdi())
    await run_in_threadpool(merkez(request.app).kutuphane_yaz, b)
    return JSONResponse({"tamam": True, "sayi": len(b["ogeler"])})


async def ajan_medya_koy(request: Request):
    if not _ajan_yetkili(request):
        return JSONResponse({"hata": "yetkisiz"}, 401)
    ad = request.path_params["ad"]
    uzunluk = request.headers.get("content-length")
    if not uzunluk or not uzunluk.isdigit() or int(uzunluk) > AZAMI_MEDYA:
        return JSONResponse({"hata": "boyut eksik ya da 200 MB üstü"}, 413)
    govde = await request.body()
    kod, mesaj = await run_in_threadpool(merkez(request.app).medya_kaydet, ad, govde)
    return JSONResponse({"durum": mesaj}, kod)


async def ajan_medya_var(request: Request):
    if not _ajan_yetkili(request):
        return JSONResponse({"hata": "yetkisiz"}, 401)
    m = merkez(request.app)
    adlar = [a for a in request.query_params.get("adlar", "").split(",")[:500] if a]
    return JSONResponse({"var": [a for a in adlar if m.medya_yol(a)], "kullanim": m.kullanim()})


async def ajan_stiller(request: Request):
    """Ajan yazı basmadan önce panelde kaydedilmiş stil belgesini alır (stiller.json repo kopyasından yeni olabilir)."""
    if not _ajan_yetkili(request):
        return JSONResponse({"hata": "yetkisiz"}, 401)
    return JSONResponse(await run_in_threadpool(_stil_belgesi, request.app.state.panel))


# ======================================================================= panel yardımcıları
def _klip_listesi(m: Merkez) -> list[dict]:
    return list((m.kutuphane() or {}).get("ogeler") or [])


def suz(ogeler: list[dict], durum: str, yayinci: str, ara: str, sirala: str) -> list[dict]:
    s = ogeler
    if durum:
        s = [o for o in s if o.get("durum") == durum]
    if yayinci:
        s = [o for o in s if o.get("yayinci") == yayinci]
    if ara:
        a = ara.casefold()
        s = [o for o in s if a in " ".join(str(o.get(k) or "") for k in ("baslik", "aciklama", "yayinci", "oyun", "kimlik",
                                                                            "neden")).casefold()
             or any(a in str(t).casefold() for t in o.get("etiketler") or [])]
    anahtar = {"yeni": lambda o: o.get("uretim") or "", "eski": lambda o: o.get("uretim") or "",
               "puan": lambda o: (o.get("juri_puani") if isinstance(o.get("juri_puani"), (int, float)) else -1),
               "sure": lambda o: o.get("sure_sn") or 0}[sirala]
    return sorted(s, key=anahtar, reverse=sirala != "eski")


def yayin_engeli(p, k, *, dondur=False):
    from . import dogrula as dg
    try:
        ayar = dg.yayin_belge(p.kok, dg.AYAR)
        if dondur:
            dg.hedef_dondur(k, ayar)
        else:
            dg.hedef_dogrula(k, ayar)
        q = dg.yayin_belge(p.kok, dg.KOMUT, {"komutlar": []})["komutlar"]
        if getattr(p, "denetim", None):
            for r in p.denetim.liste(dosya=dg.KOMUT):
                if r["durum"] in ("bekliyor", "tamam") and isinstance(r["yamalar"], dict):
                    q.append(r["yamalar"])
        dg.yayin_kontrol(k, q, dg.yayin_belge(p.kok, dg.SONUC, {"sonuclar": {}})["sonuclar"],
                         dg.yayin_belge(p.kok, dg.DEFTER))
    except dg.Hata as e:
        return str(e)
    except (ValueError, KeyError, TypeError, OSError, AttributeError):
        return "Yayın kayıtları okunamadı."
    return None


def onay_al(p, komut):
    if not surum_tutuyor(p.komixi.oge(komut["oge"]), komut):
        return "Klip değişti. Yeniden onaylayın."
    return yayin_engeli(p, komut)


PAYLASIM_BITTI = ("gonderilmedi", "elle_bak", "kismi", "tamam", "atlandi", "hata", "suresi_doldu", "iptal")


def _paylasim_gorunumu(pay: dict, hazirlik: dict | None) -> dict:
    """Panelde gösterilecek tek kutu: başlık, neden (iş akışının 'ayrinti'si) ve Türkçe sonraki adım."""
    s, durum = pay["sonuc"], pay["durum"]
    mesaj = str(s.get("ayrinti") or s.get("mesaj") or "")
    ip_s = pay.get("iptal_sonuc") or {}
    if durum in ("elle_bak", "kismi", "hata"):
        hedefler = s.get("hedefler")
        if isinstance(hedefler, dict):
            ozet = {"tamam": "paylaşıldı", "gonderilmedi": "gönderilmedi", "elle_bak": "kontrol edilmeli"}
            mesaj = " ".join(f"{ad} {ozet[hedefler[p]]}." for p, ad in (
                ("youtube", "YouTube"), ("instagram", "Instagram")) if hedefler.get(p) in ozet) or mesaj
        return {"baslik": "Kısmen paylaşıldı." if durum == "kismi" else "Paylaşım kontrol edilmeli.",
                "mesaj": mesaj, "sinif": "hata", "sonraki": "Yeniden paylaşmadan önce hedef hesapları kontrol edin."}
    if durum == "tamam" and pay.get("iptal"):
        return {"baslik": "İptal geç kaldı: klip zaten paylaşılmıştı.", "mesaj": mesaj, "sinif": "tamam",
                "sonraki": "Videoyu kaldırmak istersen YouTube Studio'dan gizle ya da sil."}
    tablo = {
        "tamam": ("Paylaşıldı.", "tamam", "YouTube bağlantısı birkaç dakika içinde yukarıdaki 'YouTube' satırında görünür."),
        "iptal": ("Paylaşım iptal edildi.", "bilgi", "Klip gönderilmedi. İstersen yeniden Paylaş'a basabilirsin."),
        "gonderilmedi": ("Paylaşım yapılmadı.", "hata", "Hedef hesabı kontrol edip yeniden Paylaş'a bas."),
        "atlandi": ("Paylaşım atlandı.", "hata", "Yeniden paylaşmadan önce hedef hesabı kontrol edin."),
        "hata": ("Paylaşım başarısız.", "hata", "Biraz sonra yeniden Paylaş'a bas; aynı hata sürerse bu kutunun ekran "
                                               "görüntüsünü al."),
        "suresi_doldu": ("Komutun süresi doldu, paylaşılmadı.", "hata", "Klip bilgisayarda hazırlanmadan gönderilemez: "
                                                                       "bilgisayar açıkken yeniden Paylaş'a bas."),
        "iptal_istendi": ("İptal istendi.", "bilgi", "Yayın akışı sıradaki turda kesinleştirir; yükleme başlamadıysa klip "
                                                    "gönderilmez. Sonuç burada görünür."),
        "isleniyor": ("Paylaşım şu an gönderiliyor.", "bilgi", "Birkaç dakika içinde sonuç burada görünür."),
    }
    if durum in tablo:
        b, sinif, sonraki = tablo[durum]
        if durum == "iptal_istendi" and ip_s.get("ayrinti"):
            mesaj = str(ip_s["ayrinti"])
        return {"baslik": b, "mesaj": mesaj if durum != "iptal_istendi" or ip_s else "", "sinif": sinif,
                "sonraki": sonraki}
    zaman = pay["komut"].get("zaman") if pay["komut"].get("kip") == "zamanla" else None
    if hazirlik and hazirlik.get("durum") == "hata":
        return {"baslik": "Bilgisayar klibi paylaşıma hazırlayamadı.", "mesaj": str(hazirlik.get("hata") or ""),
                "sinif": "hata", "sonraki": "Sorunu giderip önce 'Paylaşımı iptal et'e, sonra yeniden Paylaş'a bas.",
                "zaman": zaman}
    return {"baslik": "Paylaşım komutu bekliyor", "mesaj": mesaj, "sinif": "bilgi", "zaman": zaman,
            "sonraki": "GitHub akışı her turda komutu dener; bilgisayar klibi hazırlayınca yükler. Genelde 5–15 dakika "
                       "sürer. Vazgeçersen 'Paylaşımı iptal et'e bas."}


def temizlik_kuyruk_bos(p,kimlik):
    """Strict server snapshot and durable writer outbox: missing/invalid is not an empty queue."""
    from . import dogrula,yazma
    try:
        commands=json.loads(yazma._dosya_metni(p,dogrula.KOMUT));results=json.loads(yazma._dosya_metni(p,dogrula.SONUC))
        if not isinstance(commands.get("komutlar"),list) or not isinstance(results.get("sonuclar"),dict):return False
        if p.denetim.bekleyenler(): return False  # conservative across all queued writes
        for c in commands["komutlar"]:
            if not isinstance(c,dict):return False
            if c.get("oge")==kimlik:
                r=results["sonuclar"].get(c.get("id"))
                if not isinstance(r,dict) or r.get("durum") not in PAYLASIM_BITTI:return False
        return True
    except (OSError,ValueError,TypeError,AttributeError):return False


def paylasim_durumu(p, kimlik: str) -> dict | None:
    """Bu klibin son komixi_paylas komutu ve sonucu (süresi dolmamış ya da sonucu yazılmışsa).
    İptal isteği tek başına paylaşımı sonlandırmaz."""
    from . import dogrula, yazma
    komutlar = [k for k in (yazma._belge(p, dogrula.KOMUT) or {}).get("komutlar") or [] if isinstance(k, dict)]
    sonuclar = yazma.komut_sonuclari(p)
    an = datetime.now(timezone.utc)
    iptaller = {k.get("hedef"): k for k in komutlar if k.get("tur") == "komixi_iptal" and k.get("oge") == kimlik}
    for k in reversed(komutlar):
        if not (k.get("tur") == "komixi_paylas" and k.get("oge") == kimlik):
            continue
        s = sonuclar.get(k.get("id")) or {}
        son = dogrula.zaman(k.get("son"))
        ip = iptaller.get(k.get("id"))
        if s.get("durum") in PAYLASIM_BITTI:
            durum, bitti = s["durum"], True
        elif ip:
            durum, bitti = "iptal_istendi", False
        elif son and son > an:
            durum, bitti = (s.get("durum") or "bekliyor"), False
        else:
            continue
        pay = {"komut": k, "sonuc": s, "bitti": bitti, "durum": durum, "iptal": ip,
               "iptal_sonuc": sonuclar.get((ip or {}).get("id")) or {}}
        hazirlik = None
        m = getattr(p, "komixi", None)
        if m is not None and not bitti:
            hazirlik = next((i for i in m.isler(kimlik, 40) if i["tur"] == "paylas_hazirla"
                             and (i.get("veri") or {}).get("komut") == k.get("id")), None)
        pay.update(_paylasim_gorunumu(pay, hazirlik))
        return pay
    return None


def _bekleme_metni(i: dict) -> str:
    b = i.get("bekleme") if i.get("durum") == "calisiyor" else None
    if not b:
        return ""
    baslangic = datetime.fromtimestamp(b["beri"], TR)
    bugun = datetime.fromtimestamp(_simdi(), TR).date()
    saat = baslangic.strftime("%H:%M" if baslangic.date() == bugun else "%d.%m.%Y %H:%M")
    if i["tur"] == "kesit_isle" and b.get("oncelik") is True and b["neden"] == "Günlük klip üretimi":
        return f"Günlük klip üretimi sürüyor. Öncelik istendi. Bekleme başlangıcı {saat}."
    if i["tur"] == "kesit_isle":
        return f"{b['neden']} sürüyor. Bekleme başlangıcı {saat}."
    return f"{b['neden']} sürüyor; bu iş o bitince kendiliğinden başlayacak. Bekleme başladı: {saat}"


def _is_ozeti(i: dict) -> dict:
    ad, sinif = IS_DURUM.get(i["durum"], (i["durum"], "notr"))
    bekleme = _bekleme_metni(i)
    if bekleme:
        ad = "Günlük klip üretimini bekliyor" if i["bekleme"]["neden"] == "Günlük klip üretimi" else "Sırasını bekliyor"
    elif i.get("baglanti_kesik"):
        ad = "Bağlantı bekleniyor"
    elif i["tur"] == "kesit_isle" and i["durum"] == "calisiyor" and not i.get("bekleme_biliniyor"):
        ad = "Bilgisayara iletildi"
    return {"id": i["id"], "tur": i["tur"], "tur_ad": IS_AD.get(i["tur"], i["tur"]), "durum": i["durum"], "durum_ad": ad,
            "sinif": sinif, "hata": i.get("hata") or "", "sonuc": i.get("sonuc") or {}, "oge": i.get("oge") or "",
            "olusturma": _iso(i["olusturma"]), "guncelleme": _iso(i["guncelleme"]), "deneme": i.get("deneme", 0),
            "bekleme": bekleme}


def _ortak(request: Request, dosya: str | None = None) -> dict:
    from . import yazma
    m = merkez(request.app)
    return {"ajan": m.ajan_ozeti(), "kullanim": m.kullanim(), "sira_ozet": m.sira_ozeti(),
            **yazma._ortak_baglam(request, dosya)}


def _metin_alanlari(form) -> tuple[dict, list[str]]:
    h = []
    baslik = str(form.get("baslik") or "").strip()
    aciklama = str(form.get("aciklama") or "").strip()
    etiketler = str(form.get("etiketler") or "").strip()
    if not baslik or len(baslik) > 100:
        h.append("Başlık 1–100 karakter olmalı (YouTube sınırı).")
    if len(aciklama) > 4500:
        h.append("Açıklama en çok 4500 karakter olabilir.")
    else:
        # Bilgisayardaki klip_duzenle aynı kuralla bayt sınırına da bakar: orada reddedilecek metin burada durur.
        from .paylasim_kurallari import yt_aciklama_hatasi, yt_aciklama_ust_siniri
        hata = yt_aciklama_hatasi(yt_aciklama_ust_siniri(aciklama, etiketler))
        if hata:
            h.append(hata + " Açıklamayı ya da etiketleri kısalt (Kiril, Türkçe harf ve emoji birden çok bayt sayılır).")
    if len(etiketler) > 500:
        h.append("Etiketler en çok 500 karakter olabilir.")
    return {"baslik": baslik, "aciklama": aciklama, "etiketler": etiketler}, h


def _sayi(form, ad: str, en_az: float, en_cok: float, h: list, etiket: str):
    v = str(form.get(ad) or "").strip().replace(",", ".")
    if v == "":
        return None
    try:
        x = float(v)
    except ValueError:
        h.append(f"{etiket} sayı olmalı.")
        return None
    if not en_az <= x <= en_cok:
        h.append(f"{etiket} {en_az:g}–{en_cok:g} arasında olmalı.")
        return None
    return x


def yazi_istegi(form, stiller: list[str]) -> tuple[dict, list[str]]:
    """Video üstü yazı formu -> klip_yeniden.istek_dogrula'nın beklediği istek (ajan aynı kuralı yeniden denetler)."""
    h: list[str] = []
    istek: dict = {}
    metin = str(form.get("metin") or "").replace("\r", "").strip()
    if metin:
        if len(metin) > 45:
            h.append("Video üstü yazı en çok 45 karakter olabilir.")
        istek["metin"] = metin
    stil = str(form.get("stil") or "")
    if stil:
        if stil not in stiller:
            h.append("Stil listede yok.")
        istek["stil"] = stil
    ozel = {}
    for ad, etiket in (("yazi_renk", "Yazı rengi"), ("kutu_renk", "Kutu rengi"), ("vurgu_renk", "Vurgu rengi")):
        v = str(form.get(ad) or "").strip()
        if v:
            if not RENK.match(v):
                h.append(f"{etiket} #RRGGBB biçiminde olmalı.")
            ozel[ad] = v.upper()
    for ad, etiket, en_cok in (("kontur", "Kontur", 14), ("golge", "Gölge", 12)):
        x = _sayi(form, ad, 0, en_cok, h, etiket)
        if x is not None:
            ozel[ad] = int(x)
    if ozel:
        istek["ozel"] = ozel
    for ad, etiket, a, b in (("boyut_carpan", "Boyut", 0.7, 1.3), ("dikey_kayma", "Dikey kayma", -400, 400),
                             ("bas_sn", "Başlangıç", 0, 180), ("bit_sn", "Bitiş", 0, 180)):
        x = _sayi(form, ad, a, b, h, etiket)
        if x is not None:
            istek[ad] = int(x) if ad == "dikey_kayma" else round(x, 2)
    if "bas_sn" in istek and "bit_sn" in istek and istek["bit_sn"] <= istek["bas_sn"]:
        h.append("Bitiş, başlangıçtan sonra olmalı.")
    if not istek:
        h.append("Değiştirilecek bir şey seçilmedi.")
    return istek, h


ALTYAZI_AZAMI = 80        # tools/klip_yeniden.py ile aynı sınırlar (ajan yeniden denetler)
ALTYAZI_KAYMA = 1.0
ALT_PAY = (200, 1600)
EN_KISA_KLIP = 2.0


def _altyazi_kayitlari(o: dict) -> dict:
    """Şimdiki düzeltmeler satır numarasına göre: {i: {"metin"?, "gizli"?, "kayma"?}}."""
    d = {}
    for k in ((o.get("yazi") or {}).get("altyazi") or []):
        if isinstance(k, dict) and isinstance(k.get("i"), int):
            d[k["i"]] = k
    return d


def altyazi_satirlari(o: dict, form: dict | None = None) -> list[dict]:
    """Altyazı düzenleyicisinin satırları: özgün metin, şimdiki düzeltme ve (hata/çakışma sonrası) kullanıcının yazdığı."""
    form = form or {}
    formdan = any(str(k).startswith("a_metin_") for k in form)
    y = o.get("yazi") or {}
    son = float(o.get("sure_ozgun") or o.get("sure_sn") or 0) - float(y.get("kes_son") or 0)
    duz = _altyazi_kayitlari(o)
    satirlar = []
    for a in o.get("altyazi") or []:
        i = a.get("i")
        k = duz.get(i, {})
        metin = k.get("metin", a.get("metin") or "")
        gizli, kayma = bool(k.get("gizli")), k.get("kayma") or 0
        if formdan:
            metin = str(form.get(f"a_metin_{i}") or "")
            gizli = bool(form.get(f"a_gizli_{i}"))
            kayma = form.get(f"a_kayma_{i}") or 0
        bas, bit = float(a.get("bas") or 0), float(a.get("bit") or 0)
        satirlar.append({"i": i, "no": i + 1, "ozgun": a.get("metin") or "", "metin": metin, "gizli": gizli,
                         "kayma": kayma, "bas": bas, "bit": bit, "degisti": bool(k),
                         "kesik": bit <= float(y.get("kes_bas") or 0) or (son > 0 and bas >= son)})
    return satirlar


def altyazi_istegi(form, o: dict) -> tuple[list, int | None, list[str]]:
    """Altyazı formu -> düzeltme listesi (yalnız özgünden farklı satırlar) + altyazı yüksekliği."""
    h: list[str] = []
    satirlar = o.get("altyazi") or []
    if not satirlar:
        return [], None, ["Bu klipte konuşma altyazısı yok; düzeltilecek satır bulunamadı."]
    liste = []
    for a in satirlar:
        i, no = a.get("i"), a.get("i", 0) + 1
        gizli = bool(form.get(f"a_gizli_{i}"))
        metin = " ".join(str(form.get(f"a_metin_{i}") or "").replace("\r", " ").replace("\n", " ").split())
        kayma = _sayi(form, f"a_kayma_{i}", -ALTYAZI_KAYMA, ALTYAZI_KAYMA, h, f"{no}. altyazının kayması")
        if gizli:
            liste.append({"i": i, "gizli": True})
            continue
        if not metin:
            h.append(f"{no}. altyazı boş olamaz; göstermek istemiyorsan “Gizle”yi seç.")
            continue
        if len(metin) > ALTYAZI_AZAMI:
            h.append(f"{no}. altyazı en çok {ALTYAZI_AZAMI} karakter olabilir.")
            continue
        k: dict = {"i": i}
        if metin != (a.get("metin") or ""):
            k["metin"] = metin
        if kayma:
            k["kayma"] = round(kayma, 2)
        if len(k) > 1:
            liste.append(k)
    pay = _sayi(form, "altyazi_pay", ALT_PAY[0], ALT_PAY[1], h, "Altyazı yüksekliği")
    return liste, (int(pay) if pay is not None else None), h


def kesim_istegi(form, o: dict) -> tuple[dict, list[str]]:
    h: list[str] = []
    sure = float(o.get("sure_ozgun") or o.get("sure_sn") or 0)
    bas = _sayi(form, "kes_bas", 0, max(sure, 0), h, "Baştan kesilecek süre")
    son = _sayi(form, "kes_son", 0, max(sure, 0), h, "Sondan kesilecek süre")
    bas, son = round(bas or 0, 2), round(son or 0, 2)
    if not h and sure and sure - bas - son < EN_KISA_KLIP:
        h.append(f"Kesimden sonra klip en az {EN_KISA_KLIP:g} saniye kalmalı.")
    y = o.get("yazi") or {}
    if not h and (bas, son) == (round(float(y.get("kes_bas") or 0), 2), round(float(y.get("kes_son") or 0), 2)):
        h.append("Kesimde değişiklik yok.")
    return {"kes_bas": bas, "kes_son": son}, h


def _stil_belgesi(p) -> dict:
    from . import dogrula, yazma
    b = yazma._belge(p, dogrula.STIL)
    return b if isinstance(b, dict) and isinstance(b.get("stiller"), list) else {"stiller": [], "varsayilan": {}}


def _stil_kimlikleri(p) -> list[str]:
    return [s.get("kimlik") for s in _stil_belgesi(p)["stiller"] if isinstance(s, dict)]


def _geri(kimlik: str) -> str:
    return f"/komixi/klip/{kimlik}"


# ======================================================================= panel sayfaları
def sonraki_yayin(p, oge: dict) -> dict:
    """Aynı hattın kuru kuyruk hesabı; eski ya da bulunmayan saat uydurulmaz."""
    s = getattr(p, "sira", None)
    an = datetime.now(timezone.utc)
    neden = "Önümüzdeki 24 saatin paylaşım sırasında yok."
    if oge.get("youtube_url") or oge.get("durum") == "paylasildi":
        neden = "YouTube'da paylaşılmış."
    elif s is None or not s.zaman_hesap or s.hata:
        neden = "Paylaşım sırası henüz hesaplanamadı."
    elif an - s.zaman_hesap > timedelta(minutes=15) or s.sha != p.depo.durum.sha:
        neden = "Güncel paylaşım sırası bekleniyor."
    else:
        zamanlar = [x["zaman"] for x in s.ogeler if x.get("kimlik") == oge["kimlik"]
                    and x.get("platform") == "youtube" and x.get("tur") in ("klip", "derleme") and x["zaman"] > an]
        if zamanlar:
            return {"zaman": min(zamanlar).isoformat(), "neden": ""}
    return {"zaman": None, "neden": neden}


def _kutuphane_sayfasi(request: Request):
    from . import app as A
    p, m = request.app.state.panel, merkez(request.app)
    q = request.query_params
    durum = q.get("durum", "")
    durum = durum if durum in DURUM_AD else ""
    sirala = q.get("sirala", "yeni")
    sirala = sirala if sirala in SIRALAR else "yeni"
    ara = (q.get("ara") or "").strip()[:100]
    yayinci = (q.get("yayinci") or "").strip()[:60]
    kut = m.kutuphane()
    ogeler = _klip_listesi(m)
    yayincilar = sorted({o.get("yayinci") for o in ogeler if o.get("yayinci")})
    yayinci = yayinci if yayinci in yayincilar else ""
    liste = suz(ogeler, durum, yayinci, ara, sirala)
    liste = [{**o, "sonraki_yayin": sonraki_yayin(p, o)} for o in liste]
    toplam_sayfa = max(1, -(-len(liste) // SAYFA_BOY))
    no = A._int(q.get("sayfa"), 1, 1, toplam_sayfa)
    from urllib.parse import urlencode

    def bag(**degis):
        d = {"durum": durum, "yayinci": yayinci, "ara": ara, "sirala": sirala, **degis}
        return "?" + urlencode({k: v for k, v in d.items() if v})
    silme = [o for o in ogeler if o.get("silme_onerisi")]
    return A.sayfa(request, "komixi_kutuphane.html", {
        "aktif": "komixi", "bolum": "kutuphane", "kut": kut, "liste": liste[(no - 1) * SAYFA_BOY: no * SAYFA_BOY],
        "eslesen": len(liste), "toplam": len(ogeler), "sayim": (kut or {}).get("sayim") or {}, "sayfa": no,
        "toplam_sayfa": toplam_sayfa, "bag": bag, "secim": {"durum": durum, "yayinci": yayinci, "ara": ara, "sirala": sirala},
        "filtreli": bool(durum or yayinci or ara), "yayincilar": yayincilar, "DURUM_AD": DURUM_AD, "SIRALAR": SIRALAR,
        "silme_sayi": len(silme), "isler": [_is_ozeti(i) for i in m.isler(adet=8)], **_ortak(request)})


ACIK_IS = ("bekliyor", "calisiyor")


def _acik_isler(m, kimlik: str, turler: tuple) -> list[dict]:
    return [i for i in m.isler(kimlik, 60) if i["tur"] in turler and i["durum"] in ACIK_IS]   # en yeni önce


def etkin_metin(m, o: dict) -> dict:
    """Formda gösterilen metin: sırada bekleyen son metin kaydı varsa o (henüz kütüphaneye yansımadı), yoksa klibinki."""
    j = next(iter(_acik_isler(m, o["kimlik"], ("metin_kaydet",))), None)
    if j:
        v = j.get("veri") or {}
        return {"baslik": v.get("baslik", ""), "aciklama": v.get("aciklama", ""),
                "etiketler": str(v.get("etiketler") or "").split()}
    return {"baslik": o.get("baslik", ""), "aciklama": o.get("aciklama", ""), "etiketler": list(o.get("etiketler") or [])}


def metin_rev(m, o: dict) -> str:
    return metin_ozeti(etkin_metin(m, o))[:16]


def yazi_rev(m, o: dict) -> str:
    """Yazı formunun dayandığı sürüm: video imzası + yazı ayarı + sıradaki basım/sürüm dönüşü işleri."""
    acik = sorted(i["id"] for i in _acik_isler(m, o["kimlik"], ("yeniden_isle", "surum_geri")))
    kanon = json.dumps({"imza": o.get("imza"), "yazi": o.get("yazi"), "acik": acik}, ensure_ascii=False, sort_keys=True,
                       default=str)
    return hashlib.sha256(kanon.encode("utf-8")).hexdigest()[:16]


def _kirp(x, n: int = 300) -> str:
    x = str(x or "")
    return x if len(x) <= n else x[:n - 1] + "…"


def _metin_catismasi(m, o: dict, form) -> dict:
    e = etkin_metin(m, o)
    return {"mesaj": "Bu metin sen sayfayı açtıktan sonra değişti (başka bir sekmeden, telefondan ya da bilgisayardan). "
                     "Senin yazdığın kaydedilmedi ve aşağıdaki formda duruyor. İkisini karşılaştır; yine de seninki "
                     "olsun istiyorsan “Metni kaydet”e yeniden bas.",
            "satirlar": [{"ad": "Başlık", "simdiki": e["baslik"], "senin": str(form.get("baslik") or "")},
                         {"ad": "Açıklama", "simdiki": _kirp(e["aciklama"]), "senin": _kirp(form.get("aciklama"))},
                         {"ad": "Etiketler", "simdiki": " ".join(e["etiketler"]), "senin": str(form.get("etiketler") or "")}]}


def _yazi_catismasi(m, o: dict, form) -> dict:
    j = next(iter(_acik_isler(m, o["kimlik"], ("yeniden_isle", "surum_geri"))), None)
    y = dict(o.get("yazi") or {})
    if j and j["tur"] == "yeniden_isle":
        y.update(((j.get("veri") or {}).get("istek") or {}))
    sira = " Sırada bekleyen bir basım ya da sürüm dönüşü var; o bitince klip yine değişecek." if j else ""

    def zaman(a, b):
        return f"{a if a not in (None, '') else '—'} – {b if b not in (None, '') else '—'} sn"
    return {"mesaj": "Bu klibin yazısı ya da videosu sen sayfayı açtıktan sonra değişti." + sira + " Senin ayarların "
                     "kaydedilmedi ve aşağıdaki formda duruyor. Karşılaştır; yine de basmak istiyorsan “Yeni sürümü "
                     "bas”a yeniden bas.",
            "satirlar": [{"ad": "Yazı", "simdiki": y.get("metin") or "—", "senin": str(form.get("metin") or "—")},
                         {"ad": "Stil", "simdiki": y.get("stil") or "—", "senin": str(form.get("stil") or "Klibin şimdiki stili")},
                         {"ad": "Zaman", "simdiki": zaman(y.get("bas_sn"), y.get("bit_sn")),
                          "senin": zaman(form.get("bas_sn"), form.get("bit_sn"))}]}


def _altyazi_catismasi(m, o: dict, form) -> dict:
    y = o.get("yazi") or {}
    j = next(iter(_acik_isler(m, o["kimlik"], ("yeniden_isle", "surum_geri"))), None)
    sira = " Sırada bekleyen bir basım ya da sürüm dönüşü var; o bitince klip yine değişecek." if j else ""
    satirlar = [{"ad": "Kesim", "simdiki": f"baştan {float(y.get('kes_bas') or 0):g} sn, sondan {float(y.get('kes_son') or 0):g} sn",
                 "senin": (f"baştan {form.get('kes_bas') or 0} sn, sondan {form.get('kes_son') or 0} sn"
                           if "kes_bas" in form or "kes_son" in form else "değiştirmedin")}]
    for st in altyazi_satirlari(o):
        senin = "gizle" if form.get(f"a_gizli_{st['i']}") else str(form.get(f"a_metin_{st['i']}") or "")
        simdiki = "gizli" if st["gizli"] else st["metin"]
        if f"a_metin_{st['i']}" in form and senin != simdiki:
            satirlar.append({"ad": f"{st['no']}. altyazı", "simdiki": simdiki, "senin": senin})
    return {"mesaj": "Bu klip sen sayfayı açtıktan sonra değişti (başka bir sekmeden, telefondan ya da bilgisayardan)." + sira
                     + " Senin düzeltmen kaydedilmedi ve aşağıdaki formda duruyor. Karşılaştır; yine de basmak "
                       "istiyorsan aynı düğmeye yeniden bas.", "satirlar": satirlar}


def _klip_sayfasi(request: Request, kimlik: str, hatalar: list | None = None, form: dict | None = None, durum: int = 200,
                  catisma: dict | None = None):
    from . import app as A
    p, m = request.app.state.panel, merkez(request.app)
    o = m.oge(kimlik)
    if o is None:
        return A.sayfa(request, "hata.html", {"baslik": "Klip bulunamadı",
                                              "mesaj": "Bu klip kütüphanede yok. Bilgisayar açıkken kütüphane eşitlenince görünür."}, 404)
    pay = paylasim_durumu(p, kimlik)
    isler = [_is_ozeti(i) for i in m.isler(kimlik, 12)]
    son_kare = next((i for i in isler if i["tur"] == "yazi_onizle" and i["durum"] == "tamam" and i["sonuc"].get("png")), None)
    acik_is = next((i for i in isler if i["durum"] in ("bekliyor", "calisiyor")), None)
    kilitli = ""
    if o.get("durum") == "yayinda":
        kilitli = "Klip yayında: video ve metin artık değiştirilemez (YouTube'daki video değişmez)."
    elif pay and not pay["bitti"]:
        kilitli = "Paylaşım komutu bekliyor: düzenleme kapalı, yanlış sürüm gitmesin diye."
    return A.sayfa(request, "komixi_klip.html", {
        "aktif": "komixi", "bolum": "kutuphane", "o": o, "pay": pay, "isler": isler, "son_kare": son_kare,
        "sonraki_yayin": sonraki_yayin(p, o),
        "acik_is": acik_is, "kilitli": kilitli, "stiller": _stil_belgesi(p)["stiller"], "hatalar": hatalar or [],
        "form": form or {}, "DURUM_AD": DURUM_AD, "simdi_tr": datetime.now(TR).strftime("%Y-%m-%dT%H:%M"),
        "mt": etkin_metin(m, o), "metin_rev": metin_rev(m, o), "yazi_rev": yazi_rev(m, o), "catisma": catisma,
        "alt_satirlar": altyazi_satirlari(o, form), "ALT_PAY": ALT_PAY, "ALTYAZI_AZAMI": ALTYAZI_AZAMI,
        **_ortak(request)}, durum)


async def kutuphane(request: Request):
    return await run_in_threadpool(_kutuphane_sayfasi, request)


async def klip(request: Request):
    kimlik = request.path_params["kimlik"]
    if not KLIP_KIMLIK.match(kimlik):
        from . import app as A
        return A.sayfa(request, "hata.html", {"baslik": "Klip bulunamadı", "mesaj": "Klip kimliği geçersiz."}, 404)
    return await run_in_threadpool(_klip_sayfasi, request, kimlik)


IZINLI_KLIP_ISLEM = ("metin", "yazi_onizle", "yeniden_isle", "temiz_uret", "onizleme", "surum_geri", "kaldir", "kurtar",
                     "geri_getir", "iptal", "altyazi_kaydet", "altyazi_onizle", "kesim_kaydet")
ISLEM_AD = {"altyazi_kaydet": "Altyazı düzeltmesi", "kesim_kaydet": "Klibi kısaltma",
            "altyazi_onizle": "Altyazı önizleme karesi"}


async def klip_islem(request: Request):
    from . import app as A
    from . import yazma
    kimlik = request.path_params["kimlik"]
    form = await A.csrf_dogrula(request)
    if form is None:
        return A.ret_403(request)
    p, m = request.app.state.panel, merkez(request.app)
    o = m.oge(kimlik) if KLIP_KIMLIK.match(kimlik) else None
    if o is None:
        return A.sayfa(request, "hata.html", {"baslik": "Klip bulunamadı", "mesaj": "Bu klip kütüphanede yok."}, 404)
    if o.get("yerel_medya") is False or m.temizlik_donuk(kimlik):
        return yazma._yonlendir(_geri(kimlik), {"mesaj":"Yerel medya gizli yükleme sonrası temizlendi; video değiştirilemez."})
    islem = str(form.get("islem") or "")
    satir = None
    if re.fullmatch(r"altyazi_onizle-\d{1,3}", islem):          # satır başına “Önizle” düğmesi
        islem, satir = "altyazi_onizle", int(islem.split("-")[1])
    if islem not in IZINLI_KLIP_ISLEM:
        return yazma._yonlendir(_geri(kimlik), {"mesaj": "Bilinmeyen işlem."})
    kim = yazma._kim(request)
    if islem == "iptal":
        ok = await run_in_threadpool(m.is_iptal, str(form.get("is") or ""))
        return yazma._yonlendir(_geri(kimlik), {"mesaj": "İş iptal edildi." if ok else "İş artık iptal edilemez (başladı ya da bitti)."})
    pay = paylasim_durumu(p, kimlik)
    degistiren = islem in ("metin", "yeniden_isle", "surum_geri", "kaldir", "altyazi_kaydet", "kesim_kaydet")
    if degistiren and (o.get("durum") == "yayinda" or (pay and not pay["bitti"])):
        return yazma._yonlendir(_geri(kimlik), {"mesaj": "Bu klip yayında ya da paylaşım sırasında; değiştirilemez."})
    # Bayat form: sayfa açıldıktan sonra metin/yazı değiştiyse (başka sekme, telefon, bilgisayar) eskisi yazılmaz;
    # iki sürüm yan yana gösterilir, kullanıcının yazdığı formda kalır.
    if islem == "metin" and str(form.get("metin_rev") or "") != metin_rev(m, o):
        return await run_in_threadpool(_klip_sayfasi, request, kimlik, None, dict(form), 409, _metin_catismasi(m, o, form))
    if islem == "yeniden_isle" and str(form.get("yazi_rev") or "") != yazi_rev(m, o):
        return await run_in_threadpool(_klip_sayfasi, request, kimlik, None, dict(form), 409, _yazi_catismasi(m, o, form))
    if islem in ("altyazi_kaydet", "kesim_kaydet") and str(form.get("yazi_rev") or "") != yazi_rev(m, o):
        return await run_in_threadpool(_klip_sayfasi, request, kimlik, None, dict(form), 409, _altyazi_catismasi(m, o, form))
    veri: dict = {"oge": kimlik, "goreli": o.get("goreli"), "imza": o.get("imza")}
    if islem in ("metin", "kaldir", "kurtar", "geri_getir") and o.get("duz_imza"):
        veri["duz_imza"] = o["duz_imza"]   # yalnız düzenleme dosyasına yazan iş: yeniden basma çakışma sayılmaz
    if islem == "metin":
        alan, h = _metin_alanlari(form)
        if h:
            return await run_in_threadpool(_klip_sayfasi, request, kimlik, h, dict(form), 400)
        veri.update(alan)
        tur = "metin_kaydet"
    elif islem in ("yazi_onizle", "yeniden_isle"):
        if not o.get("temiz"):
            return yazma._yonlendir(_geri(kimlik), {"mesaj": "Bu klibin yazısız kesimi yok: önce 'Yazısız kesim üret'."})
        istek, h = yazi_istegi(form, _stil_kimlikleri(p))
        if h:
            return await run_in_threadpool(_klip_sayfasi, request, kimlik, h, dict(form), 400)
        veri["istek"] = istek
        if islem == "yazi_onizle":
            x = _sayi(form, "saniye", 0, 180, [], "")
            veri["saniye"] = x if x is not None else 1.5
        veri["stiller_surum"] = _stil_belgesi(p).get("surum")
        tur = islem
    elif islem in ("altyazi_kaydet", "altyazi_onizle", "kesim_kaydet"):
        if not o.get("temiz"):
            return yazma._yonlendir(_geri(kimlik), {"mesaj": "Bu klibin yazısız kesimi yok: önce 'Yazısız kesim üret'."})
        if islem == "kesim_kaydet":
            istek, h = kesim_istegi(form, o)
        else:
            liste, pay, h = altyazi_istegi(form, o)
            istek = {"altyazi": liste}
            y = o.get("yazi") or {}
            if pay is not None and pay != (y.get("altyazi_pay") or y.get("alt_pay_ozgun")):
                istek["altyazi_pay"] = pay
            if islem == "altyazi_kaydet" and not h:
                simdi = sorted(_altyazi_kayitlari(o).values(), key=lambda k: k["i"])
                if liste == simdi and "altyazi_pay" not in istek:
                    h.append("Altyazıda değişiklik yok.")
            if islem == "altyazi_onizle" and not h:
                a = next((a for a in o.get("altyazi") or [] if a.get("i") == satir), None)
                if a is None:
                    return yazma._yonlendir(_geri(kimlik), {"mesaj": "Altyazı satırı bulunamadı."})
                k = next((k for k in liste if k["i"] == satir), {})
                bas, bit = float(a.get("bas") or 0), float(a.get("bit") or 0)
                veri["saniye"] = round(max(0.0, bas + min(0.3, (bit - bas) / 2) + float(k.get("kayma") or 0)), 2)
        if h:
            return await run_in_threadpool(_klip_sayfasi, request, kimlik, h, dict(form), 400)
        veri["istek"] = istek
        veri["stiller_surum"] = _stil_belgesi(p).get("surum")
        tur = "yazi_onizle" if islem == "altyazi_onizle" else "yeniden_isle"
    elif islem == "surum_geri":
        sha = str(form.get("sha") or "")
        if not re.fullmatch(r"[0-9a-f]{12}", sha):
            return yazma._yonlendir(_geri(kimlik), {"mesaj": "Sürüm seçilmedi."})
        veri["sha"] = sha
        tur = islem
    else:
        tur = islem
    try:
        i = await run_in_threadpool(lambda: m.is_ekle(tur, veri, kim, anahtar="" if tur not in ("onizleme", "temiz_uret")
                                                      else f"{tur}:{kimlik}:{o.get('imza')}"))
    except ValueError as exc:
        return yazma._yonlendir(_geri(kimlik), {"mesaj":str(exc)})
    await m.uyar()
    mesaj = f"{ISLEM_AD.get(islem) or IS_AD[tur]} sıraya alındı." + ("" if m.ajan_acik() else " Bilgisayar kapalı: açılınca yapılır.")
    return RedirectResponse(f"{_geri(kimlik)}?is={i['id']}&{_q({'uyari': mesaj})}", status_code=303)


def _q(d: dict) -> str:
    from urllib.parse import urlencode
    return urlencode(d)


async def klip_paylas(request: Request):
    """Paylaş / Zamanla / Şimdi paylaş -> önizleme (onay) sayfası. Onayda yazma.onay komutu kuyruğa koyar ve
    bilgisayara 'paylaşıma hazırla' işi açar."""
    from . import app as A
    from . import yazma
    kimlik = request.path_params["kimlik"]
    form = await A.csrf_dogrula(request)
    if form is None:
        return A.ret_403(request)
    p, m = request.app.state.panel, merkez(request.app)
    o = m.oge(kimlik) if KLIP_KIMLIK.match(kimlik) else None
    if o is None:
        return A.sayfa(request, "hata.html", {"baslik": "Klip bulunamadı", "mesaj": "Bu klip kütüphanede yok."}, 404)
    if o.get("yerel_medya") is False or m.temizlik_donuk(kimlik):
        return yazma._yonlendir(_geri(kimlik), {"mesaj":"Yerel medya gizli yükleme sonrası temizlendi."})
    if o.get("durum") in ("yayinda", "kaldirildi", "elendi"):
        return yazma._yonlendir(_geri(kimlik), {"mesaj": f"{DURUM_AD[o['durum']]} klip paylaşılamaz."
                                                + (" Önce 'Kurtar' ile geri al." if o["durum"] == "elendi" else "")})
    if o.get("sure_sn", 0) > 180 or not o.get("dikey"):
        return yazma._yonlendir(_geri(kimlik), {"mesaj": "Shorts için klip dikey ve en çok 180 sn olmalı."})
    pay = paylasim_durumu(p, kimlik)
    if pay and not pay["bitti"]:
        return yazma._yonlendir(_geri(kimlik), {"mesaj": "Bu klip için zaten bekleyen bir paylaşım komutu var."})
    kip = str(form.get("kip") or "")
    if kip not in ("paylas", "zamanla", "simdi"):
        return yazma._yonlendir(_geri(kimlik), {"mesaj": "Paylaşım biçimi seçilmedi."})
    if not (isinstance(o.get("imza"), str) and re.fullmatch(r"[0-9a-f]{16}", o["imza"])
            and re.fullmatch(r"[0-9a-f]{64}", str(o.get('video_sha256') or ''))):
        return yazma._yonlendir(_geri(kimlik), {"mesaj": "Klibin sürüm bilgisi eksik; bilgisayar açılıp kütüphaneyi "
                                                         "gönderince yeniden dene."})
    metin = {"baslik": o.get("baslik", ""), "aciklama": o.get("aciklama", ""), "etiketler": o.get("etiketler", [])}
    hatalar = yazma.dogrula.kesit_metin_hatalari(metin, ["youtube"])
    if hatalar:
        return yazma._yonlendir(_geri(kimlik), {"mesaj": hatalar[0]})
    # Onaylanan sürüm donar: video imzası + şu an gösterilen başlık/açıklama/etiketler. Bilgisayar ve iş akışı
    # yalnız tam bu sürümü gönderir; arada değişirse paylaşmaz, açık bir sonuç yazar.
    komut = {"id": secrets.token_hex(16), "tur": "komixi_paylas", "oge": kimlik, "dil": "tr", "ad": "youtube", "kip": kip,
             "imza": o["imza"], "metin_ozeti": metin_ozeti(o), "video_sha256": o['video_sha256']}
    engel = yayin_engeli(p, komut, dondur=True)
    if engel:
        return yazma._yonlendir(_geri(kimlik), {"mesaj": engel})
    etiket = ", ".join(metin["etiketler"])
    satirlar = [{"ad": "Başlık", "eski": "", "yeni": o.get("baslik") or kimlik},
                {"ad": "Açıklama", "eski": "", "yeni": o.get("aciklama") or "(boş)"},
                {"ad": "Etiketler", "eski": "", "yeni": etiket or "(yok)"},
                {"ad": "Hedef", "eski": "", "yeni": "Komixi YouTube Shorts (herkese açık)"}]
    if kip == "zamanla":
        try:
            an = datetime.strptime(str(form.get("zaman") or ""), "%Y-%m-%dT%H:%M").replace(tzinfo=TR)
        except ValueError:
            return yazma._yonlendir(_geri(kimlik), {"mesaj": "Zamanlama için tarih ve saat seç."})
        simdi = datetime.now(timezone.utc)
        if not simdi + timedelta(minutes=10) <= an <= simdi + timedelta(days=6):
            return yazma._yonlendir(_geri(kimlik), {"mesaj": "Zaman en erken 10 dakika, en geç 6 gün sonrası olabilir."})
        komut["zaman"] = an.astimezone(timezone.utc).isoformat(timespec="seconds")
        satirlar.append({"ad": "Zaman", "eski": "", "yeni": an.strftime("%d.%m.%Y %H:%M") + " (Türkiye)"})
    aciklama = {"paylas": "Klip sıradaki uygun saatte (sessiz saatler ve günlük sınır korunarak) herkese açık Short olarak gider.",
                "zamanla": "Klip seçtiğin saatten sonraki ilk turda herkese açık Short olarak gider (sessiz saat ve sınır korunur).",
                "simdi": "Sessiz saat ve paylaşım aralığı beklenmez; günlük toplam Komixi sınırı yine korunur."}[kip]
    aciklama += (" Gönderilecek olan tam bu video ve bu yazılardır; onaydan sonra klip ya da yazı değişirse paylaşılmaz."
                 " Önce bilgisayar klibi son kez denetler ve medya sunucusuna koyar; bilgisayar kapalıysa açılınca yapılır. "
                 "Aynı klip ikinci kez gitmez. Komut süresi içinde işlenmezse kendiliğinden düşer.")
    if not m.ajan_acik():
        aciklama += " Şu an bilgisayar kapalı görünüyor."
    return yazma._onizleme_sayfasi(
        request, baslik={"paylas": "Paylaş", "zamanla": "Zamanla", "simdi": "Şimdi paylaş"}[kip], tehlikeli=True,
        aciklama=aciklama, satirlar=satirlar, dosya=yazma.dogrula.KOMUT, yamalar=None, komut=komut, eylem="komixi_paylas",
        ozet=f"Komixi {kip}: {o.get('baslik') or kimlik}"[:300], mesaj=f"komixi {kip}: {kimlik}"[:200], geri=_geri(kimlik),
        dugme={"paylas": "Paylaş", "zamanla": "Zamanla", "simdi": "Şimdi paylaş"}[kip])


async def paylasim_iptal(request: Request):
    """"Paylaşımı iptal et": kuyruğa komixi_iptal komutu yazılır (yayın akışı hedef komutu yüklemeden düşürür, yüklemeden
    hemen önce de depoya bakar); bilgisayarın henüz başlamamış hazırlık işi de iptal edilir."""
    from . import app as A
    from . import dogrula, yazma
    kimlik = request.path_params["kimlik"]
    form = await A.csrf_dogrula(request)
    if form is None:
        return A.ret_403(request)
    p, m = request.app.state.panel, merkez(request.app)
    if not KLIP_KIMLIK.match(kimlik) or m.oge(kimlik) is None:
        return A.sayfa(request, "hata.html", {"baslik": "Klip bulunamadı", "mesaj": "Bu klip kütüphanede yok."}, 404)
    pay = await run_in_threadpool(paylasim_durumu, p, kimlik)
    if not pay or pay["durum"] == "iptal_istendi":
        return yazma._yonlendir(_geri(kimlik), {"mesaj": "İptal zaten istendi." if pay else
                                                "İptal edilecek bekleyen paylaşım yok."})
    if pay["bitti"]:
        return yazma._yonlendir(_geri(kimlik), {"mesaj": "Bu paylaşım zaten sonuçlandı; iptal edilecek bir şey yok."})
    an = datetime.now(timezone.utc)
    komut = {"id": secrets.token_hex(16), "tur": "komixi_iptal", "oge": kimlik, "dil": "tr", "ad": "youtube",
             "hedef": pay["komut"]["id"], "olusturma": dogrula.iso(an), "son": dogrula.iso(an + timedelta(days=3)),
             "kim": yazma._kim(request)}
    sonuc = await yazma._yaz(request, dosya=dogrula.KOMUT, eylem="komixi_iptal", ozet=f"Komixi paylaşım iptali: {kimlik}",
                             mesaj=f"komixi iptal: {kimlik}"[:200], komut=komut, istek_id=komut["id"])
    if sonuc.get("durum") in ("tamam", "bekliyor"):
        await run_in_threadpool(m.komut_isini_iptal, pay["komut"]["id"])
    return yazma._yonlendir(_geri(kimlik), sonuc)


def metin_ozeti(metin: dict) -> str:
    """tools/klip_sosyal.metin_ozeti'nin aynısı (panel kabı tools/ içermez): onay anında gösterilen başlık/açıklama/
    etiketlerin özeti. Komut bu özeti taşır; iş akışı yalnız bu metinle onaylanmış klibi gönderir."""
    kanon = {"baslik": metin.get("baslik", ""), "aciklama": metin.get("aciklama", ""),
             "etiketler": list(metin.get("etiketler") or [])}
    return hashlib.sha256(json.dumps(kanon, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()


def surum_tutuyor(o: dict | None, komut: dict) -> bool:
    """Kütüphanedeki klip, komutun dondurduğu sürümle (video + metin) hâlâ aynı mı?"""
    return (isinstance(o, dict) and o.get("imza") == komut.get("imza")
            and o.get('video_sha256') == komut.get('video_sha256')
            and metin_ozeti(o) == komut.get("metin_ozeti"))


def komut_son(komut: dict, an: datetime) -> datetime:
    """Komixi komutunun geçerlilik sonu: paylaş/şimdi 3 gün, zamanla seçilen saat + 2 gün (en çok 8 gün)."""
    if komut.get("kip") == "zamanla":
        from . import dogrula
        z = dogrula.zaman(komut.get("zaman")) or an
        return min(z + timedelta(days=2), an + timedelta(days=8) - timedelta(minutes=1))
    return an + timedelta(days=3)


def paylasim_onaylandi(p, komut: dict, kim: str, sonuc: dict) -> None:
    """yazma.onay çağırır: komut yazıcıya bırakıldıysa bilgisayara 'paylaşıma hazırla' işi açılır."""
    if komut.get("tur") != "komixi_paylas" or sonuc.get("durum") not in ("tamam", "bekliyor"):
        return
    _hazirlik_isi_ac(p, komut, kim)


def _hazirlik_isi_ac(p, komut: dict, kim: str) -> None:
    o = p.komixi.oge(komut["oge"]) or {}
    # Önizlemede dondurulan sürüm (kütüphanenin şimdiki imzası değil): bilgisayar bundan farklı klibi onaylamaz.
    p.komixi.is_ekle("paylas_hazirla", {"oge": komut["oge"], "goreli": o.get("goreli"), "komut": komut["id"],
                                         "imza": komut["imza"], "metin_ozeti": komut["metin_ozeti"],
                                         "video_sha256": komut.get('video_sha256')}, kim,
                     anahtar=f"paylas_hazirla:{komut['id']}")


YAZICI_RED = ("red", "cakisma", "hata")


def hazirliklari_uzlastir(p) -> dict:
    """Panel kuyruk komutunu (yazıcı) ve bilgisayarın 'paylaşıma hazırla' işini (merkez) ayrı ayrı yazar; arada çökme
    olursa ikisi ayrışır. Açılışta ve düzenli aralıkla çağrılır:
    - kuyrukta bekleyen (süresi dolmamış, sonuçlanmamış, iptal edilmemiş) paylaşım komutunun hiç işi yoksa iş açılır
      (önizlemede dondurulan imza/metin özetiyle; anahtar aynı olduğundan iki tur kopya açmaz);
    - yazıcının kesin reddettiği (kuyruğa hiç girmemiş) komutun bekleyen işi iptal edilir."""
    from . import dogrula, yazma
    m = getattr(p, "komixi", None)
    sonuc = {"eklenen": 0, "iptal": 0}
    if m is None:
        return sonuc
    komutlar = [k for k in (yazma._belge(p, dogrula.KOMUT) or {}).get("komutlar") or [] if isinstance(k, dict)]
    sonuclar = yazma.komut_sonuclari(p)
    iptaller = {k.get("hedef") for k in komutlar if k.get("tur") == "komixi_iptal"}
    with m._k:
        isli = {(i.get("veri") or {}).get("komut"): i["durum"] for i in m._isler if i["tur"] == "paylas_hazirla"}
    an = datetime.now(timezone.utc)
    kuyrukta = set()
    for k in komutlar:
        kid = k.get("id")
        if k.get("tur") != "komixi_paylas" or not dogrula.HEX32.match(str(kid or "")):
            continue
        kuyrukta.add(kid)
        son = dogrula.zaman(k.get("son"))
        if kid in isli or kid in iptaller or (sonuclar.get(kid) or {}).get("durum") in PAYLASIM_BITTI \
                or not (son and son > an) or not (k.get("imza") and k.get("metin_ozeti")) or not m.oge(k.get("oge")):
            continue
        _hazirlik_isi_ac(p, k, "uzlastirma")
        sonuc["eklenen"] += 1
    yazici = getattr(p, "yazici", None)
    for kid, durum in isli.items():
        if durum != "bekliyor" or not kid or kid in kuyrukta or yazici is None:
            continue
        if ((yazici.sonuc(kid) or {}).get("durum")) in YAZICI_RED:
            sonuc["iptal"] += m.komut_isini_iptal(kid)
    return sonuc


async def medya(request: Request):
    m = merkez(request.app)
    ad = request.path_params["ad"]
    yol = m.medya_yol(ad)
    if yol is None:
        return Response("Bulunamadı", 404, media_type="text/plain; charset=utf-8")
    # Ad içeriğin SHA-256 özeti: aynı ad hep aynı bayt; değişmez önbellek güvenli (bayat önizleme olamaz).
    return FileResponse(yol, media_type=ICERIK[ad.rsplit(".", 1)[1]],
                        headers={"Cache-Control": "private, max-age=31536000, immutable",
                                 "X-Content-Type-Options": "nosniff"})


# ---------------------------------------------------------------- stiller
def _stiller_sayfasi(request: Request, hatalar=None, durum=200):
    from . import app as A
    from . import dogrula
    p, m = request.app.state.panel, merkez(request.app)
    b = _stil_belgesi(p)
    kareler = {}
    for s in b["stiller"]:
        if not isinstance(s, dict):
            continue
        i = m.is_ekle("stil_kare", {"stil": s, "metin": "Örnek yazı: çok iyi oyun"}, "panel",
                      anahtar="stil_kare:" + hashlib.sha256(json.dumps(s, sort_keys=True).encode()).hexdigest()[:24],
                      onbellek=True)
        kareler[s["kimlik"]] = _is_ozeti(i)
    return A.sayfa(request, "komixi_stiller.html", {
        "aktif": "komixi", "bolum": "stiller", "belge": b, "kareler": kareler, "hatalar": hatalar or [],
        "yazi_tipleri": b.get("yazi_tipleri") or [], "duzenle": request.query_params.get("duzenle", ""),
        **_ortak(request, dogrula.STIL)}, durum)


async def stiller(request: Request):
    r = await run_in_threadpool(_stiller_sayfasi, request)
    await merkez(request.app).uyar()
    return r


STIL_ALANLARI = (("yazi_renk", "renk"), ("kutu_renk", "renk"), ("vurgu_renk", "renk_bos"), ("cerceve_renk", "renk_bos"),
                 ("kutu_opaklik", (0, 255)), ("kontur", (0, 16)), ("golge", (0, 16)))


def stil_formu_coz(form, eski: dict, tipler: list[str]) -> tuple[dict, list[str]]:
    import copy
    yeni = copy.deepcopy(eski)
    h = []
    ad = str(form.get("ad") or "").strip()
    if not ad or len(ad) > 40:
        h.append("Ad 1–40 karakter olmalı.")
    yeni["ad"] = ad
    a = yeni.setdefault("aciklama", {})
    tip = str(form.get("yazi_tipi") or a.get("yazi_tipi") or "")
    if tip not in tipler:
        h.append("Yazı tipi listede yok.")
    a["yazi_tipi"] = tip
    a["kutu"] = "dolu" if form.get("kutu") == "dolu" else "yok"
    a["kutu_golge"] = form.get("kutu_golge") == "1"
    for alan, kural in STIL_ALANLARI:
        v = str(form.get(alan) or "").strip()
        if kural in ("renk", "renk_bos"):
            if v == "" and kural == "renk_bos":
                a[alan] = ""
            elif RENK.match(v):
                a[alan] = v.upper()
            else:
                h.append(f"{alan}: #RRGGBB biçiminde renk gir.")
        else:
            try:
                x = int(v)
            except ValueError:
                h.append(f"{alan}: tam sayı gir.")
                continue
            if not kural[0] <= x <= kural[1]:
                h.append(f"{alan}: {kural[0]}–{kural[1]} arasında olmalı.")
            a[alan] = x
    return yeni, h


async def stil_islem(request: Request):
    """Stil kopyala / düzenle / varsayılan yap -> önizleme (onay) sayfası; kayıt yazıcıyla, geri alınabilir."""
    import copy

    from . import app as A
    from . import dogrula, yazma
    form = await A.csrf_dogrula(request)
    if form is None:
        return A.ret_403(request)
    p = request.app.state.panel
    b = _stil_belgesi(p)
    stl = [s for s in b["stiller"] if isinstance(s, dict)]
    kimlik = str(form.get("kimlik") or "")
    hedef = next((s for s in stl if s.get("kimlik") == kimlik), None)
    islem = str(form.get("islem") or "")
    if hedef is None or islem not in ("kopyala", "duzenle", "varsayilan"):
        return yazma._yonlendir("/komixi/stiller", {"mesaj": "Stil ya da işlem bulunamadı."})
    surum = int(b.get("surum") or 1)
    yamalar = [{"yol": ["surum"], "eski": b.get("surum"), "yeni": surum + 1}]   # PC önbelleği daha yeni sürümü seçer
    if islem == "varsayilan":
        yeni_v = {**(b.get("varsayilan") or {}), "komixi": kimlik}
        yamalar.append({"yol": ["varsayilan"], "eski": b.get("varsayilan"), "yeni": yeni_v})
        satirlar = [{"ad": "Komixi varsayılan stili", "eski": (b.get("varsayilan") or {}).get("komixi", ""), "yeni": kimlik}]
        baslik, ozet = "Varsayılan stili değiştir", f"Komixi varsayılan stili: {kimlik}"
    elif islem == "kopyala":
        kullanilan = {s.get("kimlik") for s in stl}
        yeni_k = next(f"{kimlik}{n}" for n in range(2, 200) if f"{kimlik}{n}" not in kullanilan)[:32]
        kopya = copy.deepcopy(hedef)
        kopya.update(kimlik=yeni_k, ad=(str(hedef.get("ad") or kimlik) + " (kopya)")[:40])
        yamalar.append({"yol": ["stiller"], "eski": b["stiller"], "yeni": b["stiller"] + [kopya]})
        satirlar = [{"ad": "Yeni stil", "eski": "", "yeni": f"{yeni_k} — {kopya['ad']}"}]
        baslik, ozet = "Stili kopyala", f"Stil kopyalandı: {kimlik} → {yeni_k}"
    else:
        tipler = [t.get("kimlik") for t in b.get("yazi_tipleri") or [] if isinstance(t, dict)]
        yeni, h = stil_formu_coz(form, hedef, tipler)
        if h:
            return await run_in_threadpool(_stiller_sayfasi, request, h, 400)
        if yeni == hedef:
            return yazma._yonlendir("/komixi/stiller", {"mesaj": "Stil değişmedi."})
        yeni_liste = [yeni if s is hedef else s for s in b["stiller"]]
        yamalar.append({"yol": ["stiller"], "eski": b["stiller"], "yeni": yeni_liste})
        satirlar = [{"ad": f"{kimlik}.{k}", "eski": str(hedef.get("aciklama", {}).get(k, "")), "yeni": str(v)}
                    for k, v in yeni["aciklama"].items() if hedef.get("aciklama", {}).get(k) != v]
        if yeni.get("ad") != hedef.get("ad"):
            satirlar.insert(0, {"ad": "Ad", "eski": hedef.get("ad", ""), "yeni": yeni["ad"]})
        baslik, ozet = "Stil değişikliğini onayla", f"Stil düzenlendi: {kimlik}"
    return yazma._onizleme_sayfasi(
        request, baslik=baslik, aciklama="Stil dosyası (otomasyon/stiller.json) yazıcıyla kaydedilir ve geri alınabilir. "
        "Yeni stil yalnız bundan sonra basılan kliplerde kullanılır; yayındaki videolar değişmez.",
        satirlar=satirlar, dosya=dogrula.STIL, yamalar=yamalar, komut=None, eylem="stil", ozet=ozet[:300],
        mesaj=f"stiller: {islem} {kimlik}"[:200], geri="/komixi/stiller", dugme="Kaydet")


# ---------------------------------------------------------------- JSON API (girişli)
async def api_kutuphane(request: Request):
    m = merkez(request.app)
    kut = m.kutuphane() or {}
    ogeler = [{**o, "sonraki_yayin": sonraki_yayin(request.app.state.panel, o)} for o in kut.get("ogeler") or []]
    sayim: dict = {}
    for o in ogeler:
        sayim[o.get("durum")] = sayim.get(o.get("durum"), 0) + 1
    alanlar = ("kimlik", "durum", "baslik", "yayinci", "oyun", "sure_sn", "juri_puani", "neden", "youtube_url", "temiz",
               "uretim", "silme_onerisi", "sonraki_yayin")
    return JSONResponse({"sayi": len(ogeler), "paket_sayisi": kut.get("paket_sayisi"), "sayim": sayim,
                         "pc_sayim": kut.get("sayim"), "olusturma": kut.get("olusturma"), "alindi": kut.get("alindi"),
                         "ogeler": [{k: o.get(k) for k in alanlar} for o in ogeler]})


async def api_is(request: Request):
    i = merkez(request.app).is_bul(request.path_params["kimlik"])
    if i is None:
        return JSONResponse({"hata": "iş yok"}, 404)
    return JSONResponse(_is_ozeti(i))


async def api_ajan(request: Request):
    m = merkez(request.app)
    return JSONResponse({"ajan": m.ajan_ozeti(), "sira": m.sira_ozeti(), "kullanim": m.kullanim(),
                         "isler": [_is_ozeti(i) for i in m.isler(adet=20)]})


async def api_kare(request: Request):
    """Canlı stil önizlemesi: kaydedilmemiş stil için bilgisayardan tek kare iste (JSON + x-csrf-token)."""
    from . import yazma
    v = await yazma._api_csrf(request)
    if v is None:
        return JSONResponse({"durum": "red", "mesaj": "Geçersiz istek."}, 403)
    p, m = request.app.state.panel, merkez(request.app)
    b = _stil_belgesi(p)
    hedef = next((s for s in b["stiller"] if isinstance(s, dict) and s.get("kimlik") == v.get("kimlik")), None)
    if hedef is None:
        return JSONResponse({"durum": "red", "mesaj": "Stil yok."}, 400)
    tipler = [t.get("kimlik") for t in b.get("yazi_tipleri") or [] if isinstance(t, dict)]
    yeni, h = stil_formu_coz({k: str(x) for k, x in v.items() if isinstance(x, (str, int, float))}, hedef, tipler)
    if h:
        return JSONResponse({"durum": "red", "mesaj": " ".join(h)}, 400)
    i = m.is_ekle("stil_kare", {"stil": yeni, "metin": "Örnek yazı: çok iyi oyun"}, yazma._kim(request),
                  anahtar="stil_kare:" + hashlib.sha256(json.dumps(yeni, sort_keys=True).encode()).hexdigest()[:24],
                  onbellek=True)
    await m.uyar()
    return JSONResponse({"durum": "tamam", "is": _is_ozeti(i), "pc_acik": m.ajan_acik()})


def rotalar(girisli) -> list:
    """app.uygulama() bunları ekler. `girisli` = app.girisli dekoratörü."""
    return [
        WebSocketRoute("/ajan/ws", ajan_ws),
        Route("/ajan/kutuphane", ajan_kutuphane, methods=["POST"]),
        Route("/ajan/temizlik-izni", ajan_temizlik_izni, methods=["POST"]),
        Route("/ajan/medya/{ad}", ajan_medya_koy, methods=["PUT"]),
        Route("/ajan/medya-var", ajan_medya_var),
        Route("/ajan/stiller", ajan_stiller),
        Route("/komixi/kutuphane", girisli()(kutuphane)),
        Route("/komixi/klip/{kimlik}", girisli()(klip)),
        Route("/komixi/klip/{kimlik}/islem", girisli()(klip_islem), methods=["POST"]),
        Route("/komixi/klip/{kimlik}/paylas", girisli()(klip_paylas), methods=["POST"]),
        Route("/komixi/klip/{kimlik}/paylasim_iptal", girisli()(paylasim_iptal), methods=["POST"]),
        Route("/komixi/medya/{ad}", girisli()(medya)),
        Route("/komixi/stiller", girisli()(stiller)),
        Route("/komixi/stiller/islem", girisli()(stil_islem), methods=["POST"]),
        Route("/api/komixi/kutuphane", girisli(api=True)(api_kutuphane)),
        Route("/api/komixi/is/{kimlik}", girisli(api=True)(api_is)),
        Route("/api/komixi/ajan", girisli(api=True)(api_ajan)),
        Route("/api/komixi/kare", girisli(api=True)(api_kare), methods=["POST"]),
    ]

