"""İçerik paneli bilgisayar ajanı (Faz C): Komixi işlerini bilgisayarda yapar, sonucu sunucudaki panele verir.

Bağlantı yalnız DIŞA doğrudur: ajan, Tailscale üzerinden panelin `/ajan/ws` ucuna WebSocket açar (Bearer anahtar);
sunucuda yeni port, hesap jetonu ya da API anahtarı yoktur. Panel işi sıraya koyar, ajan "iş ver" der, sunucu işi
süreli (kira) olarak verir; ajan `durum` mesajıyla süren işin kirasını uzatır. Uyku/yeniden başlatmada bağlantı
kendiliğinden yeniden kurulur; bitmiş ama gönderilememiş sonuçlar `giden.json`da bekler ve bağlanınca gönderilir.

Kurallar:
- Yalnız izinli iş türleri (IZINLI) çalışır; bilinmeyen tür kalıcı hata döner.
- Aynı anda en çok bir AĞIR (video) ve bir HAFİF iş. Klip dosyasını değiştiren her iş klip hattının kilidini alır.
- Klip yolu panelden gelir: yalnız çalışma dizini içindeki var olan `.json` paketi kabul edilir.
- Paneldeki imza bilgisayardaki dosyayla uyuşmazsa (klip bu arada değişti) iş yapılmaz.
- Boşta: kütüphaneyi 10 dakikada bir eşitler, eski kliplere yazısız kesim ve telefon önizlemesi üretir.
- Anahtar ve sunucu adresi günlüğe yazılmaz.

Kullanım:
    py tools/panel_ajan.py anahtar-uret --sunucu https://<panel-adresi>   # ajan.json yazar, yalnız SHA-256 özetini basar
    py tools/panel_ajan.py                                                # çalış (zamanlanmış görev: panel_ajan_kur.ps1)
"""
from __future__ import annotations

import argparse
import asyncio
import contextlib
import datetime as dt
import hashlib
import json
import multiprocessing
import os
import pathlib
import queue
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import traceback
import urllib.error
import urllib.parse
import urllib.request

ARAC = pathlib.Path(__file__).resolve().parent
if str(ARAC) not in sys.path:
    sys.path.insert(0, str(ARAC))

import klip_duzenle as kd  # noqa: E402
import klip_kilit as kl  # noqa: E402
import klip_sosyal as ks  # noqa: E402
import klip_stil  # noqa: E402
import klip_yayin as ky  # noqa: E402
import klip_yeniden as kyn  # noqa: E402
import komixi_kutuphane as kk  # noqa: E402
import yayin_klip as yk  # noqa: E402
import uyanik_tut  # noqa: E402
import kesit_uret  # noqa: E402
import json_guvenli as jg

SURUM = "faz-c-1+temizlik-drive-v2"
AGIR = frozenset({"temiz_uret", "onizleme", "yeniden_isle", "surum_geri", "paylas_hazirla", "kesit_isle",
                  "kesit_hazirla"})
HAFIF = frozenset({"esitle", "yazi_onizle", "stil_kare", "metin_kaydet", "kaldir", "kurtar", "geri_getir"})
IZINLI = AGIR | HAFIF
IS_AD = {"temiz_uret": "Yazısız kesim", "onizleme": "Telefon önizlemesi", "yeniden_isle": "Yazıyı yeniden basma",
         "surum_geri": "Eski sürüme dönme", "paylas_hazirla": "Paylaşıma hazırlama", "esitle": "Kütüphane eşitleme",
         "yazi_onizle": "Yazı önizleme", "stil_kare": "Stil önizleme", "metin_kaydet": "Başlık/açıklama kaydı",
         "kaldir": "Kaldırma", "kurtar": "Kurtarma", "geri_getir": "Geri getirme", "arka": "Arka plan hazırlığı",
         "kesit_isle": "Yüklenen kesiti hazırlama", "kesit_hazirla": "Kesiti paylaşıma hazırlama"}
KLIP_KIMLIK = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{2,120}")
MEDYA_AD = re.compile(r"[0-9a-f]{64}\.(mp4|jpg|png)")
KESIT_MEDYA_AD = re.compile(r"[0-9a-f]{64}\.(mp4|jpg|png|json)")
KESIT_TASLAK = re.compile(r"[0-9a-f]{32}")
SHA256 = re.compile(r"[0-9a-f]{64}")
ESITLE_ARALIK_SN = 600
POSTER_BUTCE_SN = 90
DURUM_ARALIK_SN = 15
TEMIZ_HATA_BEKLE_SN = 7 * 86400
ONIZLEME_KOTA_PAYI = 0.5
KILIT_BEKLE_SN = {True: 2 * 3600, False: 600}
GUNLUK_AZAMI = 1_000_000
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


class Kalici(Exception):
    """Yeniden denemekle düzelmeyecek hata (panelde Cio'ya gösterilir)."""


class Gecici(OSError):
    """Bağlantı, kilit ya da zaman aşımı: sunucu işi sıraya geri koyar."""


# ----------------------------------------------------------------------------- dosyalar ve günlük
def kok() -> pathlib.Path:
    return kk.panel_dizini()


_gkilit = threading.Lock()


def gunluk(mesaj: str) -> None:
    satir = f"[{dt.datetime.now():%Y-%m-%d %H:%M:%S}] {mesaj}"
    with _gkilit:
        try:
            y = kok() / "ajan.log"
            y.parent.mkdir(parents=True, exist_ok=True)
            if y.exists() and y.stat().st_size > GUNLUK_AZAMI:
                eski = y.read_text(encoding="utf-8", errors="replace").splitlines()
                y.write_text("\n".join(eski[-1500:]) + "\n", encoding="utf-8")
            with open(y, "a", encoding="utf-8") as f:
                f.write(satir + "\n")
        except OSError:
            pass


class _GunlukAkis:
    """print() kullanan klip araçlarının çıktısı günlüğe gider (gizli pencerede konsol yok)."""

    def __init__(self):
        self._tampon = ""

    def write(self, s):
        self._tampon += str(s)
        while "\n" in self._tampon:
            satir, self._tampon = self._tampon.split("\n", 1)
            if satir.strip():
                gunluk("  " + satir.rstrip()[:400])
        return len(s)

    def flush(self):
        pass


def _json_oku(yol: pathlib.Path, varsayilan):
    try:
        v = json.loads(jg.oku(yol))
        return v if isinstance(v, type(varsayilan)) else varsayilan
    except (FileNotFoundError, ValueError):
        return varsayilan


def _json_yaz(yol: pathlib.Path, veri) -> None:
    jg.yaz(yol, json.dumps(veri, ensure_ascii=False, indent=1, sort_keys=True))


def ayar_yukle() -> dict:
    """ajan.json {sunucu, anahtar}; ortam değişkenleri KOMIXI_AJAN_SUNUCU / KOMIXI_AJAN_ANAHTAR üstüne yazar."""
    a = _json_oku(kok() / "ajan.json", {})
    sunucu = (os.environ.get("KOMIXI_AJAN_SUNUCU") or a.get("sunucu") or "").strip().rstrip("/")
    anahtar = (os.environ.get("KOMIXI_AJAN_ANAHTAR") or a.get("anahtar") or "").strip()
    if not re.match(r"^https://[^/\s]+|^http://(127\.0\.0\.1|localhost)(:\d+)?$", sunucu):
        raise SystemExit("ajan.json: sunucu https:// ile başlamalı (yerel deneme için yalnız http://127.0.0.1).")
    if len(anahtar) < 32:
        raise SystemExit("ajan.json: anahtar eksik ya da kısa; `panel_ajan.py anahtar-uret` çalıştır.")
    return {"sunucu": sunucu, "anahtar": anahtar}


def anahtar_uret(sunucu: str) -> str:
    """Yeni anahtar üretir, ajan.json'a yazar; döndürdüğü SHA-256 özeti sunucudaki KOMIXI_AJAN_OZET olur."""
    anahtar = secrets.token_urlsafe(32)
    y = kok() / "ajan.json"
    _json_yaz(y, {"sunucu": sunucu.strip().rstrip("/"), "anahtar": anahtar})
    return hashlib.sha256(anahtar.encode("utf-8")).hexdigest()


# ----------------------------------------------------------------------------- hata sınıflandırma ve güvenlik
def _dosya_sha(yol: pathlib.Path) -> str:
    h = hashlib.sha256()
    with open(yol, "rb") as f:
        while blok := f.read(1 << 20):
            h.update(blok)
    return h.hexdigest()


def siniflandir(e: BaseException) -> tuple[str, bool]:
    """-> (Türkçe mesaj, kalıcı mı). Kalıcı hata yeniden denenmez; geçici olanı sunucu sıraya geri koyar."""
    if isinstance(e, Kalici):
        return str(e) or "İş yapılamadı.", True
    if isinstance(e, kyn.YenidenHatasi):
        return str(e) or "Yeniden işleme hatası.", True
    if isinstance(e, (kd.Hata, ky.Hata)):
        return str(e) or "Klip hatası.", True
    if isinstance(e, getattr(yk, "KlipHatasi", ())):
        return str(e) or "Klip hatası.", True
    if isinstance(e, kesit_uret.UretimHatasi):
        return str(e) or "Kesit üretilemedi.", True
    if isinstance(e, kl.KilitDolu):
        return f"Başka klip işi sürüyor ({e}); sonra yeniden denenecek.", False
    if isinstance(e, (OSError, EOFError, subprocess.SubprocessError, TimeoutError)):
        return f"Geçici sorun ({type(e).__name__}: {str(e)[:200]}); yeniden denenecek.", False
    return f"Beklenmeyen hata: {type(e).__name__}", True


