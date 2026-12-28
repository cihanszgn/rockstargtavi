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
import re
import subprocess
import tempfile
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


def _git(depo, *arg: str, index=None) -> str:
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}
    if index is not None:
        env["GIT_INDEX_FILE"] = str(index)
    r = subprocess.run(["git", "-C", str(depo), *arg], capture_output=True, text=True, encoding="utf-8",
                       errors="replace", timeout=120, env=env)
    if r.returncode != 0:
        raise GitHatasi(f"git {arg[0]}: {(r.stderr or r.stdout).strip()[-300:]}")
    return r.stdout



class Rezervasyon:
    """One runner, one immutable approval. Only an acknowledged fast-forward grants a write."""
    alanlar = set(("id dil hesap platform bicim sosyal_tur durum asama sahip hesap_kimligi video_sha256 "
                   "ham_sha256 metin_ozeti gizlilik nesil izin panel_komut niyet_zamani zaman kimlik dogrulandi poster ad gorseller sira durdurma").split())

    def __init__(self, depo, komut):
        self.depo = Path(depo)
        self.komut = json.loads(json.dumps(komut))
        self.rev = _git(depo, "rev-parse", "HEAD").strip()
        self.owned = {}

    def onay(self, out, sha):
        rows = [s for s in out.splitlines() if "\t" in s]
        if len(rows) != 1:
            return False
        match = re.fullmatch(r" \t" + re.escape(sha) + r":refs/heads/main\t([a-f0-9]{4,40})\.\.([a-f0-9]{4,40})", rows[0])
        return bool(match and self.rev.startswith(match[1]) and sha.startswith(match[2]) and self.rev != sha)

    def belge(self, yol):
        return json.loads(_git(self.depo, "show", self.rev + ":" + yol))

    def __call__(self, key, rec):
        try:
            return self._yaz(key, rec)
        except Exception:
            return False  # No retry/rebase, backup or provider error in the authorization path.

    def _iptal_surumunu_al(self):
        """Only an unsent terminal write may follow a concurrent queue-only cancellation."""
        from panel import dogrula as dg
        root = self.depo
        _git(root, "fetch", "-q", UZAK, DAL)
        remote = _git(root, "rev-parse", "FETCH_HEAD").strip()
        if remote == self.rev:
            return True
        if (_git(root, "merge-base", self.rev, remote).strip() != self.rev
                or _git(root, "diff", "--name-only", self.rev, remote).splitlines() != [dg.KOMUT]):
            return False
        old = self.belge(dg.KOMUT)["komutlar"]
        new = json.loads(_git(root, "show", remote + ":" + dg.KOMUT))["komutlar"]
        if not isinstance(old, list) or not isinstance(new, list) or new[:-1] != old or not new:
            return False
        cancel = new[-1]
        if (dg.komut_hatasi(cancel) or cancel["tur"] != "komixi_iptal"
                or cancel["hedef"] != self.komut["id"] or cancel["oge"] != self.komut["oge"]
                or any(c["id"] == cancel["id"] for c in old)):
            return False
        _git(root, "merge", "--ff-only", "--quiet", remote)
        self.rev = remote
        return _git(root, "rev-parse", "HEAD").strip() == remote

    def _yaz(self, key, rec):
        from panel import dogrula as dg
        k, root = self.komut, self.depo
        if set(rec) - self.alanlar or _git(root, "rev-parse", "HEAD").strip() != self.rev:
            return False
        if dg.komut_hatasi(k) or "metin" in k or k["tur"] not in dg.ELLE:
            return False
        if "durdurma" in rec:
            if (not k.get("gorseller") or rec["asama"] != "durdu" or rec["durum"] != "gonderilmedi"
                    or rec["durdurma"] not in ("iptal", "denetlenemedi") or key not in self.owned):
                return False
            if rec["durdurma"] == "iptal" and not self._iptal_surumunu_al():
                return False
        queue = self.belge(dg.KOMUT)["komutlar"]
        if [x for x in queue if x.get("id") == k["id"]] != [k]:
            return False
        dg.hedef_dogrula(k, self.belge(dg.AYAR))
        results = self.belge(SONUC)["sonuclar"] if _git(root, "ls-tree", self.rev, "--", SONUC) else {}
        if k["id"] in results or not isinstance(results, dict):
            return False
        ledger = self.belge(DEFTER)
        if ledger != dg.yayin_belge(root, DEFTER):
            return False
        p = rec["platform"]
        images = k.get("gorseller")
        if images:
            if (p != "instagram" or rec["hesap"] != "tr" or "poster" in rec
                    or rec.get("gorseller") != images or rec.get("ad") != k["ad"]
                    or type(rec.get("sira")) is not int):
                return False
        elif {"ad", "gorseller", "sira"} & set(rec):
            return False
        elif p == "instagram":
            if not dg.KESIT_POSTER.fullmatch(rec.get("poster", "")) or rec["poster"] != k.get("poster"):
                return False
        elif "poster" in rec:
            return False
        previous = self.owned.get(key)
        repost = k.get("tekrar", {})
        if (rec["panel_komut"] != k["id"] or rec["id"] != k["oge"] or rec["hesap_kimligi"] != k["hesaplar"][p]
                or rec["gizlilik"] != "public" or rec["nesil"] != repost.get("nesil", 1)
                or rec.get("izin") != repost.get("izin") or not dg.HEX32.fullmatch(rec["sahip"])
                or any(rec.get(a) != k.get(a) for a in ("video_sha256", "metin_ozeti", "ham_sha256"))
                or rec["sosyal_tur"] != "klip" or rec["dil"] != rec["hesap"]
                or not re.fullmatch("[a-z]{2,8}", rec["hesap"]) or not dg.zaman(rec["niyet_zamani"])
                or rec["bicim"] != (k["ad"].removeprefix("instagram_") if images
                                   else {"youtube":"short", "instagram":"reel"}[p])):
            return False
        base = "|".join((rec["id"], rec["hesap"], p, rec["bicim"]))
        if key != (base.replace("|", "@" + k["id"] + "|", 1) if repost or (base in ledger and ledger[base].get("panel_komut") != k["id"]) else base):
            return False
        if ledger.get(key) != previous:
            return False
        state = rec["asama"]
        if images:
            # Each child and the parent need a separate acknowledged fast-forward.
            count = len(images) + int(len(images) > 1)
            before = previous["sira"] if previous else 0
            if rec["sira"] != before + int(state == "gorsel_denendi") or rec["sira"] > count:
                return False
            if state not in {
                None: ("ayrildi",),
                "ayrildi": ("gorsel_denendi", "durdu"),
                "gorsel_denendi": ("kapsayici" if before == count else "gorsel_denendi", "durdu", "belirsiz"),
                "kapsayici": ("yayim_denendi", "durdu", "belirsiz"),
                "yayim_denendi": ("dogrulandi", "belirsiz") + (("durdu",) if "durdurma" in rec else ()),
            }.get(previous and previous["asama"], ()):
                return False
        elif state not in {
            None: ("ayrildi",), "ayrildi": ("yayim_denendi", "kapsayici", "durdu", "belirsiz"),
            "kapsayici": ("yayim_denendi", "durdu", "belirsiz"),
            "yayim_denendi": ("dogrulandi", "belirsiz")
        }.get(previous and previous["asama"], ()):
            return False
        if previous and any(rec.get(a) != v for a,v in previous.items() if a not in ("durum","asama","sira")):
            return False
        if rec["durum"] != {"dogrulandi":"tamam","belirsiz":"elle_bak","durdu":"gonderilmedi"}.get(state,"niyet"):
            return False
        if state == "dogrulandi":
            if (rec["dogrulandi"] is not True or not dg.zaman(rec["zaman"]) or not re.fullmatch(
                    r"[A-Za-z0-9_-]{11}" if p=="youtube" else r"[0-9]{1,30}", rec["kimlik"])):
                return False
        elif {"dogrulandi","zaman","kimlik"} & set(rec):
            return False
        if rec["durum"] == "niyet":
            now = dg.simdi()
            if (not dg.zaman(k["olusturma"]) <= now < dg.zaman(k["son"])
                    or (k.get("zaman") and dg.zaman(k["zaman"]) > now)
                    or any(x.get("hedef") == k["id"] for x in queue)):
                return False
            other = {a:b for a,b in ledger.items() if a not in self.owned}
            dg.yayin_kontrol(k, queue, results, other, yurut=True)
        ledger[key] = rec
        # A rejected candidate must never reach HEAD, the normal index or the checkout.
        # The workflow's final result push may rebase all three onto a newer cancellation.
        with tempfile.TemporaryDirectory() as td:
            index = Path(td) / "index"
            data = Path(td) / "ledger"
            data.write_bytes((json.dumps(ledger, ensure_ascii=False, indent=2)+"\n").encode("utf8"))
            blob = _git(root, "hash-object", "-w", "--no-filters", str(data)).strip()
            _git(root, "read-tree", self.rev, index=index)
            _git(root, "update-index", "--add", "--cacheinfo", "100644", blob, DEFTER, index=index)
            tree = _git(root, "write-tree", index=index).strip()
            new = _git(root, "commit-tree", tree, "-p", self.rev, "-m", "sosyal: panel yayın durumu").strip()
        if _git(root, "rev-parse", new+"^").strip() != self.rev:
            return False
        ref = "refs/heads/main"
        ack = _git(root, "push", "--porcelain", "--force-with-lease="+ref+":"+self.rev, UZAK, new+":"+ref)
        if not self.onay(ack,new) or _git(root,"ls-remote","--refs",UZAK,ref).strip() != new+"\t"+ref:
            return False
        if _git(root, "rev-parse", "HEAD").strip() != self.rev:
            return False
        _git(root, "merge", "--ff-only", "--quiet", new)
        if _git(root, "rev-parse", "HEAD").strip() != new:
            return False
        self.rev = new
        self.owned[key] = dict(rec)
        return True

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


