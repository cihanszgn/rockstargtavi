"""Sürekli otomatik klip çıkarma (zamanlanmış görev `Komixsi Klip Cikar`: her gün 10:00, gün boyu 3 saatte bir tekrar).

Tur çakışmaz: görev "IgnoreNew" (önceki tur sürüyorsa yenisi başlamaz) + çalışma dizinindeki kilit. Yayıncılar sırayla
döner (`klip-otomatik-sira.json`): yarıda kalan turdan sonra sıradaki tur kalan yayıncıdan başlar, baştakiler kayırılmaz.

Etkin her yayıncı için `yayin_klip.py otomatik --yayinci <ad> --en-cok 2 --konusma` çalıştırır; işlenmiş yayınları o komut
zaten atlar. Büyük modda tur başına yayıncı başına tek yayın işlenir (`--en-cok 1`) ve `buyuk_model.tur_suresi` dolunca yeni
yayına başlanmaz: yarım iş sonraki turda önbellekten sürer. Büyük modda otomatik-gizli, klip çıkan her yayıncıdan sonra ve tur sonunda çalışır. Kapalıyken klip üretimi onaylamaz, yüklemez, paylaşmaz, push yapmaz. Hat "panelde hazır"da DURUR (Faz C, 2026-12-15, Cio):
her yayıncıdan sonra ve tur sonunda Komixi kütüphanesi (`komixi_kutuphane.py`) yeniden yazılır; PC ajanı (`panel_ajan.py`)
onu içerik paneline gönderir. YouTube'a yükleme YALNIZ panelden "Paylaş/Zamanla" komutuyla olur (komut kuyruğu ->
sosyal.yml). Büyük mod dışında gizli/özel otomatik yükleme yapılmaz.
Canlı tur (`klip_canli.py`) sıra isterse iş, döküm parçası ya da klip kesimi arasında durur ve sonra kaldığı yerden sürer.
`--kuru`: üretim komutları çalıştırılmaz, yalnız sıra ve kütüphane özeti loga yazılır (yükleme çağrısı yok).
Panelden başlatılan klip işiyle aynı anda çalışmaz (çalışma dizinindeki `klip-cikar.kilit`): kilit doluysa en çok
BEKLEME_SN bekler, olmazsa bu tur atlanır ("0 yeni klip onay bekliyor"; sonraki turda tekrar denenir).
Log: C:\\Cihan.Ai\\.scratch\\yayin-klip\\gunluk\\klip-YYYY-MM-DD.log, son satır "N yeni klip onay bekliyor"."""
from __future__ import annotations

import contextlib
import json
import os
import pathlib
import re
import subprocess
import sys
import tempfile
import time
import threading
import uuid

KOK = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(KOK / "tools"))
import klip_kilit as kk  # noqa: E402
import uyanik_tut  # noqa: E402

GUNLUK = pathlib.Path(r"C:\Cihan.Ai\.scratch\yayin-klip\gunluk")
CALISMA = pathlib.Path(r"C:\Cihan.Ai\.scratch\yayin-klip")
AYAR = KOK / "otomasyon" / "klip-yayincilar.json"
BEKLEME_SN = 30 * 60               # tur 3 saatte bir tekrarlandığı için uzun beklemeye gerek yok
SIRA_ADI = "klip-otomatik-sira.json"   # CALISMA altında; yol çağrı anında çözülür (testler CALISMA'yı değiştirir)
BEKLEME_ARALIK = 30
YAYINCI_ZAMAN_ASIMI = 3 * 3600     # bir yayıncı için üst sınır; aşarsa o yayıncı atlanır, diğerleri sürer
TARAMA_ZAMAN_ASIMI = 10 * 60       # yalnız yayın listesi okunur; aşarsa dönen sıra kullanılır
EN_COK_YAYIN = "2"
EN_COK_YAYIN_BUYUK = "1"           # büyük modda bir yayın saatler sürebilir: önce herkesin en yeni yayını
TUR_SAAT, TUR_SAAT_AZAMI = 5, 6    # buyuk_model.tur_suresi: bu süreden sonra yeni yayına başlanmaz
TUR_SON_AN = 7 * 3600              # başlamış son yayın da burada durur; görev 8 saatte sonlandırılır, kalanı yükleme ve özete
SAAT = time.monotonic
BASLATAN_ENV = "KLIP_TUR_BASLATAN"  # klip_otomatik.ps1: turu başlatan süreçlerin numaraları

_SIR = re.compile(r"(https?://)[^/@\s]+@|(?i:(token|belirte[cç]|key|secret|password)\s*[=:]\s*)\S+")


_JSON_SIR = re.compile(r'''(?i)(["'](?:authorization|access_token|client_secret|refresh_token|api_key|token|belirte(?:[cç]|\\u00e7)|key|secret|password)["']\s*:\s*)(["'])(?:\\.|(?!\2).)*\2''')
_BOT_PATH = re.compile(r"(/bot)[\w-]+:[\w-]+")
_BEARER = re.compile(r"(?i)(\bAuthorization:\s*(?:Bearer|token|Basic)\s+)[^\s\"',;]+")