def klip_json(veri: dict) -> pathlib.Path:
    """Panelden gelen klip yolunu doğrular: çalışma dizini içinde var olan .json paketi (yanında .mp4)."""
    oge, goreli = veri.get("oge"), veri.get("goreli")
    if not isinstance(oge, str) or not KLIP_KIMLIK.fullmatch(oge):
        raise Kalici("Klip kimliği geçersiz.")
    if (not isinstance(goreli, str) or not goreli.endswith(".json") or "\\" in goreli or ":" in goreli
            or goreli.startswith("/") or any(p in ("", ".", "..") for p in goreli.split("/"))):
        raise Kalici("Klip yolu geçersiz.")
    d = pathlib.Path(yk.calisma_dizini()).resolve()
    y = (d / goreli).resolve()
    if d not in y.parents:
        raise Kalici("Klip yolu çalışma dizininin dışında.")
    if not y.is_file() or not y.with_suffix(".mp4").is_file():
        raise Kalici("Klip dosyası bilgisayarda bulunamadı (taşınmış ya da silinmiş olabilir).")
    return y


def imza_denetle(veri: dict, y: pathlib.Path) -> None:
    beklenen = veri.get("imza")
    if beklenen and kk.imza({"json": y, "mp4": y.with_suffix(".mp4")}) != beklenen:
        raise Kalici("Klip bu arada değişti; sayfayı yenileyip yeniden dene.")


def duz_imza_denetle(veri: dict, y: pathlib.Path) -> None:
    """Yalnız düzenleme dosyasına yazan işler (metin, kaldır/kurtar/geri getir): video yeniden basıldıysa çakışma sayılmaz,
    yalnız başlık/açıklama/işaretler bu arada başka yerden değiştiyse iş yapılmaz. Eski işte (alan yoksa) tam imza."""
    if "duz_imza" not in veri:
        imza_denetle(veri, y)
    elif kk.duz_imza(y) != veri["duz_imza"]:
        raise Kalici("Başlık/açıklama bu arada başka yerden değişti; sayfayı yenileyip yeniden dene.")


_is_baglami = threading.local()        # bu iş parçacığında çalışan panel işinin kimliği (bekleme bildirimi için)
_bekleme: dict[str, dict] = {}
_bekleme_k = threading.Lock()
# Panel işleri birbiriyle yine sırayla: paylaşım manifesti gibi ortak dosyalar yalnız panel işlerince yazılır.
_panel_is_k = threading.RLock()


def bekleme_listesi() -> list[dict]:
    """Kilit bekleyen işler: [{"id", "beri" (epoch sn), "neden"}] — durum mesajıyla panele gider."""
    with _bekleme_k:
        return [dict(v) for v in _bekleme.values()]


def _bekleme_neden(sahip: str) -> str:
    metin = str(sahip).strip()
    if "günlük" in metin.lower():
        return "Günlük klip üretimi"
    if any(x in metin.lower() for x in ("doğrulanamadı", "kapanıyor", "panel işi")):
        return metin[0].upper() + metin[1:]
    return "Başka bir klip işi"


@contextlib.contextmanager
def klip_kilidi(ne: str, bekle_sn: float, paket: pathlib.Path | None = None, oncelik: bool = False):
    """Klip hattıyla kilit. Genel kilit boşsa alınır (paket verilmişse onun kilidi de). Genel kilidi paket kilidine uyan
    günlük tur tutuyorsa (`paket_kilidi` alanı) yalnız bu işin paket klasörü kilitlenir ve iş günlük turla aynı anda
    çalışır; o klasöre günlük tur yazıyorsa ya da kilit eski kodlu bir süreçteyse beklenir (bekleme panele bildirilir).

    `oncelik` (yüklenen kesit): genel kilidi devir ilan eden günlük tur tutuyorsa istek yazılır; tur bir sonraki güvenli
    noktada (döküm parçası/klip kesimi arası) durup izin verince iş genel kilit olmadan çalışır, bitince tur kaldığı
    yerden sürer. Eski günlük turda (kilitte `devir` yok) eskisi gibi beklenir."""
    calisma = yk.calisma_dizini()
    sahip = f"içerik paneli ajanı: {ne}"
    k = kl.Kilit(calisma, sahip)
    pk = kl.PaketKilidi(paket, sahip) if paket is not None else None
    son = time.monotonic() + bekle_sn
    kimlik = getattr(_is_baglami, "kimlik", None) or f"_{threading.get_ident()}"
    istek = kl.OncelikIstegi(calisma, sahip) if oncelik and paket is None else None
    istekte = devirde = False
    tutuyor = False
    try:
        while True:
            dolu = None
            if _panel_is_k.acquire(blocking=False):
                tutuyor = True
                try:
                    k.al()
                    if pk is not None:
                        try:
                            pk.al()
                        except kl.KilitDolu:
                            k.birak()
                            raise
                    break
                except kl.KilitDolu as e:
                    dolu = e
                if istek is not None and not k.elde:
                    if kl.devir_destekli(kl.sahip_bilgisi(calisma)):
                        istekte = istek.iste()          # her yoklamada tazelenir; başka kesit önce istediyse False
                        if istekte and istek.izin():
                            devirde = True              # günlük tur güvenli noktada durdu: iş _panel_is_k altında
                            break
                    elif istekte:
                        istek.birak()                   # kilit el değiştirdi: yol verecek tur yok
                        istekte = False
                if pk is not None and not k.elde and kl.paralel_izinli(kl.sahip_bilgisi(calisma)):
                    try:
                        pk.al()
                        # Bilgiyi okuduktan sonra sahip değişmiş olabilir: yeniden bak, eski düzenliyse bırak, bekle.
                        if kl.paralel_izinli(kl.sahip_bilgisi(calisma)):
                            break
                        pk.birak()
                    except kl.KilitDolu as e:
                        dolu = e
                _panel_is_k.release()
                tutuyor = False
            else:
                dolu = kl.KilitDolu("başka bir panel işi")
                if istekte:
                    istek.birak()                       # sırayı başka panel işi aldı; verilen izin boşa beklemesin
                    istekte = False
            if time.monotonic() >= son:
                raise Gecici(f"Başka klip işi sürüyor ({dolu}); sonra yeniden denenecek.") from None
            with _bekleme_k:
                b = _bekleme.setdefault(kimlik, {"id": kimlik, "beri": int(time.time())})
                b.update(neden=_bekleme_neden(dolu.sahip), oncelik=bool(istekte))
            time.sleep(min(2.0 if istek is not None else 10.0, max(0.02, son - time.monotonic())))
        if istek is not None and not devirde:
            istek.birak()
            istek.dogrudan()
        with _bekleme_k:
            _bekleme.pop(kimlik, None)
        if istek is not None:
            k.kesit_kimlik = istek.kimlik
        yield k
    finally:
        if istek is not None:
            # Okunamayan kayıt izin değildir. Kalıntı, diğer işlerin başlamasını önler.
            with contextlib.suppress(kl.KilitDolu, OSError, ValueError):
                istek.birak()
        with _bekleme_k:
            _bekleme.pop(kimlik, None)
        if pk is not None:
            pk.birak()
        k.birak()
        if tutuyor:
            _panel_is_k.release()


def _kesit_isci(kanal, veri, dizin, calisma, kimlik, baslatan, dogum, uretici=None):
    """Each cut owns its job; credentials and unrelated panel workers stay in the parent."""
    os.environ["KLIP_AGAC_BASLATAN_PID"] = str(baslatan)
    os.environ["KLIP_AGAC_BASLATAN_DOGUM"] = str(dogum)
    try:
        with kl.kisa_kilit(pathlib.Path(calisma) / kl.DEVIR_ADI, 5):
            kayit = kl._oku_saglam(pathlib.Path(calisma) / kl.KESIT)
            if kayit.get("nesil") != kimlik or not kayit.get("bekliyor"):
                raise RuntimeError("Kesit sahipliği doğrulanamadı")
            kl.agac_kaydet(calisma, kl.KESIT, kimlik)
        class Kopru:
            def ham_indir(self, t, hedef, boyut):
                return self._iste("ham", t, str(hedef), boyut)
            def medya_koy(self, yol, uzanti):
                return self._iste("medya", str(yol), uzanti)
            def _iste(self, *args):
                kanal.send(args)
                ok, sonuc = kanal.recv()
                if not ok:
                    permanent, message = sonuc
                    raise (Kalici if permanent else Gecici)(message)
                return sonuc
        sonuc = (uretici or kesit_uret.isle)(veri, Kopru(), pathlib.Path(dizin))
        kanal.send(("sonuc", sonuc))
    except BaseException as e:
        with contextlib.suppress(EOFError, OSError):
            kanal.send(("hata", "Kalici" if siniflandir(e)[1] else "Gecici", str(e)))
    finally:
        kanal.close()


def _kesit_calistir(veri, istemci, dizin, calisma, kimlik, uretici=None):
    ctx = multiprocessing.get_context("spawn")
    kanal, cocuk = ctx.Pipe()
    proc = ctx.Process(target=_kesit_isci, args=(cocuk, veri, dizin, calisma, kimlik,
                                                os.getpid(), kl.dogum(os.getpid()), uretici))
    proc.start()
    cocuk.close()
    son = time.monotonic() + 7200
    try:
        while time.monotonic() < son:
            if not kanal.poll(.2):
                if not proc.is_alive():
                    raise Gecici("Kesit işçisi sonuç vermeden kapandı")
                continue
            mesaj = kanal.recv()
            if mesaj[0] == "sonuc":
                return mesaj[1]
            if mesaj[0] == "hata":
                hata = Kalici if mesaj[1] in ("UretimHatasi", "Kalici") else Gecici
                raise hata(mesaj[2])
            try:
                if mesaj[0] == "ham":
                    sonuc = istemci.kesit_ham_indir(mesaj[1], pathlib.Path(mesaj[2]), mesaj[3])
                elif mesaj[0] == "medya":
                    sonuc = istemci.kesit_medya_koy(pathlib.Path(mesaj[1]), mesaj[2])
                else:
                    raise ValueError("Bilinmeyen kesit isteği")
                kanal.send((True, sonuc))
            except Exception as e:
                kanal.send((False, (siniflandir(e)[1], str(e))))
        raise Gecici("Kesit işçisi zaman aşımına uğradı")
    except (EOFError, BrokenPipeError) as e:
        raise Gecici("Cut worker connection closed") from e
    finally:
        kanal.close()
        proc.join(2)
        if proc.is_alive():
            if not kl.agac_durdur(calisma, proc.pid, kimlik, ad=kl.KESIT):
                proc.terminate()  # This exact spawned child has not registered its job yet.
            proc.join(4)
        if proc.is_alive():
            raise Gecici("Kesit işçisi kapanıyor")