def _etiketli_baglanti(k, e, alan, url):
    import klip_kanit_oku as ko
    tag = e["buyuk"]["baglanti_nesil"]
    niyet = ko.niyet_kimligi(e)
    if type(tag) is not int or type(niyet["onay_nesil"]) is not int or tag != niyet["onay_nesil"]:
        return ("sahipsiz", k, {"url": url, "alan": alan, "onay_nesil": tag, "zaman": _zaman()},
                f"{k}: bağlantı nesli onayla uyuşmuyor, sahipsiz: {url}")
    return ("bagla", k, alan, url, niyet)


def _klip_degisiklikleri(taban, bizim) -> list:
    """Bu kopyanın manifeste yazdıkları: bağlantılar (nesil etiketliyse niyetiyle) ve yeni sahipsiz video notları."""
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
                out.append(_etiketli_baglanti(k, e, alan, e[alan]) if "baglanti_nesil" in b
                           else ("bagla", k, alan, e[alan], None))
        tb = t.get("buyuk") if isinstance(t.get("buyuk"), dict) else {}
        eski = [s.get("url") for s in tb.get("sahipsiz_video") or [] if isinstance(s, dict)]
        out += [("sahipsiz", k, s) for s in b.get("sahipsiz_video") or [] if isinstance(s, dict) and s.get("url") not in eski]
    return out