def temizle(metin: str) -> str:
    metin = _JSON_SIR.sub(lambda m: m[1] + m[2] + "***" + m[2], metin)
    metin = _BOT_PATH.sub(r"\1***", metin)
    metin = _BEARER.sub(lambda m: m[1] + "***", metin)
    return _SIR.sub(lambda m: (m.group(1) + "***@") if m.group(1) else m.group(2) + "=***", metin)


class Gunluk:
    def __init__(self, yol: pathlib.Path):
        yol.parent.mkdir(parents=True, exist_ok=True)
        self.f = open(yol, "a", encoding="utf-8", buffering=1)
        self.satirlar = []

    def yaz(self, satir: str) -> None:
        self.satirlar.append(temizle(satir))
        self.f.write(f"{time.strftime('%H:%M:%S')} {temizle(satir)}\n")
        self.f.flush()

    def kapat(self) -> None:
        self.f.close()


class GunlukAkisi:
    """Print çıktısını satır satır aynı zaman damgalı, sırları maskelenmiş günlüğe taşır."""
    def __init__(self, log: Gunluk):
        self.log = log
        self.bekleyen = ""

    def write(self, metin: str) -> int:
        self.bekleyen += metin
        while "\n" in self.bekleyen:
            satir, self.bekleyen = self.bekleyen.split("\n", 1)
            self.log.yaz(satir)
        return len(metin)

    def flush(self) -> None:
        if self.bekleyen:
            self.log.yaz(self.bekleyen)
            self.bekleyen = ""


@contextlib.contextmanager
def alt_surec_gunlugu(log: Gunluk):
    """Python akışları dışında, alt süreçlerin devraldığı işletim sistemi çıktısını da yakalar."""
    with tempfile.TemporaryFile() as f, contextlib.ExitStack() as geri:
        if os.name == "nt":
            # Windows Popen CRT fd'lerini değil GetStdHandle'ı devralır.
            import ctypes
            import ctypes.wintypes as wt
            import msvcrt
            kernel = ctypes.WinDLL("kernel32", use_last_error=True)
            kernel.GetStdHandle.argtypes = [wt.DWORD]
            kernel.GetStdHandle.restype = wt.HANDLE
            kernel.SetStdHandle.argtypes = [wt.DWORD, wt.HANDLE]
            kernel.SetStdHandle.restype = wt.BOOL
            for n in (-11, -12):
                ad = n & 0xffffffff
                eski = kernel.GetStdHandle(ad)
                if not kernel.SetStdHandle(ad, msvcrt.get_osfhandle(f.fileno())):
                    raise ctypes.WinError(ctypes.get_last_error())
                geri.callback(kernel.SetStdHandle, ad, eski)
        else:
            for fd in (1, 2):
                eski = os.dup(fd)
                geri.callback(os.close, eski)
                geri.callback(os.dup2, eski, fd)
                os.dup2(f.fileno(), fd)
        try:
            yield
        finally:
            geri.close()
            if f.tell():
                log.yaz("[otomatik-gizli: alt süreç çıktısı BAŞLANGIÇ (gecikmeli blok)]")
                f.seek(0)
                for satir in f:
                    log.yaz(satir.decode("utf-8", "replace").rstrip("\r\n"))
                log.yaz("[otomatik-gizli: alt süreç çıktısı BİTİŞ]")


def yayincilar() -> list[str]:
    veri = json.loads(AYAR.read_text(encoding="utf-8"))
    return [str(y["ad"]) for y in veri.get("yayincilar", []) if isinstance(y, dict) and y.get("etkin", True) and y.get("ad")]


KOLTUK = {
    "neon": "Gemini izle+dinle + müsaitse Astra 2. görüş",
    "astra": "Astra izler, sesi duymaz (Gemini'nin hakkı dolu) + 2. görüş Claude; o yoksa klip bekler",
    "claude": "Claude izler, sesi duymaz (Gemini'nin hakkı dolu, Astra kullanılamıyor) + dönerse 2. görüş Astra; dönmezse klip bekler",
    "yok": "şu an değerlendiren yok (Gemini, Astra ve Claude kapalı), klipler bekler",
    "belirsiz": "şu an değerlendiren belli değil (bir süredir cevap veren hakem yok)",
}


def koltuk_metni(kim: str, ayar) -> str:
    import klip_juri as kj
    if kim == "claude" and kj.tek_oy_acik(ayar):
        return KOLTUK[kim].replace("klip bekler", "klip Claude'un tek oyuyla gizli yüklenebilir")
    return KOLTUK[kim]


