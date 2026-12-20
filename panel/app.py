"""İçerik paneli — Faz A (okuma) + Faz B (düzenleme). Starlette + Jinja2.

Ortam değişkenleri:
  PANEL_VERI            veri klasörü (/data): repo kopyası, panel.db, kapak önbelleği, sifre
  PANEL_SIFRE_HASH      ilk parolanın scrypt özeti (parola değiştirilince /data/sifre öncelikli)
  PANEL_REPO_URL        herkese açık depo adresi (anonim HTTPS)
  PANEL_GUVENLI_CEREZ   1 = çerezler yalnız HTTPS (varsayılan 1)
  PANEL_ARKA_PLAN       0 = arka plan işlerini başlatma (testler)
  PANEL_REPO_KOK        verilirse eşitleme yapılmaz, bu klasör okunur (yerel deneme / test)
  PANEL_YAZICI_KUYRUK   sunucudaki yazıcının klasör kuyruğu; yoksa yazma kapalı (yalnız okuma)
"""
from __future__ import annotations

import contextlib
import json
import os
import re
import secrets
import shutil
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlencode, urlsplit

from jinja2 import Environment, FileSystemLoader, select_autoescape
from starlette.applications import Starlette
from starlette.exceptions import HTTPException
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from . import auth, data_loader as dl, denetim, kesit, komixi_c, kuyruk, repo, settings_tr, thumbs, yazici_istemci

BURASI = Path(__file__).resolve().parent
CEREZ = "panel_oturum"
GIRIS_CEREZ = "panel_giris"
SAYFA_BOYU = 24
ESIK_SAAT = 26          # günlük işlerin verisi bundan eskiyse uyarı
GH_API = "https://api.github.com/repos/cihanszgn/rockstargtavi/actions/runs?per_page=40"
IS_AKISI_AD = {
    "olcum.yml": "Günlük ölçüm ve kanal listesi", "sosyal.yml": "Sosyal paylaşım", "video.yml": "Haber videosu",
    "indexnow.yml": "Arama motoru bildirimi", "indirim.yml": "İndirim verisi", "anahtar-kontrol.yml": "Anahtar kontrolü",
    "haber-test.yml": "Haber hattı testleri", "ses-ornek.yml": "Ses listesi ve örnekleri",
    "pages-build-deployment": "Site yayını (GitHub Pages)",
}
SONUC_AD = {"success": ("Başarılı", "iyi"), "failure": ("Hata", "kotu"), "cancelled": ("İptal edildi", "uyari"),
            "skipped": ("Atlandı", "notr"), "timed_out": ("Zaman aşımı", "kotu"), "action_required": ("Onay bekliyor", "uyari"),
            None: ("Sürüyor", "notr"), "": ("Sürüyor", "notr")}

CSP = ("default-src 'self'; img-src 'self'; style-src 'self'; script-src 'self'; font-src 'self'; "
       "media-src 'self' https://medya.ctrl-agame.com; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'; object-src 'none'")


