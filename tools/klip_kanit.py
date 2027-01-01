"""neon-astra v4 §3.7 — `klip_kanit`: yoklama (P1–P2), kanıt üretimi (P3–P4), aşama kayıtları (M4, M5, F3).

Her işlev deponun anlık görüntüsünü `bm_anlik.kullan` içinden okur (sandviç doğrulama) ve `Sonuc` döner; ffmpeg'in
çıkış kodu tek başına hiçbir şeyin kanıtı değildir: kabul, çözülen kare / örnek zaman damgalarından çıkar.
"""
from __future__ import annotations

import pathlib
import re
import subprocess
import tempfile
import time
from dataclasses import dataclass

import bm_anlik as ba
import bm_sonuc as bs
import buyuk_model as bm
import klip_kanit_oku as kko

METIN_YALNIZ = object()                 # medyasız (yalnız metin) aşama girdisi: kaydı hiçbir tutamaç için geçerli olmaz
MODEL_ASAMALARI = ("inceleme", "juri_neon", "juri_astra")
ASGARI_SURE_SN = 3.0
ASGARI_KARE = 30
AZAMI_KARE_BOSLUGU_SN = 1.0
AZAMI_SES_BOSLUGU_SN = 0.25
VEKIL_KARE_ORANI = 0.9
KOLAJ_KARE = 6
KOLAJ_GENISLIK = 360
ORNEK_ARALIGI_SN = 0.5
SESSIZ_TANI = b"matches no streams"     # `-map 0:a:0` ses akışı olmayan girdide bu tanıyı verir (P2)


class KanitYok(Exception):
    """Model aşaması için teslim kanıtı yok ya da kanıt bu tutamaca bağlı değil: kayıt (oy) yazılmaz (F3)."""


class _Uygunsuz(Exception):
    pass


@dataclass(frozen=True)
class Kanit:
    """Türetilmiş dosya ve M9 kenarı. `kareler`: kolajda altı zaman damgası, vekilde (hedef fps,)."""

    yol: pathlib.Path
    sha256: str
    tur: str
    ebeveyn_sha256: str
    donusum: str
    donusum_surumu: int
    kareler: tuple = ()

    def kayit(self) -> dict:
        return {"tur": self.tur, "sha256": self.sha256, "ebeveyn_sha256": self.ebeveyn_sha256,
                "donusum": self.donusum, "donusum_surumu": self.donusum_surumu}


@dataclass(frozen=True)
class KareSeti:
    yollar: tuple
    zamanlar: tuple
    sonuc: dict | None = None


# ------------------------------------------------------------------------------------------------- ffmpeg dikişleri
def _kos(cmd,zaman_asimi=180):
    from komixi_render_scratch import current_budget
    budget=current_budget()
    # Only existing output-producing FFmpeg calls have -y and a concrete PNG target.
    if budget is not None and "-y" in cmd:
        return budget.run_ffmpeg(cmd,outputs=[str(cmd[-1])],capture_output=True,timeout=zaman_asimi,creationflags=bm.CREATE_NO_WINDOW)
    return subprocess.run(cmd,capture_output=True,timeout=zaman_asimi,creationflags=bm.CREATE_NO_WINDOW)


def _kare_cikar(ff, yol, t, hedef):
    _kos([ff, "-hide_banner", "-loglevel", "error", "-y", "-ss", f"{t:.3f}", "-i", str(yol), "-frames:v", "1",
          "-vf", f"scale={KOLAJ_GENISLIK}:-2", str(hedef)])


def _resim_oku(yol):
    import cv2
    import numpy as np
    try:
        ham = np.fromfile(str(yol), dtype=np.uint8)
    except OSError:
        return None
    return cv2.imdecode(ham, cv2.IMREAD_COLOR) if ham.size else None