def _yeniden_uygula(yol: Path, degisiklik: list) -> None:
    """Taze manifeste kilit + rev ile yeniden yazar; onay nesli değiştiyse bağlamaz, sahipsiz not düşer (O2/X2).
    Niyetsiz bağlantı taze manifestteki başka bir bağlantının üstüne yazılmaz; o da sahipsiz olur."""
    import klip_manifest as km
    for d in degisiklik:
        if d[0] == "sahipsiz":
            if not km.sahipsiz_yaz(yol, d[1], d[2]):
                raise GitHatasi(f"{d[1]}: sahipsiz video notu yazilamadi: {d[2].get('url')}")
            if len(d) > 3:
                _hata_notu(d[3])
            continue
        _, k, alan, url, niyet = d
        r = km._bagla(yol, k, alan, url, niyet, yalniz_bos=True)
        if r in ("nesil_degisti", "dolu"):
            if not km.sahipsiz_yaz(yol, k, {"url": url, "onay_nesil": (niyet or {}).get("onay_nesil"),
                                          "medya_sha256": (niyet or {}).get("medya_sha256"), "zaman": _zaman()}):
                raise GitHatasi(f"{k}: sahipsiz video notu yazilamadi: {url}")
            _hata_notu(f"{k}: yükleme sırasında onay nesli değişti; bağlantı yeni onaya yazılmadı, sahipsiz: {url}"
                       if r == "nesil_degisti" else
                       f"{k}: kayıtta başka bir bağlantı var; eski kopyanın bağlantısı üstüne yazılmadı, sahipsiz: {url}")
        elif r is not True:
            raise GitHatasi(f"{k}: baglanti taze manifeste yazilamadi: {url}")


