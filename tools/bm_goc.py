"""neon-astra v4 §5.1 — bütçe defterinin tek seferlik geçişi (`kur`) ve geri alınması (`geri`).

`kur` eski `butce.json` dosyasını GEÇİŞ İŞARETİNE çevirir (her eski sürüm bu dosyayı okuyunca hak vermez: L10),
sonra `defter.json` + `defter-iz.json` çiftini kurar. Yazma sırası sabittir: işaret → defter → tanık; süreç hangi
yazmadan sonra ölürse ölsün depo kapalı kalır ve yeniden koşu var olan dosyayı yeniden yazmadan tamamlar.
`geri` bugünün sayaçlarını v1 biçiminde `butce.json`'a yazar ve yeni dosyaları `_geri-<epoch>/` altına taşır;
hiçbir durumda kapasite kazandırmaz (kapalı gün kapalı kalır).

Kullanım:  py tools/bm_goc.py kur [--kuru]   |   py tools/bm_goc.py geri   (`geri` kuru çalışmaz)
"""
from __future__ import annotations

import contextlib
import json
import os
import pathlib
import shutil
import subprocess
import sys

import bm_defter as bd
import bm_depo

ESKI_KILIT_AD = "butce.lock"
DEPO_ADI = "rockstargtavi"
GERI_GUNLUK_AD = "geri-gunluk.json"
ESITLEME_ADLARI = ("onedrive", "dropbox", "google drive", "googledrive", "icloud")


class GocReddi(Exception):
    """Geçiş önkoşulu sağlanmadı; hiçbir şey yazılmadı."""


# --- dikişler (testler yamalar)
def _surec_listesi() -> list[tuple[int, str]]:
    """Bu depodan çalışan diğer Python süreçleri: [(pid, komut satırı)]. Listelenemezse reddeder (kapalı taraf)."""
    kendi = {os.getpid(), os.getppid()}
    try:
        if os.name == "nt":
            komut = ("Get-CimInstance Win32_Process -Filter \"Name like 'py%'\" | "
                     "ForEach-Object { \"$($_.ProcessId)`t$($_.CommandLine)\" }")
            r = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", komut],
                               capture_output=True, text=True, timeout=60, encoding="utf-8", errors="replace")
        else:
            r = subprocess.run(["ps", "-eo", "pid=,args="], capture_output=True, text=True, timeout=60)
        if r.returncode != 0:
            raise OSError(f"çıkış kodu {r.returncode}")
    except (OSError, subprocess.SubprocessError) as e:
        raise GocReddi(f"çalışan süreçler listelenemedi ({type(e).__name__}); geçiş yapılmadı") from e
    kok_yol = pathlib.Path(bd._bm().KOK)
    kok = str(kok_yol).replace("\\", "/").lower()
    bulunan = []
    for satir in r.stdout.splitlines():
        pid_s, _, cmd = satir.strip().partition("\t" if os.name == "nt" else " ")
        if not pid_s.strip().isdigit() or int(pid_s) in kendi:
            continue
        duz = cmd.replace("\\", "/").lower()
        if "python" in duz.split(" ")[0] or duz.startswith("py") or "python" in duz:
            # göreli betik yolu (`python tools/x.py`) depo adını taşımaz: bu depoda varsa o da yazıcı sayılır
            goreli = any(p.endswith(".py") and not os.path.isabs(p) and (kok_yol / p).is_file()
                         for p in (parca.strip("\"'") for parca in cmd.split()))
            if DEPO_ADI in duz or kok in duz or goreli:
                bulunan.append((int(pid_s), cmd.strip()))
    return bulunan


