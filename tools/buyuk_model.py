"""Shared big-model runner (Gemini 4 Neon & GPT-6.3 Astra) — cross-platform, isolated, fail-closed.

Public API:
  - neon_izle(media_paths, prompt, schema=None, ...)
  - neon_metin(prompt, schema=None, ...)
  - astra_yaz(prompt, images=None, schema=None, ...)
  - cagir(...)
  - siki_sema(sema) -> dict
  - komixi_etkin_mi(sosyal_ayar=None) -> bool
  - medya_proxy_hazirla(medya_yolu, hedef_dizin, ...) -> Path
  - butce_ozeti(...) -> dict
  - engelli_oku(...) -> dict | None

Guarantees:
  - Banned models (gpt-6.2-astra, gpt-6.2-sol) are rejected unconditionally.
  - Headless Gemini CLI runs in an isolated ephemeral GEMINI_CLI_HOME (no ~/.gemini/GEMINI.md, no hooks, no MCP).
  - Codex CLI runs with --ignore-user-config --ignore-rules --ephemeral --sandbox read-only.
  - Astra -> Neon automatic routing while Astra is in real quota cooldown (auto switch-back after reset time).
  - Self-imposed daily budget caps raise BuyukModelButceDoldu (subclass of BuyukModelEngelli) and NEVER write to kota.py.
  - Only real usage-limit / 429 / RESOURCE_EXHAUSTED errors write cooldowns to kota-soguma.json + kota.py yaz.
  - Zero third-party dependencies (Python stdlib only).
"""
from __future__ import annotations

import contextlib
import copy
import datetime
import fnmatch
import hashlib
import json
import math
import os
import pathlib
import platform
import random
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
from typing import Any

KOK = pathlib.Path(__file__).resolve().parent.parent
API_SURUM = 1
NEON_MODEL = "gemini-4-neon"
ASTRA_MODEL = "gpt-6.3-astra"
YASAK_MODELLER = ("gpt-6.2-astra", "gpt-6.2-sol", "gpt-6.2")

VARSAYILAN_TAVAN = {"neon": 90, "astra": 60}
ONCELIK_PAYLARI = {
    "voice": 1.0,
    "news": 0.80,
    "komixi": 0.65,
    "backfill": 0.50,
}
# Her katmanın başka katmanlarca tüketilemeyen ayrılmış günlük taban payı (toplam <= 1.0).
# voice 0.10 (9 Neon/6 Astra) + news 0.15 (13/9) + komixi 0.25 (22/15) + backfill 0.0 = 0.50;
# kalan %50 ortak havuzdur, katmanlar kendi tavanına kadar ortak havuzu paylaşır.
ONCELIK_TABANLARI = {
    "voice": 0.10,
    "news": 0.15,
    "komixi": 0.25,
    "backfill": 0.0,
}
KILIT_BEKLE_SN = 10.0
# Lock-busy (transient) waits retry after this many seconds instead of blocking the VOD until midnight (DA-b R2 S2).
KILIT_MESGUL_SIFIRLAMA_SN = 300
# Windows: os.replace / open fail with PermissionError while another process holds the target open (readers
# open without FILE_SHARE_DELETE). Those collisions last milliseconds: retry briefly before failing closed (F3).
YAZMA_TEKRAR_SN = 2.0
OKUMA_TEKRAR_SN = 0.5

IST_TZ = datetime.timezone(datetime.timedelta(hours=3))
CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
_KILIT = threading.RLock()

VIDEO_UZANTI = {".mp4", ".mkv", ".mov", ".webm", ".avi", ".ts", ".m4v"}
SES_UZANTI = {".wav", ".mp3", ".m4a", ".aac", ".ogg", ".flac", ".opus"}
GORSEL_UZANTI = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp"}
GEMINI_AUTH_DOSYALARI = ("oauth_creds.json", "google_accounts.json", "gemini-credentials.json")

AYLAR = {a: i for i, a in enumerate(("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"), 1)}
_SIR_DESEN = re.compile(r"(https?://)[^/@\s]+@|(?i:(api[_-]?key|token|secret|password|authorization|bearer)\s*[=:]\s*)\S+")


class BuyukModelHatasi(RuntimeError):
    """Base error for big-model invocation failures."""


class _GonderimTavani(BuyukModelHatasi):
    """v4 F4: the caller's dispatch counter refused this provider (ceiling reached or stale claim); nothing sent."""


class _GonderimOncesiHata(BuyukModelHatasi):
    """Pre-send setup failure before any CLI subprocess is spawned (safe to refund reserved budget)."""


class _CliYok(_GonderimOncesiHata):
    """The provider's program is missing or does not start: no call can work until somebody repairs it."""


class BuyukModelYerelHata(BuyukModelHatasi):
    """v4 F4 (tek_gonderim): local preparation failed before any dispatch; every unit was refunded. It is a
    counted stage failure, not provider unavailability, so it is deliberately NOT a BuyukModelEngelli."""


class BuyukModelCliHatasi(BuyukModelHatasi):
    """A CLI run failed. `cli_metni` is ONLY the CLI's own error text (its stderr, its error envelope or its
    error events) — never the command line, the prompt or the model's reply. Quota and transient detection read
    this field alone, so text the streamer/chat/model produced can never start a quota cooldown (heyet-1 F8)."""

    def __init__(self, mesaj: str, *, cli_metni: str = "") -> None:
        super().__init__(mesaj)
        self.cli_metni = str(cli_metni or "")


class _KotaHatasi(BuyukModelCliHatasi):
    """Internal marker: the provider itself reported a usage limit (decided once, on the CLI's own text).
    A transport that knows more sets `bitis` (reset epoch) and `modeller` (every model the limit covers).
    `yerel`: our own pause, not a limit the provider answered with (never written to the shared board)."""

    yerel = False

    def __init__(self, mesaj: str, *, cli_metni: str = "", bitis: float | None = None, modeller=()) -> None:
        super().__init__(mesaj, cli_metni=cli_metni)
        self.bitis, self.modeller = bitis, tuple(modeller)


class _GirisGecersiz(_KotaHatasi):
    """The CLI login was refused: no model work was done, so everything is refunded and the provider cools down."""


class BuyukModelEngelli(BuyukModelHatasi):
    """Raised fail-closed when no authorized big model is available (quota, cooldown, or budget)."""

    def __init__(
        self,
        neden: str,
        *,
        en_erken_sifirlama: str | None = None,
        saglayicilar: dict[str, Any] | None = None,
        butce_siniri: bool = False,
    ) -> None:
        self.neden = neden
        self.en_erken_sifirlama = en_erken_sifirlama
        self.saglayicilar = saglayicilar or {}
        self.butce_siniri = butce_siniri
        ek = f" (en erken sıfırlanma: {en_erken_sifirlama})" if en_erken_sifirlama else ""
        super().__init__(f"{neden}{ek}")