# ======================================================================= durum
class Panel:
    def __init__(self, veri: Path, repo_kok: Path | None, repo_url: str, env_ozet: str, guvenli: bool):
        self.veri_klasor = veri
        veri.mkdir(parents=True, exist_ok=True)
        self.sabit_kok = repo_kok
        self.depo = repo.Depo(veri / "repo", repo_url)
        self.oturum = auth.Oturumlar(veri, env_ozet)
        self.kilit_giris = auth.Kilit()
        self.kapak = thumbs.Onbellek(veri / "kapak")
        self.guvenli = guvenli
        self.veri = dl.Veri()
        self.sira = kuyruk.Sira()
        self.denetim = denetim.Denetim(veri)
        kuyruk_yolu = os.environ.get("PANEL_YAZICI_KUYRUK", "")
        self.yazici = yazici_istemci.Istemci(Path(kuyruk_yolu) if kuyruk_yolu else None)
        self.onizlemeler: dict[str, dict] = {}
        self.gh: dict = {"zaman": None, "hata": "", "isler": []}
        self.yukleme_zaman: datetime | None = None
        self._kilit = threading.Lock()
        self._dur = threading.Event()
        self._sira_zaman = 0.0
        self.yt_olcum_yol = veri / "yt-olcum.json"
        self.yt_olcum: dict[str, dict] = self._yt_olcum_oku()
        self.komixi = komixi_c.Merkez(veri / "komixi", os.environ.get("KOMIXI_AJAN_OZET", ""))

    @property
    def kok(self) -> Path:
        return self.sabit_kok or self.depo.yol

    def yeniden_yukle(self):
        v = dl.yukle(self.kok, self.depo.durum.sha)
        dl.yt_olcum_uygula(v, self.yt_olcum)
        with self._kilit:
            self.veri = v
            self.yukleme_zaman = datetime.now(timezone.utc)
        self.kapak.tanit(v.kapak_adresleri())

    def sira_hesapla(self, zorla: bool = False):
        if not zorla and time.monotonic() - self._sira_zaman < 600 and self.sira.sha == self.depo.durum.sha:
            return
        self._sira_zaman = time.monotonic()
        s = kuyruk.hesapla(self.kok, self.depo.durum.sha)
        with self._kilit:
            self.sira = s

    def github_yokla(self):
        try:
            istek = urllib.request.Request(GH_API, headers={"Accept": "application/vnd.github+json",
                                                            "User-Agent": "icerik-paneli/1.0"})
            with urllib.request.urlopen(istek, timeout=15) as r:
                veri = json.loads(r.read(4 * 1024 * 1024))
            son: dict[str, dict] = {}
            for run in veri.get("workflow_runs") or []:
                ad = str(run.get("path") or "").rsplit("/", 1)[-1] or str(run.get("name") or "")
                if ad in son:
                    continue
                son[ad] = {"dosya": ad, "ad": IS_AKISI_AD.get(ad, str(run.get("name") or ad)),
                           "durum": run.get("status"), "sonuc": run.get("conclusion"),
                           "zaman": dl.zaman_coz(run.get("updated_at") or run.get("created_at")),
                           "url": str(run.get("html_url") or "")}
            self.gh = {"zaman": datetime.now(timezone.utc), "hata": "", "isler": sorted(son.values(), key=lambda x: x["ad"])}
        except Exception as e:
            self.gh = {**self.gh, "zaman": datetime.now(timezone.utc), "hata": repo.hata_temizle(str(e))}

    def _yt_olcum_oku(self) -> dict:
        try:
            d = json.loads(self.yt_olcum_yol.read_text(encoding="utf-8"))
            return {k: v for k, v in d.items() if isinstance(v, dict)} if isinstance(d, dict) else {}
        except (OSError, ValueError):
            return {}

    def yt_yokla(self, sinir: int = 60, tazelik: int = 6 * 3600) -> int:
        """Kanal listesinde görünmeyen YouTube videolarını herkese açık oEmbed ile ölçer (hesap ve çerez yok).
        Her video en çok 6 saatte bir, tur başına en çok `sinir` video. Ölçülen sayıyı döndürür."""
        simdi = datetime.now(timezone.utc)
        adaylar = sorted(dl.yt_olcum_adaylari(self.veri))
        eski = [k for k in adaylar if not (z := dl.zaman_coz((self.yt_olcum.get(k) or {}).get("zaman")))
                or (simdi - z).total_seconds() > tazelik][:sinir]
        olculen = 0
        for kimlik in eski:
            if self._dur.is_set() or not re.fullmatch(r"[A-Za-z0-9_-]{6,20}", kimlik):
                continue
            adres = "https://www.youtube.com/oembed?" + urlencode(
                {"url": f"https://www.youtube.com/watch?v={kimlik}", "format": "json"})
            try:
                with urllib.request.urlopen(urllib.request.Request(adres, headers={"User-Agent": "icerik-paneli/1.0"}),
                                            timeout=15) as r:
                    kod = r.status
            except urllib.error.HTTPError as e:
                kod = e.code
            except Exception:
                continue
            durum = dl.yt_olcum_kodu(kod)
            if durum:
                self.yt_olcum[kimlik] = {"durum": durum, "zaman": simdi.isoformat(timespec="seconds"), "http": kod}
                olculen += 1
            self._dur.wait(0.5)
        if olculen:
            gecici = self.yt_olcum_yol.with_suffix(".tmp")
            gecici.write_text(json.dumps(self.yt_olcum, ensure_ascii=False, indent=1), encoding="utf-8")
            os.replace(gecici, self.yt_olcum_yol)
            with self._kilit:
                dl.yt_olcum_uygula(self.veri, self.yt_olcum)
        return olculen

    # ---------------------------------------------------------------- arka plan
    def hazirlik_uzlastir(self):
        """Kuyruk komutu ile bilgisayarın hazırlık işi ayrı yazılır; açılışta ve her depo turunda eşlenir."""
        with contextlib.suppress(Exception):
            from . import komixi_c
            komixi_c.hazirliklari_uzlastir(self)
        with contextlib.suppress(Exception):
            from . import kesit
            kesit.hazirliklari_uzlastir(self)

    def baslat(self):
        if self.sabit_kok:
            self.yeniden_yukle()
            threading.Thread(target=self.sira_hesapla, args=(True,), daemon=True).start()
        else:
            if (self.depo.yol / ".git").exists():
                with contextlib.suppress(Exception):
                    self.yeniden_yukle()   # eski kopyayla hemen hizmet ver

            def sonra(degisti: bool):
                if degisti or self.yukleme_zaman is None:
                    self.yeniden_yukle()
                    threading.Thread(target=self.kapak.on_yukle, daemon=True).start()
                self.sira_hesapla()
                self.hazirlik_uzlastir()

            threading.Thread(target=repo.dongu, args=(self.depo, 120, sonra, self._dur), daemon=True).start()

        def gh_dongu():
            while not self._dur.is_set():
                self.hazirlik_uzlastir()
                self.github_yokla()
                with contextlib.suppress(Exception):
                    self.yt_yokla()
                self._dur.wait(600)

        threading.Thread(target=gh_dongu, daemon=True).start()

    def durdur(self):
        self._dur.set()