def _esitleme_kokleri() -> list[pathlib.Path]:
    """Bulut eşitleme klasörleri (OneDrive, Dropbox). Var olan kayıt okunamıyorsa reddeder (kapalı taraf)."""
    kokler = [os.environ.get(ad) for ad in ("OneDrive", "OneDriveConsumer", "OneDriveCommercial")]
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\OneDrive\Accounts") as hesaplar:
            for i in range(winreg.QueryInfoKey(hesaplar)[0]):
                with contextlib.suppress(FileNotFoundError), winreg.OpenKey(hesaplar, winreg.EnumKey(hesaplar, i)) as h:
                    kokler.append(winreg.QueryValueEx(h, "UserFolder")[0])
    except (ImportError, FileNotFoundError):
        pass
    except OSError as e:
        raise GocReddi(f"OneDrive eşitleme kayıtları okunamadı ({type(e).__name__}); geçiş yapılmadı") from e
    for ortam in ("APPDATA", "LOCALAPPDATA"):
        bilgi = pathlib.Path(os.environ.get(ortam) or "_yok_") / "Dropbox" / "info.json"
        try:
            for hesap in json.loads(bilgi.read_text(encoding="utf-8")).values():
                kokler.append(hesap.get("path"))
        except FileNotFoundError:
            continue
        except (OSError, ValueError, AttributeError) as e:
            raise GocReddi(f"Dropbox eşitleme kaydı okunamadı ({bilgi}: {type(e).__name__}); geçiş yapılmadı") from e
    return [pathlib.Path(k) for k in kokler if isinstance(k, str) and k.strip()]


def _sabit_surucu_mu(yol) -> bool:
    """Yol yerel sabit diskte mi (ağ, çıkarılabilir ve sanal sürücü değil)."""
    if os.name != "nt":
        return True
    import ctypes

    return ctypes.windll.kernel32.GetDriveTypeW(pathlib.Path(yol).resolve().anchor) == 3


def _icinde(yol: pathlib.Path, kok: pathlib.Path) -> bool:
    a, b = (os.path.normcase(str(pathlib.Path(p).resolve())) for p in (yol, kok))
    return a == b or a.startswith(b.rstrip("\\/") + os.sep)


def _onkosul(vd: pathlib.Path) -> None:
    for parca in pathlib.Path(vd).resolve().parts:
        if parca.lower().startswith(ESITLEME_ADLARI):
            raise GocReddi(f"veri dizini bulut eşitleme klasörü adını taşıyor ({parca}); geçiş yapılmadı")
    for kok in _esitleme_kokleri():
        if _icinde(vd, kok):
            raise GocReddi(f"veri dizini bulut eşitleme klasörünün içinde ({kok}); geçiş yapılmadı")
    if not _sabit_surucu_mu(vd):
        raise GocReddi(f"veri dizini yerel sabit diskte değil ({vd}); geçiş yapılmadı")
    surecler = _surec_listesi()
    if surecler:
        liste = "; ".join(f"PID {pid}: {cmd[:120]}" for pid, cmd in surecler[:10])
        raise GocReddi(f"bu depodan çalışan süreç var, önce durdurun — {liste}")


# --- ithal kuralı ve kurulum parçaları
def _ithal(ham, bugun: str, makine: str) -> tuple[str, dict | None]:
    """Eski v1 defterinden ne alınacağı: (aktarim, aktarilan). Kuşkulu her şey `kapali`dır (bugün hak yok)."""
    if ham is None:
        return "yok", None
    try:
        v = bm_depo.coz_sikica(ham)
    except (bm_depo.DepoBozuk, ValueError, TypeError):
        return "kapali", None
    if not isinstance(v, dict):
        return "kapali", None
    toplam, onc, mak = v.get("toplam"), v.get("oncelikler", {}), v.get("makineler", {})
    gecerli = (bd._gercek_gun(v.get("tarih")) and v["tarih"] <= bugun and v.get("surum") == 1
               and type(v.get("surum")) is int
               and isinstance(toplam, dict) and set(toplam) == set(bd.MODELLER)
               and all(bd._sayac(toplam[m]) for m in bd.MODELLER)
               and isinstance(onc, dict) and set(onc) <= set(bd.KATMANLAR)
               and all(isinstance(k, dict) and set(k) <= set(bd.MODELLER) and all(bd._sayac(x) for x in k.values())
                       for k in onc.values())
               and all(toplam[m] == sum(k.get(m, 0) for k in onc.values()) for m in bd.MODELLER)
               and isinstance(mak, dict) and set(mak) <= {makine}
               and (mak[makine] == toplam if makine in mak else not any(toplam.values())))
    if not gecerli:
        return "kapali", v
    return ("gecerli" if v["tarih"] == bugun else "eski_gun"), v