class BuyukModelButceDoldu(BuyukModelEngelli):
    """Self-imposed daily pipeline budget ceiling reached — NEVER written to kota.py."""

    def __init__(
        self,
        neden: str,
        *,
        en_erken_sifirlama: str | None = None,
        saglayicilar: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(neden, en_erken_sifirlama=en_erken_sifirlama, saglayicilar=saglayicilar, butce_siniri=True)


class BuyukModelKurulmamis(BuyukModelEngelli):
    """v4 §3.4: a claim-bound (`gonderim=`) call on a data dir without the cut-over ledger. Nothing is spent."""


class BuyukModelKilitMesgul(BuyukModelButceDoldu):
    """Budget ledger lock could not be taken in time (transient, fail-closed): reset is now + 5 min, never midnight."""


def _temiz_metin(metin: str, azami: int = 400) -> str:
    s = _SIR_DESEN.sub(lambda m: (m.group(1) + "***@") if m.group(1) else m.group(2) + "=***", str(metin or ""))
    return " ".join(s.split())[:azami]


def _model_yasak_kontrol(model: str) -> None:
    m = str(model or "").strip().lower()
    if any(y in m for y in YASAK_MODELLER):
        raise ValueError(f"Yasak model kullanılamaz: {model}")


def _simdi_ist(simdi: float | None = None) -> datetime.datetime:
    ts = time.time() if simdi is None else float(simdi)
    return datetime.datetime.fromtimestamp(ts, tz=IST_TZ)


def _ist_gun(simdi: float | None = None) -> str:
    return _simdi_ist(simdi).strftime("%Y-%m-%d")


def _ist_sonra_str(saniye: float, simdi: float | None = None) -> str:
    """IST wall-clock time `saniye` seconds from now, rounded UP to the minute ("%Y-%m-%d %H:%M")."""
    dt = _simdi_ist(simdi) + datetime.timedelta(seconds=max(0.0, float(saniye)))
    if dt.second or dt.microsecond:
        dt = (dt + datetime.timedelta(minutes=1)).replace(second=0, microsecond=0)
    return dt.strftime("%Y-%m-%d %H:%M")


def _ist_yarin_gece_yarisi_str(simdi: float | None = None) -> str:
    dt = _simdi_ist(simdi)
    yarin = (dt + datetime.timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    return yarin.strftime("%Y-%m-%d %H:%M")


def _utc_iso(simdi: float | None = None) -> str:
    ts = time.time() if simdi is None else float(simdi)
    return datetime.datetime.fromtimestamp(ts, tz=datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _atomik_json_yaz(yol: pathlib.Path, veri: Any) -> None:
    yol = pathlib.Path(yol)
    yol.parent.mkdir(parents=True, exist_ok=True)
    tmp = yol.with_name(f"{yol.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    son = time.monotonic() + max(0.0, float(YAZMA_TEKRAR_SN))
    try:
        tmp.write_text(json.dumps(veri, ensure_ascii=False, indent=2), encoding="utf-8")
        while True:
            try:
                os.replace(tmp, yol)
                return
            except PermissionError:
                # Windows: a reader has the target open right now. Transient; never leave the caller with a
                # raw PermissionError on the first collision (F3).
                if time.monotonic() >= son:
                    raise
                time.sleep(0.002 + random.random() * 0.008)
    except BaseException:
        try:
            tmp.unlink(missing_ok=True)  # a failed write never leaves "<name>.<pid>.<tid>.tmp" behind
        except OSError:
            pass
        raise


def _json_oku(yol: pathlib.Path, varsayilan: Any = None) -> Any:
    try:
        return json.loads(pathlib.Path(yol).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return varsayilan


def _cekirdek_kilidi_al(fd: int) -> bool:
    """Try to take an exclusive OS lock on an open descriptor without blocking. False = someone else holds it."""
    try:
        if os.name == "nt":
            import msvcrt

            os.lseek(fd, 0, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return True
    except OSError:
        return False


def _cekirdek_kilidi_birak(fd: int) -> None:
    try:
        if os.name == "nt":
            import msvcrt

            os.lseek(fd, 0, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
        else:
            import fcntl

            fcntl.flock(fd, fcntl.LOCK_UN)
    except OSError:
        pass  # closing the descriptor releases the lock anyway


@contextlib.contextmanager
def _dosya_kilidi(kilit_yolu: pathlib.Path, bekle_sn: float | None = None):
    """Cross-process mutex: an OS-level exclusive lock on a persistent lock file (stdlib only, fail-closed).

    The lock is the kernel lock on the open handle (msvcrt.locking on Windows, flock on POSIX), NOT the existence
    of the file. Consequences (heyet-1 F3):
    - Only the holder can release it; the OS releases it the instant the holder's handle closes or its process
      dies, so there is no orphaned lock, no PID/hostname bookkeeping and no stale-age stealing of a live owner.
    - The file is never deleted, so nothing depends on unlink succeeding while another handle is open (WinError 32)
      and nobody can remove a lock a newer owner has just taken. A leftover file from any version is harmless.
    - Any OSError while opening/locking (sharing violation, delete-pending, AV scanner) means "busy": retry until
      the deadline, then raise TimeoutError. A raw PermissionError never escapes.
    """
    kilit_yolu = pathlib.Path(kilit_yolu)
    kilit_yolu.parent.mkdir(parents=True, exist_ok=True)
    sure = KILIT_BEKLE_SN if bekle_sn is None else float(bekle_sn)
    son = time.monotonic() + max(0.0, sure)
    fd: int | None = None
    while True:
        aday: int | None = None
        try:
            aday = os.open(str(kilit_yolu), os.O_RDWR | os.O_CREAT, 0o644)
            if _cekirdek_kilidi_al(aday):
                # Guard against the path having been replaced between open and lock (someone deleted the file by
                # hand): the lock only counts when it is on the file the path names right now.
                try:
                    ayni = os.path.samestat(os.fstat(aday), os.stat(str(kilit_yolu)))
                except OSError:
                    ayni = False
                if ayni:
                    fd, aday = aday, None
                    break
        except OSError:
            pass
        finally:
            if aday is not None:
                try:
                    os.close(aday)
                except OSError:
                    pass
        kalan = son - time.monotonic()
        if kalan <= 0:
            raise TimeoutError(f"dosya kilidi zaman aşımı ({sure:.2f} sn): {kilit_yolu}")
        time.sleep(min(kalan, 0.002 + random.random() * 0.010))
    try:
        yield
    finally:
        _cekirdek_kilidi_birak(fd)
        try:
            os.close(fd)
        except OSError:
            pass


def sosyal_ayar_oku(kok: pathlib.Path = KOK) -> dict[str, Any]:
    veri = _json_oku(pathlib.Path(kok) / "sosyal" / "ayarlar.json", {})
    return veri if isinstance(veri, dict) else {}


def buyuk_model_ayari(sosyal_ayar: dict[str, Any] | None = None) -> dict[str, Any]:
    kaynak = sosyal_ayar if isinstance(sosyal_ayar, dict) else sosyal_ayar_oku()
    bm = kaynak.get("buyuk_model") if isinstance(kaynak.get("buyuk_model"), dict) else {}
    return dict(bm)


def komixi_etkin_mi(sosyal_ayar: dict[str, Any] | None = None) -> bool:
    """Single switch for Komixi big-model mode. Env BUYUK_MODEL_KOMIXI overrides sosyal/ayarlar.json."""
    ortam = os.environ.get("BUYUK_MODEL_KOMIXI")
    if ortam is not None and ortam.strip() != "":
        v = ortam.strip().lower()
        if v in ("1", "true", "evet", "yes", "on"):
            return True
        if v in ("0", "false", "hayir", "no", "off"):
            return False
    return buyuk_model_ayari(sosyal_ayar).get("komixi_etkin") is True


def veri_dizini(ayar: dict[str, Any] | None = None) -> pathlib.Path:
    """Durable production data directory (NOT .scratch). Configurable via BUYUK_MODEL_VERI_DIZINI."""
    ortam = os.environ.get("BUYUK_MODEL_VERI_DIZINI")
    if ortam and ortam.strip():
        return pathlib.Path(ortam.strip()).expanduser()
    if isinstance(ayar, dict) and ayar.get("veri_dizini"):
        return pathlib.Path(str(ayar["veri_dizini"])).expanduser()
    bm = buyuk_model_ayari()
    if bm.get("veri_dizini"):
        return pathlib.Path(str(bm["veri_dizini"])).expanduser()
    return KOK / "otomasyon" / "buyuk-model"


def kota_durumu_yolu() -> pathlib.Path:
    ortam = os.environ.get("KOTA_DURUMU_YOLU")
    if ortam and ortam.strip():
        return pathlib.Path(ortam.strip()).expanduser()
    if os.name == "nt":
        return pathlib.Path(r"C:\Cihan.Ai\skills\orkestrasyon\kota_durumu.json")
    return pathlib.Path.home() / ".cio" / "kota_durumu.json"


# The live pipeline's own data folder; the panel agent's pinned copies link to it.
CANLI_VERI = pathlib.Path(r"C:\Cihan.Ai\03-Web\rockstargtavi\otomasyon\buyuk-model")


def pano_bizim(veri_dizin: pathlib.Path) -> bool:
    """Whether a limit met with this data folder may go to the board every tool on this machine reads. Only the live
    pipeline's may: a test's or a copy's limit once held a real stream for four hours (2026-12-27). A run that names a
    writer of its own (KOTA_PY_YOLU) gets that one. KOTA_DURUMU_YOLU alone closes the board: `kota.py` does not know
    that variable and always writes the file beside itself."""
    if (os.environ.get("KOTA_PY_YOLU") or "").strip():
        return True
    if (os.environ.get("KOTA_DURUMU_YOLU") or "").strip():
        return False
    return os.path.normcase(os.path.realpath(veri_dizin)) == os.path.normcase(os.path.realpath(CANLI_VERI))


def kota_py_yolu() -> pathlib.Path | None:
    ortam = os.environ.get("KOTA_PY_YOLU")
    if ortam and ortam.strip():
        p = pathlib.Path(ortam.strip()).expanduser()
        return p if p.exists() else None
    if os.name == "nt":
        p = pathlib.Path(r"C:\Cihan.Ai\skills\orkestrasyon\kota.py")
        return p if p.exists() else None
    p = pathlib.Path.home() / ".cio" / "kota.py"
    return p if p.exists() else None


# ---------------------------------------------------------------- Cross-platform CLI resolution

def gemini_komutu(env: dict[str, str] | None = None) -> list[str]:
    """Resolve Gemini CLI entrypoint without shell wrappers across Windows/Linux/macOS."""
    e = os.environ if env is None else env
    override = e.get("BUYUK_MODEL_GEMINI_BIN")
    if override and override.strip():
        p = pathlib.Path(override.strip())
        if p.suffix.lower() in (".js", ".mjs", ".cjs"):
            node = shutil.which("node") or "node"
            return [node, str(p)]
        return [str(p)]
    if os.name == "nt":
        appdata = e.get("APPDATA") or str(pathlib.Path.home() / "AppData" / "Roaming")
        bundle = pathlib.Path(appdata) / "npm" / "node_modules" / "@google" / "gemini-cli" / "bundle" / "gemini.js"
        node = shutil.which("node")
        if bundle.exists() and node:
            return [node, str(bundle)]
        exe = shutil.which("gemini.exe") or shutil.which("gemini")
        if exe:
            return [exe]
    else:
        for cand in (
            shutil.which("gemini"),
            str(pathlib.Path.home() / ".npm-global" / "bin" / "gemini"),
            str(pathlib.Path.home() / ".local" / "bin" / "gemini"),
            "/usr/local/bin/gemini",
            "/usr/bin/gemini",
        ):
            if cand and pathlib.Path(cand).exists():
                return [cand]
        node = shutil.which("node")
        if node:
            for base in (
                pathlib.Path.home() / ".npm-global" / "lib" / "node_modules",
                pathlib.Path("/usr/local/lib/node_modules"),
                pathlib.Path("/usr/lib/node_modules"),
            ):
                bundle = base / "@google" / "gemini-cli" / "bundle" / "gemini.js"
                if bundle.exists():
                    return [node, str(bundle)]
    raise BuyukModelHatasi("Gemini CLI bulunamadı (gemini veya @google/gemini-cli/bundle/gemini.js)")


def codex_komutu(env: dict[str, str] | None = None) -> list[str]:
    """Resolve native Codex CLI entrypoint across Windows/Linux(x64,arm64)/macOS."""
    e = os.environ if env is None else env
    override = e.get("BUYUK_MODEL_CODEX_BIN")
    if override and override.strip():
        return [override.strip()]
    if os.name == "nt":
        appdata = e.get("APPDATA") or str(pathlib.Path.home() / "AppData" / "Roaming")
        mach = platform.machine().lower()
        arch_candidates = (
            [("codex-win32-arm64", "aarch64-pc-windows-msvc"), ("codex-win32-x64", "x86_64-pc-windows-msvc")]
            if "arm" in mach or "aarch64" in mach
            else [("codex-win32-x64", "x86_64-pc-windows-msvc"), ("codex-win32-arm64", "aarch64-pc-windows-msvc")]
        )
        bases = [
            pathlib.Path(appdata) / "npm" / "node_modules" / "@openai",
            pathlib.Path.home() / ".local" / "lib" / "node_modules" / "@openai",
        ]
        for base in bases:
            for pkg, triple in arch_candidates:
                cand = base / pkg / "vendor" / triple / "bin" / "codex.exe"
                if cand.exists():
                    return [str(cand)]
            # Also check nested under @openai/codex/node_modules/@openai/
            for pkg, triple in arch_candidates:
                cand = base / "codex" / "node_modules" / "@openai" / pkg / "vendor" / triple / "bin" / "codex.exe"
                if cand.exists():
                    return [str(cand)]
        exe = shutil.which("codex.exe") or shutil.which("codex")
        if exe:
            return [exe]
    else:
        for cand in (
            shutil.which("codex"),
            str(pathlib.Path.home() / ".local" / "bin" / "codex"),
            str(pathlib.Path.home() / ".npm-global" / "bin" / "codex"),
            "/usr/local/bin/codex",
            "/usr/bin/codex",
        ):
            if cand and pathlib.Path(cand).exists():
                return [cand]
    raise BuyukModelHatasi("Codex CLI bulunamadı (codex)")


def ffmpeg_yolu() -> str:
    override = os.environ.get("BUYUK_MODEL_FFMPEG_BIN")
    if override and override.strip():
        return override.strip()
    found = shutil.which("ffmpeg")
    if found:
        return found
    if os.name == "nt":
        for cand in (
            pathlib.Path(r"C:\ffmpeg\bin\ffmpeg.exe"),
            pathlib.Path.home() / "scoop" / "shims" / "ffmpeg.exe",
            KOK / "tools" / "ffmpeg.exe",
        ):
            if cand.exists():
                return str(cand)
    raise BuyukModelHatasi("ffmpeg bulunamadı")


# ---------------------------------------------------------------- Gemini CLI Isolation (DA 7)

@contextlib.contextmanager
def _izole_gemini_home(sahip_home: pathlib.Path | None = None):
    """Create an ephemeral isolated GEMINI_CLI_HOME with NO GEMINI.md, NO hooks, NO MCP servers.

    Auth stays intact without touching or editing the owner's real ~/.gemini directory:
    - GEMINI_API_KEY env var works directly.
    - On Windows with selectedType='gemini-api-key', HybridTokenStorage reads OS Credential Manager directly.
    - If OAuth / file-based credentials exist in ~/.gemini, only auth files are copied into the ephemeral
      dir (outside git, chmod 0600 on POSIX) and removed immediately on exit.
    """
    gercek_gemini = (sahip_home or pathlib.Path.home()) / ".gemini"
    auth_type = "gemini-api-key"
    if not os.environ.get("GEMINI_API_KEY"):
        sahip_ayar = _json_oku(gercek_gemini / "settings.json", {})
        if isinstance(sahip_ayar, dict):
            sec = sahip_ayar.get("security") or {}
            auth = sec.get("auth") if isinstance(sec, dict) else {}
            if isinstance(auth, dict) and auth.get("selectedType"):
                auth_type = str(auth["selectedType"])
    with tempfile.TemporaryDirectory(prefix="gemini-iso-") as td:
        tdp = pathlib.Path(td)
        gdir = tdp / ".gemini"
        work = tdp / "work"
        gdir.mkdir(parents=True, exist_ok=True)
        work.mkdir(parents=True, exist_ok=True)
        min_settings = {
            "security": {"auth": {"selectedType": auth_type}},
            "tools": {
                "exclude": [
                    "google_web_search",
                    "web_fetch",
                    "run_shell_command",
                    "write_file",
                    "replace",
                    "save_memory",
                    "codebase_investigator",
                    "cli_help",
                    "list_directory",
                    "glob",
                    "grep_search",
                ]
            },
        }
        ayar_yolu = gdir / "settings.json"
        ayar_yolu.write_text(json.dumps(min_settings, indent=2), encoding="utf-8")
        if os.name != "nt":
            try:
                os.chmod(gdir, 0o700)
                os.chmod(ayar_yolu, 0o600)
            except OSError:
                pass
        # Copy only auth files if present (needed for OAuth or Linux file-backed credentials).
        for ad in GEMINI_AUTH_DOSYALARI:
            src = gercek_gemini / ad
            if src.is_file():
                dst = gdir / ad
                shutil.copy2(src, dst)
                if os.name != "nt":
                    try:
                        os.chmod(dst, 0o600)
                    except OSError:
                        pass
        yield tdp, work


# ---------------------------------------------------------------- Media Proxy (DA 10)

def medya_proxy_hazirla(
    medya_yolu: pathlib.Path | str,
    hedef_dizin: pathlib.Path,
    *,
    ad_onek: str = "medya",
    max_yukseklik: int = 480,
    fps: int | None = None,
    sadece_ses: bool = False,
    ff: str | None = None,
    zaman_asimi: int = 300,
) -> pathlib.Path:
    """Create a compact 480p mono-AAC proxy for Neon video/audio watching & listening."""
    kaynak = pathlib.Path(medya_yolu)
    if not kaynak.is_file():
        raise BuyukModelHatasi(f"Medya dosyası bulunamadı: {kaynak}")
    hedef_dizin = pathlib.Path(hedef_dizin)
    from komixi_render_scratch import current_budget
    budget=current_budget()
    if budget is not None and budget.root.resolve() not in hedef_dizin.resolve().parents:raise BuyukModelHatasi("bounded proxy output path")
    hedef_dizin.mkdir(parents=True, exist_ok=True)
    def copy_proxy(source,target):
        if budget is not None:budget.reserve_copy(source.stat().st_size)
        shutil.copy2(source,target)
        if budget is not None:budget.check()
    def run_proxy(cmd,target,**kw):
        return budget.run_ffmpeg(cmd,outputs=[str(target)],**kw) if budget is not None else subprocess.run(cmd,**kw)
    ext = kaynak.suffix.lower()

    if ext in GORSEL_UZANTI:
        hedef = hedef_dizin / f"{ad_onek}{ext}"
        copy_proxy(kaynak,hedef)
        return hedef

    ff_bin = ff or ffmpeg_yolu()
    if ext in SES_UZANTI or sadece_ses:
        # Wrap audio in tiny 1-fps black-frame MP4 so Gemini CLI @file handles it reliably across versions.
        hedef = hedef_dizin / f"{ad_onek}.mp4"
        cmd = [
            ff_bin, "-hide_banner", "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", "color=c=black:s=160x90:r=1",
            "-i", str(kaynak),
            "-map", "0:v:0", "-map", "1:a:0",
            "-shortest",
            "-c:v", "libx264", "-preset", "ultrafast", "-tune", "stillimage", "-crf", "35", "-pix_fmt", "yuv420p",
            "-ac", "1", "-ar", "24000", "-c:a", "aac", "-b:a", "64k",
            "-movflags", "+faststart",
            str(hedef),
        ]
        r = run_proxy(cmd,hedef,capture_output=True,text=True,encoding="utf-8",errors="replace",
                           timeout=zaman_asimi, creationflags=CREATE_NO_WINDOW)
        if r.returncode != 0 or not hedef.is_file():
            raise BuyukModelHatasi(f"Ses proxy üretilemedi ({r.returncode}): {_temiz_metin(r.stderr)}")
        return hedef

    if ext in VIDEO_UZANTI:
        hedef = hedef_dizin / f"{ad_onek}.mp4"
        h = max(144, int(max_yukseklik))
        hedef_fps = 15 if fps is None else fps
        vf_parts = [
            f"fps={hedef_fps:g}",
            f"scale=-2:'min({h},ih)'",
            "scale=trunc(iw/2)*2:trunc(ih/2)*2",
        ]
        cmd = [
            ff_bin, "-hide_banner", "-loglevel", "error", "-y",
            "-i", str(kaynak),
            "-map", "0:v:0", "-map", "0:a:0?",
            "-vf", ",".join(vf_parts),
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "30", "-pix_fmt", "yuv420p",
            "-ac", "1", "-ar", "24000", "-c:a", "aac", "-b:a", "48k",
            "-movflags", "+faststart",
            str(hedef),
        ]
        r = run_proxy(cmd,hedef,capture_output=True,text=True,encoding="utf-8",errors="replace",
                           timeout=zaman_asimi, creationflags=CREATE_NO_WINDOW)
        if r.returncode != 0 or not hedef.is_file():
            raise BuyukModelHatasi(f"Video proxy üretilemedi ({r.returncode}): {_temiz_metin(r.stderr)}")
        return hedef

    hedef = hedef_dizin / f"{ad_onek}{ext}"
    copy_proxy(kaynak,hedef)
    return hedef


# ---------------------------------------------------------------- Quota Board & Cooldowns

def _on_odeme_tukendi(metin: str) -> bool:
    """Billing exhaustion needs a long backoff, not transient quota retries."""
    return bool(re.search(r"\b402\b|prepayment credits are depleted", str(metin or ""), re.I))


def gecici_sinir_mi(metin: str) -> bool:
    """Explicit server-side throttle; these words outweigh ambiguous quota terms."""
    return bool(re.search(
        r"temporarily limiting requests|not your usage limit|temporary capacity issue|"
        r"temporarily at capacity|temporarily overloaded|server (?:busy|overloaded)", str(metin or ""), re.I))


def kota_hatasi_mi(metin: str) -> bool:
    """Positive exhausted allowance evidence, not a generic HTTP429 or transport rate limit."""
    s = re.sub(r"disk quota|edquot|not enough quota is available", " ", str(metin or "").lower())
    if not s:
        return False
    if re.search(r"rate_limit_info:\s*rejected", s):
        return True  # structured provider rejection kept by bm_claude, not generic 429 text
    if gecici_sinir_mi(s):
        return False
    if _on_odeme_tukendi(s):
        return True
    return bool(re.search(
        r"(?:quota|usage[\s_-]*limit|allowance|credits)\s*(?:is |has been |was )?"
        r"(?:exceeded|exhausted|depleted|reached|used up|runs? out)|"
        r"(?:exceeded|exhausted|reached|hit)\s+(?:your |the |its )?(?:[\w-]+\s+){0,3}"
        r"(?:quota|usage[\s_-]*limit|allowance)|"
        r"(?:you've|you have)\s+(?:hit|reached)\s+your\s+(?:[\w-]+\s+){0,4}limit|"
        r"exhausted your capacity|freeusagelimit|individual quota|"
        r"rate_limit_info:\s*rejected|out of (?:usage )?credits|"
        r"(?:quota|usage[\s_-]*limit)\s*[,.:;]?\s*(?:resets? in|try again in|retry after)",
        s))


def gecici_hata_mi(metin: str) -> bool:
    s = str(metin or "").lower()
    return not kota_hatasi_mi(s) and (gecici_sinir_mi(s) or bool(re.search(
        r"\b429\b|resource_exhausted|rate[\s_-]*limit|too many requests|capacity exceeded|"
        r"\b50[0234]\b|internal error|service unavailable|bad gateway|overloaded|timed out|timeout|econnreset|etimedout",
        s,
    )))


def kota_bitisi_coz(metin: str, simdi: float | None = None) -> float | None:
    """Parse reset timestamp from Codex/Gemini usage-limit errors -> epoch seconds."""
    now = time.time() if simdi is None else float(simdi)
    s = str(metin or "")
    # 1. Codex: "try again at Dec 19th, 2026 7:42 AM"
    m = re.search(
        r"try again at ([A-Za-z]{3})[a-z]* (\d{1,2})(?:st|nd|rd|th)?,? (\d{4}),? (\d{1,2}):(\d{2})\s*([AP]M)?",
        s,
        re.I,
    )
    if m and m.group(1).lower() in AYLAR:
        saat = int(m.group(4))
        if m.group(6):
            saat = saat % 12 + (12 if m.group(6).upper() == "PM" else 0)
        try:
            an = datetime.datetime(int(m.group(3)), AYLAR[m.group(1).lower()], int(m.group(2)), saat, int(m.group(5))).timestamp()
            if now < an <= now + 14 * 86400:
                return an
        except ValueError:
            pass
    # 2. Relative duration: "Resets in 83h36m56s", "4h58m", "retry after 60s"
    m2 = re.search(r"(?:resets?\s+in|try\s+again\s+in|retry\s+after)\s+(?:(\d+)d\s*)?(?:(\d+)h\s*)?(?:(\d+)m\s*)?(?:(\d+)s)?", s, re.I)
    if m2 and any(m2.groups()):
        sn = (
            int(m2.group(1) or 0) * 86400
            + int(m2.group(2) or 0) * 3600
            + int(m2.group(3) or 0) * 60
            + int(m2.group(4) or 0)
        )
        if 0 < sn <= 14 * 86400:
            return now + sn
    # 3. ISO or local YYYY-MM-DD HH:MM
    m3 = re.search(r"(20\d{2}-\d{2}-\d{2})[T ](\d{2}:\d{2})(?::(\d{2}))?(Z)?", s)
    if m3:
        try:
            dt = datetime.datetime.strptime(f"{m3.group(1)} {m3.group(2)}:{m3.group(3) or '00'}", "%Y-%m-%d %H:%M:%S")
            if m3.group(4) == "Z":
                dt = dt.replace(tzinfo=datetime.timezone.utc)
            an = dt.timestamp()
            if now < an <= now + 14 * 86400:
                return an
        except ValueError:
            pass
    return None


def _zaman_coz(deger: str, naif_tz: datetime.tzinfo | None) -> float | None:
    s = str(deger or "").strip()
    if not s:
        return None
    dt: datetime.datetime | None = None
    for fmt in ("%Y-%m-%d %H:%M", "%Y-%m-%d %H:%M:%S"):
        try:
            dt = datetime.datetime.strptime(s, fmt)
            break
        except ValueError:
            pass
    if dt is None:
        try:
            dt = datetime.datetime.fromisoformat(s.replace("Z", "+00:00"))
        except ValueError:
            return None
    if dt.tzinfo is None and naif_tz is not None:
        dt = dt.replace(tzinfo=naif_tz)
    try:
        return dt.timestamp()  # still-naive value = host local time
    except (OverflowError, OSError, ValueError):
        return None


def _tarih_epoch(deger: str) -> float | None:
    """Epoch of a pipeline time string. A naive "YYYY-MM-DD HH:MM" is IST (fixed +03:00) on EVERY host.

    Every `en_erken_sifirlama` this module produces is an IST wall-clock string (_ist_sonra_str,
    _ist_yarin_gece_yarisi_str). Parsing it in the host's local zone made a 5-minute retry 3 h 5 min on a UTC
    host (heyet-1 F2). Values that carry their own offset ("...Z", "+01:00") keep it.
    """
    return _zaman_coz(deger, IST_TZ)


def _pano_tarih_epoch(deger: str) -> float | None:
    """Epoch of a shared quota-board `until` value. kota.py writes HOST-LOCAL naive time; that format is not ours
    to change, so it is the one place a naive string is read in the host's zone."""
    return _zaman_coz(deger, None)


def _yerel_zaman_str(epoch: float) -> str:
    return datetime.datetime.fromtimestamp(epoch).strftime("%Y-%m-%d %H:%M")


def _kota_eslesir_mi(kayit_sag: str, kayit_mod: str, saglayici: str, model: str) -> bool:
    ks, km = str(kayit_sag or "").lower(), str(kayit_mod or "").lower()
    s, m = str(saglayici or "").lower(), str(model or "").lower()
    if ks != s and not (ks == "google" and s == "gemini"):
        return False
    return km == m or fnmatch.fnmatch(m, km)


def _aktif_sogumalar(
    saglayici: str,
    model: str,
    *,
    veri_dizin: pathlib.Path | None = None,
    simdi: float | None = None,
) -> list[tuple[float, str]]:
    """Every active (end_epoch, reason) record from the shared kota_durumu.json and the local kota-soguma.json."""
    now = time.time() if simdi is None else float(simdi)
    kayitlar: list[tuple[float, str]] = []

    # 1. Shared ecosystem quota board (read-only)
    pano = _json_oku(kota_durumu_yolu(), [])
    if isinstance(pano, list):
        for rec in pano:
            if not isinstance(rec, dict):
                continue
            if not _kota_eslesir_mi(rec.get("provider", ""), rec.get("model", ""), saglayici, model):
                continue
            ep = _pano_tarih_epoch(rec.get("until", ""))
            if ep and ep > now:
                kayitlar.append((float(ep), f"kota_durumu.json: {rec.get('note') or rec.get('until')}"))

    # 2. Local pipeline cooldowns (real usage-limit errors only)
    vd = veri_dizin or veri_dizini()
    yerel = _json_oku(vd / "kota-soguma.json", {})
    if isinstance(yerel, dict):
        rec = yerel.get(f"{saglayici}/{model}")
        if isinstance(rec, dict):
            ep = _tarih_epoch(rec.get("bitis_utc", "")) or rec.get("bitis_epoch")
            if isinstance(ep, (int, float)) and ep > now:
                kayitlar.append((float(ep), f"kota-soguma: {rec.get('neden') or rec.get('bitis_yerel')}"))
    return kayitlar


def saglayici_soguma_bitisi(
    saglayici: str,
    model: str,
    *,
    veri_dizin: pathlib.Path | None = None,
    simdi: float | None = None,
) -> tuple[float | None, str | None]:
    """Latest-ending active cooldown (shared board + local) and its reason. The reason is for display only:
    billing exhaustion is decided by `odeme_tukendi_aktif`, which looks at every record."""
    en_gec: float | None = None
    neden: str | None = None
    for ep, n in _aktif_sogumalar(saglayici, model, veri_dizin=veri_dizin, simdi=simdi):
        if en_gec is None or ep > en_gec:
            en_gec, neden = ep, n
    return en_gec, neden


def odeme_tukendi_aktif(
    saglayici: str,
    model: str,
    *,
    veri_dizin: pathlib.Path | None = None,
    simdi: float | None = None,
) -> bool:
    """True when ANY active cooldown record is a 402 / prepayment-depleted one. A longer ordinary cooldown
    (429, usage limit) written later must not hide it: that masking sent Komixi to a live 402 instead of the
    same-family subscription seat."""
    return any(_on_odeme_tukendi(n) for _, n in _aktif_sogumalar(saglayici, model, veri_dizin=veri_dizin, simdi=simdi))


def saglayici_musait(
    saglayici: str,
    model: str,
    *,
    veri_dizin: pathlib.Path | None = None,
    simdi: float | None = None,
) -> bool:
    ep, _ = saglayici_soguma_bitisi(saglayici, model, veri_dizin=veri_dizin, simdi=simdi)
    return ep is None


def gercek_kota_kaydet(
    saglayici: str,
    model: str,
    hata_metni: str,
    *,
    veri_dizin: pathlib.Path | None = None,
    simdi: float | None = None,
    varsayilan_saat: float = 2.0,
    pano_yaz: bool = True,
) -> str:
    """Record a REAL usage-limit error to kota-soguma.json and shared kota.py yaz (with KOTA_YAZAN).

    NEVER call this for self-imposed daily budget caps (DA 3). Returns the reset time as the HOST-LOCAL string
    written to the board (kota.py's own convention); use _gercek_kota_kaydet_epoch for arithmetic.
    """
    return _yerel_zaman_str(_gercek_kota_kaydet_epoch(
        saglayici, model, hata_metni,
        veri_dizin=veri_dizin, simdi=simdi, varsayilan_saat=varsayilan_saat, pano_yaz=pano_yaz,
    ))


def _gercek_kota_kaydet_epoch(
    saglayici: str,
    model: str,
    hata_metni: str,
    *,
    veri_dizin: pathlib.Path | None = None,
    simdi: float | None = None,
    varsayilan_saat: float = 2.0,
    pano_yaz: bool = True,
    bitis: float | None = None,
) -> float:
    """Same as gercek_kota_kaydet but returns the reset moment as epoch seconds (zone-free, F2). `bitis`: a reset
    moment the transport already knows; otherwise it is read from the error text. No text is no evidence: nothing is
    recorded and nobody pauses."""
    now = time.time() if simdi is None else float(simdi)
    if not str(hata_metni or "").strip():
        return now
    bitis = bitis or kota_bitisi_coz(hata_metni, now) or (now + varsayilan_saat * 3600)
    if _on_odeme_tukendi(hata_metni):
        bitis = max(bitis, now + 6 * 3600)
    bitis_yerel = _yerel_zaman_str(bitis)
    bitis_utc = _utc_iso(bitis)
    temiz = _temiz_metin(hata_metni, 220)
    if _on_odeme_tukendi(hata_metni):
        temiz = "HTTP 402 prepayment credits depleted: " + temiz[:180]
    vd = veri_dizin or veri_dizini()
    yol = vd / "kota-soguma.json"
    try:
        with _KILIT, _dosya_kilidi(vd / "kota-soguma.lock"):
            mevcut = _json_oku(yol, {})
            if not isinstance(mevcut, dict):
                mevcut = {}
            mevcut[f"{saglayici}/{model}"] = {
                "saglayici": saglayici,
                "model": model,
                "bitis_epoch": round(bitis, 1),
                "bitis_utc": bitis_utc,
                "bitis_yerel": bitis_yerel,
                "kayit_utc": _utc_iso(now),
                "neden": temiz,
            }
            _atomik_json_yaz(yol, mevcut)
    except OSError:
        # Lock timeout / unwritable cooldown file (TimeoutError is an OSError): the caller still fails closed
        # with this reset time and the shared board below is still written; never a raw error from here.
        pass

    if pano_yaz and pano_bizim(vd):
        kpy = kota_py_yolu()
        if kpy is not None:
            env = {**os.environ, "KOTA_YAZAN": "buyuk-model-hat", "PYTHONUTF8": "1"}
            try:
                subprocess.run(
                    [sys.executable, str(kpy), "yaz", saglayici, model, bitis_yerel, f"buyuk_model: {temiz[:140]}"],
                    env=env,
                    capture_output=True,
                    text=True,
                    timeout=15,
                    creationflags=CREATE_NO_WINDOW,
                )
            except (OSError, subprocess.SubprocessError):
                pass
    return bitis


# ---------------------------------------------------------------- Shared Priority Budget Ledger (DA 3)

def _tavan_pay_ve_tabanlar(
    ayar: dict[str, Any] | None = None,
) -> tuple[dict[str, int], dict[str, float], dict[str, float]]:
    bm = {**buyuk_model_ayari(), **(ayar or {})}
    tavan = dict(VARSAYILAN_TAVAN)
    if isinstance(bm.get("neon_gunluk_tavan"), (int, float)) and not isinstance(bm.get("neon_gunluk_tavan"), bool):
        tavan["neon"] = max(0, int(bm["neon_gunluk_tavan"]))
    if isinstance(bm.get("astra_gunluk_tavan"), (int, float)) and not isinstance(bm.get("astra_gunluk_tavan"), bool):
        tavan["astra"] = max(0, int(bm["astra_gunluk_tavan"]))
    for k, env_ad in (("neon", "BUYUK_MODEL_NEON_TAVAN"), ("astra", "BUYUK_MODEL_ASTRA_TAVAN")):
        v = os.environ.get(env_ad)
        if v is not None and v.strip().isdigit():
            tavan[k] = int(v.strip())
    if "_neon_transport_tavan" in bm:
        tavan["neon"] = min(tavan["neon"], bm["_neon_transport_tavan"])
    paylar = dict(ONCELIK_PAYLARI)
    if isinstance(bm.get("oncelik_paylari"), dict):
        for k, v in bm["oncelik_paylari"].items():
            try:
                f = float(v)
                if 0.0 <= f <= 1.0:
                    paylar[str(k)] = f
            except (TypeError, ValueError):
                pass
    if bm.get("_astra_tarama") is True:  # a scan asking Astra (`cagir`): half of the komixi share, the rest is the seats'
        paylar["komixi"] = paylar.get("komixi", 0.0) / 2
    tabanlar = {k: float(ONCELIK_TABANLARI.get(k, 0.0)) for k in paylar}
    if isinstance(bm.get("oncelik_tabanlari"), dict):
        for k, v in bm["oncelik_tabanlari"].items():
            try:
                f = float(v)
                if 0.0 <= f <= 1.0:
                    tabanlar[str(k)] = f
            except (TypeError, ValueError):
                pass
    return tavan, paylar, tabanlar


def _tavan_ve_paylar(ayar: dict[str, Any] | None = None) -> tuple[dict[str, int], dict[str, float]]:
    tavan, paylar, _ = _tavan_pay_ve_tabanlar(ayar)
    return tavan, paylar


def _oncelik_limitleri(
    tavan: dict[str, int],
    paylar: dict[str, float],
    tabanlar: dict[str, float],
) -> tuple[dict[str, dict[str, int]], dict[str, dict[str, int]]]:
    """Compute integer per-tier ceilings and reserved floors for neon & astra."""
    tavan_map: dict[str, dict[str, int]] = {k: {"neon": 0, "astra": 0} for k in paylar}
    taban_map: dict[str, dict[str, int]] = {k: {"neon": 0, "astra": 0} for k in paylar}
    for m in ("neon", "astra"):
        maks = max(0, int(tavan.get(m, 0)))
        for k, pay in paylar.items():
            t_pay = 0 if (maks <= 0 or pay <= 0.0) else max(1, int(math.floor(maks * pay)))
            f_pay = 0 if maks <= 0 else int(math.floor(maks * tabanlar.get(k, 0.0)))
            tavan_map[k][m] = min(maks, t_pay)
            taban_map[k][m] = min(tavan_map[k][m], max(0, f_pay))
        # Ensure sum of floors never exceeds daily total cap
        toplam_taban = sum(taban_map[k][m] for k in taban_map)
        if toplam_taban > maks and toplam_taban > 0:
            olcek = maks / float(toplam_taban)
            for k in taban_map:
                taban_map[k][m] = int(math.floor(taban_map[k][m] * olcek))
    return tavan_map, taban_map


def bm_gecis_var(veri_dizin: pathlib.Path | None = None, ayar: dict[str, Any] | None = None) -> bool:
    """True once the v4 ledger cutover has started in this data dir (`bm_goc kur`): witness or ledger exists."""
    vd = pathlib.Path(veri_dizin) if veri_dizin is not None else veri_dizini(ayar)
    return (vd / "defter-iz.json").exists() or (vd / "defter.json").exists()


def _bm_defter():
    """Lazy v4 ledger module (never imported before the cutover), bound to THIS module's settings/exceptions."""
    import bm_defter

    bm_defter.bm = sys.modules[__name__]
    return bm_defter


def _bm_engel():
    """Lazy v4 block-event module (never imported before the cutover), bound like `_bm_defter`."""
    import bm_engel

    bm_engel.bm = sys.modules[__name__]
    return bm_engel


def _bos_butce(gun: str, tavan: dict[str, int]) -> dict[str, Any]:
    return {
        "surum": 1,
        "tarih": gun,
        "tavan": dict(tavan),
        "toplam": {"neon": 0, "astra": 0},
        "oncelikler": {p: {"neon": 0, "astra": 0} for p in ONCELIK_PAYLARI},
        "makineler": {},
    }


def _butce_oku_sikica(
    vd: pathlib.Path,
    gun: str,
    tavan: dict[str, int],
    *,
    simdi: float | None = None,
) -> dict[str, Any]:
    """Fail-closed budget reader: missing file starts at 0, corrupt/unreadable file raises BuyukModelButceDoldu."""
    if bm_gecis_var(vd):
        return _bm_defter().oku_sikica(vd, gun, tavan, simdi=simdi)
    yol = vd / "butce.json"
    yarin = _ist_yarin_gece_yarisi_str(simdi)
    son = time.monotonic() + max(0.0, float(OKUMA_TEKRAR_SN))
    try:
        while True:
            try:
                ham = yol.read_text(encoding="utf-8")
                break
            except FileNotFoundError:
                return _bos_butce(gun, tavan)
            except PermissionError:
                # Windows: a writer is swapping the file in right now (os.replace). A healthy ledger must not be
                # reported as corrupt for that; retry briefly, then fail closed as before (F3).
                if time.monotonic() >= son:
                    raise
                time.sleep(0.002 + random.random() * 0.008)
        veri = json.loads(ham)
    except (OSError, ValueError) as e:
        raise BuyukModelButceDoldu(
            f"bütçe defteri okunamadı/bozuk ({yol.name}): {_temiz_metin(str(e), 120)}",
            en_erken_sifirlama=yarin,
        ) from e
    if not isinstance(veri, dict) or not isinstance(veri.get("tarih"), str) or not isinstance(veri.get("toplam"), dict):
        raise BuyukModelButceDoldu(
            f"bütçe defteri şeması bozuk ({yol.name})",
            en_erken_sifirlama=yarin,
        )
    if veri.get("tarih") != gun:
        return _bos_butce(gun, tavan)
    for m in ("neon", "astra"):
        val = veri["toplam"].get(m, 0)
        if isinstance(val, bool) or not isinstance(val, int) or val < 0:
            raise BuyukModelButceDoldu(
                f"bütçe defteri toplam.{m} değeri geçersiz ({yol.name})",
                en_erken_sifirlama=yarin,
            )
    if "oncelikler" in veri and not isinstance(veri["oncelikler"], dict):
        raise BuyukModelButceDoldu(
            f"bütçe defteri oncelikler alanı bozuk ({yol.name})",
            en_erken_sifirlama=yarin,
        )
    if "makineler" in veri and not isinstance(veri["makineler"], dict):
        raise BuyukModelButceDoldu(
            f"bütçe defteri makineler alanı bozuk ({yol.name})",
            en_erken_sifirlama=yarin,
        )
    # Inner counters (F12): every tier/host entry must be a dict whose neon/astra values, when present, are
    # non-negative ints. A string/list/None would raise a raw ValueError/AttributeError in the reservation
    # arithmetic and a negative count would open extra headroom, so both fail closed here instead.
    for alan in ("oncelikler", "makineler"):
        for ad, sayac in (veri.get(alan) or {}).items():
            gecerli = isinstance(sayac, dict) and all(
                not isinstance(sayac[m], bool) and isinstance(sayac[m], int) and sayac[m] >= 0
                for m in ("neon", "astra")
                if m in sayac
            )
            if not gecerli:
                raise BuyukModelButceDoldu(
                    f"bütçe defteri {alan}.{_temiz_metin(str(ad), 40)} değeri geçersiz ({yol.name})",
                    en_erken_sifirlama=yarin,
                )
    veri.setdefault("oncelikler", {p: {"neon": 0, "astra": 0} for p in ONCELIK_PAYLARI})
    veri.setdefault("makineler", {})
    veri["tavan"] = dict(tavan)
    return veri


def _katman_kullanim(veri: dict[str, Any], katman: str, model_kisa: str) -> int:
    k = (veri.get("oncelikler") or {}).get(katman)
    if not isinstance(k, dict):
        return 0
    try:
        return max(0, int(k.get(model_kisa, 0)))
    except (TypeError, ValueError):
        return 0


def _katman_kalan(
    veri: dict[str, Any],
    maks: int,
    tavan_map: dict[str, dict[str, int]],
    taban_map: dict[str, dict[str, int]],
    model_kisa: str,
    katman: str,
) -> int:
    """Calls `katman` can still make today if no other tier spends (same rules as _butce_kontrol_ve_ayir)."""
    mevcut_toplam = int((veri.get("toplam") or {}).get(model_kisa, 0) or 0)
    kendi_tavan = tavan_map[katman][model_kisa]
    diger_rezerv = sum(
        max(0, taban_map[k][model_kisa] - _katman_kullanim(veri, k, model_kisa))
        for k in taban_map
        if k != katman
    )
    kalan = min(
        kendi_tavan - _katman_kullanim(veri, katman, model_kisa),
        max(0, maks - diger_rezerv) - mevcut_toplam,
    )
    if taban_map[katman][model_kisa] == 0:
        kalan = min(kalan, kendi_tavan - mevcut_toplam)
    return max(0, kalan)


def butce_ozeti(
    *,
    veri_dizin: pathlib.Path | None = None,
    ayar: dict[str, Any] | None = None,
    simdi: float | None = None,
) -> dict[str, Any]:
    if bm_gecis_var(veri_dizin, ayar):
        return _bm_defter().ozet(veri_dizin=veri_dizin, ayar=ayar, simdi=simdi)
    vd = veri_dizin or veri_dizini(ayar)
    tavan, paylar, tabanlar = _tavan_pay_ve_tabanlar(ayar)
    tavan_map, taban_map = _oncelik_limitleri(tavan, paylar, tabanlar)
    gun = _ist_gun(simdi)
    bozuk = False
    bozuk_hata = None
    try:
        veri = _butce_oku_sikica(vd, gun, tavan, simdi=simdi)
    except BuyukModelButceDoldu as e:
        bozuk = True
        bozuk_hata = str(e)
        veri = _bos_butce(gun, tavan)
        veri["toplam"] = dict(tavan)
    kalan_map = {
        k: {
            m: 0 if bozuk else _katman_kalan(veri, int(tavan.get(m, 0)), tavan_map, taban_map, m, k)
            for m in ("neon", "astra")
        }
        for k in tavan_map
    }
    return {
        **veri,
        "bozuk": bozuk,
        "oncelik_kalan": kalan_map,
        **({"hata": bozuk_hata} if bozuk_hata else {}),
        "oncelik_paylari": paylar,
        "oncelik_tabanlari": tabanlar,
        "oncelik_tavanlari": tavan_map,
        "oncelik_tabanlari_adet": taban_map,
    }


def _butce_kontrol_ve_ayir(
    model_kisa: str,
    oncelik: str,
    *,
    veri_dizin: pathlib.Path,
    ayar: dict[str, Any] | None = None,
    simdi: float | None = None,
    tuket: bool = False,
) -> tuple[bool, str]:
    """Fail-closed priority budget check/reservation with per-tier reserved floors.

    - Lock timeout or corrupt/unreadable butce.json raises BuyukModelButceDoldu.
    - Each tier gets its own reserved floor that other tiers cannot consume.
    - When tuket=True, increments atomically under lock BEFORE the subprocess executes.
    """
    if bm_gecis_var(veri_dizin):
        return _bm_defter().kontrol_ve_ayir(model_kisa, oncelik, veri_dizin=veri_dizin, ayar=ayar, simdi=simdi, tuket=tuket)
    tavan, paylar, tabanlar = _tavan_pay_ve_tabanlar(ayar)
    tavan_map, taban_map = _oncelik_limitleri(tavan, paylar, tabanlar)
    gun = _ist_gun(simdi)
    maks = tavan.get(model_kisa, 0)
    etkin_onc = oncelik if oncelik in tavan_map else "komixi"
    kendi_tavan = tavan_map[etkin_onc][model_kisa]
    kendi_taban = taban_map[etkin_onc][model_kisa]
    makine = socket.gethostname() or "bilinmeyen"
    yol = veri_dizin / "butce.json"
    try:
        with _KILIT, _dosya_kilidi(veri_dizin / "butce.lock"):
            veri = _butce_oku_sikica(veri_dizin, gun, tavan, simdi=simdi)
            mevcut_toplam = int(veri["toplam"].get(model_kisa, 0))
            kendi_kullanim = int((veri["oncelikler"].get(etkin_onc) or {}).get(model_kisa, 0))
            diger_rezerv = sum(
                max(0, taban_map[k][model_kisa] - int((veri["oncelikler"].get(k) or {}).get(model_kisa, 0)))
                for k in taban_map
                if k != etkin_onc
            )
            toplam_izin = max(0, maks - diger_rezerv)
            if kendi_kullanim >= kendi_tavan:
                return False, (
                    f"günlük katman sınırı ({oncelik} {model_kisa} {kendi_kullanim}/{kendi_tavan}, "
                    f"toplam {mevcut_toplam}/{maks})"
                )
            if mevcut_toplam >= toplam_izin:
                return False, (
                    f"günlük bütçe sınırı ({model_kisa} toplam {mevcut_toplam}/{toplam_izin}, "
                    f"diğer katman rezervi {diger_rezerv}, tavan {maks}, öncelik={oncelik})"
                )
            if kendi_taban == 0 and mevcut_toplam >= kendi_tavan:
                return False, (
                    f"günlük bütçe sınırı ({model_kisa} {mevcut_toplam}/{kendi_tavan}, "
                    f"toplam tavan {maks}, öncelik={oncelik})"
                )
            if tuket:
                veri["toplam"][model_kisa] = mevcut_toplam + 1
                onc = veri["oncelikler"].setdefault(etkin_onc, {"neon": 0, "astra": 0})
                onc[model_kisa] = int(onc.get(model_kisa, 0)) + 1
                mak = veri["makineler"].setdefault(makine, {"neon": 0, "astra": 0})
                mak[model_kisa] = int(mak.get(model_kisa, 0)) + 1
                veri["son_guncelleme_utc"] = _utc_iso(simdi)
                _atomik_json_yaz(yol, veri)
            return True, ""
    except TimeoutError as e:
        # Transient lock contention is NOT budget exhaustion: retry in ~5 min, never block the VOD until midnight.
        raise BuyukModelKilitMesgul(
            str(e), en_erken_sifirlama=_ist_sonra_str(KILIT_MESGUL_SIFIRLAMA_SN, simdi),
        ) from e
    except OSError as e:
        # The ledger could not be written (e.g. Windows sharing violation that outlived the retry window).
        # Nothing was reserved; the caller must not send. Same transient, typed, fail-closed answer (F3).
        raise BuyukModelKilitMesgul(
            f"bütçe defteri yazılamadı ({yol.name}): {_temiz_metin(str(e), 120)}",
            en_erken_sifirlama=_ist_sonra_str(KILIT_MESGUL_SIFIRLAMA_SN, simdi),
        ) from e


def _butce_iade_et(
    model_kisa: str,
    oncelik: str,
    *,
    veri_dizin: pathlib.Path,
    ayar: dict[str, Any] | None = None,
    simdi: float | None = None,
) -> None:
    """Refund 1 unit ONLY on pre-send failure (before subprocess execution)."""
    _butce_iade_kanitli(model_kisa, oncelik, veri_dizin=veri_dizin, ayar=ayar, simdi=simdi)


def _butce_iade_kanitli(
    model_kisa: str,
    oncelik: str,
    *,
    veri_dizin: pathlib.Path,
    ayar: dict[str, Any] | None = None,
    simdi: float | None = None,
) -> bool:
    """`_butce_iade_et` with proof: True iff the refund was written to the ledger (v4 F7)."""
    if bm_gecis_var(veri_dizin):
        return _bm_defter().iade_et(model_kisa, oncelik, veri_dizin=veri_dizin, ayar=ayar, simdi=simdi)
    tavan, paylar, _ = _tavan_pay_ve_tabanlar(ayar)
    oncelik = oncelik if oncelik in paylar else "komixi"  # same tier key the reservation used (C1)
    gun = _ist_gun(simdi)
    makine = socket.gethostname() or "bilinmeyen"
    yol = veri_dizin / "butce.json"
    try:
        with _KILIT, _dosya_kilidi(veri_dizin / "butce.lock"):
            veri = _butce_oku_sikica(veri_dizin, gun, tavan, simdi=simdi)
            veri["toplam"][model_kisa] = max(0, int(veri["toplam"].get(model_kisa, 0)) - 1)
            onc = veri["oncelikler"].get(oncelik)
            if isinstance(onc, dict):
                onc[model_kisa] = max(0, int(onc.get(model_kisa, 0)) - 1)
            mak = veri["makineler"].get(makine)
            if isinstance(mak, dict):
                mak[model_kisa] = max(0, int(mak.get(model_kisa, 0)) - 1)
            veri["son_guncelleme_utc"] = _utc_iso(simdi)
            _atomik_json_yaz(yol, veri)
        return True
    except (TimeoutError, BuyukModelButceDoldu, OSError):
        return False


def engelli_kaydet(
    hat: str,
    neden: str,
    *,
    en_erken_sifirlama: str | None = None,
    saglayicilar: dict[str, Any] | None = None,
    butce_siniri: bool = False,
    veri_dizin: pathlib.Path | None = None,
    simdi: float | None = None,
    oncelik: str | None = None,
) -> None:
    vd = veri_dizin or veri_dizini()
    if bm_gecis_var(vd):  # v4: one immutable event file per block (B1-B3); `engelli.json` is no longer written
        return _bm_engel().kaydet(
            oncelik=oncelik, hat=hat, neden=_temiz_metin(neden, 300), saglayicilar=saglayicilar or {},
            bitis_epoch=_tarih_epoch(en_erken_sifirlama or ""), butce_siniri=butce_siniri, veri_dizin=vd, simdi=simdi)
    kayit = {
        "zaman_utc": _utc_iso(simdi),
        "tarih_ist": _ist_gun(simdi),
        "hat": hat,
        "neden": _temiz_metin(neden, 300),
        "en_erken_sifirlama": en_erken_sifirlama,
        "butce_siniri": butce_siniri,
        "saglayicilar": saglayicilar or {},
    }
    try:
        _atomik_json_yaz(vd / "engelli.json", kayit)
    except OSError:
        pass


def engelli_oku(veri_dizin: pathlib.Path | None = None) -> dict[str, Any] | None:
    vd = veri_dizin or veri_dizini()
    if bm_gecis_var(vd):  # v4: the latest still-active event, in the base record's shape
        return _bm_engel().taban_bicimi(_bm_engel().son_kayit(time.time(), veri_dizin=vd))
    veri = _json_oku(vd / "engelli.json", None)
    return veri if isinstance(veri, dict) else None


def _gunluk_yaz(veri_dizin: pathlib.Path, kayit: dict[str, Any]) -> None:
    try:
        veri_dizin.mkdir(parents=True, exist_ok=True)
        yol = veri_dizin / "cagri-gunluk.jsonl"
        with _KILIT:
            with open(yol, "a", encoding="utf-8") as f:
                f.write(json.dumps(kayit, ensure_ascii=False) + "\n")
    except OSError:
        pass


# ---------------------------------------------------------------- JSON & Schema Validation

def json_cikar(ham: str) -> Any:
    """Extract strict JSON object/array from raw model text (strips markdown fences if present)."""
    s = str(ham or "").strip()
    if not s:
        raise ValueError("boş yanıt")
    s = re.sub(r"^```(?:json)?\s*|\s*```$", "", s, flags=re.I | re.S).strip()
    try:
        return json.loads(s)
    except ValueError:
        pass
    # Fallback: outermost JSON object or array
    for ac, kapa in (("{", "}"), ("[", "]")):
        i = s.find(ac)
        j = s.rfind(kapa)
        if i != -1 and j > i:
            try:
                return json.loads(s[i : j + 1])
            except ValueError:
                pass
    raise ValueError(f"geçersiz JSON: {_temiz_metin(s, 180)}")


def _tip_uygun_mu(deger: Any, tip: str) -> bool:
    if tip == "null":
        return deger is None
    if tip == "boolean":
        return isinstance(deger, bool)
    if tip == "integer":
        return isinstance(deger, int) and not isinstance(deger, bool)
    if tip == "number":
        return isinstance(deger, (int, float)) and not isinstance(deger, bool) and math.isfinite(deger)
    if tip == "string":
        return isinstance(deger, str)
    if tip == "array":
        return isinstance(deger, list)
    if tip == "object":
        return isinstance(deger, dict)
    return True


def _nesne_semasi_mi(dugum: dict[str, Any]) -> bool:
    t = dugum.get("type")
    if t == "object" or (isinstance(t, list) and "object" in t):
        return True
    return "properties" in dugum


def _bos_olabilir_yap(alt: dict[str, Any]) -> dict[str, Any]:
    """Express an optional property schema as nullable under OpenAI strict structured outputs."""
    out = dict(alt)
    if _nesne_semasi_mi(out):
        t = out.get("type")
        if isinstance(t, list) and "null" in t:
            return out
        return {"anyOf": [out, {"type": "null"}]}
    if "type" in out:
        t = out["type"]
        if isinstance(t, str):
            if t != "null":
                out["type"] = [t, "null"]
        elif isinstance(t, list):
            if "null" not in t:
                out["type"] = [*t, "null"]
        if isinstance(out.get("enum"), list) and None not in out["enum"]:
            out["enum"] = [*out["enum"], None]
        return out
    for anahtar in ("anyOf", "oneOf"):
        if isinstance(out.get(anahtar), list):
            dallar = list(out[anahtar])
            if not any(isinstance(x, dict) and x.get("type") == "null" for x in dallar):
                dallar.append({"type": "null"})
            out[anahtar] = dallar
            return out
    return {"anyOf": [out, {"type": "null"}]}


_OPENAI_SIKI_IZINLI_ANAHTARLAR = frozenset({
    "type", "properties", "required", "additionalProperties", "items",
    "enum", "const", "anyOf", "$ref", "$defs", "title", "description",
    # Base-model string/number/array constraints supported by OpenAI Structured Outputs
    # (https://developers.openai.com/api/docs/guides/structured-outputs, checked 2026-12-21).
    "minLength", "maxLength", "pattern", "format",
    "minimum", "maximum", "exclusiveMinimum", "exclusiveMaximum", "multipleOf",
    "minItems", "maxItems",
})
_OPENAI_SIKI_FORMATLAR = frozenset({
    "date-time", "time", "date", "duration", "email", "hostname", "ipv4", "ipv6", "uuid",
})


def _siki_sema_dugum(dugum: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(dugum, dict):
        raise ValueError(f"Strict şema düğümü dict olmalı, gelen: {type(dugum).__name__}")
    # Reject unsupported contracts before spending a model call; never silently discard or invert a rule.
    desteklenmeyen = sorted(set(dugum.keys()) - _OPENAI_SIKI_IZINLI_ANAHTARLAR)
    if desteklenmeyen:
        raise ValueError(f"Strict şemada desteklenmeyen anahtar: {desteklenmeyen}")
    if "format" in dugum and dugum["format"] not in _OPENAI_SIKI_FORMATLAR:
        raise ValueError(f"Strict şemada desteklenmeyen format: {dugum['format']!r}")
    if "additionalProperties" in dugum and dugum["additionalProperties"] is not False:
        raise ValueError(
            "Strict şemada additionalProperties yalnız False olabilir "
            f"(gelen: {type(dugum['additionalProperties']).__name__})"
        )
    tip = dugum.get("type")
    if (tip == "array" or isinstance(tip, list) and "array" in tip) and not isinstance(dugum.get("items"), dict):
        raise ValueError("Strict array şemasında items nesnesi zorunlu")
    out: dict[str, Any] = {}
    for k, v in dugum.items():
        if k == "properties" and isinstance(v, dict):
            continue  # normalized below with required + nullable optionals
        if k == "items":
            if not isinstance(v, dict):
                raise ValueError("Strict array şemasında items nesnesi zorunlu")
            out[k] = _siki_sema_dugum(v)
        elif k == "anyOf":
            if not isinstance(v, list) or not v or not all(isinstance(x, dict) for x in v):
                raise ValueError("Strict şemada anyOf boş olmayan nesne listesi olmalı")
            out[k] = [_siki_sema_dugum(x) for x in v]
        elif k == "$defs":
            if not isinstance(v, dict) or not all(isinstance(dv, dict) for dv in v.values()):
                raise ValueError("Strict şemada $defs nesne sözlüğü olmalı")
            out[k] = {dk: _siki_sema_dugum(dv) for dk, dv in v.items()}
        else:
            out[k] = copy.deepcopy(v)

    if _nesne_semasi_mi(dugum):
        ham_props = dugum.get("properties")
        if not isinstance(ham_props, dict):
            raise ValueError("Strict object şemasında properties nesnesi zorunlu (serbest biçimli nesne desteklenmez)")
        ham_req = dugum.get("required")
        if ham_req is not None:
            if not isinstance(ham_req, list) or not all(isinstance(r, str) for r in ham_req):
                raise ValueError("Strict object şemasında required string listesi olmalı")
            eksik_tanim = [r for r in ham_req if r not in ham_props]
            if eksik_tanim:
                raise ValueError(f"Strict şemada properties tanımı olmayan required alan(lar): {eksik_tanim}")
        mevcut_zorunlu = set(ham_req or [])
        yeni_props: dict[str, Any] = {}
        for pk, pv in ham_props.items():
            if not isinstance(pv, dict):
                raise ValueError(f"Strict şemada özellik tanımı dict olmalı: {pk}")
            alt = _siki_sema_dugum(pv)
            if pk not in mevcut_zorunlu:
                alt = _bos_olabilir_yap(alt)
            yeni_props[pk] = alt
        out["properties"] = yeni_props
        out["required"] = list(yeni_props.keys())
        out["additionalProperties"] = False
    return out


def siki_sema(sema: dict[str, Any]) -> dict[str, Any]:
    """Normalize a JSON Schema for OpenAI/Codex strict structured outputs.

    Guarantees on every object node (root, nested, array items, combinators, defs):
      - "additionalProperties": False
      - "required" lists every key in "properties"
      - properties absent from the input "required" list become nullable
    Rejects schemas that strict mode cannot represent without changing meaning.
    Idempotent and non-mutating.
    """
    if not isinstance(sema, dict):
        raise TypeError(f"sema dict olmalı, gelen: {type(sema).__name__}")
    if sema.get("type") != "object" or "anyOf" in sema:
        raise ValueError("Strict şemanın kökü object olmalı; kökte anyOf kullanılamaz")
    return _siki_sema_dugum(sema)


def sema_dogrula(veri: Any, sema: dict[str, Any], yol: str = "$", *, opsiyonel_null: bool = False) -> list[str]:
    """Validate parsed JSON against a lightweight JSON Schema subset -> list of error strings.

    When `opsiyonel_null=True` (prompt-only Gemini path & cache check), properties absent from `required`
    may be omitted OR explicitly set to `null`.
    """
    if not isinstance(sema, dict):
        return []
    hatalar: list[str] = []
    for comb in ("anyOf", "oneOf"):
        dallar = sema.get(comb)
        if isinstance(dallar, list) and dallar:
            eslesen = sum(
                not sema_dogrula(veri, dal, yol, opsiyonel_null=opsiyonel_null)
                for dal in dallar
                if isinstance(dal, dict)
            )
            if eslesen == 0 or (comb == "oneOf" and eslesen != 1):
                hatalar.append(f"{yol}: {comb} eşleşen dal sayısı {eslesen}")
                return hatalar
    if "type" in sema:
        tipler = sema["type"] if isinstance(sema["type"], list) else [sema["type"]]
        if not any(_tip_uygun_mu(veri, t) for t in tipler):
            hatalar.append(f"{yol}: beklenen tip {tipler}, gelen {type(veri).__name__}")
            return hatalar
    if "enum" in sema and veri not in sema["enum"]:
        hatalar.append(f"{yol}: değer izinli listede değil ({sema['enum']})")
    if isinstance(veri, (int, float)) and not isinstance(veri, bool):
        if "minimum" in sema and veri < sema["minimum"]:
            hatalar.append(f"{yol}: {veri} < minimum {sema['minimum']}")
        if "maximum" in sema and veri > sema["maximum"]:
            hatalar.append(f"{yol}: {veri} > maximum {sema['maximum']}")
    if isinstance(veri, str):
        if "minLength" in sema and len(veri) < sema["minLength"]:
            hatalar.append(f"{yol}: uzunluk < {sema['minLength']}")
        if "maxLength" in sema and len(veri) > sema["maxLength"]:
            hatalar.append(f"{yol}: uzunluk > {sema['maxLength']}")
    if isinstance(veri, dict):
        zorunlu = set(sema.get("required") or [])
        for req in sema.get("required") or []:
            if req not in veri:
                hatalar.append(f"{yol}.{req}: zorunlu alan eksik")
        props = sema.get("properties") or {}
        if sema.get("additionalProperties") is False:
            for k in veri:
                if k not in props:
                    hatalar.append(f"{yol}.{k}: tanımsız alan")
        for k, sub in props.items():
            if k in veri:
                if opsiyonel_null and veri[k] is None and k not in zorunlu:
                    continue
                hatalar.extend(sema_dogrula(veri[k], sub, f"{yol}.{k}", opsiyonel_null=opsiyonel_null))
    if isinstance(veri, list):
        if "minItems" in sema and len(veri) < sema["minItems"]:
            hatalar.append(f"{yol}: öğe sayısı < {sema['minItems']}")
        if "maxItems" in sema and len(veri) > sema["maxItems"]:
            hatalar.append(f"{yol}: öğe sayısı > {sema['maxItems']}")
        if isinstance(sema.get("items"), dict):
            for idx, item in enumerate(veri):
                hatalar.extend(sema_dogrula(item, sema["items"], f"{yol}[{idx}]", opsiyonel_null=opsiyonel_null))
    return hatalar


# ---------------------------------------------------------------- SHA-256 Content Cache

def _dosya_sha256(yol: pathlib.Path) -> str:
    h = hashlib.sha256()
    with open(yol, "rb") as f:
        while True:
            parca = f.read(1 << 20)
            if not parca:
                break
            h.update(parca)
    return h.hexdigest()


def _onbellek_anahtari(
    *,
    rol: str,
    model: str,
    prompt: str,
    medyalar: list[pathlib.Path],
    gorseller: list[pathlib.Path],
    sema: dict[str, Any] | None,
    proxy_bilgi: tuple[Any, ...],
) -> str:
    payload = {
        "v": API_SURUM,
        "rol": rol,
        "model": model,
        "prompt": hashlib.sha256(prompt.encode("utf-8")).hexdigest(),
        "medyalar": [_dosya_sha256(p) for p in medyalar],
        "gorseller": [_dosya_sha256(p) for p in gorseller],
        "sema": hashlib.sha256(json.dumps(sema, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest() if sema else None,
        "proxy": list(proxy_bilgi),
    }
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode("utf-8")).hexdigest()


# ---------------------------------------------------------------- CLI Execution

def _yankisiz(metin: str, *yankilar: str) -> str:
    """`metin` with every echo of `yankilar` (prompt, model reply) removed — whole text first, then line by line —
    so only the CLI's own words are left for quota/transient detection (F8)."""
    s = str(metin or "")
    for y in yankilar:
        y = str(y or "")
        if len(y.strip()) >= 8:
            s = s.replace(y, " ").replace(y.strip(), " ")
        for satir in y.splitlines():
            satir = satir.strip()
            if len(satir) >= 16:
                s = s.replace(satir, " ")
    return s


def _gemini_cli_calistir(
    prompt: str,
    *,
    model: str = NEON_MODEL,
    medya_dosyalari: list[pathlib.Path] | None = None,
    timeout: int = 240,
    proxy: bool = True,
    proxy_yukseklik: int = 480,
    proxy_fps: int | None = None,
    sadece_ses: bool = False,
    dikis=None,
) -> tuple[str, dict[str, Any]]:
    """Run headless Gemini CLI in an isolated GEMINI_CLI_HOME with optional staged media proxies."""
    _model_yasak_kontrol(model)
    try:
        cmd_base = gemini_komutu()
    except BuyukModelHatasi as e:
        raise _GonderimOncesiHata(str(e)) from e
    with _izole_gemini_home() as (iso_home, work_dir):
        at_refs: list[str] = []
        proxy_bilgileri: list[dict[str, Any]] = []
        try:
            for idx, m_yol in enumerate(medya_dosyalari or []):
                p = pathlib.Path(m_yol)
                if not p.is_file():
                    raise _GonderimOncesiHata(f"Medya dosyası bulunamadı: {p}")
                if proxy and (p.suffix.lower() in VIDEO_UZANTI or p.suffix.lower() in SES_UZANTI or sadece_ses):
                    staged = medya_proxy_hazirla(
                        p,
                        work_dir,
                        ad_onek=f"girdi_{idx}",
                        max_yukseklik=proxy_yukseklik,
                        fps=proxy_fps,
                        sadece_ses=sadece_ses,
                    )
                else:
                    staged = work_dir / f"girdi_{idx}{p.suffix.lower() or '.bin'}"
                    shutil.copy2(p, staged)
                at_refs.append(f"@{staged.name}")
                proxy_bilgileri.append({"ad": staged.name, "boyut_bayt": staged.stat().st_size})
        except _GonderimOncesiHata:
            raise
        except (BuyukModelHatasi, OSError) as e:
            raise _GonderimOncesiHata(str(e)) from e

        tam_prompt = (" ".join(at_refs) + "\n\n" + prompt) if at_refs else prompt
        env = os.environ.copy()
        env["GEMINI_CLI_HOME"] = str(iso_home)
        env["GEMINI_CLI_TRUST_WORKSPACE"] = "true"
        env["PYTHONUTF8"] = "1"
        env.setdefault("NO_COLOR", "1")

        # Pass long prompts via stdin to avoid OS argv limits (32 KB on Windows),
        # while keeping @media references in -p so Gemini CLI always attaches media.
        # For short prompts, explicitly close stdin (DEVNULL) so Gemini CLI never blocks waiting for pipe EOF.
        if len(tam_prompt) > 6000:
            p_kisa = (
                " ".join(at_refs) + " Process the full instructions on stdin and reply strictly as requested."
                if at_refs
                else "Process the full instructions on stdin and reply strictly as requested."
            )
            cmd = [*cmd_base, "-m", model, "-o", "json", "--skip-trust", "-p", p_kisa]
            run_kwargs: dict[str, Any] = {"input": prompt}
        else:
            cmd = [*cmd_base, "-m", model, "-o", "json", "--skip-trust", "-p", tam_prompt]
            run_kwargs = {"stdin": subprocess.DEVNULL}

        if dikis is not None:  # v4 M9: digest of every staged file, immediately before the spawn
            dikis([work_dir / ref[1:] for ref in at_refs])
        try:
            r = subprocess.run(
                cmd,
                cwd=str(work_dir),
                env=env,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout,
                creationflags=CREATE_NO_WINDOW,
                **run_kwargs,
            )
        except (FileNotFoundError, PermissionError) as e:
            raise _GonderimOncesiHata(f"Gemini CLI başlatılamadı: {e}") from e
        birlesik_hata = ((r.stderr or "") + "\n" + (r.stdout or "")).strip()
        stdout = (r.stdout or "").strip()
        # The CLI's OWN error text: its stderr without any echo of the prompt, plus the `error` field of its
        # JSON envelope. stdout outside that field is the model's reply and is never scanned for quota (F8).
        cli_stderr = _yankisiz(r.stderr or "", tam_prompt, prompt)
        if r.returncode != 0:
            zarf_hatasi = ""
            try:
                z = json.loads(stdout)
                if isinstance(z, dict) and z.get("error"):
                    zarf_hatasi = str(z["error"])
            except ValueError:
                pass
            raise BuyukModelCliHatasi(
                f"Gemini CLI çıkış {r.returncode}: {_temiz_metin(birlesik_hata, 350)}",
                cli_metni=(cli_stderr + "\n" + zarf_hatasi).strip(),
            )
        try:
            zarf = json.loads(stdout)
        except ValueError:
            # Some CLI versions print noise lines before JSON object
            try:
                zarf = json_cikar(stdout)
            except ValueError as e:
                raise BuyukModelCliHatasi(
                    f"Gemini CLI çıktısı JSON değil: {_temiz_metin(str(e), 200)}", cli_metni=cli_stderr.strip(),
                ) from e
        if not isinstance(zarf, dict):
            raise BuyukModelHatasi("Gemini CLI JSON zarfı nesne değil")
        if zarf.get("error"):
            raise BuyukModelCliHatasi(
                f"Gemini CLI hata: {_temiz_metin(str(zarf['error']), 350)}", cli_metni=str(zarf["error"]),
            )
        yanit = zarf.get("response")
        if not isinstance(yanit, str) or not yanit.strip():
            raise BuyukModelHatasi("Gemini CLI boş response döndürdü")
        meta = {
            "session_id": zarf.get("session_id"),
            "proxy": proxy_bilgileri,
        }
        return yanit.strip(), meta


def _codex_cli_calistir(
    prompt: str,
    *,
    model: str = ASTRA_MODEL,
    medyalar: list[pathlib.Path] | None = None,
    gorseller: list[pathlib.Path] | None = None,
    sema: dict[str, Any] | None = None,
    timeout: int = 300,
    dikis=None,
) -> tuple[str, dict[str, Any]]:
    """Run headless Codex CLI isolated from user config/rules, prompt on stdin. A video travels as Claude's contact
    sheets with the same no-audio rule; `dikis` checks the sources before they are read and again before the spawn."""
    _model_yasak_kontrol(model)
    try:
        cmd_base = codex_komutu()
    except BuyukModelHatasi as e:
        raise _CliYok(str(e)) from e
    kaynaklar = [pathlib.Path(x) for x in (*(medyalar or []), *(gorseller or []))]
    with (tempfile.TemporaryDirectory(prefix="codex-iso-") as td,
          tempfile.TemporaryDirectory(prefix="komixi-kare-", ignore_cleanup_errors=True) as kare_dizini):
        tdp = pathlib.Path(td)
        if medyalar:
            if dikis is not None:
                dikis(kaynaklar)
            try:
                prompt, gorseller = _bm_claude().dosyali_girdi(prompt, medyalar, gorseller or [],
                                                               pathlib.Path(kare_dizini), timeout)
            except _GonderimOncesiHata:
                raise
            except (OSError, ValueError, subprocess.SubprocessError, BuyukModelHatasi) as e:
                raise _GonderimOncesiHata(f"Video kareleri hazırlanamadı ({type(e).__name__})") from e
        cmd = [
            *cmd_base,
            "exec",
            "--model",
            model,
            "--ignore-user-config",
            "--ignore-rules",
            "--skip-git-repo-check",
            "--ephemeral",
            "--sandbox",
            "read-only",
            "--json",
            "-C",
            str(tdp),
        ]
        if sema is not None:
            try:
                siki = siki_sema(sema)
            except (ValueError, TypeError) as e:
                raise BuyukModelHatasi(f"Geçersiz strict şema ({model}): {e}") from e
            sema_yolu = tdp / "schema.json"
            sema_yolu.write_text(json.dumps(siki, ensure_ascii=False, indent=2), encoding="utf-8")
            cmd.extend(["--output-schema", str(sema_yolu)])
        for img in gorseller or []:
            p = pathlib.Path(img)
            if not p.is_file():
                raise _GonderimOncesiHata(f"Görsel dosyası bulunamadı: {p}")
            cmd.extend(["-i", str(p)])
        cmd.append("-")

        env = os.environ.copy()
        env["PYTHONUTF8"] = "1"
        if dikis is not None:  # v4 M9: digest of every file argument, immediately before the spawn
            dikis(kaynaklar)
        try:
            r = subprocess.run(
                cmd,
                cwd=str(tdp),
                env=env,
                input=prompt,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout,
                creationflags=CREATE_NO_WINDOW,
            )
        except (FileNotFoundError, PermissionError) as e:
            raise _CliYok(f"Codex CLI başlatılamadı: {e}") from e
        son_mesaj = ""
        hata_metinleri: list[str] = []
        for line in (r.stdout or "").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                ev = json.loads(line)
            except ValueError:
                continue
            if not isinstance(ev, dict):
                continue
            if ev.get("type") == "item.completed":
                item = ev.get("item") or {}
                if item.get("type") == "agent_message" and item.get("text"):
                    son_mesaj = str(item["text"])
            elif ev.get("type") in ("error", "turn.failed"):
                msg = ev.get("message") or (ev.get("error") or {}).get("message") or str(ev)
                hata_metinleri.append(str(msg))
        if r.returncode != 0 or (not son_mesaj and hata_metinleri):
            detay = " | ".join(hata_metinleri) or (r.stderr or "") or (r.stdout or "")
            # CLI's own error text: its error/turn.failed events, else its stderr without prompt/reply echoes.
            # Agent messages on stdout are the model's reply and are never scanned for quota (F8).
            cli_metni = " | ".join(hata_metinleri) or _yankisiz(r.stderr or "", prompt, son_mesaj)
            raise BuyukModelCliHatasi(
                f"Codex CLI çıkış {r.returncode}: {_temiz_metin(detay, 350)}", cli_metni=cli_metni.strip(),
            )
        if not son_mesaj.strip():
            raise BuyukModelHatasi("Codex CLI boş yanıt döndürdü")
        return son_mesaj.strip(), {"ses_dinlenmedi": True} if medyalar else {}


# ---------------------------------------------------------------- Unified Orchestration

def _sema_talimati(sema: dict[str, Any] | None) -> str:
    if not sema:
        return ""
    return (
        "\n\nReturn ONLY a single valid JSON value matching this JSON Schema (no markdown fences, no commentary):\n"
        + json.dumps(sema, ensure_ascii=False)
    )


SES_DUYMAYANLAR = frozenset({"claude", "codex"})  # they judge a video from still frames and the transcript
_PROMPT_SEMA_SAGLAYICILAR = frozenset({"gemini", "antigravity", "claude"})


def _tek_saglayici_cagir(
    saglayici: str,
    model: str,
    prompt: str,
    *,
    medyalar: list[pathlib.Path],
    gorseller: list[pathlib.Path],
    sema: dict[str, Any] | None,
    timeout: int,
    proxy: bool,
    proxy_yukseklik: int,
    proxy_fps: int | None,
    sadece_ses: bool,
    retry_bekle_sn: float,
    calistirici=None,
    butce_ayir=None,
    butce_iade=None,
    tek_gonderim: bool = False,
    dikis=None,
    sinyal=None,
) -> tuple[Any, dict[str, Any]]:
    """Invoke one provider with 1x retry on JSON/schema error and 1x retry on transient 5xx.

    Every subprocess attempt reserves 1 budget unit BEFORE execution (fail-closed); only pre-send
    setup failures refund the unit. Retries, timeouts, and failed CLI runs stay counted.
    """
    if sema is not None and saglayici == "codex":
        try:
            etkin_sema = siki_sema(sema)
        except (ValueError, TypeError) as e:
            raise BuyukModelHatasi(f"Geçersiz strict şema ({saglayici}/{model}): {e}") from e
    else:
        etkin_sema = sema
    # Transports without native structured output get the schema as prompt text; the same set validates with
    # optional-null tolerance, so the prompt contract and its validator can never drift apart per transport.
    prompt_semasi = saglayici in _PROMPT_SEMA_SAGLAYICILAR
    istenen_prompt = prompt + _sema_talimati(etkin_sema) if (etkin_sema and prompt_semasi) else prompt
    # tek_gonderim (v4 F4): exactly one reserve + dispatch; transient and schema failures go back to the stage.
    gecici_denendi = bool(tek_gonderim)
    sema_denendi = bool(tek_gonderim)

    def _kos(p_metin: str) -> tuple[str, dict[str, Any]]:
        if calistirici is not None:
            if dikis is not None:
                dikis([*medyalar, *gorseller])
            return calistirici(
                saglayici=saglayici,
                model=model,
                prompt=p_metin,
                medyalar=medyalar,
                gorseller=gorseller,
                sema=etkin_sema,
                timeout=timeout,
            )
        if saglayici == "gemini":
            tum_medya = [*medyalar, *gorseller]
            return _gemini_cli_calistir(
                p_metin,
                model=model,
                medya_dosyalari=tum_medya,
                timeout=timeout,
                proxy=proxy,
                proxy_yukseklik=proxy_yukseklik,
                proxy_fps=proxy_fps,
                sadece_ses=sadece_ses,
                dikis=dikis,
            )
        if saglayici in SES_DUYMAYANLAR and sadece_ses and medyalar:
            raise _GonderimOncesiHata("Bu hakem ses girdisini dinleyemez")
        if saglayici == "codex":
            return _codex_cli_calistir(
                p_metin,
                model=model,
                medyalar=medyalar,
                gorseller=gorseller,
                sema=etkin_sema,
                timeout=timeout,
                dikis=dikis,
            )
        if saglayici == "antigravity":
            import bm_antigravity
            return bm_antigravity.calistir(p_metin, medyalar=medyalar, gorseller=gorseller,
                                           timeout=timeout, dikis=dikis)
        if saglayici == "claude":
            return _bm_claude().calistir(p_metin, model=model, medyalar=medyalar, gorseller=gorseller,
                                         timeout=timeout, dikis=dikis, sinyal=sinyal)
        raise _GonderimOncesiHata(f"Desteklenmeyen sağlayıcı: {saglayici}")

    while True:
        if butce_ayir is not None:
            butce_ayir()
        try:
            ham, meta = _kos(istenen_prompt)
        except _GonderimOncesiHata as e:
            if butce_iade is not None:
                butce_iade()
            raise BuyukModelHatasi(str(e)) from e
        except subprocess.TimeoutExpired as e:
            # str(TimeoutExpired) is the whole command line, i.e. the prompt: never scan it, never echo it (F8).
            # A timeout is transient: one retry, then a plain error.
            if not gecici_denendi:
                gecici_denendi = True
                if retry_bekle_sn > 0:
                    time.sleep(retry_bekle_sn)
                continue
            raise BuyukModelHatasi(f"{saglayici} CLI zaman aşımı ({timeout} sn, {1 if tek_gonderim else 2} deneme)") from e
        except _KotaHatasi:
            raise  # the transport classified its own error (reset time, covered models)
        except (BuyukModelHatasi, OSError) as e:
            hata_str = str(e)
            # Text the CLI itself produced. A plain BuyukModelHatasi (a runner without echo, or a test fake) is
            # its own message; a CLI error carries the echo-free text separately.
            cli_metni = e.cli_metni if isinstance(e, BuyukModelCliHatasi) else hata_str
            if isinstance(e, BuyukModelHatasi) and kota_hatasi_mi(cli_metni):
                raise _KotaHatasi(hata_str, cli_metni=cli_metni) from e
            if not gecici_denendi and gecici_hata_mi(cli_metni):
                gecici_denendi = True
                if retry_bekle_sn > 0:
                    time.sleep(retry_bekle_sn)
                continue
            raise BuyukModelHatasi(hata_str) from e

        if etkin_sema is None:
            return ham, meta
        try:
            veri = json_cikar(ham)
            hatalar = sema_dogrula(veri, etkin_sema, opsiyonel_null=prompt_semasi)
            if hatalar:
                raise ValueError("; ".join(hatalar[:6]))
            return veri, meta
        except ValueError as ve:
            if not sema_denendi:
                sema_denendi = True
                istenen_prompt = (
                    f"{prompt}{_sema_talimati(etkin_sema)}\n\n"
                    f"PREVIOUS OUTPUT FAILED VALIDATION ({ve}). Return ONLY corrected valid JSON."
                )
                continue
            raise BuyukModelHatasi(f"JSON/şema doğrulama hatası ({saglayici}/{model}): {ve}") from ve


class _DikisHatasi(_GonderimOncesiHata):
    """v4 M9: a file about to be handed to a CLI does not carry the digest of its expected edge."""


class _Dikis:
    """Seam hook of one handle call: digests the files in dispatch order and compares them with the handles."""

    def __init__(self, beklenen: list[str]):
        self.beklenen, self.ozetler = list(beklenen), []

    def __call__(self, dosyalar) -> None:
        try:
            ozetler = [_dosya_sha256(pathlib.Path(d)) for d in dosyalar]
        except OSError as e:
            raise _DikisHatasi(f"dikiş: gönderilecek dosya okunamadı ({type(e).__name__})") from e
        if ozetler != self.beklenen:
            raise _DikisHatasi("dikiş: gönderilecek baytlar tutamacın özetini tutmuyor")
        self.ozetler = ozetler


def _bm_anlik():
    import bm_anlik
    return bm_anlik


def _bm_claude():
    import bm_claude
    return bm_claude


# ---- Astra's own faults (login, model, server, time-out). Not a quota: never a cooldown, never on the shared board, and
#      never a reason for the single vote (`klip_juri.TEK_OY_NEDENLERI`).
ASTRA_ARIZA_AD = "astra-ariza.json"
ASTRA_ARIZA_GUN_AD = "astra-ariza-gun.json"  # {"gun"}: the last budget day on which a fault used up one of Astra's units
ASTRA_ARIZA_SN = 2 * 3600       # Astra's pause; shorter than the 3-hourly round, so that every round asks once again
ASTRA_KLIP_BEKLE_SN = 4 * 3600  # the clip that met a passing fault sits one round out: a clip which itself breaks Astra
                                # must not pause it for all the others in every round
ASTRA_KALICI = ("giris", "model", "kurulum")
# A refresh that failed on the way (network, 5xx) clears by itself; one that was refused does not.
_ASTRA_GIRIS = re.compile(r"unauthori[sz]ed|\b(?:http|status|code|error)\W{0,3}401\b|(?:log|sign)(?:ing)? in again|not logged in"
                          r"|codex login|codex to authenticate|\byour (?:\w+ )?session has (?:expired|ended)"
                          r"|refresh[ _]token\b[^\n]{0,40}\b(?:40[01]|reused|already been used|expired|revoked|invalid|rejected)"
                          r"|refresh_token_\w+|token[ _](?:is |was |has )?(?:been )?(?:expired|revoked|invalidated)", re.I)
# The sentence must be about the model itself ("model `x` does not exist"), not about its output, stream or input.
_MODEL_ADI = r"(?:[`'\"][^`'\"\n]{1,60}[`'\"]|[\w./-]*\d[\w./-]*)"
_ASTRA_MODEL_YOK = re.compile(
    r"model_not_found|\b(?:unknown|invalid|unsupported) model(?: (?:name|id|slug))?(?=\s*(?:$|[:.,;)]|" + _MODEL_ADI + r"))"
    r"|\bmodel(?: provider)?(?: " + _MODEL_ADI + r")? (?:is |was )?(?:does not exist|not found|not supported|requires a newer version)",
    re.I | re.M)


def _astra_ariza_turu(e: Exception) -> str:
    """Which fault a failed Astra call met, read from the CLI's own text only. "giris" (login expired), "model" (unknown
    model, or a program too old for it) and "kurulum" (no program) cannot clear by themselves; "hata" (server, time-out)
    can; "cevap" is an unusable answer, perhaps the clip's own doing. "" is a local failure of ours, not Astra's."""
    asil = e.__cause__
    if isinstance(asil, _CliYok):
        return "kurulum"
    if isinstance(asil, _GonderimOncesiHata):
        return ""
    if isinstance(asil, ValueError):
        return "cevap"
    metin = asil.cli_metni if isinstance(asil, BuyukModelCliHatasi) else str(asil) if isinstance(asil, BuyukModelHatasi) else ""
    return "giris" if _ASTRA_GIRIS.search(metin) else "model" if _ASTRA_MODEL_YOK.search(metin) else "hata"


def astra_arizasi(veri_dizin: pathlib.Path) -> dict[str, Any] | None:
    """The fault Astra was last paused for: {"tur", "zaman_epoch", "bitis_epoch"}. It stays after the pause, until Astra
    answers again; None when there is none (or the record cannot be read: Astra is then simply asked)."""
    k = _json_oku(veri_dizin / ASTRA_ARIZA_AD, None)
    if (isinstance(k, dict) and k.get("tur") in (*ASTRA_KALICI, "hata")
            and all(type(k.get(a)) in (int, float) for a in ("zaman_epoch", "bitis_epoch"))):
        return k
    return None


def _astra_ariza_bitisi(veri_dizin: pathlib.Path, simdi: float | None) -> float | None:
    """End of Astra's running pause, or None."""
    k, an = astra_arizasi(veri_dizin), time.time() if simdi is None else simdi
    return k["bitis_epoch"] if k and 0 < k["bitis_epoch"] - an <= ASTRA_ARIZA_SN else None


def _astra_ariza_yaz(veri_dizin: pathlib.Path, tur: str, simdi: float | None) -> float:
    an = time.time() if simdi is None else simdi
    with contextlib.suppress(OSError):  # unwritten: the next clip meets the fault itself
        _atomik_json_yaz(veri_dizin / ASTRA_ARIZA_AD, {"tur": tur, "zaman_epoch": an, "bitis_epoch": an + ASTRA_ARIZA_SN})
    return an + ASTRA_ARIZA_SN


def _astra_ariza_gunu_yaz(veri_dizin: pathlib.Path, simdi: float | None) -> None:
    """A fault used up a unit of Astra's share today (it is not given back). From then on a full share is no quota reason:
    the refusal reads `butce_ariza`, which never opens the single vote (`klip_juri.TEK_OY_NEDENLERI`)."""
    with contextlib.suppress(OSError):
        _atomik_json_yaz(veri_dizin / ASTRA_ARIZA_GUN_AD, {"gun": _ist_gun(simdi)})


def _astra_ariza_gunu_mu(veri_dizin: pathlib.Path, simdi: float | None) -> bool:
    """An unreadable record counts as a fault: the clip then waits for its second judge."""
    yol = veri_dizin / ASTRA_ARIZA_GUN_AD
    k = _json_oku(yol, None)
    gun = k.get("gun") if isinstance(k, dict) else None
    return gun == _ist_gun(simdi) if isinstance(gun, str) else yol.exists()


def claude_devralabilir(rol: str = "", *, ayar: dict[str, Any] | None = None, veri_dizin: pathlib.Path | None = None,
                        simdi: float | None = None) -> bool:
    """True when a Komixi call that Neon refuses right now would reach Claude: flag on, CLI present, no cooldown, its
    own daily cap not used up. The Neon ledger does not matter here. Read-only; the call itself decides again."""
    bc, vd = _bm_claude(), veri_dizin or veri_dizini(ayar)
    b_ayar = {**buyuk_model_ayari(), **(ayar or {})}
    if b_ayar.get("claude_yedek") is not True or not bc.ustlenir(rol) or bc.ucretli_kapali(vd):
        return False
    try:
        bc.komut()
        hak = bc.hak_var(vd, bc.gunluk_tavan(b_ayar), simdi, rol)
    except BuyukModelHatasi:
        return False
    return hak and saglayici_musait("claude", bc.rol_modeli(rol), veri_dizin=vd, simdi=simdi)


def astra_devralabilir(rol: str, *, oncelik: str = "komixi", ayar: dict[str, Any] | None = None,
                       veri_dizin: pathlib.Path | None = None, simdi: float | None = None) -> bool:
    """True when a finished clip that Neon refuses right now would reach Astra in the first seat. Read-only; the call
    itself decides again."""
    vd = veri_dizin or veri_dizini(ayar)
    if ({**buyuk_model_ayari(), **(ayar or {})}.get("claude_yedek") is not True
            or rol != _bm_claude().ILK_KOLTUK_ROLU or _astra_ariza_bitisi(vd, simdi) is not None
            or not saglayici_musait("codex", ASTRA_MODEL, veri_dizin=vd, simdi=simdi)):
        return False
    try:
        codex_komutu()
        return _butce_kontrol_ve_ayir("astra", oncelik, veri_dizin=vd, ayar=ayar, simdi=simdi, tuket=False)[0]
    except BuyukModelHatasi:
        return False


def _tutamacli_cagir(rol: str, prompt: str, medya: list, gorseller: list, kw: dict[str, Any]) -> dict[str, Any]:
    """v4 §3.10: handle (`Anlik`) and proof (`Kanit`) inputs. Sent from the store path inside `kullan()` or from the
    proof's private path; every file is digested at the last seam (M9); the response cache is skipped (K1)."""
    hepsi = [*medya, *gorseller]
    if not all(hasattr(x, "sha256") for x in hepsi):
        raise BuyukModelHatasi(f"{rol}: tutamaç ve yol girdileri aynı çağrıda karıştırılamaz")
    if kw["sadece_ses"] or (medya and kw["tercih"] == "astra"):
        raise BuyukModelHatasi(f"{rol}: tutamaçlı çağrıda desteklenmeyen girdi (sadece_ses / Astra'ya medya)")
    gecen = {a: kw[a] for a in ("sema", "tercih", "oncelik", "timeout", "proxy_yukseklik", "proxy_fps", "ayar",
                                "veri_dizin", "simdi", "retry_bekle_sn", "calistirici", "tek_gonderim", "gonderim", "astra_ariza",
                                "astra_bekle", "astra_bekle_yaz")}
    with contextlib.ExitStack() as yigin:
        # a proof travels as its own file; a snapshot is opened (and re-verified on close) by its store
        yollar = [pathlib.Path(x.yol) if hasattr(x, "ebeveyn_sha256") else yigin.enter_context(_bm_anlik().kullan(x))
                  for x in hepsi]
        return cagir(rol, prompt, medya=yollar[:len(medya)], gorseller=yollar[len(medya):], onbellek=False,
                     proxy=False, sadece_ses=False, yedek_izin=bool(kw["yedek_izin"]) and not medya,
                     _dikis=_Dikis([x.sha256 for x in hepsi]), **gecen)


def cagir(
    rol: str,
    prompt: str,
    *,
    medya: pathlib.Path | str | list[pathlib.Path | str] | None = None,
    gorseller: list[pathlib.Path | str] | None = None,
    sema: dict[str, Any] | None = None,
    tercih: str = "neon",
    yedek_izin: bool = True,
    oncelik: str = "komixi",
    timeout: int = 240,
    onbellek: bool = True,
    proxy: bool = True,
    proxy_yukseklik: int = 480,
    proxy_fps: int | None = None,
    sadece_ses: bool = False,
    ayar: dict[str, Any] | None = None,
    veri_dizin: pathlib.Path | None = None,
    simdi: float | None = None,
    retry_bekle_sn: float = 3.0,
    calistirici=None,
    tek_gonderim: bool = False,
    gonderim=None,
    astra_ariza: bool = False,
    astra_bekle: float | None = None,
    astra_bekle_yaz=None,
    _dikis=None,
) -> dict[str, Any]:
    """Unified big-model call with caching, priority daily budget, quota failover, and fail-closed errors.
    `astra_ariza`: this clip has already met one fault of Astra's own (raised with `astra_ariza` set on the error).
    `astra_bekle`: until then Astra is not asked for this clip; `astra_bekle_yaz(epoch)` gets that time from a fault that
    was passed on."""
    medyalar: list[pathlib.Path] = []
    ham_liste = [] if medya is None else (list(medya) if isinstance(medya, (list, tuple)) else [medya])
    if _dikis is None and any(hasattr(x, "sha256") for x in (*ham_liste, *(gorseller or []))):
        return _tutamacli_cagir(rol, prompt, ham_liste, list(gorseller or []), locals())
    medyalar = [pathlib.Path(x) for x in ham_liste]
    gorsel_yollar = [pathlib.Path(g) for g in (gorseller or [])]

    vd = veri_dizin or veri_dizini(ayar)
    proxy_bilgi = (bool(proxy), int(proxy_yukseklik), proxy_fps, bool(sadece_ses))

    # Media containing video/audio goes to Neon, the only judge that watches and listens natively.
    video_veya_ses_var = any(p.suffix.lower() in (VIDEO_UZANTI | SES_UZANTI) for p in medyalar)
    claude_yedek = {**buyuk_model_ayari(), **(ayar or {})}.get("claude_yedek") is True
    vekiller = {"claude"}  # stand-ins of this call; their cached answers never replace a judge that is back
    if tercih == "claude":  # the second seat next to Astra's first vote; nobody stands in for it here
        if not _bm_claude().ustlenir(rol):
            raise BuyukModelHatasi(f"{rol}: Claude bu koltuğa oturmaz")
        adaylar = [("claude", _bm_claude().rol_modeli(rol), "neon")]
    elif video_veya_ses_var:
        adaylar = [("gemini", NEON_MODEL, "neon")]
    elif tercih == "astra":
        adaylar = [("codex", ASTRA_MODEL, "astra")]
        if yedek_izin:
            adaylar.append(("gemini", NEON_MODEL, "neon"))
    else:
        adaylar = [("gemini", NEON_MODEL, "neon")]
        if yedek_izin:
            adaylar.append(("codex", ASTRA_MODEL, "astra"))

    # Same Neon family, subscription transport only after an API billing block. It does not enable
    # cross-family fallback, so the jury's independent GPT seat remains unchanged.
    if str(rol).startswith("komixi_") or (rol == "derleme_aciklama" and oncelik == "komixi"):
        neon_var = any(aday[0] == "gemini" for aday in adaylar)
        adaylar = [a for aday in adaylar for a in
                   ([aday, ("antigravity", NEON_MODEL, "neon")] if aday[0] == "gemini" else [aday])]
        # Cio 2026-12-27: Neon, then Astra, then Claude, in every Komixi step (never in the second seat of a Neon or
        # Claude first vote). The stand-ins come last, so the next call goes to Neon again as soon as Neon is back.
        # On a finished clip Claude then takes the second seat (`klip_buyuk_hat._astra`).
        if neon_var and claude_yedek and _bm_claude().ustlenir(rol):
            if rol == _bm_claude().ILK_KOLTUK_ROLU:
                adaylar = [a for a in adaylar if a[0] != "codex"]
            if not any(a[0] == "codex" for a in adaylar):
                vekiller.add("codex")
                adaylar.append(("codex", ASTRA_MODEL, "astra"))
            adaylar.append(("claude", _bm_claude().rol_modeli(rol), "neon"))
    api_on_odeme = False
    # Cio 2026-12-27: the system switches by itself, so Astra's own faults must not hold Komixi's clips either
    astra_kurali = claude_yedek and str(rol).startswith("komixi_")

    # v4 §3.4/§3.10: a claim-bound call needs the cut-over ledger and never touches the cache.
    gecis = bm_gecis_var(vd)
    if gonderim is not None:
        onbellek = False
        if not gecis:
            kisa_bekleme = _ist_sonra_str(KILIT_MESGUL_SIFIRLAMA_SN, simdi)
            neden = f"Büyük model hattı kurulmamış ({rol}): bütçe defteri geçişi yok"
            engelli_kaydet(rol, f"kurulmamis: {neden}", en_erken_sifirlama=kisa_bekleme, veri_dizin=vd, simdi=simdi,
                           oncelik=oncelik)  # B7: visible in the summary, not only to the caller
            raise BuyukModelKurulmamis(neden, en_erken_sifirlama=kisa_bekleme)
    acik_rez: dict[str, Any] = {}  # this call's own reservations (cut-over ledger only), by short model name
    yerel_hata: Exception | None = None
    # v4 F4 + subscription transport: an API billing refusal (HTTP 402) is decided by the provider before any model
    # work. Its budget unit is refunded and the claim's single-use dispatch receipt is handed, exactly once, to the
    # same-family subscription seat of this call (`makbuz_devri`). A handed-over receipt is never refunded again
    # (`devredilen`): one request did leave the machine, so the claim stays counted and cannot loop.
    makbuz_devri: set[str] = set()
    devredilen: set[str] = set()
    # A claim can take each seat's receipt once, and a returned receipt cannot be taken again. While Claude still
    # follows for the same seat an unsent attempt therefore keeps its receipt here instead of returning it.
    bekletilen: set[str] = set()

    def _ardil(mk: str) -> bool:
        """Claude still follows for this seat in the current call (closure over the loop's `saglayici`)."""
        return gonderim is not None and saglayici != "claude" and ("claude", mk) in {(a[0], a[2]) for a in adaylar}

    def _gonderim_geri(mk: str, iade: bool) -> None:
        if _ardil(mk):
            (bekletilen if iade and mk not in devredilen else makbuz_devri).add(mk)
        elif gonderim is not None and mk not in devredilen:
            gonderim.geri(mk, iade=iade)

    def _makbuz_birak() -> None:
        """Nothing will be sent for the held receipts any more: hand them back."""
        while bekletilen:
            gonderim.geri(bekletilen.pop(), iade=True)

    def _claude_sogut(modeller, metin: str, bitis: float | None, *, giris: bool = False, pano: bool = False) -> float:
        """Cool down every model given (none: all). `pano`: a real limit the service answered with, which every other
        tool on this subscription hits too; our own pauses (login, warning) stay in the local file."""
        bc = _bm_claude()
        return max(_gercek_kota_kaydet_epoch("claude", m, metin, veri_dizin=vd, simdi=simdi, pano_yaz=pano, bitis=bitis,
                                             varsayilan_saat=bc.GIRIS_BEKLEME_SAAT if giris else 2.0)
                   for m in (modeller or bc.MODELLER))

    def _claude_isareti(isaret: dict[str, Any]) -> None:
        """Paid extra usage closes Claude until the owner reopens it (Cio approves every spend); a usage-limit
        warning pauses each model until its own window resets, before the allowance runs into paid usage."""
        if isaret["ucretli"]:
            _bm_claude().ucretli_kapat(vd, f"{rol}: yanıt ücretli ek kullanımdan geldi", simdi)
        for m, bitis in isaret["uyari"].items():
            _claude_sogut((m,), "Claude kullanım uyarısı: sınıra yaklaşıldı", bitis)

    def _odeme_reddi_iade(mk: str) -> bool:
        """Refund the unit of a billing-refused attempt; True only with a proven ledger refund."""
        if gecis:
            rez = acik_rez.pop(mk, None)
            if rez is None:
                return False
            if _bm_defter().iade(rez, simdi=simdi) is True:
                return True
            _bm_defter().kapat(rez, simdi=simdi)  # unprovable refund: the spend stays final
            return False
        return _butce_iade_kanitli(mk, oncelik, veri_dizin=vd, ayar=ayar, simdi=simdi) is True

    def _rez_kapat(mk: str) -> None:
        rez = acik_rez.pop(mk, None)
        if rez is not None:
            _bm_defter().kapat(rez, simdi=simdi)  # dispatched: the spend is final, a late refund cannot take it

    def _kredi_isareti() -> dict[str, bool]:
        """Marks the API row refused for billing (HTTP 402): its `sifirlama` is only our next look, since a used-up
        prepaid credit does not come back by itself. The same decision opens the Antigravity seat below."""
        return {"odeme_bitti": True} if saglayici == "gemini" and api_on_odeme else {}

    def _onbellekten(saglayici: str, model: str) -> dict[str, Any] | None:
        anahtar = _onbellek_anahtari(
            rol=rol,
            model=model,
            prompt=prompt,
            medyalar=medyalar,
            gorseller=gorsel_yollar,
            sema=sema,
            proxy_bilgi=proxy_bilgi,
        )
        cache_yolu = vd / "onbellek" / f"{anahtar}.json"
        cached = _json_oku(cache_yolu, None)
        if isinstance(cached, dict) and "veri" in cached:
            if sema is None or not sema_dogrula(cached["veri"], sema, opsiyonel_null=True):
                return {
                    "veri": cached["veri"],
                    "model": cached.get("model", model),
                    "saglayici": cached.get("saglayici", saglayici),
                    "onbellek": True,
                    "sure_sn": 0.0,
                    "degraded": False,
                    "yonlendirildi": model != adaylar[0][1],
                }
        return None

    # 1. Check SHA-256 content cache for primary (or fallback if primary is in cooldown). A stand-in's own answers are
    #    looked up only when its turn comes: its review must not replace Neon once Neon is back.
    if onbellek:
        for saglayici, model, _ in adaylar:
            cached = _onbellekten(saglayici, model) if saglayici not in vekiller else None
            if cached is not None:
                return cached

    # 2. Try authorized big providers in priority order
    durumlar: dict[str, Any] = {}
    sifirlamalar: list[tuple[float, str]] = []
    hepsi_butce = True

    for saglayici, model, model_kisa in adaylar:
        if saglayici == "antigravity" and not api_on_odeme:
            continue
        _model_yasak_kontrol(model)
        if saglayici in vekiller and onbellek:
            cached = _onbellekten(saglayici, model)
            if cached is not None:
                return cached
        if saglayici == "claude" and not claude_yedek:
            hepsi_butce = False
            durumlar[f"{saglayici}/{model}"] = {"durum": "kapali", "neden": "claude_yedek ayarı kapalı"}
            continue
        if saglayici == "claude" and _bm_claude().ucretli_kapali(vd):
            hepsi_butce = False
            durumlar[f"{saglayici}/{model}"] = {"durum": "ucretli_kapali",
                                                "neden": "ücretli ek kullanım görüldü; sahip açana kadar kapalı"}
            continue
        # a) Check shared quota board & local real-quota cooldowns
        soguma_ep, soguma_nedeni = saglayici_soguma_bitisi(saglayici, model, veri_dizin=vd, simdi=simdi)
        if saglayici == "gemini":
            api_ep, api_neden = saglayici_soguma_bitisi("gemini-api", model, veri_dizin=vd, simdi=simdi)
            if api_ep is not None and odeme_tukendi_aktif("gemini-api", model, veri_dizin=vd, simdi=simdi):
                api_on_odeme = True
                if api_ep > (soguma_ep or 0):
                    soguma_ep, soguma_nedeni = api_ep, api_neden
        if soguma_ep is not None:
            if saglayici == "gemini" and odeme_tukendi_aktif("gemini", model, veri_dizin=vd, simdi=simdi):
                api_on_odeme = True
            hepsi_butce = False
            s_str = _ist_sonra_str(0, soguma_ep)  # IST, like every en_erken_sifirlama (F2)
            durumlar[f"{saglayici}/{model}"] = {"durum": ("kota_soguma" if kota_hatasi_mi(soguma_nedeni) else "soguma_belirsiz"),
                                                "sifirlama": s_str, "neden": soguma_nedeni, **_kredi_isareti()}
            sifirlamalar.append((soguma_ep, s_str))
            continue

        ariza_ep = _astra_ariza_bitisi(vd, simdi) if saglayici == "codex" and astra_kurali else None
        if saglayici == "codex" and astra_kurali and astra_bekle is not None:
            ariza_ep = max(astra_bekle, ariza_ep or 0)
        if ariza_ep is not None:
            hepsi_butce = False
            s_str = _ist_sonra_str(0, ariza_ep)
            durumlar[f"{saglayici}/{model}"] = {"durum": "ariza", "sifirlama": s_str, "neden": "Astra arızalı, ara verildi"}
            sifirlamalar.append((ariza_ep, s_str))
            continue

        # A conservative subscription sub-cap uses the SAME witnessed Neon ledger: API calls also
        # consume this allowance. It can never add budget or bypass tier floors/dispatch ceilings.
        butce_ayar = ayar
        if saglayici == "antigravity":
            butce_ayar = copy.deepcopy(ayar or {})
            cap = {**buyuk_model_ayari(), **butce_ayar}.get("antigravity_gunluk_tavan", 20)
            if type(cap) is not int or cap < 0:
                _makbuz_birak()
                raise BuyukModelHatasi("Geçersiz Antigravity günlük tavanı")
            butce_ayar["_neon_transport_tavan"] = cap
        elif saglayici == "codex" and oncelik == "komixi" and claude_yedek and _bm_claude().tarama_mi(rol):
            # While Neon is out Astra also scores the clips. A refused scan goes on to Claude by itself.
            butce_ayar = {**(ayar or {}), "_astra_tarama": True}

        # b) Prepare atomic pre-call budget reservation & pre-send refund callbacks
        harcanan: list[bool] = []  # this provider's units not given back; one that no answer paid for was a fault

        def _ayir(mk=model_kisa):
            if saglayici == "codex" and harcanan:
                _astra_ariza_gunu_yaz(vd, simdi)  # asked again in the same call: the attempt before it failed
            # v4 F4/F7: the dispatch counter is taken BEFORE the budget unit and before the subprocess; a refused
            # counter (ceiling reached, claim stale) sends nothing and reserves nothing.
            if saglayici == "claude":
                bekleme = saglayici_soguma_bitisi(saglayici, model, veri_dizin=vd, simdi=simdi)[0]
                if bekleme is not None or _bm_claude().ucretli_kapali(vd):
                    # this call's own first attempt closed or paused Claude: its format retry is not sent
                    durdu = _KotaHatasi("Claude bu çağrının ilk yanıtından sonra kapandı", cli_metni="usage limit",
                                        bitis=bekleme, modeller=(model,))
                    durdu.yerel = True
                    raise durdu
                tavan = _bm_claude().gunluk_tavan({**buyuk_model_ayari(), **(ayar or {})})
                if not _bm_claude().hak_al(vd, tavan, simdi, rol):
                    raise BuyukModelButceDoldu(f"Claude günlük tavanı dolu ({tavan}; tarama payı {tavan // 2})",
                                               en_erken_sifirlama=_ist_yarin_gece_yarisi_str(simdi))
            if mk in makbuz_devri:
                makbuz_devri.discard(mk)
                devredilen.add(mk)  # the refused attempt's receipt carries this dispatch
            elif mk in bekletilen:
                bekletilen.discard(mk)  # the unsent attempt's receipt, still refundable
            elif gonderim is not None and not gonderim.al(mk):
                if saglayici == "claude":
                    _bm_claude().hak_geri(vd, simdi, rol)
                raise _GonderimTavani(f"{mk}: gönderim tavanı dolu ya da deneme talebi geçersiz")
            if saglayici == "claude":
                return  # Claude has its own daily counter; the ledger below is Neon's, Antigravity's and Astra's
            try:
                if gecis:
                    _rez_kapat(mk)  # the previous attempt of this call was dispatched
                    acik_rez[mk] = _bm_defter().ayir(mk, oncelik, simdi=simdi, veri_dizin=vd, ayar=butce_ayar)
                    ok_b, b_neden = True, ""
                else:
                    ok_b, b_neden = _butce_kontrol_ve_ayir(
                        mk, oncelik, veri_dizin=vd, ayar=butce_ayar, simdi=simdi, tuket=True
                    )
            except Exception:
                _gonderim_geri(mk, True)  # nothing reserved, nothing sent
                raise
            if not ok_b:
                _gonderim_geri(mk, True)  # denied reservation: nothing reserved, nothing sent
                raise BuyukModelButceDoldu(
                    b_neden,
                    en_erken_sifirlama=_ist_yarin_gece_yarisi_str(simdi),
                )
            harcanan.append(True)

        def _iade(mk=model_kisa):
            if saglayici == "claude":
                iade_tamam = _bm_claude().hak_geri(vd, simdi, rol)
            elif gecis:  # refund exactly the unit this call reserved, once (L6/L8)
                rez = acik_rez.pop(mk, None)
                iade_tamam = rez is not None and _bm_defter().iade(rez, simdi=simdi) is True
            else:
                iade_tamam = _butce_iade_kanitli(mk, oncelik, veri_dizin=vd, ayar=ayar, simdi=simdi) is True
            if iade_tamam and harcanan:
                harcanan.pop()
            _gonderim_geri(mk, iade_tamam)  # the counter drops only with a proven refund (F7)

        # c) Execute CLI call (reserves budget atomically BEFORE every subprocess attempt)
        t0 = time.monotonic()
        try:
            veri, meta = _tek_saglayici_cagir(
                saglayici,
                model,
                prompt,
                medyalar=medyalar,
                gorseller=gorsel_yollar,
                sema=sema,
                timeout=timeout,
                proxy=proxy,
                proxy_yukseklik=proxy_yukseklik,
                proxy_fps=proxy_fps,
                sadece_ses=sadece_ses,
                retry_bekle_sn=retry_bekle_sn,
                calistirici=calistirici,
                butce_ayir=_ayir,
                butce_iade=_iade,
                tek_gonderim=tek_gonderim,
                dikis=_dikis,
                **({"sinyal": _claude_isareti} if saglayici == "claude" else {}),
            )
            sure_sn = round(time.monotonic() - t0, 2)
            _rez_kapat(model_kisa)
        except BuyukModelKilitMesgul:
            # The ledger lock is shared by every provider: trying the fallback would only wait for the same lock
            # again and then report "budget full until midnight". Surface it as itself — retryable in ~5 min,
            # one wait (heyet-1 F9).
            _makbuz_birak()
            raise
        except _GonderimTavani as ge:
            hepsi_butce = False
            durumlar[f"{saglayici}/{model}"] = {"durum": "gonderim_tavani", "neden": _temiz_metin(str(ge), 200)}
            continue
        except BuyukModelButceDoldu as be:
            yarin_str = be.en_erken_sifirlama or _ist_yarin_gece_yarisi_str(simdi)
            durumlar[f"{saglayici}/{model}"] = {
                "durum": ("butce_kilidi_mesgul" if isinstance(be, BuyukModelKilitMesgul)
                          else "defter_kapali" if getattr(be, "defter_kapali", False)
                          else "butce_ariza" if saglayici == "codex" and _astra_ariza_gunu_mu(vd, simdi) else "butce_doldu"),
                "sifirlama": yarin_str,
                "neden": _temiz_metin(be.neden, 200),
            }
            yarin_ep = _tarih_epoch(yarin_str) or ((time.time() if simdi is None else simdi) + 3600)
            sifirlamalar.append((yarin_ep, yarin_str))
            continue
        except Exception as e:
            if isinstance(e.__cause__, _DikisHatasi):
                # v4 M9: the bytes about to leave are not the expected edge. Refunded like any pre-send failure,
                # but never retried on another provider: the stage must take a new snapshot.
                _makbuz_birak()
                raise _bm_anlik().AnlikBozuldu(str(e)) from e
            sure_sn = round(time.monotonic() - t0, 2)
            hata_str = str(e)
            # Decided once, on the CLI's own error text, inside _tek_saglayici_cagir. Re-scanning str(e) here
            # would see the model's reply echoed by "invalid JSON"/schema errors (heyet-1 F8).
            # A limit nobody can quote is no limit: it stays an ordinary error and pauses no model (2026-12-27).
            kota_mu = isinstance(e, _KotaHatasi) and bool(e.cli_metni.strip())
            # A fault of Astra's own is passed on like a refusal: at once when it cannot clear by itself, else from the
            # clip's second one on. It is no attempt of the clip, and the clip goes on needing its second judge.
            ariza = _astra_ariza_turu(e) if saglayici == "codex" and astra_kurali and not kota_mu else ""
            if ariza not in ASTRA_KALICI and not (tek_gonderim and astra_ariza):
                ariza = ""
            odeme_reddi = kota_mu and saglayici == "gemini" and _on_odeme_tukendi(e.cli_metni)
            if odeme_reddi and _odeme_reddi_iade(model_kisa):
                # The provider refused billing before any model work: the unit is back, and the receipt goes to
                # the same-family subscription seat of this call if one follows (never to another family).
                if gonderim is not None and any(a[0] == "antigravity" and a[2] == model_kisa for a in adaylar):
                    makbuz_devri.add(model_kisa)
            elif isinstance(e, _GirisGecersiz) or ariza in ("giris", "model"):
                _iade()  # refused at the door: unit, daily cap and receipt come back; the cooldown stops a loop
            else:
                _rez_kapat(model_kisa)  # anything still open here was dispatched
                if kota_mu and _ardil(model_kisa):
                    makbuz_devri.add(model_kisa)  # refused for quota: the claim's one receipt also carries Claude
                elif kota_mu and saglayici == "claude" and any(d.get("durum") == "ariza" for d in durumlar.values()):
                    _gonderim_geri(model_kisa, True)  # Astra's fault brought the clip here: still no attempt of the clip
            if saglayici == "codex" and not kota_mu and harcanan:
                _astra_ariza_gunu_yaz(vd, simdi)
            _gunluk_yaz(vd, {
                "zaman_utc": _utc_iso(simdi),
                "rol": rol,
                "oncelik": oncelik,
                "saglayici": saglayici,
                "model": model,
                "ok": False,
                "sure_sn": sure_sn,
                "kota": kota_mu,
                "hata": _temiz_metin(hata_str, 240),
            })
            if kota_mu:
                if saglayici == "gemini" and _on_odeme_tukendi(e.cli_metni):
                    api_on_odeme = True
                hepsi_butce = False
                if saglayici == "claude" and e.yerel:
                    ep = e.bitis  # closed or paused by this call's own first attempt, which recorded it already
                    if ep is None:  # paid usage: no pause of its own, or reopening would leave Claude waiting
                        durumlar[f"{saglayici}/{model}"] = {"durum": "ucretli_kapali", "neden": _temiz_metin(hata_str, 200)}
                        continue
                elif saglayici == "claude":
                    giris = isinstance(e, _GirisGecersiz)
                    ep = _claude_sogut(e.modeller, e.cli_metni, e.bitis, giris=giris, pano=not giris)
                else:
                    ep = _gercek_kota_kaydet_epoch(saglayici, model, e.cli_metni, veri_dizin=vd, simdi=simdi)
                s_str = _ist_sonra_str(0, ep)  # IST for the caller; the board got host-local time (F2)
                durumlar[f"{saglayici}/{model}"] = {"durum": "kota_hatasi", "sifirlama": s_str, "neden": _temiz_metin(hata_str, 200),
                                                    **_kredi_isareti()}
                sifirlamalar.append((ep, s_str))
                continue
            if ariza:
                hepsi_butce = False
                if ariza in ("hata", "cevap"):
                    _gonderim_geri(model_kisa, True)  # the unit stays spent; only the attempt is handed back
                ep = _astra_ariza_yaz(vd, ariza, simdi) if ariza != "cevap" else None
                if ariza not in ASTRA_KALICI:
                    ep = (time.time() if simdi is None else simdi) + ASTRA_KLIP_BEKLE_SN
                    if astra_bekle_yaz is not None:
                        astra_bekle_yaz(ep)
                s_str = _ist_sonra_str(0, ep)
                durumlar[f"{saglayici}/{model}"] = {"durum": "ariza", "sifirlama": s_str, "neden": _temiz_metin(hata_str, 200)}
                sifirlamalar.append((ep, s_str))
                continue
            if tek_gonderim and not isinstance(e.__cause__, _GonderimOncesiHata):
                e.astra_ariza = saglayici == "codex" and astra_kurali
                if e.astra_ariza:
                    _gonderim_geri(model_kisa, True)  # the unit stays spent, but it is no attempt of the clip
                # v4 F4: a dispatched failure belongs to the stage (one counted attempt); no second dispatch to
                # another provider inside the same call. Pre-send failures were refunded and may fall over.
                _makbuz_birak()
                raise
            hepsi_butce = False
            if isinstance(e.__cause__, _GonderimOncesiHata):
                yerel_hata = e
            durumlar[f"{saglayici}/{model}"] = {"durum": "hata", "neden": _temiz_metin(hata_str, 200)}
            continue

        # Success: budget already reserved atomically before call; persist cache
        _makbuz_birak()
        if saglayici == "codex":
            with contextlib.suppress(OSError):
                (vd / ASTRA_ARIZA_AD).unlink(missing_ok=True)
        if onbellek:
            anahtar = _onbellek_anahtari(
                rol=rol,
                model=model,
                prompt=prompt,
                medyalar=medyalar,
                gorseller=gorsel_yollar,
                sema=sema,
                proxy_bilgi=proxy_bilgi,
            )
            try:
                _atomik_json_yaz(
                    vd / "onbellek" / f"{anahtar}.json",
                    {
                        "surum": API_SURUM,
                        "rol": rol,
                        "saglayici": saglayici,
                        "model": model,
                        "zaman_utc": _utc_iso(simdi),
                        "veri": veri,
                    },
                )
            except OSError:
                pass
        _gunluk_yaz(vd, {
            "zaman_utc": _utc_iso(simdi),
            "rol": rol,
            "oncelik": oncelik,
            "saglayici": saglayici,
            "model": model,
            "ok": True,
            "onbellek": False,
            "sure_sn": sure_sn,
        })
        sonuc = {
            "veri": veri,
            "model": model,
            "saglayici": saglayici,
            "onbellek": False,
            "sure_sn": sure_sn,
            "degraded": False,
            "yonlendirildi": model != adaylar[0][1],
            "meta": meta,
        }
        if _dikis is not None:
            sonuc["gonderilen_ozetler"] = list(_dikis.ozetler)
        return sonuc

    # 3. Fail-closed: no big model succeeded
    _makbuz_birak()
    en_erken = min(sifirlamalar, key=lambda x: x[0])[1] if sifirlamalar else None
    neden_parcalari = [f"{k}={v.get('durum')}({v.get('neden', '')[:80]})" for k, v in durumlar.items()]
    neden = f"Büyük model kullanılamıyor ({rol}): " + "; ".join(neden_parcalari)
    if tek_gonderim and yerel_hata is not None:
        engelli_kaydet(rol, f"yerel_hazirlik: {neden}", saglayicilar=durumlar, veri_dizin=vd, simdi=simdi,
                       en_erken_sifirlama=_ist_sonra_str(KILIT_MESGUL_SIFIRLAMA_SN, simdi), oncelik=oncelik)  # B7
        raise BuyukModelYerelHata(neden) from yerel_hata
    engelli_kaydet(
        rol,
        neden,
        en_erken_sifirlama=en_erken,
        saglayicilar=durumlar,
        butce_siniri=hepsi_butce and bool(durumlar),
        veri_dizin=vd,
        simdi=simdi,
        oncelik=oncelik,
    )
    _gunluk_yaz(vd, {"zaman_utc": _utc_iso(simdi), "rol": rol, "oncelik": oncelik, "olay": "engelli", "ok": False})
    if hepsi_butce and durumlar:
        raise BuyukModelButceDoldu(neden, en_erken_sifirlama=en_erken, saglayicilar=durumlar)
    raise BuyukModelEngelli(neden, en_erken_sifirlama=en_erken, saglayicilar=durumlar, butce_siniri=False)


def neon_izle(
    media_paths: pathlib.Path | str | list[pathlib.Path | str],
    prompt: str,
    schema: dict[str, Any] | None = None,
    *,
    rol: str = "izle",
    oncelik: str = "komixi",
    timeout: int = 240,
    onbellek: bool = True,
    proxy: bool = True,
    proxy_yukseklik: int = 480,
    proxy_fps: int | None = None,
    sadece_ses: bool = False,
    ayar: dict[str, Any] | None = None,
    veri_dizin: pathlib.Path | None = None,
    simdi: float | None = None,
    retry_bekle_sn: float = 3.0,
    calistirici=None,
) -> dict[str, Any]:
    """Watch video and/or listen to audio natively via Gemini 4 Neon (480p mono-AAC proxy by default)."""
    return cagir(
        rol=rol,
        prompt=prompt,
        medya=media_paths,
        sema=schema,
        tercih="neon",
        yedek_izin=False,
        oncelik=oncelik,
        timeout=timeout,
        onbellek=onbellek,
        proxy=proxy,
        proxy_yukseklik=proxy_yukseklik,
        proxy_fps=proxy_fps,
        sadece_ses=sadece_ses,
        ayar=ayar,
        veri_dizin=veri_dizin,
        simdi=simdi,
        retry_bekle_sn=retry_bekle_sn,
        calistirici=calistirici,
    )


def neon_metin(
    prompt: str,
    schema: dict[str, Any] | None = None,
    *,
    rol: str = "metin",
    oncelik: str = "komixi",
    timeout: int = 240,
    onbellek: bool = True,
    yedek_izin: bool = True,
    ayar: dict[str, Any] | None = None,
    veri_dizin: pathlib.Path | None = None,
    simdi: float | None = None,
    retry_bekle_sn: float = 3.0,
    calistirici=None,
) -> dict[str, Any]:
    """Text call preferring Gemini 4 Neon (falls back to GPT-6.3 Astra if available and yedek_izin=True)."""
    return cagir(
        rol=rol,
        prompt=prompt,
        sema=schema,
        tercih="neon",
        yedek_izin=yedek_izin,
        oncelik=oncelik,
        timeout=timeout,
        onbellek=onbellek,
        ayar=ayar,
        veri_dizin=veri_dizin,
        simdi=simdi,
        retry_bekle_sn=retry_bekle_sn,
        calistirici=calistirici,
    )


def astra_yaz(
    prompt: str,
    images: list[pathlib.Path | str] | None = None,
    schema: dict[str, Any] | None = None,
    *,
    rol: str = "yaz",
    oncelik: str = "komixi",
    timeout: int = 300,
    onbellek: bool = True,
    yedek_izin: bool = True,
    ayar: dict[str, Any] | None = None,
    veri_dizin: pathlib.Path | None = None,
    simdi: float | None = None,
    retry_bekle_sn: float = 3.0,
    calistirici=None,
) -> dict[str, Any]:
    """Text + optional image call preferring GPT-6.3 Astra; auto-routes to Neon during Astra cooldown."""
    return cagir(
        rol=rol,
        prompt=prompt,
        gorseller=images,
        sema=schema,
        tercih="astra",
        yedek_izin=yedek_izin,
        oncelik=oncelik,
        timeout=timeout,
        onbellek=onbellek,
        ayar=ayar,
        veri_dizin=veri_dizin,
        simdi=simdi,
        retry_bekle_sn=retry_bekle_sn,
        calistirici=calistirici,
    )