def kalite_ozeti() -> str:
    """Log satırı: kurallar sosyal/ayarlar.json'dan, klipleri şu an değerlendiren koltuk çağrı günlüğünden okunur."""
    try:
        import buyuk_model as bm
        import sosyal_yayinla as sy
        ayar = json.loads((KOK / "sosyal" / "ayarlar.json").read_text(encoding="utf-8"))
        k = sy.klip_ayari(ayar)
        if bm.komixi_etkin_mi(ayar):
            import klip_gozetim
            import klip_juri as kj
            genel = kj.esik_oku(ayar.get("klip"))
            return (f"{koltuk_metni(klip_gozetim.degerlendiren(bm, bm.veri_dizini())[0], ayar)}; "
                    f"eşik ≥ {kj.sinir_metni(genel, kj.claude_esigi(ayar, genel))}; "
                    f"günlük en çok {k['gizli_gunluk_en_fazla']} gizli Shorts, degraded_no_audio yüklenmez.")
        return (f"son MP4'te yayıncı kamerası ve en az iki bağımsız aileden kanıtlı jüri zorunlu (medyan ≥ {k['juri_min_puan']:g}); "
                f"günlük en çok {k['gizli_gunluk_en_fazla']} gizli Shorts, fazlası puan sırasıyla kuyruğa.")
    except Exception as e:  # noqa: BLE001 - yalnız günlük satırı; üretimi durdurmaz
        return f"son MP4'te yayıncı kamerası ve iki bağımsız kanıtlı jüri zorunlu (ayar okunamadı: {type(e).__name__})."


def sirala_doner(adlar: list[str], yol: pathlib.Path | None = None) -> list[str]:
    """Son tamamlanan yayıncıdan sonrakiyle başlar (yuvarlak sıra). Kayıt yok/bozuksa liste olduğu gibi."""
    yol = yol or CALISMA / SIRA_ADI
    try:
        son = json.loads(yol.read_text(encoding="utf-8")).get("son")
    except (OSError, ValueError, AttributeError):
        return list(adlar)
    if son not in adlar:
        return list(adlar)
    i = adlar.index(son) + 1
    return adlar[i:] + adlar[:i]


def en_yeni_once(adlar: list[str], log: Gunluk, *, cesitli=False, azami=3, bounded_probe=False) -> list[str]:
    """Büyük modelde günlük tarama hakkı sınırlı: en yeni bekleyen yayını olan yayıncı önce. Tarama yapılamazsa ya da
    bekleyen yayını olmayanlarda dönen sıra aynen kalır."""
    komut = [sys.executable, str(KOK / "tools" / "yayin_klip.py"), "--ayar", str(AYAR), "--dizin", str(CALISMA), "tara"]
    if bounded_probe:komut.append("--bounded-scheduler")
    try:
        p = subprocess.run(komut, stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=TARAMA_ZAMAN_ASIMI, env={**os.environ, "PYTHONUTF8": "1"},
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        rows = json.loads(p.stdout)["yeni"] if p.returncode == 0 else None
        yeni = [v["yayinci"] for v in rows] if isinstance(rows,list) else None
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError):
        yeni = None
    if yeni is None:
        if bounded_probe:
            log.yaz("Komixi bounded scheduler proof unavailable; no scan fallback")
            return []
        log.yaz("UYARI: en yeni yayına göre sıralanamadı; dönen sıra kullanılıyor")
        return list(adlar)[:azami] if cesitli else list(adlar)
    if cesitli:
        return cesitli_sec(adlar,rows,azami=azami)
    return sorted([ad for ad in adlar if ad in yeni] if bounded_probe else adlar, key=lambda ad: yeni.index(ad) if ad in yeni else len(yeni))


def cesitli_sec(adlar, rows, *, azami=3, yol=None):
    """Oldest attempted eligible source first; category diversity only among least-sampled sources."""
    yol=yol or CALISMA / SIRA_ADI
    try:
        seen=(json.loads(yol.read_text(encoding="utf-8")).get("denenen") or {})
        if not isinstance(seen,dict): seen={}
    except (OSError,ValueError,AttributeError): seen={}
    latest={}
    for r in rows:
        if isinstance(r,dict) and r.get("yayinci") in adlar and r.get("anahtar"):
            latest.setdefault(r["yayinci"],r)
    def category(ad):
        v=str(latest[ad].get("oyun") or "").casefold()
        if any(w in v for w in ("just chatting","irl","talk","sohbet")): return "chat/irl"
        if any(w in v for w in ("roleplay","gta","red dead")): return "roleplay"
        if any(w in v for w in ("party","quiz","jackbox","among us","fall guys")): return "party"
        return "gaming" if v else "unknown"
    def age(ad):
        v=seen.get(ad,0)
        return v if type(v) in (int,float) and v>=0 else 0
    available=[ad for ad in adlar if ad in latest]; result=[]; cats=set()
    while available and len(result)<azami:
        # Reserve oldest source before category consideration, then prefer diversity among
        # never/least-recently sampled sources only. No repeatedly popular creator monopolizes slots.
        oldest=min(age(a) for a in available)
        fair=[a for a in available if age(a)==oldest]
        ad=min(fair,key=lambda a:(category(a) in cats,adlar.index(a)))
        available.remove(ad);result.append(ad);cats.add(category(ad))
    return result