def _defter_kur(isaret: dict, ham_M: bytes, bugun: str, simdi: float, *, kapali: bool = False) -> dict:
    """İşaretten ilk defter (nesil 1, zincirin başı işaretin özeti)."""
    kapali = kapali or (isaret.get("aktarim") == "kapali" and bd.ist_gun(isaret.get("tasindi_epoch", 0)) == bugun)
    v = bd.bos_defter(bugun, simdi, isaret["makine"], isaret["depo_kimlik"], 1, bd.ozet_al(ham_M),
                      bugun if kapali else None)
    a = isaret.get("aktarilan")
    if isaret.get("aktarim") == "gecerli" and isinstance(a, dict) and a.get("tarih") == bugun:
        for m in bd.MODELLER:
            v["toplam"][m] = a["toplam"][m]
            for k, sayac in a.get("oncelikler", {}).items():
                v["oncelikler"][k][m] = sayac.get(m, 0)
    return v


def _ilk_defter_gecerli(ham_L, ham_M: bytes, makine: str, kimlik: str) -> bool:
    try:
        v = bm_depo.coz_sikica(ham_L)
        bd.sema_denetle(v, makine, kimlik)
    except (bm_depo.DepoBozuk, bd.DefterBozuk, ValueError, TypeError):
        return False
    return v["nesil"] == 1 and v["onceki_ozet"] == bd.ozet_al(ham_M)


def sinif_raporu(ogeler) -> dict:
    """§5.2: düğme açıldığında manifestteki her klibin başlayacağı sınıf (sayı). Yalnız verilen sözlüğe bakar."""
    say: dict = {}
    for e in (ogeler.values() if isinstance(ogeler, dict) else ()):
        onay = e.get("onay") if isinstance(e, dict) else None
        if not isinstance(e, dict) or e.get("tur") != "klip":
            s = "sayılmayan (klip değil ya da bozuk kayıt)"
        elif e.get("otomatik_red") is True:
            s = "SAHIP_GERI_CEKTI"
        elif e.get("youtube"):
            s = "YAYINDA"
        elif not isinstance(onay, dict):
            s = "DEGERLENDIR (eski karar ya da kararsız)"
        elif onay.get("muhur"):
            s = "MUHURLU ONAY (çalışırken HAZIR / ONAY_GEREK / SURESI_DOLDU)"
        elif onay.get("otomatik") is True:
            s = "DEGERLENDIR (otomatik onay)"
        else:
            s = "DEGERLENDIR (elle onay: karar olumluysa yeniden onay ister)"
        say[s] = say.get(s, 0) + 1
    return dict(sorted(say.items()))


def manifest_siniflari(yol) -> dict:
    """Kuru çalıştırmanın sınıf raporu: manifesti katı okur, yazmaz; okunamıyorsa bunu söyler."""
    import klip_manifest
    try:
        return sinif_raporu(klip_manifest.oku(yol).get("ogeler"))
    except bm_depo.DepoBozuk:
        return {"hata": "manifest_okunamadi"}


def kur(veri_dizin, *, simdi=None, kuru=False, denetim=True, manifest=None) -> dict:
    """Tek seferlik geçiş. `kuru`: kilit almaz, yazmaz, yalnız ne yazılacağını bildirir. Yinelenebilir."""
    vd = pathlib.Path(veri_dizin)
    if denetim:
        _onkosul(vd)
    if kuru:
        rapor = _deneme_tanigi(vd, _kur(vd, simdi, True), True)
        if manifest is not None:
            rapor["siniflar"] = manifest_siniflari(manifest)
        return rapor
    b = bd._bm()
    try:
        with b._dosya_kilidi(vd / ESKI_KILIT_AD), bd._kilitli(vd):   # eski yazıcılar da dışarıda kalır
            return _deneme_tanigi(vd, _kur(vd, simdi, False), False)
    except (TimeoutError, bm_depo.KilitAlinamadi) as e:
        raise GocReddi(f"depo kilidi alınamadı ({type(e).__name__}); çalışan süreç olabilir") from e


