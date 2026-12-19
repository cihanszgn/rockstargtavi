"""Denetim kaydı: panelden yapılan her yazma girişimi (kim, ne, ne zaman, hangi commit, sonuç).

Kayıt panel.db içinde ayrı bir tabloda durur. Geri alma yalnız bir dosyanın panelden yapılmış SON
başarılı değişikliğine uygulanır (kendisi geri alma olmayan ve daha önce geri alınmamış olan).
Ayrıca yazma hız sınırı burada tutulur (oturum başına ve toplam).
"""
from __future__ import annotations

import json
import sqlite3
import threading
import time
from collections import deque
from datetime import datetime, timezone
from pathlib import Path

from . import dogrula

OTURUM_SINIR = (20, 600)      # 10 dakikada 20 yazma (oturum başına)
TOPLAM_SINIR = (60, 600)      # 10 dakikada 60 yazma (bütün oturumlar)
SAKLAMA_GUN = 365

EYLEM_AD = {"yayin": "YouTube düzenlemesi", "ayar": "Ayar değişikliği", "kaynak": "Kaynak değişikliği", "sira": "Sıra düzeltmesi",
            "paylas": "Şimdi paylaş komutu", "geri_al": "Geri alma"}
DURUM_AD = {"bekliyor": ("Yazıcı bekleniyor", "notr"), "tamam": ("Kaydedildi", "iyi"),
            "degisiklik_yok": ("Değişiklik yoktu", "notr"), "cakisma": ("Çakışma: kaydedilmedi", "uyari"),
            "red": ("Reddedildi", "kotu"), "hata": ("Gönderilemedi", "kotu"), "kapali": ("Yazma kapalıydı", "kotu")}


def _yayin_ozeti(eylem, komut):
    tur = komut.get("tur") if isinstance(komut, dict) else None
    if tur == "yayin_geri_al":
        return "YouTube düzenlemesini geri al"
    if eylem == "yayin" or tur == "yayin_guncelle":
        return "YouTube düzenlemesi"
    return ""