def panel_olustur() -> Panel:
    veri = Path(os.environ.get("PANEL_VERI", "/data"))
    kok = os.environ.get("PANEL_REPO_KOK")
    return Panel(veri, Path(kok) if kok else None, os.environ.get("PANEL_REPO_URL", repo.VARSAYILAN_URL),
                 os.environ.get("PANEL_SIFRE_HASH", ""), os.environ.get("PANEL_GUVENLI_CEREZ", "1") != "0")


# ======================================================================= şablon
def _sayi(n):
    return dl.sayi_bicim(n)


def _sure(sn):
    if sn is None:
        return ""
    sn = int(round(float(sn)))
    return f"{sn // 60}:{sn % 60:02d}" if sn >= 60 else f"{sn} sn"


def _boyut(b):
    for birim in ("B", "KB", "MB", "GB", "TB"):
        if b < 1024 or birim == "TB":
            return f"{b:.0f} {birim}" if birim in ("B", "KB") else f"{b:.1f} {birim}".replace(".", ",")
        b /= 1024


def _alan(url: str) -> str:
    try:
        return (urlsplit(url).hostname or "").removeprefix("www.")
    except ValueError:
        return ""


def _kirp(metin: str, n: int = 220) -> str:
    metin = metin or ""
    if len(metin) <= n:
        return metin
    kes = metin[:n].rsplit(" ", 1)[0]
    return kes.rstrip(" ,.;:-") + "…"


def _iso_dt(s):
    """'2026-12-14T20:40:04Z' -> datetime (UTC); bozuksa None."""
    if isinstance(s, datetime):
        return s
    try:
        d = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
    except ValueError:
        return None
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def _kisa(d) -> str:
    """'15 Ara 2026, 13:00' -> '15 Ara, 13:00' (yıl olmadan)."""
    if not d:
        return ""
    tarih, _, saat = dl.tr_zaman(d).partition(", ")
    return " ".join(tarih.split(" ")[:2]) + (", " + saat if saat else "")


GUN_KISA = ("Pzt", "Sal", "Çar", "Per", "Cum", "Cmt", "Paz")

sablon = Environment(loader=FileSystemLoader(BURASI / "templates"), autoescape=select_autoescape(["html"]),
                     trim_blocks=True, lstrip_blocks=True)
sablon.filters.update({"sayi": _sayi, "tr": dl.tr_zaman, "sure": _sure, "boyut": _boyut, "alan": _alan,
                       "kirp": _kirp, "iso": _iso_dt, "gun_kisa": lambda d: GUN_KISA[d.weekday()], "kisa": _kisa, "kapak": lambda u: f"/kapak/{thumbs.anahtar(u)}" if u and thumbs.izinli(u) else ""})

sablon.globals.update({"KLIP_DURUM": dl.KLIP_DURUM_AD, "HESAP_AD": dl.HESAP_AD, "TUR_AD": dl.TUR_AD})


# ======================================================================= yardımcılar
def istemci_ip(request: Request) -> str:
    xff = request.headers.get("x-forwarded-for", "")
    if xff:
        son = xff.split(",")[-1].strip()
        if son:
            return son[:64]
    return request.client.host if request.client else "?"


def oturum_csrf(request: Request) -> str | None:
    return request.app.state.panel.oturum.bul(request.cookies.get(CEREZ))


def sayfa(request: Request, ad: str, baglam: dict, durum: int = 200) -> HTMLResponse:
    p: Panel = request.app.state.panel
    simdi = datetime.now(timezone.utc)
    html = sablon.get_template(ad).render(
        istek=request, simdi=simdi, once=lambda d: dl.ne_zaman_once(d, simdi), panel=p, **baglam)
    return HTMLResponse(html, status_code=durum)


def cerez_yaz(yanit: Response, request: Request, ad: str, deger: str, sure: int | None):
    p: Panel = request.app.state.panel
    yanit.set_cookie(ad, deger, max_age=sure, path="/", secure=p.guvenli, httponly=True, samesite="strict")


def capraz_site(request: Request) -> bool:
    return request.headers.get("sec-fetch-site", "") in ("cross-site", "same-site")


def _int(s, varsayilan=0, en_az=None, en_cok=None):
    try:
        n = int(s)
    except (TypeError, ValueError):
        return varsayilan
    if en_az is not None and n < en_az:
        return varsayilan
    if en_cok is not None and n > en_cok:
        return varsayilan
    return n