def _birlestir(ff, kare_yollari, cikti):
    """Altı kareyi 3x2 kayıpsız PNG'ye dizer (`ff` dikiş imzası içindir; birleştirme bellekte yapılır)."""
    import cv2
    import numpy as np
    k = [_resim_oku(p) for p in kare_yollari]
    tuval = np.vstack([np.hstack(k[0:3]), np.hstack(k[3:6])])
    tamam, veri = cv2.imencode(".png", tuval)
    if not tamam:
        raise OSError("kolaj kodlanamadı")
    from komixi_render_scratch import current_budget
    budget=current_budget()
    if budget is not None:
        budget.reserve_copy(int(veri.nbytes))
        if budget.root.resolve() not in pathlib.Path(cikti).resolve().parents:raise OSError('bounded kolaj output path')
    veri.tofile(str(cikti))


# ---------------------------------------------------------------------------------------------------------- yoklama
def _tolerans(sure: float) -> float:
    return max(0.5, 0.02 * sure)


def _son(stderr: bytes) -> str:
    satirlar = [s.strip() for s in stderr.decode("utf-8", "replace").splitlines() if s.strip()]
    return (satirlar[-1] if satirlar else "çıktı yok")[:200]


def _framecrc(cikti: bytes):
    """framecrc çıktısı -> (zaman tabanı sn, [(pts, süre)])."""
    tb, satirlar = None, []
    for s in cikti.decode("ascii", "replace").splitlines():
        m = re.match(r"#tb 0: (\d+)/(\d+)", s)
        if m and int(m.group(2)):
            tb = int(m.group(1)) / int(m.group(2))
        elif s and not s.startswith("#"):
            p = [x.strip() for x in s.split(",")]
            try:
                satirlar.append((int(p[2]), int(p[3])))
            except (IndexError, ValueError):
                raise _Uygunsuz("prob_cikti_okunamadi") from None
    if tb is None:
        raise _Uygunsuz("prob_zaman_tabani_yok")
    return tb, satirlar


def _yokla(yol, beklenen_sure_sn) -> dict:
    """P1 / P2: uygun değilse `_Uygunsuz(neden)`. Çıkış kodu 0 hiçbir şey kanıtlamaz; kareler ve örnekler sayılır."""
    ff = bm.ffmpeg_yolu()
    bas = _kos([ff, "-hide_banner", "-i", str(yol)]).stderr
    m = re.search(rb"Duration: (\d+):(\d\d):(\d\d(?:\.\d+)?)", bas)
    if not m:
        raise _Uygunsuz(f"prob_baslik:{_son(bas)}")
    sure = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))
    video_n = len(re.findall(rb"Stream #0:\d+[^\n]*: Video:", bas))
    ses_n = len(re.findall(rb"Stream #0:\d+[^\n]*: Audio:", bas))
    if video_n < 1:
        raise _Uygunsuz("video_akisi_yok")
    tol = _tolerans(sure)
    if sure < ASGARI_SURE_SN:
        raise _Uygunsuz("sure_kisa")
    if beklenen_sure_sn is not None and abs(sure - float(beklenen_sure_sn)) > _tolerans(float(beklenen_sure_sn)):
        raise _Uygunsuz("sure_paketle_uyusmuyor")

    ortak = [ff, "-v", "error", "-xerror", "-nostats", "-i", str(yol)]
    r = _kos([*ortak, "-map", "0:v:0", "-fps_mode", "passthrough", "-f", "framecrc", "-"])
    if r.returncode != 0 or r.stderr.strip():
        raise _Uygunsuz(f"prob_goruntu:{_son(r.stderr)}")
    tb, kareler_ = _framecrc(r.stdout)
    if len(kareler_) < ASGARI_KARE:
        raise _Uygunsuz("kare_az")
    zaman = [p * tb for p, _ in kareler_]
    if zaman[0] > tol or abs((kareler_[-1][0] + kareler_[-1][1]) * tb - sure) > tol:
        raise _Uygunsuz("goruntu_sureyi_kaplamiyor")
    if any(b - a > AZAMI_KARE_BOSLUGU_SN for a, b in zip(zaman, zaman[1:])):
        raise _Uygunsuz("goruntu_boslugu")

    r = _kos([*ortak, "-map", "0:a:0", "-f", "framecrc", "-"])
    if ses_n == 0:
        if r.returncode == 0 or SESSIZ_TANI not in r.stderr:       # sessizlik yalnız sabitlenmiş tanıyla kanıtlanır
            raise _Uygunsuz(f"prob_ses:{_son(r.stderr)}")
        return {"video": True, "ses": False, "sure_sn": sure, "kare": len(kareler_), "ornek": 0}
    if r.returncode != 0 or r.stderr.strip():
        raise _Uygunsuz(f"prob_ses:{_son(r.stderr)}")
    tb, paketler = _framecrc(r.stdout)
    if not paketler:
        raise _Uygunsuz("ses_ornegi_yok")
    toplam = sum(d for _, d in paketler) * tb
    if toplam < sure - tol:
        raise _Uygunsuz("ses_sureyi_kaplamiyor")
    son = 0.0
    for p, d in paketler:
        if p * tb - son > AZAMI_SES_BOSLUGU_SN:
            raise _Uygunsuz("ses_boslugu")
        son = (p + d) * tb
    hz = re.search(rb": Audio:[^\n]*?(\d+) Hz", bas)
    return {"video": True, "ses": True, "sure_sn": sure, "kare": len(kareler_),
            "ornek": int(round(toplam * int(hz.group(1)))) if hz else 0}