def cesitlilik_ayar(ayar):
    b=ayar.get("buyuk_model") if isinstance(ayar,dict) else None
    if not isinstance(b,dict) or b.get("yayinci_cesitlilik") is not True:return 0
    v=b.get("yayinci_tur_azami",3)
    return min(3,max(1,v)) if type(v) is int else 3


def tarama_kota_engeli():
    """Positive existing local quota closure on both actual finished-VOD scan providers."""
    try:
        import buyuk_model as bm, klip_gozetim as kg
        vd=bm.veri_dizini(); now=time.time()
        return kg._neon_donusu(bm,vd,now) is not None and not bm.claude_devralabilir("komixi_zirve_proxy",veri_dizin=vd,simdi=now)
    except Exception: return False  # unknown evidence must not redefine the provider policy


def kapasite_kalan(baseline=None):
    """Existing selector's daily private/total cap and pending approvals (no upload)."""
    try:
        import klip_yayin as ky, klip_sosyal as ks, sosyal_yayinla as sy
        config=sy.klip_ayari(ky.sosyal_ayar_oku()); ledger=ky.gonderilenler_oku(); gun=sy.komixi_gun()
        manifest=ks.yukle_siki(ky.manifest_yolu())
        if baseline is not None: baseline.update(manifest=manifest,ledger=ledger)
        return max(0,min(config["gizli_gunluk_en_fazla"]-sy.komixi_gizli_sayisi(ledger,gun),config["komixi_gunluk_toplam"]-sy.komixi_bugunku_sayi(ledger,gun))-len(ky.otomatik_bekleyenler(manifest,ledger)))
    except Exception: return None  # final selector remains authoritative on incomplete local evidence


def cesitli_olcum(manifest, ledger, *, kalite_gecerli):
    """Separate stage identities; only server-authenticated receipt counts as verified private."""
    out={}
    for cid,e in (manifest.get("ogeler") or {}).items():
        if not isinstance(e,dict) or e.get("tur")!="klip" or not e.get("yayinci"):continue
        ad=e["yayinci"]; m=out.setdefault(ad,{"kalite":set(),"kuyruk":set(),"dogrulanmis_gizli":set()})
        if kalite_gecerli(e): m["kalite"].add(cid)
        a=e.get("onay") or {}
        if a.get("otomatik") is True and a.get("gizli") is True:m["kuyruk"].add(cid)
    for r in ledger.values() if isinstance(ledger,dict) else ():
        if not isinstance(r,dict):continue
        e=(manifest.get("ogeler") or {}).get(r.get("id")) or {}; ad=e.get("yayinci")
        q=r.get("temizlik_kaniti") or {}
        if ad in out and r.get("durum")=="tamam" and r.get("gizli") is True and q.get("source")=="youtube.videos.list" and q.get("privacy")=="private" and q.get("upload_status")=="processed" and q.get("video_id")==r.get("kimlik") and q.get("media_sha256")==r.get("medya_sha256") and q.get("generation")==r.get("onay_nesil"):
            out[ad]["dogrulanmis_gizli"].add(r["id"])
    return out


def cesitli_olcum_log(log, before, after, attempted):
    for ad in attempted:
        msg=[]
        for k in ("kalite","kuyruk","dogrulanmis_gizli"):
            msg.append(f"{k}_yeni={len(after.get(ad,{}).get(k,set())-before.get(ad,{}).get(k,set()))}")
        log.yaz(f"Cesitli kaynak olcumu: {ad}; tarama_denendi=1, "+", ".join(msg))


def sira_yaz(ad: str, yol: pathlib.Path | None = None) -> None:
    yol = yol or CALISMA / SIRA_ADI
    try:
        yol.parent.mkdir(parents=True, exist_ok=True)
        gecici = yol.with_suffix(".tmp")
        try:
            seen=json.loads(yol.read_text(encoding="utf-8")).get("denenen") or {}
            if not isinstance(seen,dict):seen={}
        except (OSError,ValueError,AttributeError):seen={}
        seen[ad]=time.time()
        gecici.write_text(json.dumps({"son": ad, "zaman": time.strftime("%Y-%m-%dT%H:%M:%S"),"denenen":seen}), encoding="utf-8")
        os.replace(gecici, yol)
    except OSError:
        pass


def tur_saati(ayar) -> float:
    """`buyuk_model.tur_suresi`; bozuksa TUR_SAAT, en çok TUR_SAAT_AZAMI."""
    blok = ayar.get("buyuk_model") if isinstance(ayar, dict) else None
    v = blok.get("tur_suresi") if isinstance(blok, dict) else None
    return min(v, TUR_SAAT_AZAMI) if type(v) in (int, float) and v > 0 else TUR_SAAT


