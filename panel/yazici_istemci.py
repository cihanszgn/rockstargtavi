"""Konteyner tarafı: yazma isteğini yazıcının klasör kuyruğuna bırakır, sonucu bekler.

Konteyner depoya yazamaz ve git çalıştırmaz. Yalnız `<kuyruk>/istek/<id>.json` dosyası bırakır;
sunucudaki ayrı kullanıcılı yazıcı (panel/yazici.py) isteği doğrular, commit'ler, gönderir ve
`<kuyruk>/sonuc/<id>.json` yazar. Kuyruk yoksa ya da yazıcı 3 dakikadır ses vermiyorsa yazma kapalıdır.
"""
from __future__ import annotations

import contextlib
import json
import os
import secrets
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import dogrula

CANLI_SN = 180


class KuyrugaBirakilmadi(OSError):
    """The attempt failed while preparing its private file, before queue publication."""


class Istemci:
    def __init__(self, klasor: Path | None):
        self.klasor = klasor

    def durum(self) -> tuple[bool, str]:
        """(yazma açık mı, açıklama)."""
        if not self.klasor:
            return False, "Yazma kapalı: bu kurulumda yazıcı bağlı değil."
        d = self.bilgi()
        if not d:
            return False, "Yazma kapalı: yazıcı servisi henüz çalışmadı ya da okunamıyor."
        z = dogrula.zaman(d.get("zaman"))
        if not z or datetime.now(timezone.utc) - z > timedelta(seconds=CANLI_SN):
            return False, "Yazma kapalı: yazıcı servisi 3 dakikadır yanıt vermiyor."
        if not os.access(self.klasor / "istek", os.W_OK):
            return False, "Yazma kapalı: istek klasörüne yazılamıyor."
        if d.get("saatlik", 0) >= d.get("saatlik_sinir", 1 << 30):
            return False, "Yazma geçici olarak kapalı: saatlik yazma sınırı doldu."
        return True, ""

    def bilgi(self) -> dict:
        if not self.klasor:
            return {}
        for deneme in range(3):     # yazıcı dosyayı tam o an değiştiriyorsa (Windows) kısa bekle, yeniden oku
            try:
                return json.loads((self.klasor / "durum.json").read_text(encoding="utf-8"))
            except (OSError, ValueError):
                if deneme < 2:
                    time.sleep(0.05)
        return {}

    def birak(self, istek: dict):
        hedef = self.klasor / "istek" / f"{istek['id']}.json"
        # A crash while preparing must not strand the durable command ID behind
        # an orphaned temp file. The worker only consumes the final <id>.json.
        gecici = self.klasor / "istek" / f".{istek['id']}.{secrets.token_hex(8)}.yaziliyor"
        try:
            fd = os.open(gecici, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o640)
        except FileExistsError:
            # Another attempt may still own this file; its outcome is unknown.
            raise
        except OSError as e:
            raise KuyrugaBirakilmadi(str(e)) from e
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(istek, f, ensure_ascii=False)
        except OSError as e:
            with contextlib.suppress(OSError):
                os.unlink(gecici)
            raise KuyrugaBirakilmadi(str(e)) from e
        try:
            os.replace(gecici, hedef)
        except BaseException:
            with contextlib.suppress(OSError):
                os.unlink(gecici)
            raise

    def sonuc(self, kimlik: str) -> dict | None:
        if not self.klasor or not dogrula.HEX32.match(kimlik or ""):
            return None
        try:
            d = json.loads((self.klasor / "sonuc" / f"{kimlik}.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        return d if isinstance(d, dict) and d.get("id") == kimlik else None

    def gonder(self, istek: dict, bekle: float = 40.0) -> dict:
        onceki = self.sonuc(istek["id"])
        if onceki:
            return onceki
        self.birak(istek)
        son = time.monotonic() + bekle
        while time.monotonic() < son:
            s = self.sonuc(istek["id"])
            if s:
                return s
            time.sleep(0.4)
        return {"id": istek["id"], "durum": "bekliyor",
                "mesaj": "Yazıcı henüz yanıt vermedi; sonuç değişiklik geçmişinde görünecek."}


def yeni_istek(tur: str, dosya: str, mesaj: str, kim: str, *, yamalar: list | None = None,
               komut: dict | None = None, geri_al: str = "", sure: timedelta = timedelta(minutes=10)) -> dict:
    an = datetime.now(timezone.utc)
    i = {"surum": dogrula.SURUM, "id": secrets.token_hex(16), "olusturma": dogrula.iso(an), "son": dogrula.iso(an + sure),
         "kim": kim[:60], "mesaj": " ".join(mesaj.split())[:200], "tur": tur, "dosya": dosya}
    if yamalar is not None:
        i["yamalar"] = yamalar
    if komut is not None:
        i["komut"] = komut
    if geri_al:
        i["geri_al"] = geri_al
    return i