def girisli(api: bool = False):
    def sarici(f):
        async def ic(request: Request):
            csrf = oturum_csrf(request)
            if not csrf:
                if api:
                    return JSONResponse({"hata": "giriş gerekli"}, status_code=401)
                if request.method not in ("GET", "HEAD"):
                    # girişsiz yazma isteği yönlendirilmez, açıkça reddedilir (hiçbir şey yazılmaz)
                    return HTMLResponse('<!doctype html><meta charset="utf-8"><title>Giriş gerekli</title>'
                                        '<p>Oturum yok ya da süresi doldu; hiçbir şey kaydedilmedi. '
                                        '<a href="/giris">Giriş yap</a></p>', status_code=401)
                return RedirectResponse("/giris", status_code=303)
            request.state.csrf = csrf
            return await f(request)
        ic.__name__ = f.__name__
        return ic
    return sarici


async def csrf_dogrula(request: Request) -> dict | None:
    """POST formunu okur; CSRF tutmazsa None."""
    if capraz_site(request):
        return None
    form = await request.form()
    if not auth.esit(form.get("csrf"), getattr(request.state, "csrf", None)):
        return None
    return dict(form)


def ret_403(request: Request) -> HTMLResponse:
    return sayfa(request, "hata.html", {"baslik": "İstek reddedildi",
                                        "mesaj": "Güvenlik denetimi tutmadı. Sayfayı yenileyip yeniden deneyin."}, 403)


# ======================================================================= giriş
async def giris(request: Request):
    p: Panel = request.app.state.panel
    if request.method == "GET":
        if oturum_csrf(request):
            return RedirectResponse("/", status_code=303)
        jeton = secrets.token_urlsafe(24)
        y = sayfa(request, "giris.html", {"jeton": jeton, "hata": "", "bekle": 0})
        cerez_yaz(y, request, GIRIS_CEREZ, jeton, 1800)
        return y

    ip = istemci_ip(request)
    bekle = p.kilit_giris.bekleme(ip)
    yeni = secrets.token_urlsafe(24)
    if bekle:
        y = sayfa(request, "giris.html", {"jeton": yeni, "hata": "", "bekle": bekle}, 429)
        y.headers["Retry-After"] = str(bekle)
        cerez_yaz(y, request, GIRIS_CEREZ, yeni, 1800)
        return y
    if capraz_site(request):
        return ret_403(request)
    form = await request.form()
    if not auth.esit(form.get("csrf"), request.cookies.get(GIRIS_CEREZ)):
        y = sayfa(request, "giris.html", {"jeton": yeni, "hata": "Oturum süresi doldu, yeniden deneyin.", "bekle": 0}, 403)
        cerez_yaz(y, request, GIRIS_CEREZ, yeni, 1800)
        return y
    parola = str(form.get("parola") or "")[:256]
    if not parola or not p.oturum.parola_dogru(parola):
        p.kilit_giris.hata(ip)
        bekle = p.kilit_giris.bekleme(ip)
        durum = 429 if bekle else 401
        y = sayfa(request, "giris.html", {"jeton": yeni, "hata": "Parola yanlış.", "bekle": bekle}, durum)
        if bekle:
            y.headers["Retry-After"] = str(bekle)
        cerez_yaz(y, request, GIRIS_CEREZ, yeni, 1800)
        return y
    p.kilit_giris.basari(ip)
    belirtec, _ = p.oturum.ac()
    y = RedirectResponse("/", status_code=303)
    cerez_yaz(y, request, CEREZ, belirtec, auth.MUTLAK_SN)
    y.delete_cookie(GIRIS_CEREZ, path="/")
    return y


@girisli()
async def cikis(request: Request):
    if await csrf_dogrula(request) is None:
        return ret_403(request)
    request.app.state.panel.oturum.kapat(request.cookies.get(CEREZ))
    y = RedirectResponse("/giris", status_code=303)
    y.delete_cookie(CEREZ, path="/")
    return y


@girisli()
async def sifre(request: Request):
    p: Panel = request.app.state.panel
    if request.method == "GET":
        return sayfa(request, "sifre.html", {"aktif": "sifre", "hata": "", "tamam": False})
    form = await csrf_dogrula(request)
    if form is None:
        return ret_403(request)
    ip = istemci_ip(request)
    bekle = p.kilit_giris.bekleme(ip)
    if bekle:
        y = sayfa(request, "sifre.html", {"aktif": "sifre", "hata": f"Çok fazla hatalı deneme. {bekle // 60 + 1} dakika sonra yeniden deneyin.", "tamam": False}, 429)
        y.headers["Retry-After"] = str(bekle)
        return y
    eski, yeni, tekrar = (str(form.get(k) or "")[:256] for k in ("eski", "yeni", "tekrar"))
    hata = ""
    if not p.oturum.parola_dogru(eski):
        p.kilit_giris.hata(ip)
        hata = "Şu anki parola yanlış."
    elif len(yeni) < auth.EN_AZ_PAROLA:
        hata = f"Yeni parola en az {auth.EN_AZ_PAROLA} karakter olmalı."
    elif yeni != tekrar:
        hata = "Yeni parola ile tekrarı aynı değil."
    elif yeni == eski:
        hata = "Yeni parola eskisiyle aynı olamaz."
    if hata:
        return sayfa(request, "sifre.html", {"aktif": "sifre", "hata": hata, "tamam": False}, 400)
    p.oturum.parola_degistir(yeni, koru=request.cookies.get(CEREZ))
    return sayfa(request, "sifre.html", {"aktif": "sifre", "hata": "", "tamam": True})