def _sha256(yol: pathlib.Path) -> str:
    h = hashlib.sha256()
    with open(yol, "rb") as f:
        for parca in iter(lambda: f.read(1 << 20), b""):
            h.update(parca)
    return h.hexdigest()


def _ffmpeg(komut: list[str], ne: str, zaman: int = 900) -> None:
    try:
        r = subprocess.run(komut, capture_output=True, text=True, encoding="utf-8", errors="replace",
                           timeout=zaman, creationflags=NO_WINDOW)
    except subprocess.TimeoutExpired:
        raise Gecici(f"{ne} zaman aşımına uğradı.") from None
    if r.returncode != 0:
        son = (r.stderr or "").strip().splitlines()[-1:] or ["?"]
        raise Kalici(f"{ne} başarısız: {son[0][:200]}")


def poster_uret(mp4: pathlib.Path, hedef: pathlib.Path, sure: float = 0.0) -> None:
    t = min(1.5, sure / 3) if sure > 0 else 1.0
    _ffmpeg([yk.ffmpeg_bul(), "-y", "-v", "error", "-ss", f"{t:.2f}", "-i", str(mp4), "-frames:v", "1",
             "-vf", "scale=360:640:force_original_aspect_ratio=decrease,pad=360:640:(ow-iw)/2:(oh-ih)/2",
             "-q:v", "4", str(hedef)], "Kapak karesi", 120)


def onizleme_uret(mp4: pathlib.Path, hedef: pathlib.Path) -> None:
    """Telefon önizlemesi: 540x960 H.264; ses AYNEN kopyalanır (yeniden kodlanmaz)."""
    _ffmpeg([yk.ffmpeg_bul(), "-y", "-v", "error", "-i", str(mp4),
             "-vf", "scale=540:960:force_original_aspect_ratio=decrease,pad=540:960:(ow-iw)/2:(oh-ih)/2",
             "-c:v", "libx264", "-preset", "veryfast", "-crf", "28", "-pix_fmt", "yuv420p",
             "-c:a", "copy", "-movflags", "+faststart", str(hedef)], "Önizleme", 900)