class Denetim:
    def __init__(self, veri: Path):
        self.yol = veri / "panel.db"
        self._kilit = threading.Lock()
        self._oturum: dict[str, deque] = {}
        self._toplam: deque = deque()
        with self._baglan() as b:
            b.execute("""CREATE TABLE IF NOT EXISTS denetim (
                id TEXT PRIMARY KEY, zaman TEXT NOT NULL, kim TEXT NOT NULL, ip TEXT NOT NULL,
                eylem TEXT NOT NULL, dosya TEXT NOT NULL, ozet TEXT NOT NULL, yamalar TEXT,
                durum TEXT NOT NULL, mesaj TEXT NOT NULL DEFAULT '', commit_sha TEXT NOT NULL DEFAULT '',
                geri_alinan TEXT NOT NULL DEFAULT '', geri_alan TEXT NOT NULL DEFAULT '')""")
            b.execute("CREATE INDEX IF NOT EXISTS denetim_zaman ON denetim(zaman)")
            esik = dogrula.iso(datetime.fromtimestamp(time.time() - SAKLAMA_GUN * 86400, timezone.utc))
            b.execute("DELETE FROM denetim WHERE zaman < ?", (esik,))

    def _baglan(self):
        b = sqlite3.connect(self.yol, timeout=10, isolation_level=None)
        b.row_factory = sqlite3.Row
        return _Kapat(b)

    # ---------------------------------------------------------------- hız sınırı
    def sinir_bekle(self, oturum: str) -> int:
        """0 = yazabilir; değilse kaç saniye sonra."""
        simdi = time.monotonic()
        with self._kilit:
            d = self._oturum.setdefault(oturum, deque())
            for q, (n, sure) in ((d, OTURUM_SINIR), (self._toplam, TOPLAM_SINIR)):
                while q and q[0] < simdi - sure:
                    q.popleft()
                if len(q) >= n:
                    return int(q[0] + sure - simdi) + 1
            d.append(simdi)
            self._toplam.append(simdi)
            if len(self._oturum) > 200:
                for k in [k for k, v in self._oturum.items() if not v]:
                    self._oturum.pop(k, None)
            return 0

    # ---------------------------------------------------------------- kayıt
    def ekle(self, istek: dict, *, ip: str, eylem: str, ozet: str, durum: str = "bekliyor", mesaj: str = "",
             geri_alinan: str = ""):
        veri = istek.get("yamalar") if istek["tur"] == "yama" else istek.get("komut")
        guvenli = _yayin_ozeti(eylem, veri)
        if guvenli:
            eylem, ozet, mesaj, veri = "yayin", guvenli, "", {"tur": veri.get("tur")} if isinstance(veri, dict) else None
        with self._baglan() as b:
            b.execute("INSERT OR IGNORE INTO denetim (id, zaman, kim, ip, eylem, dosya, ozet, yamalar, durum, mesaj, geri_alinan)"
                      " VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                      (istek["id"], istek["olusturma"], istek["kim"], ip[:64], eylem, istek["dosya"], ozet[:300],
                       json.dumps(veri, ensure_ascii=False),
                       durum, mesaj[:300], geri_alinan))

    def sonuclandir(self, kimlik: str, sonuc: dict):
        durum = sonuc.get("durum") if sonuc.get("durum") in DURUM_AD else "hata"
        with self._baglan() as b:
            b.execute("UPDATE denetim SET durum=?, mesaj=CASE WHEN eylem='yayin' THEN '' ELSE ? END, commit_sha=? WHERE id=?",
                      (durum, str(sonuc.get("mesaj") or "")[:300], str(sonuc.get("commit") or "")[:40], kimlik))
            if durum == "tamam":
                r = b.execute("SELECT geri_alinan FROM denetim WHERE id=?", (kimlik,)).fetchone()
                if r and r["geri_alinan"]:
                    b.execute("UPDATE denetim SET geri_alan=? WHERE id=?", (kimlik, r["geri_alinan"]))

    def bekleyenler(self) -> list[str]:
        with self._baglan() as b:
            return [r["id"] for r in b.execute("SELECT id FROM denetim WHERE durum='bekliyor' ORDER BY zaman DESC LIMIT 50")]

    def bul(self, kimlik: str) -> dict | None:
        with self._baglan() as b:
            r = b.execute("SELECT * FROM denetim WHERE id=?", (kimlik,)).fetchone()
        return _sozluk(r) if r else None

    def liste(self, sinir: int = 100, dosya: str = "") -> list[dict]:
        with self._baglan() as b:
            if dosya:
                rows = b.execute("SELECT * FROM denetim WHERE dosya=? ORDER BY zaman DESC, rowid DESC LIMIT ?", (dosya, sinir))
            else:
                rows = b.execute("SELECT * FROM denetim ORDER BY zaman DESC, rowid DESC LIMIT ?", (sinir,))
            out = [_sozluk(r) for r in rows]
        geri = {d: self.geri_alinabilir(d) for d in dogrula.DOSYALAR}
        for o in out:
            g = geri.get(o["dosya"])
            o["geri_alinabilir"] = bool(g and g["id"] == o["id"])
        return out

    def geri_alinabilir(self, dosya: str) -> dict | None:
        """Bu dosyanın panelden yapılmış son başarılı değişikliği (geri alınabiliyorsa)."""
        if not dogrula.DOSYALAR.get(dosya):
            return None
        with self._baglan() as b:
            r = b.execute("SELECT * FROM denetim WHERE dosya=? AND durum='tamam' AND geri_alinan='' "
                          "ORDER BY zaman DESC, rowid DESC LIMIT 1", (dosya,)).fetchone()
        if not r or r["geri_alan"] or not r["commit_sha"]:
            return None
        return _sozluk(r)


class _Kapat:
    def __init__(self, b):
        self.b = b

    def __enter__(self):
        return self.b

    def __exit__(self, *a):
        self.b.close()


def _sozluk(r) -> dict:
    d = dict(r)
    try:
        d["yamalar"] = json.loads(d.get("yamalar") or "null")
    except ValueError:
        d["yamalar"] = None
    guvenli = _yayin_ozeti(d["eylem"], d["yamalar"])
    if guvenli:
        d.update(eylem="yayin", ozet=guvenli, mesaj="", yamalar=None)
    d["zaman_dt"] = dogrula.zaman(d["zaman"])
    d["eylem_ad"] = EYLEM_AD.get(d["eylem"], d["eylem"])
    d["durum_ad"], d["durum_sinif"] = DURUM_AD.get(d["durum"], (d["durum"], "notr"))
    return d