# ======================================================================= sayfalar
def _tazelik(p: Panel, simdi: datetime) -> list[dict]:
    v = p.veri
    defter_son = max((g.zaman for g in v.gonderiler if g.zaman and g.kaynak == "defter"), default=None)
    paylasim_son = max((g.zaman for g in v.gonderiler if g.zaman), default=None)
    klip_son = max((k.tarih for k in v.klipler if k.tarih), default=None)
    satir = [
        ("Depo eşitleme (panelin kendi kopyası)", p.depo.durum.son_basari if not p.sabit_kok else p.yukleme_zaman, 0.2),
        ("Depodaki son değişiklik", p.depo.durum.commit_zaman, ESIK_SAAT),
        ("Kanal listesi (günlük ölçüm)", v.kanal_guncelleme, ESIK_SAAT),
        ("Ölçüm verisi", v.olcum_guncelleme, ESIK_SAAT),
        ("Son paylaşım (herhangi bir hesap)", paylasim_son, None),
        ("Son klip kaydı", klip_son, None),
    ]
    out = []
    for ad, z, esik in satir:
        if esik is None:
            durum = "notr"
        elif z is None:
            durum = "kotu"
        else:
            durum = "iyi" if simdi - z <= timedelta(hours=esik) else "uyari"
        out.append({"ad": ad, "zaman": z, "durum": durum})
    return out


def _uyarilar(p: Panel, simdi: datetime) -> list[str]:
    u = []
    v = p.veri
    if not p.sabit_kok and p.depo.durum.hata:
        u.append(f"Depo eşitlenemedi ({p.depo.durum.ardisik_hata} kez üst üste). Gösterilen veri eski olabilir.")
    for h in v.hatalar:
        u.append(f"Bir veri dosyası okunamadı: {h}")
    if v.kanal_guncelleme is None:
        u.append("Kanal listesi henüz yok. Günlük ölçüm çalışınca dolacak.")
    elif simdi - v.kanal_guncelleme > timedelta(hours=ESIK_SAAT):
        u.append(f"Kanal listesi {dl.ne_zaman_once(v.kanal_guncelleme, simdi)} güncellendi; günlük ölçüm aksamış olabilir.")
    for anahtar, hd in v.hesap_durum.items():
        if hd["durum"] != "tamam":
            ne = "eksik" if hd["durum"] == "kismi" else "alınamadı"
            u.append(f"{dl.HESAP_AD.get(anahtar, anahtar)} listesi {ne}: {hd['hata'] or 'neden bildirilmedi'}")
    for i in p.gh.get("isler") or []:
        if i["sonuc"] in ("failure", "timed_out"):
            u.append(f"Son \"{i['ad']}\" çalışması hata verdi ({dl.tr_zaman(i['zaman'])}).")
    return u


def _disk(p: Panel) -> dict | None:
    try:
        d = shutil.disk_usage(p.veri_klasor)
        return {"toplam": d.total, "bos": d.free, "dolu_yuzde": round(100 * (d.total - d.free) / d.total)}
    except OSError:
        return None


@girisli()
async def genel(request: Request):
    p: Panel = request.app.state.panel
    simdi = datetime.now(timezone.utc)
    return sayfa(request, "genel.html", {
        "aktif": "genel", "ozet": dl.ozet(p.veri, simdi), "serit": dl.yayin_seridi(p.veri, simdi),
        "uyarilar": _uyarilar(p, simdi), "disk": _disk(p), "gh": p.gh, "sira": p.sira,
    })


def _filtre_baglam(request: Request, gonderiler: list, varsayilan_platform: str = "") -> dict:
    q = request.query_params
    platform = q.get("platform", varsayilan_platform)
    platform = platform if platform in ("instagram", "youtube") else ""
    tur = q.get("tur", "")
    tur = tur if tur in dl.TUR_AD else ""
    gun = _int(q.get("gun"), 0)
    gun = gun if gun in (7, 30, 90, 365) else 0
    gorunurluk = q.get("gorunurluk", "")
    gorunurluk = gorunurluk if gorunurluk in ("public", "private", "unlisted", "yok") else ""
    ara = (q.get("ara") or "").strip()[:100]
    sirala = q.get("sirala", "yeni")
    sirala = sirala if sirala in ("yeni", "eski", "izlenme") else "yeni"
    liste = dl.suz(gonderiler, platform=platform, tur=tur, gun=gun, ara=ara, gorunurluk=gorunurluk,
                   simdi=datetime.now(timezone.utc), sirala=sirala)
    parca, no, toplam_sayfa = dl.sayfala(liste, _int(q.get("sayfa"), 1, 1, 10_000), SAYFA_BOYU)
    secim = {"platform": platform, "tur": tur, "gun": gun or "", "gorunurluk": gorunurluk, "ara": ara,
             "sirala": sirala if sirala != "yeni" else ""}

    def bag(**degis):
        d = {**secim, **degis}
        return "?" + urlencode({k: v for k, v in d.items() if v not in ("", None, 0) and not (k == "sayfa" and v == 1)})

    filtreli = any(v for k, v in secim.items() if k != "sirala")
    return {"liste": parca, "eslesen": len(liste), "toplam": len(gonderiler), "sayfa": no, "toplam_sayfa": toplam_sayfa,
            "secim": secim, "bag": bag, "filtreli": filtreli}