def _zaman() -> str:
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _bilinen(e) -> set:
    """Ana dalın bir kayıt için zaten tuttuğu bütün yükleme adresleri: güncel, önceki nesil ve sahipsiz."""
    e = e if isinstance(e, dict) else {}
    b = e.get("buyuk") if isinstance(e.get("buyuk"), dict) else {}
    gecmis = [s for a in ("eski_baglanti", "sahipsiz_video") if isinstance(b.get(a), list) for s in b[a]]
    return {e[a] for a in ("youtube", "instagram") if e.get(a)} | {s.get("url") for s in gecmis if isinstance(s, dict)}


def _yedek_degisiklikleri(ana, yedek) -> list:
    """F3-01: yedek dalın ana dala göre farkı geçmişe bakmadan çıkar (CI tek commit derinlikli klonla çalışır).
    Ana dalın bir yerde zaten tuttuğu adres yeniden uygulanmaz (F3-04: tekrar rapor yok); nesil etiketi olmayan eski
    bağlantı yalnız kayıtta bağlantı yokken ve onay aynıyken bağlanır, değilse sahipsiz not olur (eski yedek, Opus F2)."""
    a_og = ana["ogeler"]
    out = []
    for k, e in yedek["ogeler"].items():
        if not isinstance(e, dict):
            continue
        # An immutable backup is a whole snapshot, not an instruction to recreate deleted clips.
        # The independent ledger merge below still retains receipts, and the backup ref stays intact.
        if k not in a_og:
            continue
        m = a_og.get(k) if isinstance(a_og.get(k), dict) else {}
        bilinen = _bilinen(m)
        b = e.get("buyuk") if isinstance(e.get("buyuk"), dict) else {}
        for alan in ("youtube", "instagram"):
            url = e.get(alan)
            if not url or url in bilinen:
                continue
            if "baglanti_nesil" in b:
                out.append(_etiketli_baglanti(k, e, alan, url))
            elif not m.get(alan) and m.get("onay") == e.get("onay"):
                out.append(("bagla", k, alan, url, None))
            else:
                out.append(("sahipsiz", k, {"url": url, "alan": alan, "kaynak": "eski_yedek", "zaman": _zaman()},
                            f"{k}: eski yedek kaydındaki bağlantı güncel kayda uymuyor; üstüne yazılmadı, sahipsiz: {url}"))
            bilinen.add(url)
        for s in b.get("sahipsiz_video") or []:
            if isinstance(s, dict) and s.get("url") not in bilinen:
                out.append(("sahipsiz", k, s))
                bilinen.add(s.get("url"))
    return out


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


def _guvenlik_alani(path, after) -> bool:
    """Leaves whose local value always wins a conflict: an approval withdrawal and a hold (nothing uploads by mistake)."""
    return len(path) == 3 and ((path[2] == "onay" and after is _YOK) or (path[2] == "beklet" and after is not _YOK and bool(after)))