def gorev_bekcisi(log: Gunluk) -> None:
    """Görev durdurulunca ya da 8 saat sınırına gelince Windows yalnız ilk süreci (conhost) kapatır; tur sınırsız sürer ve
    sonraki her tur sıra dolu diye biterdi. Başlatan süreçlerden biri kapanırsa tur da kapanır; işçileri
    `klip_agac` gözcüsü bu sürecin ölümüyle kapatır, kilitler ölü sürecinki sayılıp geri alınır."""
    baslatan = os.environ.pop(BASLATAN_ENV, "")      # alt süreçlere geçmez
    if os.name != "nt" or not re.fullmatch(r"\d{1,9}(,\d{1,9})*", baslatan):
        return
    import ctypes as c
    k = c.WinDLL("kernel32", use_last_error=True)
    k.OpenProcess.restype = c.c_void_p
    acik, kapandi = [], False
    for pid in baslatan.split(","):
        if h := k.OpenProcess(0x100000, False, int(pid)):       # SYNCHRONIZE
            acik.append(h)
        else:
            kapandi |= c.get_last_error() == 87                 # böyle bir süreç yok: tur başlarken kapanmış

    def bekle():
        if not kapandi and k.WaitForMultipleObjects(len(acik), (c.c_void_p * len(acik))(*acik), False, -1) not in range(len(acik)):
            return                                              # bekleme başarısız (-1): sağlıklı tur kapatılmaz
        try:
            log.yaz("Tur durduruldu: zamanlanmış görev sonlandırıldı; yarım iş sonraki turda sürer")
        finally:
            os._exit(1)

    if acik or kapandi:
        threading.Thread(target=bekle, daemon=True).start()


def sure_asimi_isaretle(basla: int) -> None:
    """Öldürülen süreç hatasını yazamaz: `basla`dan sonra en son başlayan yayın, hata veren yayın gibi sona geçer."""
    import yayin_klip as yk
    adaylar = {a: k["basladi_epoch"] for a, k in yk.durum_oku(CALISMA)["vod"].items() if k.get("basladi_epoch", 0) >= basla}
    if adaylar:
        yk.durum_isaretle(CALISMA, max(adaylar, key=adaylar.get), hata_epoch=int(time.time()))