@girisli()
async def ctrl(request: Request):
    p: Panel = request.app.state.panel
    bolum = request.query_params.get("bolum", "gonderiler")
    bolum = bolum if bolum in ("gonderiler", "sira") else "gonderiler"
    gonderiler = [g for g in p.veri.gonderiler if g.marka == "ctrl"]
    turler = sorted({g.tur for g in gonderiler if g.tur}, key=lambda t: dl.TUR_AD.get(t, t))
    from . import yazma
    ek = yazma.sira_baglami(p) if bolum == "sira" else {}
    return sayfa(request, "ctrl.html", {"aktif": "ctrl", "bolum": bolum, "sira": p.sira, "turler": turler, **ek,
                                        **yazma._ortak_baglam(request, yazma.dogrula.OZEL),
                                        **_filtre_baglam(request, gonderiler)})


@girisli()
async def komixi(request: Request):
    p: Panel = request.app.state.panel
    q = request.query_params
    bolum = q.get("bolum", "kanal")
    bolum = bolum if bolum in ("kanal", "klipler") else "kanal"
    baglam: dict = {"aktif": "komixi", "bolum": bolum, "kutuphane_var": p.komixi.kutuphane() is not None}
    if bolum == "klipler" and baglam["kutuphane_var"]:
        return RedirectResponse("/komixi/kutuphane", status_code=303)   # Faz C: bilgisayardaki tam kütüphane
    if bolum == "kanal":
        gonderiler = [g for g in p.veri.gonderiler if g.marka == "komixi"]
        say = {"public": 0, "private": 0, "unlisted": 0, "yok": 0}
        for g in gonderiler:
            say["yok" if g.kaynak == "defter" else g.gorunurluk] = say.get("yok" if g.kaynak == "defter" else g.gorunurluk, 0) + 1
        baglam.update(_filtre_baglam(request, gonderiler), gor_say=say,
                      kanal_var="komixi_youtube" in p.veri.hesap_durum)
    else:
        durum = q.get("durum", "")
        durum = durum if durum in ("yayinda", "hazir", "bekliyor", "elendi") else ""
        ara = (q.get("ara") or "").strip()[:100]
        klipler = p.veri.klipler
        say: dict[str, int] = {}
        for k in klipler:
            say[k.durum] = say.get(k.durum, 0) + 1
        liste = [k for k in klipler if (not durum or k.durum == durum)]
        if ara:
            a = ara.casefold()
            liste = [k for k in liste if a in f"{k.baslik} {k.yayinci} {k.oyun} {k.kimlik}".casefold()]
        parca, no, toplam_sayfa = dl.sayfala(liste, _int(q.get("sayfa"), 1, 1, 10_000), SAYFA_BOYU)

        def bag(**degis):
            d = {"bolum": "klipler", "durum": durum, "ara": ara, **degis}
            return "?" + urlencode({k: v for k, v in d.items() if v not in ("", None, 0) and not (k == "sayfa" and v == 1)})

        baglam.update(liste=parca, eslesen=len(liste), toplam=len(klipler), sayfa=no, toplam_sayfa=toplam_sayfa,
                      secim={"durum": durum, "ara": ara}, bag=bag, say=say, filtreli=bool(durum or ara))
    return sayfa(request, "komixi.html", baglam)


ROL_AD = {"kesif": "Keşif", "resmi": "Resmî", "karma": "Karma"}
SINIR_AD = {
    "tur_basina": ("Tür başına", "Bir haber türünden (söylenti, güncelleme…) bir çalışmada en çok kaç haber yazılır."),
    "gunluk": ("Günlük", "Günde en çok kaç haber yazılır."),
    "son_saat": ("Son saat", "Yalnız son bu kadar saatte çıkmış kaynak yazıları değerlendirilir."),
    "en_az_hype": ("En az ilgi puanı", "Bu puanın altındaki gelişmeler habere dönüşmez."),
    "kaynak_basina": ("Kaynak başına", "Tek bir kaynaktan bir çalışmada en çok kaç aday alınır."),
    "yazim_deneme": ("Yazım denemesi", "Resmî kaynaklardan bir çalışmada en çok kaç haber yazılmaya çalışılır."),
    "kesif_yazim_deneme": ("Keşif yazım denemesi", "Keşif (söylenti, sızıntı) kaynaklarından en çok kaç deneme yapılır."),
}