def _sonuc(fn) -> bs.Sonuc:
    def sar():
        try:
            return bs.Sonuc.tamam(fn())
        except _Uygunsuz as e:
            return bs.Sonuc.gecici(str(e))
    return bs.calistir("kanit", sar)


def akis_yokla(anlik, *, beklenen_sure_sn=None) -> bs.Sonuc:
    """P1 / P2 yoklaması: `Sonuc[{'video': True, 'ses': bool, 'sure_sn', 'kare', 'ornek'}]`."""
    def fn():
        with ba.kullan(anlik) as yol:
            return _yokla(yol, beklenen_sure_sn)
    return _sonuc(fn)


def _dosya_ozeti(yol) -> str:
    try:
        return ba._oku_ozet(yol)[0]
    except OSError:
        raise _Uygunsuz("kanit_dosyasi_yok") from None


def proxy_dogrula(proxy: Kanit, kaynak_ozeti) -> bs.Sonuc:
    """P3: vekil, kaynağın süresini ve hedef fps'in en az %90 karesini taşır; sesi tam kaynakta ses varsa taşır."""
    def fn():
        if not isinstance(kaynak_ozeti, dict) or kaynak_ozeti.get("video") is not True:
            raise _Uygunsuz("kaynak_yoklanmadi")
        if _dosya_ozeti(proxy.yol) != proxy.sha256:
            raise _Uygunsuz("vekil_degisti")
        sure = float(kaynak_ozeti["sure_sn"])
        o = _yokla(proxy.yol, sure)
        if o["ses"] is not kaynak_ozeti["ses"]:
            raise _Uygunsuz("vekil_ses_uyusmuyor")
        if o["kare"] < VEKIL_KARE_ORANI * float(proxy.kareler[0]) * sure:
            raise _Uygunsuz("vekil_kare_az")
        if _dosya_ozeti(proxy.yol) != proxy.sha256:
            raise _Uygunsuz("vekil_degisti")
        return o
    return _sonuc(fn)


def vekil(anlik, hedef_dizin, kaynak_ozeti, *, yukseklik=480, fps=15) -> bs.Sonuc:
    """İnceleme vekilini anlık görüntüden üretir ve P3 ile doğrular: `Sonuc[Kanit]`."""
    def fn():
        if not isinstance(kaynak_ozeti, dict):
            raise _Uygunsuz("kaynak_yoklanmadi")
        with ba.kullan(anlik) as yol:
            cikti = bm.medya_proxy_hazirla(yol, hedef_dizin, ad_onek="vekil", max_yukseklik=yukseklik, fps=fps)
        kanit = Kanit(pathlib.Path(cikti), _dosya_ozeti(cikti), "vekil", anlik.sha256, f"vekil_{yukseklik}", 1, (fps,))
        s = proxy_dogrula(kanit, kaynak_ozeti)
        if s.durum is not bs.Durum.TAMAM:
            raise _Uygunsuz(s.neden)
        return kanit
    return _sonuc(fn)