def yayinci_calistir(ad: str, log: Gunluk, komut: list[str] | None = None, azami_sn: float | None = None, cikti=None,
                     *, en_cok: str = EN_COK_YAYIN, son_an: float | None = None, recovery_pin=None) -> int:
    """Alt süreci satır satır loga yazar; üretilen mp4 sayısını döndürür. `cikti` (dosya) verilirse standart çıktı oraya
    gider, loga yalnız hata akışı yazılır (klip_canli). `son_an` (monotonic): devir süresi eklense de aşılmaz."""
    komut = komut or [sys.executable, str(KOK / "tools" / "yayin_klip.py"), "--ayar", str(AYAR), "--dizin", str(CALISMA),
             "otomatik", "--yayinci", ad, "--en-cok", en_cok, "--konusma"]
    if recovery_pin is not None:
        if ad.casefold()!='hype' or en_cok!='1':raise ValueError('exact one-source recovery only')
        komut=[*komut,'--bounded-cache-recovery',recovery_pin['vod'].removeprefix('kick:'),'--analysis-sha',recovery_pin['analysis_sha256']]
        from komixi_final_only_route import active_scope
        if active_scope() is not None:komut.extend(['--final-only-authorization',active_scope()])
    env = {**os.environ, "PYTHONUTF8": "1", "PYTHONUNBUFFERED": "1", "KLIP_YAYINCILAR": str(AYAR),
           "YAYIN_KLIP_DIZIN": str(CALISMA)}
    basla = int(time.time())
    p = kk.isci_baslat(CALISMA, komut, stdout=cikti or subprocess.PIPE,
                       stderr=subprocess.PIPE if cikti else subprocess.STDOUT,
                       stdin=subprocess.DEVNULL, text=True, encoding="utf-8", errors="replace",
                       env=env, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    akis = p.stderr if cikti else p.stdout
    bitis = time.monotonic() + (azami_sn or YAYINCI_ZAMAN_ASIMI)
    son_an = float("inf") if son_an is None else son_an
    ilk_kredi = kk.son_devir_kredisi(CALISMA, p.klip_sahibi[1], 0.)
    n = 0

    def oku():
        nonlocal n
        with akis:
            for ham in akis:
                s = " ".join(ham.split())[:400]
                if s:
                    log.yaz(f"  {ad}: {s}")
                    n += int(s.lower().endswith(".mp4"))

    okuyucu = threading.Thread(target=oku, daemon=True)
    okuyucu.start()
    kredi = 0.
    asim = False
    try:
        while p.poll() is None:
            try:
                kredi = max(kredi, kk.devir_kredisi(CALISMA, p.klip_sahibi[1]) - ilk_kredi)
            except (kk.KilitDolu, OSError, ValueError, KeyError, TypeError):
                pass  # doğrulanmamış süre eklenmez
            kalan = min(bitis + kredi, son_an) - time.monotonic()
            if kalan <= 0:
                kredi = max(kredi, kk.son_devir_kredisi(CALISMA, p.klip_sahibi[1], ilk_kredi + kredi) - ilk_kredi)
                if min(bitis + kredi, son_an) > time.monotonic():
                    continue
                asim = True
                break
            with contextlib.suppress(subprocess.TimeoutExpired):
                p.wait(timeout=min(.25, kalan))
    finally:
        kk.isci_durdur(p)
        okuyucu.join(timeout=2)
    rc = p.returncode
    if asim and cikti is None and time.monotonic() < son_an:   # yayının kendi hakkı doldu; turun sonu onun hatası değil
        sure_asimi_isaretle(basla)
    if asim or okuyucu.is_alive():
        log.yaz(f"  {ad}: zaman aşımı; süreç ağacı durduruldu, devir süresi {kredi:.1f} sn")
        rc = 124
    log.yaz(f"{ad}: bitti (çıkış kodu {rc}, {n} yeni klip)")
    return n if rc == 0 else -n - 1000      # hata işareti: negatif


def panel_hazir_adimi(log: Gunluk, kuru: bool = False) -> dict | None:
    """Kütüphaneyi yeniden yazar (panel_ajan.py panele taşır). Yükleme/paylaşım YOK. Hata üretimi bozmaz. -> sayım"""
    try:
        import komixi_kutuphane as kk_
        belge = kk_.kur()
        if not kuru:
            kk_.yaz(belge)
        s = belge["sayim"]
        log.yaz(f"panelde hazır: kütüphane {len(belge['ogeler'])} klip (bekliyor {s['bekliyor']}, paylaşıma hazır {s['hazir']}, "
                f"yayında {s['yayinda']}, elendi {s['elendi']}, kaldırıldı {s['kaldirildi']})"
                + (" [kuru: dosya yazılmadı]" if kuru else ""))
        return s
    except Exception as e:  # noqa: BLE001 - üretim korunur
        log.yaz(f"UYARI: kütüphane yazılamadı: {type(e).__name__}: {e}")
        return None


def canli_klip_var(sonra: float) -> bool:
    """Bu tur sürerken araya giren canlı tur klip çıkardı mı? Kuyruk bu turda olduğundan yüklemesi de bu tura düşer."""
    for p in (CALISMA / "cikti").glob("*/canli-*.mp4"):
        with contextlib.suppress(OSError):
            if p.stat().st_mtime > sonra:
                return True
    return False


def bekleyerek_al(al, log: Gunluk) -> bool:
    """Kilit ya da sıra doluysa en çok BEKLEME_SN bekler. -> alındı mı"""
    bitis = time.monotonic() + BEKLEME_SN
    while True:
        try:
            al()
            return True
        except kk.KilitDolu as e:
            if time.monotonic() >= bitis:
                log.yaz(f"Başka iş çalışıyor ({e.sahip}); {BEKLEME_SN // 60} dk beklendi, kalan yayıncılar bu turda atlandı")
                return False
            log.yaz(f"Başka iş çalışıyor ({e.sahip}); bekleniyor")
            time.sleep(BEKLEME_ARALIK)


def gizli_yukle(log: Gunluk, sonuc: dict, ara: bool = False) -> bool:
    """Gizli yükleme adımı (klip_yayin otomatik-gizli); seçici klip kilidini kendisi alır, çağıran kilit ve sıra tutmamalı.
    Turun bütün çağrılarına aynı `sonuc` verilir: tur başına sınır onunla tutulur. -> hata oldu mu"""
    import klip_yayin
    akis, bas = GunlukAkisi(log), len(log.satirlar)
    try:
        with alt_surec_gunlugu(log), contextlib.redirect_stdout(akis), contextlib.redirect_stderr(akis):
            try:
                kod = klip_yayin.ana(["otomatik-gizli"] + ["--ara"] * ara, sonuc=sonuc)
            finally:
                akis.flush()
        if kod:
            log.yaz("HATA: büyük model gizli yükleme turu tamamlanamadı")
        return bool(kod)
    except Exception as e:  # üretim özeti korunur; KeyboardInterrupt/SystemExit yayılır
        log.yaz(f"HATA: büyük model gizli yükleme turu tamamlanamadı: {type(e).__name__}: {e}")
        return True
    finally:
        if "tur_sonucu" in sonuc:  # yapılandırılmış sonuç var: başlık içerebilen çıktı alarmın kanıtı sayılmasın
            del log.satirlar[bas:]


def main(argv=None) -> int:
    import argparse
    ap = argparse.ArgumentParser(description="Komixi klip çıkarma turu (büyük modda gizli yükleme)")
    ap.add_argument("--kuru", action="store_true", help="üretim çalıştırılmaz; sıra ve kütüphane özeti loga")
    ap.add_argument('--bounded-cache-recovery',help=argparse.SUPPRESS)
    ap.add_argument('--analysis-sha',help=argparse.SUPPRESS)
    ap.add_argument('--final-only-authorization',help=argparse.SUPPRESS)
    args=ap.parse_args([] if argv is None else argv);kuru=args.kuru
    recovery_pin=None
    if args.bounded_cache_recovery is not None or args.analysis_sha is not None:
        import klip_coverage as coverage
        if kuru:return 2
        try:recovery_pin=coverage.recovery_pin(args.bounded_cache_recovery,args.analysis_sha)
        except ValueError:return 2
    if args.final_only_authorization is not None:
        from komixi_final_only_route import set_scope
        try:set_scope(args.final_only_authorization,recovery_pin)
        except (ValueError,RuntimeError):return 2
    log = Gunluk(GUNLUK / f"klip-{time.strftime('%Y-%m-%d')}.log")
    toplam, hatali = 0, 0
    gizli_hata = 0  # yalnız gizli yükleme aşaması; üretici çıkış kodu yükleme alarmı sayılmaz
    buyuk, sonuc = False, {}
    basla = SAAT()
    import klip_gozetim
    son_ozet = ""

    def nobet():
        nonlocal son_ozet
        if buyuk:
            klip_gozetim.nobet_bildir(calisma=CALISMA, cikti=log.yaz)
            if (ozet := kalite_ozeti()) != son_ozet:
                log.yaz(f"Değerlendirme: {ozet}")
                son_ozet = ozet

    uyku = contextlib.ExitStack()
    try:
        if not kuru:  # tur sürerken bilgisayar boşta uykuya geçmesin; tur bitince (hata olsa da) bırakılır
            uyku.enter_context(uyanik_tut.uyanik("Komixi günlük klip üretimi", gunluk=log.yaz))
            gorev_bekcisi(log)
        log.yaz("Klip çıkarma turu başladı")
        import klip_sosyal as ks
        ayar = ks.buyuk_ayar() or {}
        local_route="hosted"
        bounded_probe=False
        if not kuru:
            import komixi_local_origin as local_origin
            import klip_yayin as ky
            try:
                producer_cfg=ky.ayar_oku().get("ayar") or {}
                local_route=local_origin.automatic_route(ayar,CALISMA,producer_cfg)
                bounded_probe=local_route=="scan" and producer_cfg.get("komixi_bounded_coverage") is True
            except (local_origin.LocalHold,OSError,ValueError,RuntimeError):
                log.yaz("Komixi local private storage/sender held before scan");return 0
            if recovery_pin is not None and local_route!="scan":
                log.yaz("Komixi exact recovery requires new protected scan; no fallback");return 1
            if local_route=="recover":
                gizli_yukle(log,sonuc)
                return 0
        buyuk = not kuru and ks._buyuk_mod(ayar)
        if recovery_pin is not None and not buyuk:return 1
        tur_saat = tur_saati(ayar)
        if buyuk:
            try:
                commit = subprocess.run(["git", "rev-parse", "HEAD"], cwd=KOK, capture_output=True,
                                        text=True, timeout=5, check=True).stdout.strip()
            except (OSError, subprocess.SubprocessError):
                commit = "okunamadı"
            log.yaz(f"Çalışan commit: {commit}")
        nobet()
        try:
            adlar = yayincilar()
        except (OSError, ValueError, KeyError) as e:
            log.yaz(f"HATA: yayıncı listesi okunamadı: {e}")
            adlar = []
            hatali += 1
            gizli_hata += 1  # liste okunamazsa hat tümden durur: yükleme alarmı da sayılır
        adlar = sirala_doner(adlar)
        if recovery_pin is not None:
            exact=[ad for ad in adlar if ad.casefold()=='hype']
            remaining=kapasite_kalan({})
            if len(exact)!=1 or type(remaining) is not int or remaining<=0 or tarama_kota_engeli():
                log.yaz("Komixi exact recovery source or daily capacity unavailable");return 1
            adlar=exact
        azami=cesitlilik_ayar(ayar) if buyuk and recovery_pin is None else 0
        attempted=[]; before=None
        if azami:
            baseline={}
            kalan=kapasite_kalan(baseline)
            if baseline:
                try: before=cesitli_olcum(baseline["manifest"],baseline["ledger"],kalite_gecerli=ks.kalite_gecerli)
                except Exception: pass
            if tarama_kota_engeli() or kalan==0:
                log.yaz("Cesitli tarama bekliyor: mevcut kota veya gizli gunluk kapasite dolu; mevcut onaylar yine islenecek")
                adlar=[]
            elif adlar:
                adlar=en_yeni_once(adlar,log,cesitli=True,azami=min(azami,kalan) if kalan is not None else azami,**({"bounded_probe":True} if bounded_probe else {}))
        elif buyuk and len(adlar) > 1:
            adlar = en_yeni_once(adlar, log, **({"bounded_probe":True} if bounded_probe else {}))
        log.yaz(f"Etkin yayıncı (bu tur sırası): {', '.join(adlar) or '(yok)'}")
        tur = uuid.uuid4().hex
        yukleme_zamani = time.time()
        sira = uyku.enter_context(contextlib.ExitStack())
        if not kuru:
            sira.enter_context(kk.GunlukSirasi(CALISMA, tur))
        for sirano, ad in enumerate(adlar, 1):
            if kuru:
                log.yaz(f"[kuru] {ad}: yayin_klip otomatik çalıştırılmadı (sıra kaydı değişmez)")
                continue
            if buyuk and SAAT() - basla >= tur_saat * 3600:
                log.yaz(f"Tur süresi ({tur_saat:g} saat) doldu; sonraki tura kalan: {', '.join(adlar[sirano - 1:])}")
                break
            # Panelde bekleyen yüklenen kesit varsa önce o kilidi alsın (yayıncılar arası boşluk 10 sn'lik yoklamaya kalmaz).
            kk.oncelige_yol_ver(CALISMA)
            # devreder: alt süreç döküm/kesim arasında bekleyen kesite yol verir (klip_kilit.DevirNoktasi)
            kilit = kk.Kilit(CALISMA, "günlük otomatik", devreder=True, tur=tur)
            if not bekleyerek_al(kilit.al, log):
                break
            n = 0
            try:
                attempted.append(ad)
                log.yaz(f"{ad}: yeni yayınlar taranıyor")
                try:
                    n = yayinci_calistir(ad, log, **({"en_cok": EN_COK_YAYIN_BUYUK, "son_an": basla + TUR_SON_AN} if buyuk else {}),**({"recovery_pin":recovery_pin} if recovery_pin is not None else {}))
                except Exception as e:  # bir yayıncı patlarsa diğerleri sürsün
                    log.yaz(f"HATA: {ad}: {type(e).__name__}: {e}")
                    hatali += 1
                if n < 0:
                    hatali += 1
                    n = -n - 1000
                toplam += n
                if azami: log.yaz(f"Cesitli kaynak: {ad}; tarama_denendi=1, yeni_klip={n}")
            finally:
                kilit.birak()
                sira_yaz(ad)
            if local_route=="scan":
                # Once the single renderer claims an output, stop all additional publishers.
                try:pending=local_origin.pending_render(ks.buyuk_ayar() or {})
                except (local_origin.LocalHold,OSError,ValueError,RuntimeError):break
                if pending is not None:break
            if n or canli_klip_var(yukleme_zamani):
                panel_hazir_adimi(log, kuru)
                if sirano < len(adlar) and ks._buyuk_mod(ks.buyuk_ayar() or {}):
                    # Klip turun sonunu beklemesin (tur saatler sürebilir). Seçici kendi kilidini alır: sıra o arada bırakılır.
                    sira.close()
                    yukleme_zamani = time.time()
                    if gizli_yukle(log, sonuc, ara=True):
                        hatali += 1
                        gizli_hata += 1
                    if not bekleyerek_al(lambda: sira.enter_context(kk.GunlukSirasi(CALISMA, tur)), log):
                        nobet()
                        break
            nobet()
        sayim = panel_hazir_adimi(log, kuru) or {}
        buyuk = not kuru and ks._buyuk_mod(ks.buyuk_ayar() or {})
        if buyuk:
            # Release GunlukSirasi before the selector takes its own clip lock.
            sira.close()
            if recovery_pin is None or local_origin.pending_render(ks.buyuk_ayar() or {}) is not None:
                if gizli_yukle(log, sonuc):
                    hatali += 1
                    gizli_hata += 1
            buyuk = ks._buyuk_mod(ks.buyuk_ayar() or {})
            nobet()
            if buyuk:
                klip_gozetim.butce_gunlugu(log.yaz)
                klip_gozetim.tur_sonu(
                    calisma=CALISMA, cikti=log.yaz, simdi=time.time(), satirlar=log.satirlar,
                    bekliyor=sayim.get("bekliyor", 0), kayit=sonuc.get("kayit"),
                    hata_sayisi=gizli_hata, sonuc=sonuc, uygun=sonuc.get("uygun", 0))
        if not buyuk:
            log.yaz("Klip hattı panelde durdu: paylaşım yalnız içerik panelinden 'Paylaş' komutuyla (bu tur yükleme yok)")
        if azami and attempted and before is not None:
            try:
                after=cesitli_olcum(ks.yukle_siki(),sonuc.get("kayit") or baseline["ledger"],kalite_gecerli=ks.kalite_gecerli)
                cesitli_olcum_log(log,before,after,attempted)
            except Exception: log.yaz("Cesitli kaynak olcumu: veri okunamadi")
        if hatali:
            log.yaz(f"Uyarı: {hatali} adımda hata oldu (ayrıntı yukarıda)")
        log.yaz(f"{toplam} yeni klip, {sonuc.get('gizli_yuklenen', 0)} gizli yüklendi" if buyuk
                else f"{toplam} yeni klip onay bekliyor")
        return 1 if hatali else 0
    except Exception as e:
        if not buyuk:
            raise
        log.yaz(f"HATA: otomatik klip turu tamamlanamadı: {type(e).__name__}: {e}")
        klip_gozetim.tur_sonu(calisma=CALISMA, cikti=log.yaz, satirlar=log.satirlar,
                              bekliyor=0, simdi=time.time(), hata_sayisi=gizli_hata + 1)
        log.yaz(f"Uyarı: {hatali + 1} adımda hata oldu (ayrıntı yukarıda)")
        log.yaz(f"{toplam} yeni klip, {sonuc.get('gizli_yuklenen', 0)} gizli yüklendi")
        return 1
    finally:
        uyku.close()
        log.kapat()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