@girisli()
async def saglik(request: Request):
    p: Panel = request.app.state.panel
    simdi = datetime.now(timezone.utc)
    return sayfa(request, "saglik.html", {
        "aktif": "saglik", "tazelik": _tazelik(p, simdi), "uyarilar": _uyarilar(p, simdi), "disk": _disk(p),
        "gh": p.gh, "depo": p.depo.durum, "sabit": bool(p.sabit_kok), "kapak": p.kapak.istatistik(), "sira": p.sira,
        "hesap_durum": p.veri.hesap_durum, "oturum_say": p.oturum.say(),
    })


async def kapak(request: Request):
    if not oturum_csrf(request):
        return Response(status_code=401)
    k = request.path_params["anahtar"]
    if not thumbs.ANAHTAR.match(k):
        return Response(status_code=404)
    sonuc = await _thread(request.app.state.panel.kapak.oku, k)
    if not sonuc:
        return Response((BURASI / "static" / "kapak-yok.svg").read_bytes(), media_type="image/svg+xml",
                        headers={"Cache-Control": "private, max-age=300"})
    veri, tur = sonuc
    return Response(veri, media_type=tur, headers={"Cache-Control": "private, max-age=86400"})


async def _thread(f, *a):
    from starlette.concurrency import run_in_threadpool
    return await run_in_threadpool(f, *a)


# ======================================================================= API (JSON)
def _gonderi_json(g: dl.Gonderi) -> dict:
    d = g.sozluk()
    d["kapak"] = f"/kapak/{thumbs.anahtar(g.kapak)}" if g.kapak and thumbs.izinli(g.kapak) else ""
    return d


@girisli(api=True)
async def api_overview(request: Request):
    p: Panel = request.app.state.panel
    simdi = datetime.now(timezone.utc)
    o = dl.ozet(p.veri, simdi)
    for h in o["hesaplar"]:
        for k in ("son", "liste_guncelleme"):
            h[k] = h[k].isoformat() if h.get(k) else None
    return JSONResponse({"sha": p.veri.sha, "kanal_guncelleme": p.veri.kanal_guncelleme.isoformat() if p.veri.kanal_guncelleme else None,
                         "kanal_sayilari": {a: p.veri.kanal_sayisi(a) for a in p.veri.hesap_durum},
                         **o, "uyarilar": _uyarilar(p, simdi)})


@girisli(api=True)
async def api_ctrl_posts(request: Request):
    p: Panel = request.app.state.panel
    b = _filtre_baglam(request, [g for g in p.veri.gonderiler if g.marka == "ctrl"])
    return JSONResponse({"eslesen": b["eslesen"], "sayfa": b["sayfa"], "toplam_sayfa": b["toplam_sayfa"],
                         "ogeler": [_gonderi_json(g) for g in b["liste"]]})


@girisli(api=True)
async def api_komixi_channel(request: Request):
    p: Panel = request.app.state.panel
    b = _filtre_baglam(request, [g for g in p.veri.gonderiler if g.marka == "komixi"])
    return JSONResponse({"eslesen": b["eslesen"], "sayfa": b["sayfa"], "toplam_sayfa": b["toplam_sayfa"],
                         "ogeler": [_gonderi_json(g) for g in b["liste"]]})


@girisli(api=True)
async def api_komixi_clips(request: Request):
    p: Panel = request.app.state.panel
    return JSONResponse({"toplam": len(p.veri.klipler), "ogeler": [
        {"kimlik": k.kimlik, "yayinci": k.yayinci, "oyun": k.oyun, "baslik": k.baslik, "durum": k.durum,
         "durum_ad": k.durum_ad, "neden": k.neden, "tarih": k.tarih.isoformat() if k.tarih else None,
         "youtube": k.youtube_url, "kanal_gorunurluk": k.kanal_gorunurluk} for k in p.veri.klipler]})


@girisli(api=True)
async def api_health(request: Request):
    p: Panel = request.app.state.panel
    simdi = datetime.now(timezone.utc)
    d = p.depo.durum
    return JSONResponse({
        "depo": {"sha": d.sha, "son_basari": d.son_basari.isoformat() if d.son_basari else None, "hata": d.hata,
                 "ardisik_hata": d.ardisik_hata},
        "tazelik": [{"ad": t["ad"], "zaman": t["zaman"].isoformat() if t["zaman"] else None, "durum": t["durum"]}
                    for t in _tazelik(p, simdi)],
        "hesaplar": {a: {"durum": h["durum"], "hata": h["hata"], "toplam": h["toplam"]} for a, h in p.veri.hesap_durum.items()},
        "uyarilar": _uyarilar(p, simdi), "kapak": p.kapak.istatistik(),
        "sira": {"hesap": p.sira.zaman_hesap.isoformat() if p.sira.zaman_hesap else None, "dolu": len(p.sira.ogeler),
                 "hata": p.sira.hata},
    })


async def saglik_yoklama(request: Request):
    """Kimlik istemeyen canlılık yoklaması (veri vermez)."""
    return JSONResponse({"tamam": True})