def kolaj(anlik, sure_sn, cikti) -> bs.Sonuc:
    """P4: altı zaman damgasının her biri kendi çözülmüş karesidir; yazılan kolaj yeniden okunur ve karo karo eşlenir."""
    import numpy as np
    cikti = pathlib.Path(cikti)
    zamanlar = tuple(round(float(sure_sn) * (i + 0.5) / KOLAJ_KARE, 3) for i in range(KOLAJ_KARE))

    def uret():
        ff = bm.ffmpeg_yolu()
        cikti.parent.mkdir(parents=True, exist_ok=True)
        from komixi_render_scratch import current_budget
        budget=current_budget()
        with tempfile.TemporaryDirectory(prefix="kolaj-",**({"dir":budget.root} if budget is not None else {})) as gecici, ba.kullan(anlik) as yol:
            yollar = [pathlib.Path(gecici) / f"{i}.png" for i in range(KOLAJ_KARE)]
            for t, p in zip(zamanlar, yollar):
                _kare_cikar(ff, yol, t, p)
            kareler_ = [_resim_oku(p) for p in yollar]
            if any(k is None for k in kareler_) or len({k.shape for k in kareler_}) != 1:
                raise _Uygunsuz("kolaj_kare_eksik")
            _birlestir(ff, yollar, cikti)
        ozet = _dosya_ozeti(cikti)
        resim = _resim_oku(cikti)
        h, w = kareler_[0].shape[:2]
        if resim is None or resim.shape[:2] != (2 * h, 3 * w):
            raise _Uygunsuz("kolaj_okunamadi")
        for i, k in enumerate(kareler_):
            if not np.array_equal(resim[(i // 3) * h:(i // 3 + 1) * h, (i % 3) * w:(i % 3 + 1) * w], k):
                raise _Uygunsuz("kolaj_karo_uyusmuyor")
        return Kanit(cikti, ozet, "kolaj", anlik.sha256, f"kolaj_{KOLAJ_KARE}", 1, zamanlar)

    def fn():
        try:
            return uret()
        except BaseException:
            cikti.unlink(missing_ok=True)          # kabul edilmeyen kolaj yerinde bırakılmaz
            raise
    return _sonuc(fn)


def kareler(anlik, cikti, *, sure_sn, paket=None, bulucu=None) -> bs.Sonuc:
    """P4 görünürlük kare seti: her örnek çözülmüş olmalı ve yüz modeli her kareye cevap vermeli: `Sonuc[KareSeti]`."""
    import klip_gorunurluk as kg
    cikti = pathlib.Path(cikti)
    n = max(1, int(float(sure_sn) / ORNEK_ARALIGI_SN + 1e-9))

    def say(bolgeler):
        if bulucu is None:
            from klip_kamera import yuzleri_bul
            yuzler = yuzleri_bul(bolgeler)
        else:
            yuzler = bulucu(bolgeler)
        if yuzler is None or len(yuzler) != len(bolgeler):
            raise _Uygunsuz("yuz_sonucu_eksik")
        return yuzler

    def fn():
        cikti.mkdir(parents=True, exist_ok=True)
        for eski in cikti.glob("*.png"):
            eski.unlink()
        with ba.kullan(anlik) as yol:
            r = _kos([bm.ffmpeg_yolu(), "-hide_banner", "-loglevel", "error", "-y", "-i", str(yol), "-map", "0:v:0",
                      "-vf", f"fps={1 / ORNEK_ARALIGI_SN:g}:start_time=0,scale=540:-2", "-frames:v", str(n),
                      str(cikti / "%05d.png")])
        if r.returncode != 0:
            raise _Uygunsuz(f"kare_cikarilamadi:{_son(r.stderr)}")
        yollar = tuple(sorted(cikti.glob("*.png")))
        resimler = [_resim_oku(p) for p in yollar]
        if len(yollar) != n or any(k is None or not k.size for k in resimler):
            raise _Uygunsuz("ornek_eksik")
        sonuc = kg.kareleri_denetle(resimler, paket or {}, say)
        if sonuc.get("kare") != n:
            raise _Uygunsuz("ornek_eksik")
        return KareSeti(yollar, tuple(i * ORNEK_ARALIGI_SN for i in range(n)), sonuc)
    return _sonuc(fn)


# ---------------------------------------------------------------------------------------------------- aşama kayıtları
def asama_kaydi(asama, anlik, girdi, sonuc, kanit, *, simdi=None, bos_koltuk=False) -> dict:
    """Aşama kaydını damgalar (M4). Medyalı model aşaması, tutamaca bağlı teslim kanıtı olmadan kayıt alamaz (F3).
    `bos_koltuk`: ikinci koltuk doldurulamadı (`kj.tek_oy_gecerli`); hiçbir modele bir şey gitmediği için kanıt da yok."""
    medya = None if anlik is METIN_YALNIZ else anlik.sha256
    ozetler = girdi.get("girdi_ozetleri") or []
    if kanit is None:
        if medya is not None and asama in MODEL_ASAMALARI and not (bos_koltuk and asama == "juri_astra"):
            raise KanitYok(f"{asama}: teslim kanıtı yok")
    elif kanit.ebeveyn_sha256 != medya or kanit.sha256 not in ozetler or medya not in ozetler:
        raise KanitYok(f"{asama}: kanıt bu tutamaca bağlı değil")
    an = time.time() if simdi is None else float(simdi() if callable(simdi) else simdi)
    return {"asama": asama, "medya_sha256": medya, "kural": girdi.get("kural"),
            "anahtar": kko.asama_anahtari(asama, girdi), "girdi": girdi, "sonuc_ozeti": kko._ozet(sonuc),
            "kanit": None if kanit is None else kanit.kayit(), "dusuk": False,
            "zaman": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(an))}


def asama_girdisi(asama, *, kural, istem_surumu, girdi_ozetleri, metin_ozeti, esikler) -> dict:
    """I1: aşama anahtarının girdisi. Dökümü okumayan erken aşamalar (prob, görünürlük) döküme bağlanmaz (I2)."""
    return {"rol": asama, "kural": kural, "istem_surumu": istem_surumu, "girdi_ozetleri": list(girdi_ozetleri),
            "metin_ozeti": metin_ozeti if asama in MODEL_ASAMALARI else None, "esikler": esikler}


def dikis_dogrula(yol, beklenen, ebeveyn) -> None:
    """M9 dikişi: `yol` baytları `beklenen` kenarının çıktısıdır ve o kenar `ebeveyn` tutamacının altındadır."""
    if beklenen.ebeveyn_sha256 != ebeveyn.sha256:
        raise ba.AnlikBozuldu(f"kanıt bu tutamacın kenarı değil ({beklenen.donusum})")
    try:
        ozet = ba._oku_ozet(yol)[0]
    except OSError as e:
        raise ba.AnlikBozuldu(f"kanıt okunamadı ({beklenen.donusum}): {type(e).__name__}") from None
    if ozet != beklenen.sha256:
        raise ba.AnlikBozuldu(f"kanıt baytları kenarın özetini tutmuyor ({beklenen.donusum})")


def gecerli(kayit, asama, anlik, girdi) -> bool:
    """Kayıt bu tutamaç ve bu girdi için yeniden kullanılabilir mi: tam özet (M4, M5) + yeniden hesaplanan anahtar (I2)."""
    if anlik is METIN_YALNIZ or not isinstance(kayit, dict) or kayit.get("asama") != asama:
        return False
    d = kayit.get("medya_sha256")
    if not (isinstance(d, str) and re.fullmatch(r"[0-9a-f]{64}", d) is not None and d == anlik.sha256):
        return False
    return kayit.get("anahtar") == kko.asama_anahtari(asama, girdi) and kayit.get("kural") == girdi.get("kural")