def _alanlari_uygula(yol, delta) -> list:
    """Leaf compare-and-swap of the panel edits onto the fresh main manifest. A leaf main changed meanwhile is a
    conflict decided once, never retried: a safety leaf (`_guvenlik_alani`) keeps the local value, any other leaf keeps
    main's value and is returned as `(path, local value, main value)`. A parent main removed is never recreated
    (`_alan_degisiklikleri` only descends where both sides were objects, so a missing parent means main removed it)."""
    import copy
    import klip_manifest as km
    dusen = []
    with km._kilit(yol):
        m = km.oku(yol)
        degisti = False
        for path, before, after in delta:
            obj = m
            for k in path[:-1]:
                if not isinstance(obj.get(k), dict):
                    obj = None
                    break
                obj = obj[k]
            now = obj.get(path[-1], _YOK) if obj is not None else _YOK
            if now == after:
                continue
            if obj is None or (now != before and not _guvenlik_alani(path, after)):
                dusen.append((path, after, now))
                continue
            if after is _YOK:
                obj.pop(path[-1], None)
            else:
                obj[path[-1]] = copy.deepcopy(after)
            degisti = True
        if degisti:
            m["rev"] = m.get("rev", 0) + 1
            km._yaz(Path(yol), m)
    return dusen


def _tasi(wt, asil, panel):
    """The transport proper, run in a private worktree. -> (error, pushed commit, dropped panel leaves)."""
    son, degisiklik, alanlar, dusen = "", None, [], []
    for n in range(len(BEKLEMELER) + 1):
        try:
            _git(wt, "reset", "--hard", asil)
            _git(wt, "fetch", "--quiet", UZAK, DAL)
            taban = _git(wt, "merge-base", "HEAD", "FETCH_HEAD").strip()
            if degisiklik is None:
                once, sonra = _manifest_goster(wt, taban), _manifest_goster(wt, "HEAD")
                degisiklik = _klip_degisiklikleri(once, sonra)
                alanlar = _alan_degisiklikleri(once, sonra) if panel else []
            dusen = []
            if _git(wt, "rev-parse", "FETCH_HEAD").strip() != taban:
                if _git(wt, "diff", "--name-only", taban, "HEAD", "--", KLIP).strip():
                    mesaj = _git(wt, "log", "-1", "--format=%B", "HEAD").strip() or "sosyal: gönderi kaydı"
                    _git(wt, "reset", "--soft", taban)
                    _git(wt, "checkout", taban, "--", KLIP)
                    _git(wt, "commit", "--quiet", "--allow-empty", "-m", mesaj)
                try:
                    _git(wt, "rebase", "--quiet", "FETCH_HEAD")
                except (GitHatasi, subprocess.TimeoutExpired):
                    try:
                        _git(wt, "rebase", "--abort")
                    except (GitHatasi, subprocess.TimeoutExpired):
                        pass
                    raise
                if degisiklik or alanlar:
                    dusen = _alanlari_uygula(wt / KLIP, alanlar)
                    _yeniden_uygula(wt / KLIP, degisiklik)
                    _git(wt, "add", "--", KLIP)
                    _git(wt, "commit", "--quiet", "--amend", "--no-edit", "--allow-empty")
            _degisiklik_dogrula(_manifest_goster(wt, "HEAD"), degisiklik)
            _git(wt, "push", "--quiet", UZAK, f"HEAD:refs/heads/{DAL}")
            return "", _git(wt, "rev-parse", "HEAD").strip(), dusen
        except (GitHatasi, subprocess.TimeoutExpired) as e:
            son = str(e)
            try:
                _git(wt, "rebase", "--abort")
            except (GitHatasi, subprocess.TimeoutExpired):
                pass
            print(f"gönderim denemesi {n + 1} başarısız: {son}", flush=True)
            if n < len(BEKLEMELER):
                time.sleep(BEKLEMELER[n])
    return son or "bilinmeyen hata", None, []


