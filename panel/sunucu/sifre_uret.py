"""Sunucuda bir kez çalışır: ilk parolayı üretir, özetini .env'e, kendisini ilk-sifre.txt'ye yazar (ikisi de 600).

Ekrana parola ya da özet YAZMAZ. Dosyalar zaten varsa dokunmaz.
Kullanım: python3 panel/sunucu/sifre_uret.py ~/servisler/icerik-paneli
"""
import os
import secrets
import sys
from pathlib import Path

KOK = Path(sys.argv[1]).expanduser().resolve()
sys.path.insert(0, str(KOK))
from panel.auth import ozet_uret  # noqa: E402


def yaz_600(yol: Path, metin: str):
    fd = os.open(yol, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(metin)
    os.chmod(yol, 0o600)


env, dosya = KOK / ".env", KOK / "ilk-sifre.txt"
if env.exists():
    print("zaten var: .env (değiştirilmedi)")
    sys.exit(0)
parola = secrets.token_urlsafe(18)          # 24 karakter, ~144 bit
yaz_600(env, f"PANEL_SIFRE_HASH={ozet_uret(parola)}\nPANEL_UID={os.getuid()}\nPANEL_GID={os.getgid()}\n")
yaz_600(dosya, "İçerik paneli ilk parolası (girişten sonra 'Parolayı değiştir' sayfasından değiştirin):\n" + parola + "\n")
(KOK / "veri").mkdir(mode=0o700, exist_ok=True)
print("hazır: .env ve ilk-sifre.txt yazıldı (600)")