# ----------------------------------------------------------------------------- sunucu istemcisi (HTTP)
class Istemci:
    def __init__(self, sunucu: str, anahtar: str):
        self.sunucu = sunucu.rstrip("/")
        self._anahtar = anahtar

    def ws_adresi(self) -> str:
        u = urllib.parse.urlsplit(self.sunucu)
        return urllib.parse.urlunsplit(("wss" if u.scheme == "https" else "ws", u.netloc, u.path + "/ajan/ws", "", ""))

    def basliklar(self) -> dict:
        return {"Authorization": "Bearer " + self._anahtar}

    def _istek(self, yontem: str, yol: str, govde: bytes | None = None, tur: str = "application/json",
               zaman: float = 60) -> tuple[int, bytes]:
        b = self.basliklar()
        if govde is not None:
            b.update({"Content-Type": tur, "Content-Length": str(len(govde))})
        r = urllib.request.Request(self.sunucu + yol, data=govde, method=yontem, headers=b)
        try:
            with urllib.request.urlopen(r, timeout=zaman) as c:  # noqa: S310 — adres ajan.json'dan, https
                return c.status, c.read()
        except urllib.error.HTTPError as e:
            return e.code, e.read() or b""
        except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
            raise Gecici(f"Sunucuya ulaşılamadı ({type(e).__name__}).") from None

    def yayin_gorsel_al(self, komut: str, sha: str) -> bytes:
        """Her istek, yalnız bu etkin komut için sunucudan yeni izin alır."""
        if (not KESIT_TASLAK.fullmatch(komut) or not SHA256.fullmatch(sha)
                or not re.fullmatch(r"https://[A-Za-z0-9.-]+(?::[0-9]+)?", self.sunucu)):
            raise Kalici("Görsel isteği geçersiz.")

        yol = f"/ajan/kesit/yayin-gorsel/{komut}/{sha}.jpg"
        req = urllib.request.Request(self.sunucu + yol, headers={**self.basliklar(), "Cache-Control": "no-cache"})
        try:
            with urllib.request.build_opener(ks.YonlendirmeYok).open(req, timeout=60) as resp:
                if resp.status != 200:
                    raise Kalici("Görsel izni doğrulanamadı.")
                return resp.read(ks.JPEG_SINIR + 1)
        except urllib.error.HTTPError as exc:
            exc.close()
            raise Kalici("Görsel izni doğrulanamadı.") from None
        except OSError:
            raise Gecici("Görsel alınamadı.") from None

    def _json(self, yontem, yol, veri=None, zaman=60) -> dict:
        govde = None if veri is None else json.dumps(veri, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        kod, ham = self._istek(yontem, yol, govde, zaman=zaman)
        if kod == 401:
            raise Gecici("Sunucu ajan anahtarını reddetti.")
        if kod >= 400:
            raise Gecici(f"Sunucu {kod} döndü ({yol.split('?')[0]}).")
        try:
            v = json.loads(ham or b"{}")
        except ValueError:
            raise Gecici("Sunucu cevabı JSON değil.") from None
        return v if isinstance(v, dict) else {}

    def medya_var(self, adlar: list[str]) -> tuple[set[str], dict]:
        adlar = [a for a in dict.fromkeys(adlar) if MEDYA_AD.fullmatch(a)]
        var, kullanim = set(), {}
        for i in range(0, max(1, len(adlar)), 100):
            parca = adlar[i:i + 100]
            v = self._json("GET", "/ajan/medya-var?" + urllib.parse.urlencode({"adlar": ",".join(parca)}))
            var |= {a for a in (v.get("var") or []) if isinstance(a, str)}
            kullanim = v.get("kullanim") if isinstance(v.get("kullanim"), dict) else kullanim
        return var, kullanim

    def medya_koy(self, yol: pathlib.Path, uzanti: str) -> str:
        govde = pathlib.Path(yol).read_bytes()
        return self.medya_koy_bayt(govde, uzanti)

    def medya_koy_bayt(self, govde: bytes, uzanti: str) -> str:
        ad = f"{hashlib.sha256(govde).hexdigest()}.{uzanti}"
        tur = {"mp4": "video/mp4", "jpg": "image/jpeg", "png": "image/png"}[uzanti]
        kod, ham = self._istek("PUT", "/ajan/medya/" + ad, govde, tur=tur, zaman=300)
        if kod in (200, 201):
            return ad
        if kod == 507:
            raise Kalici("Sunucuda medya yeri doldu (kota ya da disk tabanı); panelde 'Temizle' ile yer aç.")
        if kod == 413:
            raise Kalici("Dosya sunucunun kabul ettiği boyuttan büyük.")
        raise Gecici(f"Medya yüklenemedi ({kod}).")

    # ------------------------------------------------------------ Faz D: yüklenen kesitler (panel/kesit.py uçları)
    def kesit_ham_indir(self, taslak: str, hedef: pathlib.Path, boyut: int) -> None:
        self._indir("/ajan/kesit/" + taslak + "/ham", hedef, boyut, zaman=3600)

    def kesit_medya_al(self, ad: str, hedef: pathlib.Path) -> None:
        self._indir("/ajan/kesit/medya/" + ad, hedef, None, zaman=1800)

    def kesit_medya_koy(self, yol: pathlib.Path, uzanti: str) -> str:
        govde = pathlib.Path(yol).read_bytes()
        ad = f"{hashlib.sha256(govde).hexdigest()}.{uzanti}"
        tur = {"mp4": "video/mp4", "jpg": "image/jpeg", "png": "image/png", "json": "application/json"}[uzanti]
        kod, _ = self._istek("PUT", "/ajan/kesit/medya/" + ad, govde, tur=tur, zaman=900)
        if kod in (200, 201):
            return ad
        if kod == 507:
            raise Kalici("Sunucuda yer kalmadı (disk tabanı); panelde yer açıp yeniden işlet.")
        if kod == 413:
            raise Kalici("Çıktı sunucunun kabul ettiği boyuttan büyük.")
        raise Gecici(f"Kesit dosyası sunucuya konamadı ({kod}).")

    def _indir(self, yol: str, hedef: pathlib.Path, boyut: int | None, zaman: float) -> None:
        """Akışla indirir (bellekte tutmaz); boyut verilmişse tutmalı."""
        r = urllib.request.Request(self.sunucu + yol, headers=self.basliklar())
        hedef = pathlib.Path(hedef)
        hedef.parent.mkdir(parents=True, exist_ok=True)
        n = 0
        try:
            with urllib.request.urlopen(r, timeout=zaman) as c, open(hedef, "wb") as f:  # noqa: S310
                while blok := c.read(1 << 20):
                    n += len(blok)
                    f.write(blok)
        except urllib.error.HTTPError as e:
            if e.code == 404:
                raise Kalici("Dosya sunucuda bulunamadı.") from None
            raise Gecici(f"Sunucu {e.code} döndü (indirme).") from None
        except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
            raise Gecici(f"Sunucuya ulaşılamadı ({type(e).__name__}).") from None
        if boyut is not None and n != boyut:
            raise Gecici(f"İndirme yarım kaldı ({n}/{boyut} bayt); yeniden denenecek.")

    def kutuphane_gonder(self, belge: dict) -> None:
        self._json("POST", "/ajan/kutuphane", belge, zaman=120)

    def temizlik_izni(self, identity: dict) -> bool:
        try:
            return self._json("POST", "/ajan/temizlik-izni", identity, zaman=20).get("tamam") is True
        except (Gecici, OSError, ValueError, TypeError):
            return False


    def stiller(self) -> dict:
        return self._json("GET", "/ajan/stiller")


# ----------------------------------------------------------------------------- ajan
class Ajan:
    def __init__(self, istemci: Istemci, *, arka_plan: bool = True):
        self.istemci = istemci
        self.arka_plan = arka_plan
        self.dur = threading.Event()
        self.bagli = threading.Event()
        self.cevap = {True: queue.Queue(), False: queue.Queue()}
        self.uyari = {True: threading.Event(), False: threading.Event()}
        self.calisan: dict[str, str] = {}
        self.jetonlar: dict[str, str] = {}
        self.etkin = {True: "", False: ""}
        self._ws = None
        self._dongu: asyncio.AbstractEventLoop | None = None
        self._giden_k = threading.RLock()   # only around list changes, never across network I/O
        self._bosalt_k = threading.Lock()   # one sender at a time; the event loop never takes it
        self._giden_yol = kok() / "giden.json"
        self.giden: list[dict] = [m for m in _json_oku(self._giden_yol, []) if isinstance(m, dict) and m.get("id")]
        self._esitle_k = threading.Lock()
        self.son_esitle = 0.0
        self.esitle_gerek = threading.Event()
        self.kullanim: dict = {}
        self._yapilan_onizleme: set[str] = set()
        self._esler: list[threading.Thread] = []

    # ---------------------------------------------------------------- mesajlaşma
    def _calisan_listesi(self, adet: int) -> list[str]:
        """Elde olan işler 'id.jeton' olarak: panel yalnız aynı kiranın işini uzatır/geri yazar (DA #7).
        Olay döngüsünde çalışır: kilit almaz (sonuç gönderen iş parçacığı döngüyü beklerken kilitlenme olmasın)."""
        bekleyen = [f"{m['id']}.{m.get('jeton') or ''}" for m in list(self.giden)]
        suren = [f"{k}.{self.jetonlar.get(k, '')}" for k in list(self.calisan)]
        return list(dict.fromkeys(suren + bekleyen))[:adet]

    def merhaba(self) -> dict:
        return {"t": "merhaba", "surum": SURUM, "calisan": self._calisan_listesi(50)}

    def durum_mesaji(self) -> dict:
        try:
            bos = round(shutil.disk_usage(yk.calisma_dizini()).free / 1e9, 1)
        except OSError:
            bos = None
        return {"t": "durum", "veri": {"agir_is": IS_AD.get(self.etkin[True], self.etkin[True]),
                                        "hafif_is": IS_AD.get(self.etkin[False], self.etkin[False]),
                                        "disk_bos_gb": bos,
                                        "calisan": self._calisan_listesi(20),
                                        "bekleme": bekleme_listesi()[:20]}}

    def gonder(self, msj: dict) -> bool:
        ws, dongu = self._ws, self._dongu
        if ws is None or dongu is None or not self.bagli.is_set():
            return False
        try:
            asyncio.run_coroutine_threadsafe(ws.send(json.dumps(msj, ensure_ascii=False)), dongu).result(timeout=20)
            return True
        except Exception:  # noqa: BLE001 — kopuk bağlantı: sonuç gidende bekler
            return False

    def _giden_kaydet(self) -> None:
        try:
            _json_yaz(self._giden_yol, self.giden)
        except OSError as e:
            gunluk(f"giden.json yazılamadı: {type(e).__name__}")

    def sonuc_birak(self, msj: dict) -> None:
        with self._giden_k:
            self.giden = [m for m in self.giden if m.get("id") != msj["id"]] + [msj]
            self._giden_kaydet()

    def gideni_bosalt(self) -> int:
        """Bekleyen sonuçları sırayla gönderir. Gönderim sırasında liste kilidi tutulmaz: durum mesajı (olay döngüsü)
        listeyi okurken gönderimi beklemez, gönderim de döngüyü beklerken kilitlenmez."""
        n = 0
        with self._bosalt_k:
            while True:
                with self._giden_k:
                    if not self.giden:
                        break
                    msj = self.giden[0]
                if not self.gonder(msj):
                    break
                with self._giden_k:                 # yeni kiraya uyarlanan kayıt (aynı iş, yeni jeton) listede kalır
                    self.giden = [m for m in self.giden if m is not msj]
                    self._giden_kaydet()
                n += 1
        return n

    def _gelen(self, metin) -> None:
        try:
            msj = json.loads(metin)
        except (TypeError, ValueError):
            return
        if not isinstance(msj, dict):
            return
        if msj.get("t") == "is":
            self.cevap[msj.get("agir") is True].put(msj)
        elif msj.get("t") == "uyar":
            for e in self.uyari.values():
                e.set()

    # ---------------------------------------------------------------- bağlantı
    def baglanti_dongusu(self) -> None:
        asyncio.run(self._baglanti())

    async def _baglanti(self) -> None:
        import websockets
        from websockets.exceptions import ConnectionClosed, InvalidStatus
        bekle = 3.0
        while not self.dur.is_set():
            try:
                async with websockets.connect(self.istemci.ws_adresi(), additional_headers=self.istemci.basliklar(),
                                              ping_interval=20, ping_timeout=20, max_size=1 << 20,
                                              open_timeout=15, close_timeout=5) as ws:
                    self._dongu = asyncio.get_running_loop()
                    await ws.send(json.dumps(self.merhaba(), ensure_ascii=False))
                    self._ws = ws
                    self.bagli.set()
                    bekle = 3.0
                    gunluk("panele bağlandı")
                    await asyncio.get_running_loop().run_in_executor(None, self.gideni_bosalt)
                    for e in self.uyari.values():
                        e.set()
                    gorev = asyncio.create_task(self._durum_gonder(ws))
                    try:
                        async for metin in ws:
                            self._gelen(metin)
                            if self.dur.is_set():
                                break
                    finally:
                        gorev.cancel()
            except InvalidStatus as e:
                kod = getattr(getattr(e, "response", None), "status_code", 0)
                if kod in (401, 403):
                    gunluk(f"panel ajan anahtarını reddetti ({kod}); 5 dk sonra yeniden denenecek")
                    bekle = 300.0
                else:
                    gunluk(f"bağlantı reddedildi ({kod})")
            except (OSError, ConnectionClosed, asyncio.TimeoutError, TimeoutError) as e:
                gunluk(f"bağlantı koptu/kurulamadı: {type(e).__name__}")
            except Exception as e:  # noqa: BLE001 — bağlantı döngüsü düşmez
                gunluk(f"bağlantı hatası: {type(e).__name__}: {str(e)[:200]}")
            finally:
                self.bagli.clear()
                self._ws = None
                for q in self.cevap.values():
                    q.put({"t": "kopuk"})
            if self.dur.is_set():
                break
            await asyncio.sleep(bekle)
            bekle = min(30.0, bekle * 2) if bekle < 300 else bekle

    async def _durum_gonder(self, ws) -> None:
        while True:
            await asyncio.sleep(DURUM_ARALIK_SN)
            await ws.send(json.dumps(self.durum_mesaji(), ensure_ascii=False))

    # ---------------------------------------------------------------- yuvalar
    def is_iste(self, agir: bool, zaman: float = 30) -> dict | None:
        q = self.cevap[agir]
        while True:
            try:
                q.get_nowait()
            except queue.Empty:
                break
        if not self.gonder({"t": "is_iste", "agir": agir}):
            return None
        try:
            c = q.get(timeout=zaman)
        except queue.Empty:
            return None
        i = c.get("is") if isinstance(c, dict) else None
        return i if isinstance(i, dict) and isinstance(i.get("id"), str) else None

    def calistir(self, i: dict, agir: bool) -> dict:
        kimlik, tur = i["id"], str(i.get("tur") or "")
        jeton = str(i.get("jeton") or "")[:40]
        with self._giden_k:
            if kimlik in self.calisan:
                # Panel kirası uykuda dolan işi yeniden kiraladı: iş ikinci kez başlamaz, süren deneme yeni kirayla
                # bildirilir ve bitirilir (eski jetonla gelen sonuç reddedilir, iş kira dolana dek askıda kalırdı).
                if jeton:
                    self.jetonlar[kimlik] = jeton
                return {}
            bekleyen = next((m for m in self.giden if m.get("id") == kimlik), None)
            if bekleyen is None:
                self.jetonlar[kimlik] = jeton
                self.calisan[kimlik] = tur
            elif jeton and bekleyen.get("jeton") != jeton:  # bitmiş ama teslim edilememiş sonuç yeni kiraya geçer
                self.giden = [dict(m, jeton=jeton) if m is bekleyen else m for m in self.giden]
                self._giden_kaydet()
        if bekleyen is not None:
            gunluk(f"iş zaten bitmişti, sonucu yeniden gönderiliyor: {tur} {kimlik}")
            self.gideni_bosalt()
            return {}
        veri = i.get("veri") if isinstance(i.get("veri"), dict) else {}
        self.etkin[agir] = tur
        _is_baglami.kimlik = kimlik
        t0 = time.monotonic()
        try:
            if tur not in IZINLI:
                raise Kalici(f"Bu iş türü bilgisayarda tanımlı değil: {tur[:40]}")
            with uyanik_tut.uyanik("Komixi panel işi", gunluk=gunluk):  # iş sürerken bilgisayar uyumasın
                sonuc = getattr(self, "is_" + tur)(veri)
            msj = {"t": "is_bitti", "id": kimlik, "jeton": jeton, "sonuc": sonuc if isinstance(sonuc, dict) else {}}
            gunluk(f"iş bitti: {tur} {kimlik} ({time.monotonic() - t0:.0f} sn)")
        except Exception as e:  # noqa: BLE001 — her hata sınıflanıp panele döner
            mesaj, kalici = siniflandir(e)
            if mesaj.startswith("Beklenmeyen"):
                gunluk("".join(traceback.format_exception(e))[-2000:])
            gunluk(f"iş hata: {tur} {kimlik} ({'kalıcı' if kalici else 'geçici'}): {mesaj}")
            msj = {"t": "is_hata", "id": kimlik, "jeton": jeton, "mesaj": mesaj[:500], "kalici": kalici}
        with self._giden_k:                       # iş sürerken yeni kira geldiyse sonuç onun jetonunu taşır
            msj["jeton"] = self.jetonlar.get(kimlik) or jeton
            self.sonuc_birak(msj)
            self.calisan.pop(kimlik, None)
            self.jetonlar.pop(kimlik, None)
        self.etkin[agir] = ""
        _is_baglami.kimlik = None
        self.gideni_bosalt()
        return msj

    def yuva(self, agir: bool) -> None:
        while not self.dur.is_set():
            try:
                if not self.bagli.wait(5):
                    continue
                i = self.is_iste(agir)
                if i is not None:
                    self.calistir(i, agir)
                    continue
                if self.arka_plan and self.bos_zaman(agir):
                    continue
                self.uyari[agir].wait(30)
                self.uyari[agir].clear()
            except Exception as e:  # noqa: BLE001 — yuva döngüsü asla düşmez (çökme döngüsü yerine bekle)
                gunluk(f"yuva hatası ({'ağır' if agir else 'hafif'}): {type(e).__name__}: {str(e)[:200]}")
                self.dur.wait(10)

    def bos_zaman(self, agir: bool) -> bool:
        """Boşta yapılacak tek adım; bir şey yaptıysa True (yuva önce yeni iş sorar)."""
        if not agir:
            simdi = time.monotonic()
            if (not self.son_esitle or simdi - self.son_esitle >= ESITLE_ARALIK_SN
                    or (self.esitle_gerek.is_set() and simdi - self.son_esitle >= 60)):
                self.etkin[False] = "esitle"
                try:
                    self.esitle()
                except Exception as e:  # noqa: BLE001
                    self.son_esitle = time.monotonic()
                    gunluk(f"eşitleme başarısız: {siniflandir(e)[0]}")
                finally:
                    self.etkin[False] = ""
                return True
            return False
        self.etkin[True] = "arka"
        try:
            return self.arka_adim()
        except Exception as e:  # noqa: BLE001
            gunluk(f"arka plan adımı başarısız: {siniflandir(e)[0]}")
            return False
        finally:
            self.etkin[True] = ""

    # ---------------------------------------------------------------- eşitleme
    def _onbellek(self) -> dict:
        return _json_oku(kok() / "medya_onbellek.json", {})

    def gizli_medya_temizle(self, d, belge):
        """Natural sync only. A fresh receipt AND durable server queue freeze AND strict local lease."""
        import komixi_yukleme_temizlik as kt
        # A pinned old agent never runs this code; server additionally checks its WS capability.
        if self.dur.is_set() or any(v not in ("","esitle",None) for v in self.etkin.values()):
            return False
        if not _panel_is_k.acquire(blocking=False):
            return False
        lock=kl.Kilit(d,"gizli medya temizlik")
        try:
            try: lock.al()
            except (kl.KilitDolu,OSError): return False
            def lease():
                info=kl.sahip_bilgisi(d) or {}
                return bool(lock.elde and info.get("pid")==os.getpid() and info.get("nesil")==lock.nesil)
            # Use one fresh, exact Git commit; no local fallback ledger.
            if ky._git("fetch","--quiet","origin","main").returncode!=0: return False
            g=ky._git("rev-parse","FETCH_HEAD")
            sha=g.stdout.strip()
            if g.returncode!=0 or not re.fullmatch(r"[0-9a-f]{40}",sha): return False
            main=ky._git("rev-parse","origin/main")
            if main.returncode!=0 or main.stdout.strip()!=sha: return False
            def read(path):
                z=ky._git("show",sha+":"+path)
                if z.returncode!=0: raise ValueError("origin snapshot unavailable")
                return json.loads(z.stdout,object_pairs_hook=ks._tek_anahtar)
            try:
                remote=read("data/klipler.json")
                ledger=read("sosyal/gonderilenler.json")
                queue=read("sosyal/panel-komut-kuyruk.json")
                import sosyal_olcum as so
                channel=so.yt_kanal_bagi(read("sosyal/marka-kimlik.json"),"klip")
                if not channel: return False
                local=ks.yukle(ky.manifest_yolu())
                commands=queue.get("komutlar")
                if not isinstance(commands,list) or not all(isinstance(x,dict) for x in commands): return False
                pending_ids={str(x.get("oge") or "") for x in commands}
                if not all(isinstance(x,dict) for x in (remote,ledger,local)): return False
            except (OSError,ValueError,TypeError,AttributeError): return False
            # Temporary mode is explicit and exact single new candidate; never historical fallback.
            from drive_mp4_archive import production_archive
            from komixi_local_origin import sender_mode,LocalHold
            from komixi_local_archive_cleanup import temporary_context
            cfg=(ky.ayar_oku().get("ayar") or {})
            try:
                social=read("sosyal/ayarlar.json")
                mode,_=sender_mode(social)
                candidate=None
                verify_current=kt.currently_private
                if mode=="hosted":archive=production_archive(d,cfg)
                elif mode=="windows-local":candidate,archive,verify_current=temporary_context(social,d,cfg,lease)
                else:return False
            except (LocalHold,OSError,ValueError,TypeError,RuntimeError):return False
            if archive is None:return False
            changed=False
            for row in belge.get("ogeler") or []:
                cid=row.get("kimlik")
                if candidate is not None and cid!=candidate:continue
                if cid in pending_ids or row.get("durum")!="yayinda": continue
                # Confirm no in-flight local work each time; server grant excludes all queued clip jobs.
                def pending():
                    return self.dur.is_set() or cid in pending_ids or any(v not in ("","esitle",None) for v in self.etkin.values())
                try:
                    result=kt.cleanup_after_authorization(d/"cikti",cid,(local.get("ogeler") or {}).get(cid),
                             (remote.get("ogeler") or {}).get(cid),ledger,row,authorize=self.istemci.temizlik_izni,
                             lease=lease,pending=pending,expected_channel=channel,verify_current=verify_current,archive=archive)
                    if "deleted" in result.values():
                        changed=True
                        gunluk(f"Gizli yükleme kanıtlı yerel medya temizlendi: {cid}")
                except (OSError,ValueError,TypeError,AttributeError,RuntimeError):
                    continue
            if changed:
                archive=kt.cleaned_library_rows(d/"cikti",local,set())
                byid={o["kimlik"]:o for o in archive}
                belge["ogeler"]=[byid.get(o["kimlik"],o) for o in belge["ogeler"]]
            return changed
        finally:
            if lock.elde: lock.birak()
            _panel_is_k.release()

    def esitle(self) -> dict:
        """Kütüphaneyi kurar, eksik kapakları üretip yükler, sunucuya gönderir. Sunucuda olmayan medya adı yazılmaz."""
        with self._esitle_k:
            self.esitle_gerek.clear()
            d = yk.calisma_dizini()
            belge = kk.kur(d)
            onb = self._onbellek()
            surum_anah = {"surum:" + v["sha12"]: (o, v) for o in belge["ogeler"] for v in (o.get("surumler") or [])
                          if isinstance(v, dict) and isinstance(v.get("sha12"), str)}
            adlar = [a for k in [o["imza"] for o in belge["ogeler"]] + list(surum_anah)
                     for a in (onb.get(k) or {}).values() if isinstance(a, str)]
            var, self.kullanim = self.istemci.medya_var(adlar)
            son = time.monotonic() + POSTER_BUTCE_SN
            dolu = False
            uretilen = 0
            imzalar = {o["imza"] for o in belge["ogeler"]}
            try:
                with tempfile.TemporaryDirectory(prefix="panel-ajan-") as gecici:
                    for o in sorted(belge["ogeler"], key=lambda x: str(x.get("uretim") or ""), reverse=True):
                        if o.get("yerel_medya") is False:
                            continue
                        m = onb.setdefault(o["imza"], {})
                        if m.get("poster") in var or dolu or time.monotonic() > son or self.dur.is_set():
                            continue
                        mp4 = (pathlib.Path(d) / o["goreli"]).with_suffix(".mp4")
                        hedef = pathlib.Path(gecici) / "kapak.jpg"
                        try:
                            poster_uret(mp4, hedef, float(o.get("sure_sn") or 0))
                            ad = self.istemci.medya_koy(hedef, "jpg")
                        except Kalici as e:
                            if "yeri doldu" in str(e):
                                dolu = True
                            gunluk(f"kapak üretilemedi {o['kimlik']}: {e}")
                            continue
                        m["poster"] = ad
                        var.add(ad)
                        uretilen += 1
                        if uretilen % 10 == 0:  # süreç ölürse yüklenen kapaklar yeniden üretilmesin
                            _json_yaz(kok() / "medya_onbellek.json", {k: v for k, v in onb.items() if v})
                    # Önceki sürümlerin küçük resmi (DA #11): sha12 ile saklanır, klip yeniden basılınca da geçerli.
                    for anah, (o, v) in surum_anah.items():
                        m = onb.setdefault(anah, {})
                        if m.get("poster") in var or dolu or time.monotonic() > son or self.dur.is_set():
                            continue
                        mp4 = kyn.onceki_klasoru((pathlib.Path(d) / o["goreli"]).with_suffix(".mp4")) / f"{v['sha12']}.mp4"
                        if not mp4.is_file():
                            continue
                        hedef = pathlib.Path(gecici) / "surum.jpg"
                        try:
                            poster_uret(mp4, hedef, float(o.get("sure_sn") or 0))
                            ad = self.istemci.medya_koy(hedef, "jpg")
                        except Kalici as e:
                            if "yeri doldu" in str(e):
                                dolu = True
                            gunluk(f"sürüm kapağı üretilemedi {o['kimlik']}/{v['sha12']}: {e}")
                            continue
                        m["poster"] = ad
                        var.add(ad)
                        uretilen += 1
            finally:
                onb = {k: v for k, v in onb.items() if (k in imzalar or k in surum_anah) and v}
                _json_yaz(kok() / "medya_onbellek.json", onb)
            for o in belge["ogeler"]:
                medya = {k: v for k, v in (onb.get(o["imza"]) or {}).items() if k in ("poster", "onizleme") and v in var}
                if medya:
                    o["medya"] = medya
                for v in o.get("surumler") or []:
                    ad = (onb.get("surum:" + str(v.get("sha12"))) or {}).get("poster") if isinstance(v, dict) else None
                    if ad in var:
                        v["poster"] = ad
            belge["ajan"] = {"surum": SURUM, "kapak_uretilen": uretilen}
            kk.yaz(belge)
            self.istemci.kutuphane_gonder(belge)
            if self.gizli_medya_temizle(d,belge):
                kk.yaz(belge)
                self.istemci.kutuphane_gonder(belge)
            self.son_esitle = time.monotonic()
            if uretilen:
                gunluk(f"eşitlendi: {len(belge['ogeler'])} klip, {uretilen} yeni kapak")
            if uretilen and not dolu and time.monotonic() > son:
                self.esitle_gerek.set()  # kapakların kalanı bir sonraki turda
            return {"ogeler": len(belge["ogeler"]), "kapak": uretilen}

    def onizleme_yukle(self, y: pathlib.Path) -> str:
        mp4 = y.with_suffix(".mp4")
        imza = kk.imza({"json": y, "mp4": mp4})
        with tempfile.TemporaryDirectory(prefix="panel-ajan-") as gecici:
            hedef = pathlib.Path(gecici) / "onizleme.mp4"
            onizleme_uret(mp4, hedef)
            ad = self.istemci.medya_koy(hedef, "mp4")
        onb = self._onbellek()
        onb.setdefault(imza, {})["onizleme"] = ad
        _json_yaz(kok() / "medya_onbellek.json", onb)
        self._yapilan_onizleme.add(imza)
        return ad

    def stilleri_esitle(self) -> None:
        """Panelde kaydedilmiş stil belgesini ONBELLEK'e yazar (klip_stil yüksek `surum`u seçer)."""
        b = self.istemci.stiller()
        if not isinstance(b.get("stiller"), list) or not b["stiller"]:
            return
        hedef = pathlib.Path(klip_stil.ONBELLEK)
        yeni = json.dumps(b, ensure_ascii=False, indent=1, sort_keys=True)
        try:
            if jg.oku(hedef) == yeni:
                return
        except FileNotFoundError:
            pass
        jg.yaz(hedef, yeni)

    # ---------------------------------------------------------------- arka plan
    def arka_adim(self) -> bool:
        """Boştaki ağır yuva: önce yazısız kesimi olmayan, sonra telefon önizlemesi olmayan EN YENİ klip."""
        belge = _json_oku(kk.kutuphane_yolu(), {})
        ogeler = [o for o in (belge.get("ogeler") or []) if isinstance(o, dict) and o.get("goreli")]
        if not ogeler:
            return False
        durum_yol = kok() / "arka.json"
        durum = _json_oku(durum_yol, {})
        hatalar = durum.setdefault("temiz_hata", {})
        simdi = time.time()
        oncelik = {"bekliyor": 0, "hazir": 0, "elendi": 1, "kaldirildi": 2, "yayinda": 3}
        sira = sorted(ogeler, key=lambda o: str(o.get("uretim") or ""), reverse=True)
        sira.sort(key=lambda o: oncelik.get(o.get("durum"), 2))  # kararlı sıralama: aynı öncelikte en yeni önce
        for o in sira:
            if not o.get("temiz_uretilebilir") or simdi - float(hatalar.get(o["imza"], 0)) < TEMIZ_HATA_BEKLE_SN:
                continue
            try:
                y = klip_json({"oge": o["kimlik"], "goreli": o["goreli"]})
                with klip_kilidi("yazısız kesim (arka plan)", 0, paket=y.parent):
                    r = kyn.temiz_uret(y)
                gunluk(f"yazısız kesim: {o['kimlik']} {r.get('durum')}")
            except Gecici:
                return False  # kilit dolu: klip hattı çalışıyor
            except Exception as e:  # noqa: BLE001
                hatalar[o["imza"]] = simdi
                _json_yaz(durum_yol, durum)
                gunluk(f"yazısız kesim üretilemedi {o['kimlik']}: {siniflandir(e)[0]}")
                return True
            self.esitle_gerek.set()
            # Kütüphaneyi günlük tur da yazar: eski kopyayı geri yazmak yerine kısa kilitle oku-değiştir-yaz.
            with kk.guncelle() as guncel:
                for g in guncel.get("ogeler") or []:
                    if isinstance(g, dict) and g.get("imza") == o["imza"]:
                        g["temiz_uretilebilir"] = False
            return True
        kota = float(self.kullanim.get("kota") or 0)
        if kota <= 0 or float(self.kullanim.get("medya") or 0) >= kota * ONIZLEME_KOTA_PAYI:
            return False
        for o in sira:
            if (o.get("durum") not in ("bekliyor", "hazir") or (o.get("medya") or {}).get("onizleme")
                    or o["imza"] in self._yapilan_onizleme):
                continue
            try:
                y = klip_json({"oge": o["kimlik"], "goreli": o["goreli"]})
                if kk.imza({"json": y, "mp4": y.with_suffix(".mp4")}) != o["imza"]:
                    self._yapilan_onizleme.add(o["imza"])
                    continue
                self.onizleme_yukle(y)
            except Exception as e:  # noqa: BLE001
                self._yapilan_onizleme.add(o["imza"])
                gunluk(f"önizleme üretilemedi {o['kimlik']}: {siniflandir(e)[0]}")
                if "yeri doldu" in str(e):
                    self.kullanim["medya"] = kota
                return True
            self.esitle_gerek.set()
            return True
        return False

    # ---------------------------------------------------------------- iş türleri
    def is_esitle(self, veri: dict) -> dict:
        return self.esitle()

    def is_onizleme(self, veri: dict) -> dict:
        ad = self.onizleme_yukle(klip_json(veri))
        self.esitle_gerek.set()
        return {"mp4": ad}

    def is_temiz_uret(self, veri: dict) -> dict:
        y = klip_json(veri)
        with klip_kilidi("yazısız kesim", KILIT_BEKLE_SN[True], paket=y.parent):
            r = kyn.temiz_uret(y)
        self.esitle()
        return {"durum": str(r.get("durum") or "")}

    def is_yazi_onizle(self, veri: dict) -> dict:
        y = klip_json(veri)
        self.stilleri_esitle()
        saniye = veri.get("saniye")
        png = kyn.onizle(y, veri.get("istek") if isinstance(veri.get("istek"), dict) else {},
                         float(saniye) if isinstance(saniye, (int, float)) and not isinstance(saniye, bool) else None)
        return {"png": self.istemci.medya_koy_bayt(png, "png")}

    def is_stil_kare(self, veri: dict) -> dict:
        stil = veri.get("stil")
        if not isinstance(stil, dict):
            raise Kalici("Stil tanımı geçersiz.")
        self.stilleri_esitle()
        ornek = None
        for o in _json_oku(kk.kutuphane_yolu(), {}).get("ogeler") or []:
            if isinstance(o, dict) and o.get("temiz") and o.get("goreli"):
                try:
                    ornek = klip_json({"oge": o["kimlik"], "goreli": o["goreli"]})
                    break
                except Kalici:
                    continue
        metin = veri.get("metin") if isinstance(veri.get("metin"), str) and veri["metin"].strip() else "Örnek yazı"
        png = kyn.stil_kare(stil, ornek, metin[:120])
        return {"png": self.istemci.medya_koy_bayt(png, "png")}

    def _onay_dusur(self, kimlik: str, neden: str) -> bool:
        yol = ky.manifest_yolu(None)
        manifest = ks.yukle(yol)
        if not ky.onayi_dusur(manifest, kimlik):
            return False
        ks.kaydet(manifest, yol)
        try:
            ky.manifesti_gonder(yol, f"klipler: {kimlik} onayı düştü ({neden}, içerik paneli)")
        except ky.ManifestCakismasi as e:                 # big mode: the withdrawal itself always wins and was sent
            gunluk(f"onay düşüşü gönderildi; başka alanda çakışma: {e}")
        except ky.TeslimEdilemedi as e:                   # big mode: say it, CI would still see the clip approved
            gunluk(f"onay düşüşü GitHub'a gönderilemedi: {e}")
            raise Kalici("Onay bu bilgisayarda düştü ama GitHub'a gönderilemedi; GitHub'da klip hâlâ onaylı görünüyor. "
                         f"Sonraki panel kaydı bunu da göndermeyi dener. Ayrıntı: {e}") from None
        except ky.Hata as e:
            gunluk(f"onay düşüşü GitHub'a gönderilemedi (yerelde duruyor, sonraki gönderimle gider): {e}")
        return True

    def _yeniden_sonrasi(self, y: pathlib.Path, kimlik: str, neden: str) -> str:
        self._onay_dusur(kimlik, neden)
        try:
            ad = self.onizleme_yukle(y)
        except Exception as e:  # noqa: BLE001 — önizleme olmasa da yeni sürüm kayıtlı
            gunluk(f"yeni sürümün önizlemesi yüklenemedi: {siniflandir(e)[0]}")
            ad = ""
        self.esitle()
        return ad

    def is_yeniden_isle(self, veri: dict) -> dict:
        y = klip_json(veri)
        istek = veri.get("istek")
        if not isinstance(istek, dict) or not istek:
            raise Kalici("Değiştirilecek bir şey yok.")
        with klip_kilidi("yazıyı yeniden basma", KILIT_BEKLE_SN[True], paket=y.parent):
            imza_denetle(veri, y)
            self.stilleri_esitle()
            r = kyn.isle(y, istek)
        ad = self._yeniden_sonrasi(y, veri["oge"], "yazı yeniden basıldı")
        return {"sha256": r.get("sha256"), "onceki": r.get("onceki"), "sure_sn": r.get("sure_sn"), "mp4": ad}

    def is_surum_geri(self, veri: dict) -> dict:
        y = klip_json(veri)
        sha = veri.get("sha")
        if not isinstance(sha, str) or not re.fullmatch(r"[0-9a-f]{12}", sha):
            raise Kalici("Sürüm seçilmedi.")
        with klip_kilidi("eski sürüme dönme", KILIT_BEKLE_SN[True], paket=y.parent):
            imza_denetle(veri, y)
            r = kyn.geri_al(y, sha)
        ad = self._yeniden_sonrasi(y, veri["oge"], "eski sürüme dönüldü")
        return {"sha256": (r or {}).get("sha256"), "mp4": ad}

    def _oge_bul(self, y: pathlib.Path, kimlik: str, ayar: dict, ogeler: list[dict] | None = None) -> dict:
        for o in ogeler if ogeler is not None else ky.tara(yk.calisma_dizini(), ayar):
            if pathlib.Path(o["json"]).resolve() == y:
                if o["id"] != kimlik:
                    raise Kalici("Klip kimliği bilgisayardaki paketle uyuşmuyor; kütüphaneyi eşitleyip yeniden dene.")
                return o
        raise Kalici("Klip bilgisayarda bulunamadı ya da gizlenmiş.")

    def is_metin_kaydet(self, veri: dict) -> dict:
        y = klip_json(veri)
        with klip_kilidi("başlık/açıklama kaydı", KILIT_BEKLE_SN[False], paket=y.parent):
            duz_imza_denetle(veri, y)
            ayar = ky.ayar_oku()
            o = self._oge_bul(y, veri["oge"], ayar)
            ek_yasak = tuple((ayar.get("ayar") or {}).get("aciklama_yasak_kelimeler") or ())
            metin, _pl, uyarilar = kd.metin_dogrula(
                {"baslik": veri.get("baslik"), "aciklama": veri.get("aciklama"),
                 "etiketler": veri.get("etiketler", ""), "platformlar": None}, o["tur"], ek_yasak)
            dz = kd.oku(y)
            once = json.dumps(dz, sort_keys=True)
            oto = o["otomatik_metin"]
            if metin == {"baslik": oto["baslik"], "aciklama": oto["aciklama"], "etiketler": list(oto["etiketler"])}:
                dz.pop("metin", None)
            else:
                dz["metin"] = metin
            degisti = json.dumps(dz, sort_keys=True) != once
            dustu = False
            if degisti:
                kd.yaz(y, dz)
                dustu = self._onay_dusur(veri["oge"], "metin değişti")
        self.esitle()
        return {"degisti": degisti, "onay_dustu": dustu, "uyarilar": list(uyarilar)[:6]}

    def _isaret(self, veri: dict, ne: str, degistir) -> dict:
        y = klip_json(veri)
        with klip_kilidi(ne, KILIT_BEKLE_SN[False], paket=y.parent):
            duz_imza_denetle(veri, y)
            dz = kd.oku(y)
            once = json.dumps(dz, sort_keys=True)
            degistir(dz)
            degisti = json.dumps(dz, sort_keys=True) != once
            if degisti:
                kd.yaz(y, dz)
        self.esitle()
        return {"degisti": degisti}

    def is_kaldir(self, veri: dict) -> dict:
        """Bekleyenlerden kaldırır: dosya SİLİNMEZ, yalnız `panel_kaldir` işareti; onay varsa düşer."""
        r = self._isaret(veri, "bekleyenlerden kaldırma", lambda dz: dz.update(panel_kaldir=True))
        if r["degisti"]:
            self._onay_dusur(veri["oge"], "panelden kaldırıldı")
        return r

    def is_kurtar(self, veri: dict) -> dict:
        return self._isaret(veri, "elenen klibi kurtarma", lambda dz: dz.update(panel_kurtar=True))

    def is_geri_getir(self, veri: dict) -> dict:
        return self._isaret(veri, "kaldırılanı geri getirme", lambda dz: dz.pop("panel_kaldir", None))

    def is_paylas_hazirla(self, veri: dict) -> dict:
        """Cio'nun Paylaş onayından sonra: elle onay (otomatik/gizli onay kullanılmaz) + medya sunucusuna yükleme +
        manifest push + paylaşım turu. Yüklemeyi GitHub Actions yapar (HERKESE AÇIK Short); burada hesap jetonu yok."""
        y = klip_json(veri)
        kimlik = veri["oge"]
        yol = ky.manifest_yolu(None)
        if not (veri.get("imza") and veri.get("metin_ozeti") and veri.get("video_sha256")):
            # Panelin onay anında gösterdiği sürüm bilinmiyor: tahminle onaylanmaz.
            raise Kalici("Bu paylaşım işi eski biçimde (onaylanan sürüm bilgisi yok); panelden yeniden Paylaş'a bas.")
        with klip_kilidi("paylaşıma hazırlama", KILIT_BEKLE_SN[True], paket=y.parent):
            imza_denetle(veri, y)
            ayar = ky.ayar_oku()
            ogeler = ky.tara(yk.calisma_dizini(), ayar)
            o = self._oge_bul(y, kimlik, ayar, ogeler)
            if kk.video_sha256(o['mp4'], taze=True) != veri['video_sha256']:
                raise Kalici("Video onaydan sonra değişti; paylaşılmadı. Klibi izleyip yeniden Paylaş'a bas.")
            if ks.metin_ozeti(o["metin"]) != veri["metin_ozeti"]:
                raise Kalici("Başlık/açıklama onaydan sonra değişti; paylaşılmadı. Yeni hâlini görüp yeniden Paylaş'a bas.")
            dz = kd.oku(y)
            if dz.get("panel_kaldir") is True:
                raise Kalici("Klip panelden kaldırılmış; önce geri getir.")
            manifest = ks.yukle(yol)
            kayit = (manifest.get("ogeler") or {}).get(kimlik) or {}
            if str(kayit.get("youtube") or "").startswith("https://"):
                return {"durum": "zaten_yayinda"}
            onay = kayit.get("onay") if isinstance(kayit.get("onay"), dict) else None
            # Eski onay ancak tam bu sürümün (aynı video özeti + Cio'nun onayda gördüğü metin) onayıysa kullanılır.
            if onay and (onay.get("otomatik") is True or not ks.onay_gecerli(kayit)
                         or onay.get('video_sha256') != veri['video_sha256']
                         or onay.get("metin_ozeti") != veri["metin_ozeti"] or onay.get("ozet") != ky.ozet_onay(o)):
                ky.onayi_dusur(manifest, kimlik)
            if not ((manifest.get("ogeler") or {}).get(kimlik) or {}).get("onay"):
                try:
                    ky.onayla_bir(o, ogeler, manifest, None, ayar, otomatik=False,
                                  elle_kurtar=dz.get("panel_kurtar") is True)
                except ky.Hata as e:
                    ks.kaydet(manifest, yol)
                    raise Kalici(f"Son denetimden geçmedi: {e}") from None
                ks.kaydet(manifest, yol)
            kayit = (ks.yukle(yol).get("ogeler") or {}).get(kimlik) or {}
            if not ks.yayinda_gecerli(kayit):
                rc = ky.komut_yukle(argparse.Namespace(manifest=None, hedef=None, kuru=False, idler=[kimlik]))
                kayit = (ks.yukle(yol).get("ogeler") or {}).get(kimlik) or {}
                if not ks.onay_gecerli(kayit):
                    raise Kalici("Yükleme sırasında onay düştü (klip değişmiş ya da kalite denetimi reddetti); "
                                 "önizlemeyi yeniden görüp Paylaş'a bas.")
                if not ks.yayinda_gecerli(kayit):
                    raise Gecici(f"Medya sunucusuna yükleme bitmedi (çıkış {rc}); yeniden denenecek.")
            manifest = ks.yukle(yol)
            onay = ((manifest.get("ogeler") or {}).get(kimlik) or {}).get("onay")
            if not isinstance(onay, dict) or onay.get("metin_ozeti") != veri["metin_ozeti"]:
                raise Kalici("Onaylanan metin Cio'nun gördüğüyle aynı değil; paylaşılmadı. Yeniden Paylaş'a bas.")
            # İş akışı yalnız bu komuta bağlı onayı gönderir (başka komut ya da sonradan yeniden onay geçersiz sayılır).
            onay["panel_komut"] = veri.get("komut") or ""
            ks.kaydet(manifest, yol)
        try:
            ky.manifesti_gonder(yol, f"klipler: {kimlik} içerik panelinden paylaşıma hazırlandı")
        except ky.Hata as e:
            raise Gecici(f"Onay GitHub'a gönderilemedi: {e}") from None
        try:
            ky.paylasim_turu_baslat()
        except ky.Hata as e:
            gunluk(f"paylaşım turu elle başlatılamadı (zamanlanmış tur yine alır): {e}")
        self.esitle_gerek.set()
        return {"durum": "hazir"}

    # ---------------------------------------------------------------- Faz D: yüklenen kesitler
    def is_kesit_isle(self, veri: dict) -> dict:
        """Yüklenen kesitten taslak sürümü (döküm, bölüm seçimi, büyük model metni, 9:16 çıktı): tools/kesit_uret.py."""
        taslak = veri.get("taslak")
        if not isinstance(taslak, str) or not KESIT_TASLAK.fullmatch(taslak):
            raise Kalici("Taslak kimliği geçersiz.")
        dizin = kk.panel_dizini() / "kesit-is"
        dizin.mkdir(parents=True, exist_ok=True)
        with klip_kilidi("video yükleme taslağı", KILIT_BEKLE_SN[True], oncelik=True) as sahip:
            return _kesit_calistir(veri, self.istemci, dizin, yk.calisma_dizini(), sahip.kesit_kimlik)

    def _gorsel_hazirla(self, veri: dict) -> dict:
        if os.getenv("PANEL_IG_GORSEL_V1") != "1":
            raise Kalici("Görsel aktarımı etkin değil.")
        kid, shas = veri.get("komut"), veri.get("gorseller")
        if (set(veri) != {"taslak", "komut", "oge", "ad", "gorseller", "video_sha256"}
                or not isinstance(kid, str) or not KESIT_TASLAK.fullmatch(kid)
                or veri["oge"] != "kesit:" + veri["taslak"]
                or not isinstance(shas, list) or not 1 <= len(shas) <= 10
                or not all(isinstance(s, str) and SHA256.fullmatch(s) for s in shas)
                or veri["ad"] != ("instagram_gorsel" if len(shas) == 1 else "instagram_album")
                or veri["video_sha256"] != hashlib.sha256(("ig-jpeg-v1:" + ",".join(shas)).encode("ascii")).hexdigest()):
            raise Kalici("Görsel onayı geçersiz.")

        def al(sha):
            try:
                data = self.istemci.yayin_gorsel_al(kid, sha)
                ks.jpeg_dogrula(data, sha)
                return data
            except ValueError:
                raise Kalici("Onaylı JPEG doğrulanamadı.") from None
            except (Kalici, Gecici):
                raise
            except Exception:
                raise Gecici("Görsel izni doğrulanamadı.") from None

        # Bütün paketi önce doğrula. Önbellek veya eşit uzak boyut izin yerine geçmez.
        for sha in shas:
            al(sha)
        try:
            hedef = ky.hedef_dogrula(os.environ.get("KLIP_YUKLEME_HEDEFI") or ky.YUKLEME_HEDEFI_VARSAYILAN)
            with tempfile.TemporaryDirectory() as tmp:
                for sha in shas:
                    ad = "kesit-" + sha + ".jpg"
                    yerel = pathlib.Path(tmp) / ad
                    yerel.write_bytes(al(sha))
                    if _dosya_sha(yerel) != sha:
                        raise Kalici("Aktarım öncesi görsel doğrulanamadı.")
                    ky.scp_yukle(yerel, hedef, ad)
        except (ky.Hata, OSError, subprocess.SubprocessError):
            # Yeni denemede her dosya için etkin komut izni baştan alınır.
            raise Gecici("Görsel aktarımı tamamlanamadı. Yetki yeniden denetlenecek.") from None
        al(shas[-1])  # Tur çağrısından hemen önce komut hâlâ etkin mi?
        try:
            ky.paylasim_turu_baslat()
        except (ky.Hata, OSError, subprocess.SubprocessError):
            gunluk("Görseller aktarıldı. Paylaşım turu başlatılamadı, zamanlanmış tur kontrol edecek.")
        return {"durum": "hazir"}

    def is_kesit_hazirla(self, veri: dict) -> dict:
        """Cio'nun Paylaş onayından sonra: onaylanan sürümü (özeti doğrulanmış) genel medya dizinine `kesit-<sha>.mp4`
        olarak koyar (önce poster) ve paylaşım turunu başlatır. Yayını GitHub Actions yapar; burada hesap jetonu yok."""
        taslak, mp4, sha, poster = veri.get("taslak"), veri.get("mp4"), veri.get("video_sha256"), veri.get("poster")
        if not isinstance(taslak, str) or not KESIT_TASLAK.fullmatch(taslak):
            raise Kalici("Taslak kimliği geçersiz.")
        if "gorseller" in veri or veri.get("ad") in ("instagram_gorsel", "instagram_album"):
            return self._gorsel_hazirla(veri)
        if not (isinstance(sha, str) and SHA256.fullmatch(sha) and mp4 == sha + ".mp4"):
            raise Kalici("Onaylanan video bilgisi geçersiz; panelden yeniden Paylaş'a bas.")
        if poster is not None and not (isinstance(poster, str) and KESIT_MEDYA_AD.fullmatch(poster)
                                       and poster.rsplit(".", 1)[1] in ("jpg", "png")):
            raise Kalici("Kapak adı geçersiz.")
        hedef = ky.hedef_dogrula(os.environ.get("KLIP_YUKLEME_HEDEFI") or ky.YUKLEME_HEDEFI_VARSAYILAN)
        dizin = kk.panel_dizini() / "kesit-yukle" / taslak
        dizin.mkdir(parents=True, exist_ok=True)
        adlar = [a for a in (poster, mp4) if a]
        for ad in adlar:   # önce hepsi indirilip doğrulanır: tek dosya tutmazsa hiçbiri genel dizine gitmez
            yerel = dizin / ad
            if not yerel.is_file() or _dosya_sha(yerel) != ad.split(".")[0]:
                self.istemci.kesit_medya_al(ad, yerel)
            if _dosya_sha(yerel) != ad.split(".")[0]:
                yerel.unlink(missing_ok=True)
                raise Kalici("Sunucudaki dosyanın özeti onaylanan sürümle tutmuyor; paylaşılmadı. "
                             "Taslağı izleyip yeniden Paylaş'a bas.")
        # Kapak önce: video herkese açık dizine düştüğünde paylaşım turu kapağı da bulsun.
        for ad in adlar:
            yerel, uzak = dizin / ad, "kesit-" + ad
            if ky.uzak_boyut(hedef, uzak) == yerel.stat().st_size:
                continue
            try:
                ky.scp_yukle(yerel, hedef, uzak)
            except ky.Hata as e:
                raise Gecici(f"Medya sunucusuna yükleme bitmedi: {e}") from None
        try:
            ky.paylasim_turu_baslat()
        except ky.Hata as e:
            gunluk(f"paylaşım turu elle başlatılamadı (zamanlanmış tur yine alır): {e}")
        return {"durum": "hazir"}

    # ---------------------------------------------------------------- yaşam döngüsü
    def baslat(self) -> None:
        for hedef, ad in ((self.baglanti_dongusu, "baglanti"), (lambda: self.yuva(True), "agir"),
                          (lambda: self.yuva(False), "hafif")):
            t = threading.Thread(target=hedef, name=f"ajan-{ad}", daemon=True)
            t.start()
            self._esler.append(t)

    def durdur(self, zaman: float = 10) -> None:
        self.dur.set()
        for e in self.uyari.values():
            e.set()
        ws, dongu = self._ws, self._dongu
        if ws is not None and dongu is not None:
            with contextlib.suppress(Exception):
                asyncio.run_coroutine_threadsafe(ws.close(), dongu).result(timeout=5)
        for t in self._esler:
            t.join(timeout=zaman)


def tek_kopya():
    """Aynı anda tek ajan (Windows dosya kilidi). Dolu ise None."""
    import msvcrt
    y = kok() / "ajan.kilit"
    y.parent.mkdir(parents=True, exist_ok=True)
    f = open(y, "a+b")  # noqa: SIM115 — süreç boyunca açık kalır
    try:
        f.seek(0)
        msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        return f
    except OSError:
        f.close()
        return None


def _gorsel_aktarim_denetle() -> int:
    """A public test fixture only. Never read drafts or start a publication cycle."""
    try:
        from PIL import Image
        taban = ks.yukle(ky.manifest_yolu()).get("taban")
        if taban != ks.TABAN_VARSAYILAN:
            raise ValueError()
        hedef = ky.hedef_dogrula(os.environ.get("KLIP_YUKLEME_HEDEFI") or ky.YUKLEME_HEDEFI_VARSAYILAN)
        with tempfile.TemporaryDirectory() as tmp:
            yerel = pathlib.Path(tmp) / "deneme.jpg"
            with Image.frombytes("L", (320, 320), os.urandom(320 * 320)) as im:
                im.save(yerel, "JPEG")
            sha = _dosya_sha(yerel)
            ks.jpeg_dogrula(yerel.read_bytes(), sha)
            ad = "kesit-" + sha + ".jpg"
            ky.scp_yukle(yerel, hedef, ad)
        with urllib.request.build_opener(ks.YonlendirmeYok).open(taban + ad, timeout=60) as resp:
            if resp.status != 200:
                raise ValueError()
            ks.jpeg_dogrula(resp.read(ks.JPEG_SINIR + 1), sha)
    except Exception:
        print("Deneme görseli doğrulanamadı. Yayını açmayın.")
        return 1
    print("Genel deneme görseli HTTPS üzerinden aynı baytlarla doğrulandı.")
    return 0


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="İçerik paneli bilgisayar ajanı")
    alt = p.add_subparsers(dest="komut")
    a = alt.add_parser("anahtar-uret", help="ajan.json yazar; yalnız SHA-256 özetini basar (sunucu .env KOMIXI_AJAN_OZET)")
    a.add_argument("--sunucu", required=True)
    probe = alt.add_parser("gorsel-denetle", allow_abbrev=False, help="Genel test JPEG'i yükler ve HTTPS ile doğrular")
    probe.add_argument("--genel-deneme-onayi", action="store_true", help="Herkese açık kalacak sentetik dosyayı onayla")
    args = p.parse_args(argv)
    if args.komut == "gorsel-denetle":
        if not args.genel_deneme_onayi:
            print("Genel deneme dosyası için açık onay gerekir.")
            return 1
        return _gorsel_aktarim_denetle()
    if args.komut == "anahtar-uret":
        print(anahtar_uret(args.sunucu))
        return 0
    kilit = tek_kopya()
    if kilit is None:
        print("ajan zaten çalışıyor")
        return 0
    ayar = ayar_yukle()
    if os.environ.get("KOMIXI_AJAN_KONSOL") != "1":
        sys.stdout = sys.stderr = _GunlukAkis()  # gizli görevde konsol yok; klip araçlarının print'i günlüğe
    gunluk(f"ajan başladı (sürüm {SURUM}, pid {os.getpid()})")
    ajan = Ajan(Istemci(ayar["sunucu"], ayar["anahtar"]), arka_plan=os.environ.get("KOMIXI_AJAN_ARKA", "1") != "0")
    ajan.baslat()
    try:
        while not ajan.dur.wait(60):
            pass
    except KeyboardInterrupt:
        ajan.durdur()
    return 0


if __name__ == "__main__":
    sys.exit(main())