def _yerel_ilerlet(depo, asil, yeni) -> None:
    """Moves the caller's checkout to the pushed commit like the old `pull --rebase` did, keeping unrelated
    uncommitted edits (`reset --keep` refuses rather than overwrite one). Skipped when HEAD moved meanwhile or the
    manifest lock is busy: the push already happened, the next transport re-applies idempotently."""
    import klip_manifest as km
    try:
        with km._kilit(depo / KLIP, 5):
            # reset --keep still resets unrelated index entries. Defer catch-up with staged work.
            if _git(depo, "diff", "--cached", "--name-only", "--no-renames", asil, "--"):
                return
            if _git(depo, "rev-parse", "HEAD").strip() == asil:
                _git(depo, "reset", "--quiet", "--keep", yeni)
    except Exception as e:                               # noqa: BLE001 - pushed; local catch-up is best effort
        print(f"gönderildi; yerel kopya ana dala ilerletilemedi (sonraki gönderim düzeltir): {e}", flush=True)


def _ana_dala_gonder_buyuk(depo, *, panel=False, cakisan=None) -> str:
    """Manifest metin birleştirmesine güvenmez: yerel commit'ler klipler.json taban hâlinde tek commit'e indirilir, taze
    ana dalın üstüne alınır, bu kopyanın bağlantıları kilit içinde nesil denetimiyle yeniden yazılır, zorlamasız itilir.
    All of it happens in a private temporary worktree, so the caller's checkout (the owner's PC, with unrelated
    uncommitted edits) is never reset; after the push the checkout is moved forward with `reset --keep`. A panel leaf
    conflict is decided once (`_alanlari_uygula`); dropped local leaves go to `cakisan` and the original commit is kept
    on `refs/klip-cakisma/<sha>`."""
    import shutil
    depo = Path(depo)
    try:
        asil = _git(depo, "rev-parse", "HEAD").strip()
    except (GitHatasi, subprocess.TimeoutExpired) as e:
        return str(e)
    td = Path(tempfile.mkdtemp(prefix="klip-tasima-"))
    wt = td / "w"
    try:
        try:
            _git(depo, "worktree", "add", "--quiet", "--detach", str(wt), asil)
        except (GitHatasi, subprocess.TimeoutExpired) as e:
            return str(e)
        try:
            son, yeni, dusen = _tasi(wt, asil, panel)
        finally:
            for arg in (("worktree", "remove", "--force", str(wt)), ("worktree", "prune")):
                try:
                    _git(depo, *arg)
                except (GitHatasi, subprocess.TimeoutExpired):
                    pass
    finally:
        shutil.rmtree(td, ignore_errors=True)
    if son:
        return son
    if dusen:
        try:
            _git(depo, "update-ref", f"refs/klip-cakisma/{asil}", asil)
        except (GitHatasi, subprocess.TimeoutExpired) as e:
            print(f"çakışan yerel commit için ref yazılamadı ({asil}): {e}", flush=True)
        print("panel alan çakışması, ana daldaki değer korundu: "
              + ", ".join(".".join(map(str, p[1:])) for p, _a, _n in dusen) + f" (yerel commit {asil})", flush=True)
        if cakisan is not None:
            cakisan.extend(dusen)
    _yerel_ilerlet(depo, asil, yeni)
    return ""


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