# ======================================================================= güvenlik başlıkları
class GuvenlikBasliklari:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        yol = scope.get("path", "")

        async def gonder(mesaj):
            if mesaj["type"] == "http.response.start":
                h = [(k, v) for k, v in mesaj.get("headers", []) if k.lower() != b"server"]
                h += [
                    (b"content-security-policy", CSP.encode()),
                    (b"x-content-type-options", b"nosniff"),
                    (b"referrer-policy", b"no-referrer"),
                    (b"x-frame-options", b"DENY"),
                    (b"cross-origin-opener-policy", b"same-origin"),
                    (b"cross-origin-resource-policy", b"same-origin"),
                    (b"permissions-policy", b"camera=(), microphone=(), geolocation=(), payment=(), usb=()"),
                    (b"strict-transport-security", b"max-age=31536000"),
                ]
                if not yol.startswith(("/static/", "/kapak/", "/komixi/medya/")):
                    h.append((b"cache-control", b"no-store"))
                mesaj = {**mesaj, "headers": h}
            await send(mesaj)

        await self.app(scope, receive, gonder)


async def hata_sayfasi(request: Request, exc: HTTPException):
    if request.url.path.startswith("/api/"):
        return JSONResponse({"hata": exc.detail}, status_code=exc.status_code)
    baslik = {404: "Sayfa bulunamadı", 405: "Bu işlem burada yapılamaz"}.get(exc.status_code, "Bir sorun oluştu")
    return sayfa(request, "hata.html", {"baslik": baslik, "mesaj": "Soldaki menüden devam edebilirsiniz."}, exc.status_code)


async def sunucu_hatasi(request: Request, exc: Exception):
    return HTMLResponse("<!doctype html><meta charset=utf-8><title>Hata</title><p>Beklenmeyen bir hata oluştu. "
                        "Sayfayı yenileyin.</p>", status_code=500)


def uygulama(panel: Panel | None = None) -> Starlette:
    p = panel or panel_olustur()

    @contextlib.asynccontextmanager
    async def omur(app):
        app.state.panel = p
        if os.environ.get("PANEL_ARKA_PLAN", "1") != "0":
            p.baslat()
        elif p.sabit_kok:
            p.yeniden_yukle()      # testler: veriyi eşzamanlı yükle, iş parçacığı açma
        yield
        p.durdur()

    from . import yazma as y      # döngüsel içe aktarmayı önlemek için burada
    from . import duzenleyici, yayinda, tekrar

    rotalar = [
        Route("/giris", giris, methods=["GET", "POST"]),
        Route("/cikis", cikis, methods=["POST"]),
        Route("/sifre", sifre, methods=["GET", "POST"]),
        Route("/", genel),
        Route("/ctrl-agame", ctrl),
        Route("/komixi", komixi),
        Route("/kaynaklar", y.kaynaklar),
        Route("/kaynaklar/duzenle", y.kaynak_formu),
        Route("/kaynaklar/onizle", y.kaynak_onizle, methods=["POST"]),
        Route("/kaynaklar/ac-kapa", y.kaynak_ac_kapa, methods=["POST"]),
        Route("/kaynaklar/sinirlar", y.sinir_onizle, methods=["POST"]),
        Route("/ayarlar", y.ayarlar),
        Route("/ayarlar/onizle", y.ayarlar_onizle, methods=["POST"]),
        Route("/ctrl-agame/oge", y.oge_sayfasi),
        Route("/ctrl-agame/oge/islem", y.oge_islem, methods=["POST"]),
        Route("/ctrl-agame/oge/onizle", y.oge_onizle, methods=["POST"]),
        Route("/onay", y.onay, methods=["POST"]),
        Route("/gecmis", y.gecmis),
        Route("/gecmis/{kimlik}/geri-al", y.geri_al, methods=["POST"]),
        Route("/saglik", saglik),
        Route("/kapak/{anahtar}", kapak),
        Route("/api/overview", api_overview),
        Route("/api/ctrl/posts", api_ctrl_posts),
        Route("/api/komixi/channel", api_komixi_channel),
        Route("/api/komixi/clips", api_komixi_clips),
        Route("/api/health", api_health),
        Route("/api/settings", y.api_settings, methods=["GET", "POST"]),
        Route("/api/history", y.api_history),
        Route("/api/history/{kimlik}/revert", y.api_history_revert, methods=["POST"]),
        Route("/yoklama", saglik_yoklama),
        *komixi_c.rotalar(girisli),
        *kesit.rotalar(girisli),
        *duzenleyici.rotalar(girisli),
        *yayinda.rotalar(girisli),
        *tekrar.rotalar(girisli),
        Mount("/static", StaticFiles(directory=BURASI / "static"), name="static"),
    ]
    app = Starlette(routes=rotalar, lifespan=omur,
                    exception_handlers={HTTPException: hata_sayfasi, Exception: sunucu_hatasi})
    app.state.panel = p
    return GuvenlikBasliklari(app)