def _deneme_tanigi(vd: pathlib.Path, rapor: dict, kuru: bool) -> dict:
    """B6 (i): önceden var olan tanıksız deneme deposu ilk tanığını geçişte alır; yoksa A4 onu kapalı tutar."""
    import bm_sonuc
    try:
        if bm_sonuc.ilk_tanik(vd, kuru=kuru):
            rapor["yazilacak"].append(bm_sonuc.IZ_AD)
    except bm_sonuc.DepoKapali as e:
        raise GocReddi(f"deneme deposu kilidi alınamadı ({e.neden}); çalışan süreç olabilir") from e
    return rapor


def _kur(vd: pathlib.Path, simdi, kuru: bool) -> dict:
    simdi = bd.saat() if simdi is None else float(simdi)
    bugun, makine = bd.ist_gun(simdi), bd.makine_adi()
    kimlik = bd.depo_kimligi(vd, makine)
    ham_M, ham_L, ham_Z = (bd._ham(vd / ad) for ad in (bd.ISARET_AD, bd.DEFTER_AD, bd.IZ_AD))
    isaret = bd.isaret_coz(ham_M, makine, kimlik)
    rapor = {"veri_dizin": str(vd), "kuru": kuru, "yazilacak": [], "aktarim": (isaret or {}).get("aktarim")}
    yaz = rapor["yazilacak"].append
    kapat = False
    if isaret is None:
        if ham_L is None and ham_Z is None:
            aktarim, aktarilan = _ithal(ham_M, bugun, makine)          # ilk geçiş
        else:
            aktarim, aktarilan, kapat = "kapali", None, True           # işaret ezilmiş: yeniden çitle, bugünü kapat
        isaret = {"surum": "tasindi", "tarih": None, "toplam": None, "makine": makine, "depo_kimlik": kimlik,
                  "tasindi_epoch": simdi, "aktarim": aktarim, "aktarilan": aktarilan}
        rapor["aktarim"] = aktarim
        yaz(bd.ISARET_AD)
        if not kuru:
            ham_M = bm_depo.yaz_atomik(vd / bd.ISARET_AD, isaret)      # 1. yazma her zaman çittir (L10)
    if ham_Z is not None:
        if not kuru:
            _engel_aktar(vd, simdi)
        return rapor   # geçiş tamam; yeniden çitlemede günü `kapali` işaretin kendisi kapatır (bd._isaret_kapali)
    if ham_L is None or not _ilk_defter_gecerli(ham_L, ham_M or b"", makine, kimlik):
        v = _defter_kur(isaret, ham_M or b"", bugun, simdi, kapali=kapat or ham_L is not None)
        yaz(bd.DEFTER_AD)
        if not kuru:
            ham_L = bm_depo.yaz_atomik(vd / bd.DEFTER_AD, v)           # 2. yazma
    else:
        v = bm_depo.coz_sikica(ham_L)                                  # yarım kalmış geçiş: defter yerinde kalır
    yaz(bd.IZ_AD)
    if not kuru:
        bd._iz_yaz(vd, v, ham_L)                                       # 3. yazma: depo ancak şimdi açılır
        _engel_aktar(vd, simdi)
    return rapor


def _engel_aktar(vd, simdi) -> None:
    """§5: hâlâ etkin `engelli.json` kaydı bir kez olay dosyası olur (yinelenen geçiş ikinci kez aktarmaz)."""
    bd._bm()._bm_engel().eskiyi_aktar(vd, simdi)