def defter_birlestir(ana: dict, yedek: dict, *, buyuk=False) -> bool:
    degisti = False
    for k, v in (yedek or {}).items():
        if not isinstance(v, dict):
            continue
        mevcut = ana.get(k)
        if isinstance(mevcut, dict) and (mevcut.get("sahip") or v.get("sahip")) and mevcut.get("sahip") != v.get("sahip"):
            continue
        vn = v.get("onay_nesil", 0) if buyuk else 0
        mn = mevcut.get("onay_nesil", 0) if buyuk and isinstance(mevcut, dict) else 0
        if not isinstance(mevcut, dict) or (isinstance(vn, int) and isinstance(mn, int) and vn > mn) or (
                vn == mn and GUC.get(v.get("durum"), 0) > GUC.get(mevcut.get("durum"), 0)):
            ana[k] = v
            degisti = True
        elif buyuk and isinstance(mevcut,dict) and mevcut.get("temizlik_adayi") is True and v.get("temizlik_adayi") is True:
            # A receipt arriving after a completed ledger save is evidence, not a new upload.
            # Only same immutable identity (no generation or account change) can enrich it.
            fields=("id","kimlik","url","durum","gizli","platform","bicim","medya_sha256","onay_nesil","hesap","sosyal_tur")
            q=v.get("temizlik_kaniti")
            if (mevcut.get("durum")=="tamam" and not mevcut.get("temizlik_kaniti")
                    and all(mevcut.get(f)==v.get(f) for f in fields) and isinstance(q,dict)
                    and q.get("source")=="youtube.videos.list" and q.get("privacy")=="private" and q.get("upload_status")=="processed"
                    and q.get("id")==v.get("id") and q.get("video_id")==v.get("kimlik")
                    and q.get("media_sha256")==v.get("medya_sha256") and q.get("generation")==v.get("onay_nesil")
                    and q.get("account")==v.get("hesap") and isinstance(q.get("channel_id"),str)
                    and re.fullmatch(r"UC[A-Za-z0-9_-]+",q["channel_id"])):
                ana[k]={**mevcut,"temizlik_kaniti":dict(q)}
                degisti=True
    return degisti


def _sira(x) -> int:
    """Yalnız pozitif tam sayı sıradır; bozuk değer (None, "5", True, eksi) 0 sayılır, kayıt yine taşınır."""
    return x if type(x) is int and x > 0 else 0


def sonuc_birlestir(ana: dict, yedek: dict) -> bool:
    degisti = False
    yedek = yedek if isinstance(yedek, dict) else {}
    a = ana.setdefault("sonuclar", {})
    if not isinstance(a, dict):
        return False  # ana defter bozuk: dokunma, okuyan taraf kapalı kalır (çift işlem riski)
    y = yedek.get("sonuclar") if isinstance(yedek.get("sonuclar"), dict) else {}
    son = max([_sira(yedek.get("son_sira"))] + [_sira(v.get("sira")) for v in (*y.values(), *a.values())
                                                 if isinstance(v, dict)])
    if son > _sira(ana.get("son_sira")) or (son and type(ana.get("son_sira")) is not int):
        ana["son_sira"] = son
        degisti = True
    kota = yedek.get("yayin_kota") if isinstance(yedek.get("yayin_kota"), dict) else {}
    for gun, paylar in kota.items():
        if not isinstance(paylar, dict):
            continue
        hepsi = ana.setdefault("yayin_kota", {})
        mevcut = hepsi.setdefault(gun, {}) if isinstance(hepsi, dict) else None
        if not isinstance(mevcut, dict):
            continue  # bozuk kota kaydı olduğu gibi kalır; ayırma tarafı onu kapalı sayar
        for kimlik, birim in paylar.items():
            if kimlik not in mevcut:
                mevcut[kimlik] = birim
                degisti = True
    for k, v in y.items():
        if k not in a or (isinstance(a[k], dict) and a[k].get("durum") == "isleniyor"
                          and isinstance(v, dict) and v.get("durum") in ("tamam", "kismi", "elle_bak")
                          and isinstance(v.get("hedefler"), dict)):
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
                once = (depo / KLIP).read_bytes()
                try:
                    ana = json.loads(once)
                    if not isinstance(ana, dict) or not isinstance(ana.get("ogeler"), dict):
                        raise ValueError("manifest shape")
                except ValueError as e:
                    raise GitHatasi(f"{KLIP}: manifest okunamadi: {e}") from e
                delta = _yedek_degisiklikleri(ana, _manifest_goster(depo, "FETCH_HEAD"))
                _yeniden_uygula(depo / KLIP, delta)
                k_degisti |= (depo / KLIP).read_bytes() != once
            y = _goster(depo, "FETCH_HEAD", DEFTER)
            if not isinstance(y, dict):
                raise GitHatasi(f"{ref} içinde defter okunamadı")
            d_degisti |= defter_birlestir(defter, y, buyuk=buyuk)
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
