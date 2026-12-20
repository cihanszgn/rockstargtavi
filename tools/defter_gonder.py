"""Gönderi defterini depoya güvenle yazar (DA #3).

Sorun: eski adım `for i in 1 2 3; do git pull --rebase && git push && break; sleep 5; done` üç gönderim de
başarısız olsa 0 ile bitiyordu. Yükleme yapılmış ama `sosyal/gonderilenler.json` depoya girmemiş olabiliyordu;
sonraki tur temiz kopyadan başladığı için kaydı görmüyor ve aynı öğeyi yeniden yükleyebiliyordu.

  gonder <depo> <tur_kimligi>
      Yerel commit'i ana dala artan beklemeyle en çok 6 kez gönderir. Hepsi başarısızsa commit'i
      `sosyal-defter-bekleyen/<tur_kimligi>` dalına koyar (kayıt kaybolmaz), GitHub'a hata notu yazar ve 1 ile
      biter: adım KIRMIZI olur.
  uzlas <depo>
      Paylaşımdan ÖNCE çalışır. Bekleyen yedek dal varsa içindeki defter kayıtlarını ana dala katar (güçlü durum
      korunur: tamam > elle_bak > niyet) ve gönderir. Böylece belirsiz öğe yeniden yüklenmez. Yedek dal varken
      okunamaz ya da katılamazsa 1 ile biter: o tur hiçbir şey yayınlamaz (çift paylaşım, kaçan bir turdan kötüdür).
      Yedek dal yoksa hiçbir şey yapmaz (normal paylaşım geçici ağ hatasında da durmaz).

Yedek dallar silinmez; uzlaştırma etkisizdir (aynı kaydı ikinci kez katmak bir şey değiştirmez).
Yalnız standart kitaplık.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

UZAK, DAL = "origin", "main"
YEDEK_ON = "sosyal-defter-bekleyen/"
DEFTER = "sosyal/gonderilenler.json"
SONUC = "sosyal/panel-komut-sonuc.json"
KLIP = "data/klipler.json"
BEKLEMELER = (5, 10, 20, 30, 45)            # 6 deneme, toplam ~2 dk
GUC = {"tamam": 3, "elle_bak": 2, "niyet": 1}


class GitHatasi(RuntimeError):
    pass


def _git(depo, *arg: str) -> str:
    r = subprocess.run(["git", "-C", str(depo), *arg], capture_output=True, text=True, encoding="utf-8",
                       errors="replace", timeout=120, env={**os.environ, "GIT_TERMINAL_PROMPT": "0"})
    if r.returncode != 0:
        raise GitHatasi(f"git {arg[0]}: {(r.stderr or r.stdout).strip()[-300:]}")
    return r.stdout


def _hata_notu(metin: str) -> None:
    print(f"::error title=Gönderi kaydı::{metin}", flush=True)


def _ana_dala_gonder(depo) -> str:
    """Başarılıysa boş metin, değilse son hata."""
    son = ""
    for n in range(len(BEKLEMELER) + 1):
        try:
            try:
                _git(depo, "pull", "--rebase", "--quiet", UZAK, DAL)
            except GitHatasi:
                try:
                    _git(depo, "rebase", "--abort")
                except GitHatasi:
                    pass
                raise
            _git(depo, "push", "--quiet", UZAK, f"HEAD:refs/heads/{DAL}")
            return ""
        except (GitHatasi, subprocess.TimeoutExpired) as e:
            son = str(e)
            print(f"gönderim denemesi {n + 1} başarısız: {son}", flush=True)
            if n < len(BEKLEMELER):
                time.sleep(BEKLEMELER[n])
    return son or "bilinmeyen hata"


def _buyuk_tasiyici(depo) -> bool:
    """A/E-10: anahtar açık ya da belirsizse manifest bağlantıları anlamsal yoldan gider; yalnız geçerli kapalı eski yol."""
    try:
        import klip_sosyal as ks
    except Exception:                                    # anahtar okunamıyor: güvenli yol
        return True
    b = ks.buyuk_ayar(Path(depo) / "sosyal" / "ayarlar.json")
    return b is None or ks._buyuk_mod(b)


def _klip_degisiklikleri(taban, bizim) -> list:
    """Bu kopyanın manifeste yazdıkları: bağlantılar (nesil etiketliyse niyetiyle) ve yeni sahipsiz video notları."""
    import klip_kanit_oku as ko
    t_og = (taban or {}).get("ogeler") if isinstance(taban, dict) else {}
    t_og = t_og if isinstance(t_og, dict) else {}
    out = []
    for k, e in (((bizim or {}).get("ogeler") or {}) if isinstance(bizim, dict) else {}).items():
        if not isinstance(e, dict):
            continue
        t = t_og.get(k) if isinstance(t_og.get(k), dict) else {}
        b = e.get("buyuk") if isinstance(e.get("buyuk"), dict) else {}
        for alan in ("youtube", "instagram"):
            if e.get(alan) and e.get(alan) != t.get(alan):
                out.append(("bagla", k, alan, e[alan], ko.niyet_kimligi(e) if b.get("baglanti_nesil") is not None else None))
        tb = t.get("buyuk") if isinstance(t.get("buyuk"), dict) else {}
        eski = [s.get("url") for s in tb.get("sahipsiz_video") or [] if isinstance(s, dict)]
        out += [("sahipsiz", k, s) for s in b.get("sahipsiz_video") or [] if isinstance(s, dict) and s.get("url") not in eski]
    return out


def _yeniden_uygula(yol: Path, degisiklik: list) -> None:
    """Taze manifeste kilit + rev ile yeniden yazar; onay nesli değiştiyse bağlamaz, sahipsiz not düşer (O2/X2)."""
    import klip_manifest as km
    from datetime import datetime, timezone
    for d in degisiklik:
        if d[0] == "sahipsiz":
            if not km.sahipsiz_yaz(yol, d[1], d[2]):
                raise GitHatasi(f"{d[1]}: sahipsiz video notu yazilamadi: {d[2].get('url')}")
            continue
        _, k, alan, url, niyet = d
        r = km._bagla(yol, k, alan, url, niyet)
        if r == "nesil_degisti":
            if not km.sahipsiz_yaz(yol, k, {"url": url, "onay_nesil": niyet.get("onay_nesil"), "medya_sha256": niyet.get("medya_sha256"),
                                          "zaman": datetime.now(timezone.utc).isoformat(timespec="seconds")}):
                raise GitHatasi(f"{k}: sahipsiz video notu yazilamadi: {url}")
            _hata_notu(f"{k}: yükleme sırasında onay nesli değişti; bağlantı yeni onaya yazılmadı, sahipsiz: {url}")
        elif r is not True:
            raise GitHatasi(f"{k}: baglanti taze manifeste yazilamadi: {url}")


_YOK = object()


def _alan_degisiklikleri(taban, bizim):
    """Panel edits: leaf-level compare-and-swap, excluding upload receipts handled by the intent-aware writer."""
    out = []
    def walk(a, b, path):
        if path == ("rev",):
            return
        if len(path) >= 3 and path[:1] == ("ogeler",):
            if path[2:] in (("buyuk", "baglanti_nesil"), ("buyuk", "sahipsiz_video")):
                return
            if path[2:] in (("youtube",), ("instagram",)) and b is not _YOK and b:
                return
        if isinstance(a, dict) and isinstance(b, dict):
            for k in sorted(a.keys() | b.keys()):
                walk(a.get(k, _YOK), b.get(k, _YOK), path + (k,))
        elif a != b:
            out.append((path, a, b))
    walk(taban, bizim, ())
    return out


def _alanlari_uygula(yol, delta):
    import copy
    import klip_manifest as km
    with km._kilit(yol):
        m = km.oku(yol)
        for path, before, after in delta:
            obj = m
            for k in path[:-1]:
                if k not in obj:
                    obj[k] = {}
                if not isinstance(obj[k], dict):
                    raise GitHatasi(f"panel field conflict: {path}")
                obj = obj[k]
            now = obj.get(path[-1], _YOK)
            if now != before and now != after:
                raise GitHatasi(f"panel field conflict: {path}")
            if after is _YOK:
                obj.pop(path[-1], None)
            else:
                obj[path[-1]] = copy.deepcopy(after)
        if delta:
            m["rev"] = m.get("rev", 0) + 1
            km._yaz(Path(yol), m)


def _ana_dala_gonder_buyuk(depo, *, panel=False) -> str:
    """Manifest metin birleştirmesine güvenmez: yerel commit'ler klipler.json taban hâlinde tek commit'e indirilir, taze
    ana dalın üstüne alınır, bu kopyanın bağlantıları kilit içinde nesil denetimiyle yeniden yazılır, zorlamasız itilir."""
    son, degisiklik, alanlar = "", None, []
    try:
        if _git(depo, "status", "--porcelain", "--untracked-files=no").strip():
            return "tracked working tree changes must be committed before transport"
        asil = _git(depo, "rev-parse", "HEAD").strip()
    except (GitHatasi, subprocess.TimeoutExpired) as e:
        return str(e)
    for n in range(len(BEKLEMELER) + 1):
        try:
            _git(depo, "reset", "--hard", asil)
            _git(depo, "fetch", "--quiet", UZAK, DAL)
            taban = _git(depo, "merge-base", "HEAD", "FETCH_HEAD").strip()
            if degisiklik is None:
                once, sonra = _manifest_goster(depo, taban), _manifest_goster(depo, "HEAD")
                degisiklik = _klip_degisiklikleri(once, sonra)
                alanlar = _alan_degisiklikleri(once, sonra) if panel else []
            if _git(depo, "rev-parse", "FETCH_HEAD").strip() != taban:
                if _git(depo, "diff", "--name-only", taban, "HEAD", "--", KLIP).strip():
                    mesaj = _git(depo, "log", "-1", "--format=%B", "HEAD").strip() or "sosyal: gönderi kaydı"
                    _git(depo, "reset", "--soft", taban)
                    _git(depo, "checkout", taban, "--", KLIP)
                    _git(depo, "commit", "--quiet", "--allow-empty", "-m", mesaj)
                try:
                    _git(depo, "rebase", "--quiet", "FETCH_HEAD")
                except (GitHatasi, subprocess.TimeoutExpired):
                    try:
                        _git(depo, "rebase", "--abort")
                    except (GitHatasi, subprocess.TimeoutExpired):
                        pass
                    raise
                if degisiklik or alanlar:
                    _alanlari_uygula(depo / KLIP, alanlar)
                    _yeniden_uygula(depo / KLIP, degisiklik)
                    _git(depo, "add", "--", KLIP)
                    _git(depo, "commit", "--quiet", "--amend", "--no-edit", "--allow-empty")
            _degisiklik_dogrula(_manifest_goster(depo, "HEAD"), degisiklik)
            _git(depo, "push", "--quiet", UZAK, f"HEAD:refs/heads/{DAL}")
            return ""
        except (GitHatasi, subprocess.TimeoutExpired) as e:
            son = str(e)
            try:
                _git(depo, "rebase", "--abort")
            except (GitHatasi, subprocess.TimeoutExpired):
                pass
            try:
                _git(depo, "reset", "--hard", asil)
            except (GitHatasi, subprocess.TimeoutExpired) as restore:
                return f"{son} | original commit restore failed: {restore}"
            print(f"gönderim denemesi {n + 1} başarısız: {son}", flush=True)
            if n < len(BEKLEMELER):
                time.sleep(BEKLEMELER[n])
    return son or "bilinmeyen hata"


def gonder(depo, tur_kimligi: str) -> int:
    depo = Path(depo)
    buyuk = _buyuk_tasiyici(depo)
    try:
        yedek_oid = _git(depo, "rev-parse", "HEAD").strip() if buyuk else "HEAD"
    except (GitHatasi, subprocess.TimeoutExpired) as e:
        _hata_notu(str(e))
        return 1
    son = _ana_dala_gonder_buyuk(depo) if buyuk else _ana_dala_gonder(depo)
    if not son:
        print("Gönderi kaydı depoya yazıldı.")
        return 0
    dal = YEDEK_ON + "".join(c for c in str(tur_kimligi) if c.isalnum() or c in "-_")[:60]
    yedeklendi = False
    for n in range(3):
        try:
            _git(depo, "push", "--quiet", UZAK, f"{yedek_oid}:refs/heads/{dal}")   # immutable original upload receipt
            yedeklendi = True
            break
        except (GitHatasi, subprocess.TimeoutExpired) as e:
            son = f"{son} | yedek dal: {e}"
            time.sleep(BEKLEMELER[n])
    if yedeklendi:
        _hata_notu(f"Gönderi kaydı ana dala yazılamadı; '{dal}' dalına konuldu. Sonraki tur paylaşımdan önce bu "
                   f"kaydı ana dala katacak, aynı öğe yeniden yüklenmeyecek. Son hata: {son[-200:]}")
    else:
        _hata_notu("Gönderi kaydı ne ana dala ne yedek dala yazılabildi. Bu turun 'gonderi-kaydi' eki indirilip "
                   "sosyal/gonderilenler.json elle birleştirilmeli; o zamana dek yeni yüklemeler çift olabilir. "
                   f"Son hata: {son[-200:]}")
    return 1


def defter_birlestir(ana: dict, yedek: dict) -> bool:
    degisti = False
    for k, v in (yedek or {}).items():
        if not isinstance(v, dict):
            continue
        mevcut = ana.get(k)
        vn = v.get("onay_nesil", 0)
        mn = mevcut.get("onay_nesil", 0) if isinstance(mevcut, dict) else 0
        if not isinstance(mevcut, dict) or (isinstance(vn, int) and isinstance(mn, int) and vn > mn) or (
                vn == mn and GUC.get(v.get("durum"), 0) > GUC.get(mevcut.get("durum"), 0)):
            ana[k] = v
            degisti = True
    return degisti


def sonuc_birlestir(ana: dict, yedek: dict) -> bool:
    degisti = False
    a, y = ana.setdefault("sonuclar", {}), (yedek or {}).get("sonuclar") or {}
    for k, v in y.items():
        if k not in a:
            a[k] = v
            degisti = True
    return degisti


def _oku(yol: Path, bos):
    try:
        return json.loads(yol.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return bos


def _goster(depo, ref: str, dosya: str):
    try:
        return json.loads(_git(depo, "show", f"{ref}:{dosya}"))
    except (GitHatasi, ValueError):
        return None


def _manifest_goster(depo, ref):
    try:
        m = json.loads(_git(depo, "show", f"{ref}:{KLIP}"))
        if not isinstance(m, dict) or not isinstance(m.get("ogeler"), dict):
            raise ValueError("manifest shape")
        return m
    except (ValueError, TypeError) as e:
        raise GitHatasi(f"{ref}: manifest okunamadi: {e}") from e


def _degisiklik_dogrula(manifest, degisiklik):
    for d in degisiklik:
        e = manifest["ogeler"].get(d[1]) or {}
        notes = (e.get("buyuk") or {}).get("sahipsiz_video") or []
        url = d[2].get("url") if d[0] == "sahipsiz" else d[3]
        if any(n.get("url") == url for n in notes):
            continue
        if d[0] == "bagla" and e.get(d[2]) == url:
            import klip_kanit_oku as ko
            if d[4] is None or ko.niyet_kimligi(e) == d[4]:
                continue
        raise GitHatasi(f"{d[1]}: committed manifest lost upload receipt: {url}")


def uzlas(depo) -> int:
    depo = Path(depo)
    buyuk = _buyuk_tasiyici(depo)
    try:
        dallar = [s.split("\t", 1)[1] for s in _git(depo, "ls-remote", "--heads", UZAK, f"refs/heads/{YEDEK_ON}*")
                  .splitlines() if "\t" in s]
    except (GitHatasi, subprocess.TimeoutExpired) as e:
        _hata_notu(f"Bekleyen gönderi kaydı denetlenemedi; çift paylaşım riski yüzünden bu tur yayın yapmıyor: {e}")
        return 1
    if not dallar:
        return 0
    defter_yol, sonuc_yol = depo / DEFTER, depo / SONUC
    defter, sonuc = _oku(defter_yol, {}), _oku(sonuc_yol, None)
    d_degisti = s_degisti = k_degisti = False
    try:
        for ref in dallar:
            _git(depo, "fetch", "--quiet", UZAK, ref)
            if buyuk:
                taban = _git(depo, "merge-base", "HEAD", "FETCH_HEAD").strip()
                delta = _klip_degisiklikleri(_manifest_goster(depo, taban), _manifest_goster(depo, "FETCH_HEAD"))
                once = (depo / KLIP).read_bytes()
                _yeniden_uygula(depo / KLIP, delta)
                k_degisti |= (depo / KLIP).read_bytes() != once
            y = _goster(depo, "FETCH_HEAD", DEFTER)
            if not isinstance(y, dict):
                raise GitHatasi(f"{ref} içinde defter okunamadı")
            d_degisti |= defter_birlestir(defter, y)
            ys = _goster(depo, "FETCH_HEAD", SONUC)
            if isinstance(sonuc, dict) and isinstance(ys, dict):
                s_degisti |= sonuc_birlestir(sonuc, ys)
    except (GitHatasi, subprocess.TimeoutExpired) as e:
        _hata_notu(f"Bekleyen gönderi kaydı ana dala katılamadı; çift paylaşım riski yüzünden bu tur yayın yapmıyor: {e}")
        return 1
    if not (d_degisti or s_degisti or k_degisti):
        print(f"Bekleyen {len(dallar)} yedek kayıt zaten ana dalda.")
        return 0
    if d_degisti:
        defter_yol.write_text(json.dumps(defter, ensure_ascii=False, indent=1, sort_keys=True) + "\n",
                              encoding="utf-8", newline="\n")
    if s_degisti:
        sonuc_yol.write_text(json.dumps(sonuc, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
    try:
        _git(depo, "add", "--", DEFTER, *( [SONUC] if s_degisti else []), *([KLIP] if k_degisti else []))
        _git(depo, "commit", "--quiet", "-m", "sosyal: bekleyen gönderi kaydı ana dala katıldı")
    except GitHatasi as e:
        _hata_notu(f"Uzlaştırma commit'i yapılamadı: {e}")
        return 1
    son = _ana_dala_gonder_buyuk(depo) if buyuk else _ana_dala_gonder(depo)
    if son:
        _hata_notu(f"Uzlaştırılan gönderi kaydı ana dala yazılamadı; bu tur yayın yapmıyor: {son[-200:]}")
        return 1
    print(f"Bekleyen gönderi kaydı ana dala katıldı ({', '.join(dallar)}).")
    return 0


def main(argv=None) -> int:
    a = list(sys.argv[1:] if argv is None else argv)
    if len(a) == 3 and a[0] == "gonder":
        return gonder(a[1], a[2])
    if len(a) == 2 and a[0] == "uzlas":
        return uzlas(a[1])
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