def geri(veri_dizin, *, simdi=None, denetim=True) -> dict:
    """Geçişi geri alır: bugünün harcaması v1 `butce.json`'a yazılır, yeni dosyalar `_geri-<epoch>/` altına taşınır."""
    vd = pathlib.Path(veri_dizin)
    if denetim:
        _onkosul(vd)
    if not ((vd / bd.DEFTER_AD).exists() or (vd / bd.IZ_AD).exists()):
        raise GocReddi("bu veri dizininde kurulu defter yok; geri alınacak bir şey yok")
    b = bd._bm()
    try:
        with b._dosya_kilidi(vd / ESKI_KILIT_AD), bd._kilitli(vd):
            simdi = bd.saat() if simdi is None else float(simdi)
            bugun, makine = bd.ist_gun(simdi), bd.makine_adi()
            tavan = b._tavan_pay_ve_tabanlar(None)[0]
            try:
                veri = bd._yukle(vd, simdi, yaz=False)[0].veri
                v1 = {"surum": 1, "tarih": bugun, "tavan": dict(tavan), "toplam": dict(veri["toplam"]),
                      "oncelikler": {k: dict(veri["oncelikler"][k]) for k in bd.KATMANLAR},
                      "makineler": {makine: dict(veri["toplam"])}}
            except bd.DefterBozuk as e:
                # kapalı depo geri alınınca da bugün kapalı kalır: eski kod eksi sayaçlı defteri reddeder,
                # ertesi gün tarih eskidiği için sıfırdan başlar
                v1 = {"surum": 1, "tarih": bugun, "tavan": dict(tavan), "toplam": {m: -1 for m in bd.MODELLER},
                      "oncelikler": {}, "makineler": {}, "kapali_neden": e.neden}
            # Yarıda kalmış `geri` yalnız KENDİ yazdığı v1 ile sürer (günlükteki özet); ilgisiz bir v1 dosyası ezilir.
            ham_M, gunluk = bd._ham(vd / bd.ISARET_AD), bd._coz(bd._ham(vd / GERI_GUNLUK_AD) or b"")
            if (isinstance(gunluk, dict) and gunluk.get("tarih") == bugun and ham_M is not None
                    and gunluk.get("ozet") == bd.ozet_al(ham_M) and isinstance(bd._coz(ham_M), dict)):
                v1 = bd._coz(ham_M)
            else:
                bm_depo.yaz_atomik(vd / GERI_GUNLUK_AD, {"surum": 1, "tarih": bugun, "ozet": bd.ozet_al(bm_depo.kodla(v1))})
                bm_depo.yaz_atomik(vd / bd.ISARET_AD, v1)
                if bd._ham(vd / bd.ISARET_AD) != bm_depo.kodla(v1):
                    raise GocReddi("yazılan butce.json doğrulanamadı; defter yerinde bırakıldı")
            hedef = vd / f"_geri-{int(simdi)}"
            hedef.mkdir(parents=True, exist_ok=True)
            for ad in (bd.DEFTER_AD, bd.IZ_AD, "engeller", GERI_GUNLUK_AD):
                if (vd / ad).exists():
                    shutil.move(str(vd / ad), str(hedef / ad))
            bd.kayit_sifirla()
            return {"tasinan_dizin": str(hedef), "butce": v1}
    except (TimeoutError, bm_depo.KilitAlinamadi) as e:
        raise GocReddi(f"depo kilidi alınamadı ({type(e).__name__}); çalışan süreç olabilir") from e


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("kur", "geri") or set(argv[1:]) - ({"--kuru"} if argv[0] == "kur" else set()):
        print(__doc__.strip().splitlines()[-1])
        return 2
    try:
        vd = bd._bm().veri_dizini(None)
        if argv[0] == "kur":
            import klip_sosyal
            rapor = kur(vd, kuru="--kuru" in argv, manifest=os.environ.get("KLIP_MANIFEST") or klip_sosyal.MANIFEST_YOLU)
        else:
            rapor = geri(vd)
    except GocReddi as e:
        print(f"REDDEDİLDİ: {e}")
        return 1
    print(json.dumps({k: v for k, v in rapor.items() if k != "butce"}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
