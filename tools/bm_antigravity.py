"""Subscription Neon via ACP. Inline media only; all tool requests are denied.

The caller owns budget reservations and the source-proof seam. No API key is used.
"""
from __future__ import annotations

import base64
import json
import os
import pathlib
import queue
import shutil
import subprocess
import tempfile
import threading
import time


def komut():
    import buyuk_model as bm
    explicit = os.environ.get("BUYUK_MODEL_ANTIGRAVITY_BIN")
    candidates = [explicit] if explicit else [
        str(pathlib.Path.home() / ".gemini/bin/agy.exe"), shutil.which("agy"), shutil.which("agy.exe")]
    for candidate in candidates:
        if candidate and pathlib.Path(candidate).is_file():
            return [str(candidate)]
    raise bm._GonderimOncesiHata("Antigravity CLI bulunamadı")


# Explicit, platform-independent: Windows' registry-backed `mimetypes` has no .webp entry (it returned None).
_MIME = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".webp": "image/webp",
         ".gif": "image/gif", ".wav": "audio/wav"}
_EOF = object()  # reader end-of-stream marker; never equal to any decoded JSON value


def _blok(path, kind, mime=None):
    """One inline ACP block. Every failure here is local and before any send (refundable)."""
    import buyuk_model as bm
    path = pathlib.Path(path)
    mime = mime or _MIME.get(path.suffix.lower())
    if not mime or not mime.startswith(kind + "/"):
        raise bm._GonderimOncesiHata(f"Antigravity medya türü desteklenmiyor ({path.suffix or 'uzantısız'})")
    try:
        data = path.read_bytes()
    except OSError as e:
        raise bm._GonderimOncesiHata(f"Antigravity medyası okunamadı ({type(e).__name__})") from e
    if not data or len(data) > 32 * 1024 * 1024:
        raise bm._GonderimOncesiHata("Antigravity medya boyutu geçersiz")
    return {"type": kind, "mimeType": mime, "data": base64.b64encode(data).decode("ascii")}


def _nesne(x):
    return x if isinstance(x, dict) else {}


def icerik_hazirla(prompt, medyalar, gorseller, dizin, timeout):
    """Preserve the full audio; sample video at one frame per second on its own clock."""
    import buyuk_model as bm
    content = [{"type": "text", "text": prompt}]
    for image in gorseller:
        content.append(_blok(pathlib.Path(image), "image"))
    for idx, source in enumerate(medyalar):
        source = pathlib.Path(source)
        if source.suffix.lower() not in bm.VIDEO_UZANTI | bm.SES_UZANTI:
            content.append(_blok(source, "image"))
            continue
        out = dizin / str(idx)
        out.mkdir()
        ff = bm.ffmpeg_yolu()
        def convert(args):
            try:
                result = subprocess.run([ff, "-hide_banner", "-loglevel", "error", "-nostdin", "-y", "-i", str(source), *args],
                                        capture_output=True, timeout=timeout, creationflags=bm.CREATE_NO_WINDOW)
            except (OSError, subprocess.SubprocessError) as e:
                raise bm._GonderimOncesiHata("Antigravity medya dönüştürülemedi") from e
            if result.returncode:
                raise bm._GonderimOncesiHata("Antigravity medya dönüştürülemedi")
        if source.suffix.lower() in bm.VIDEO_UZANTI:
            convert(["-an", "-vf", "fps=1:start_time=0,scale=480:-2", "-frames:v", "121", str(out / "%04d.jpg")])
            frames = sorted(out.glob("*.jpg"))
            if not frames or len(frames) > 120:
                raise bm._GonderimOncesiHata("Antigravity video süresi/kareleri geçersiz")
            content.append({"type": "text", "text": "Video sampled at 1 fps. Each timestamp is relative to this supplied clip, not the source VOD. Full clip audio follows; judge it together with the timed transcript. Missing/unclear evidence must be rejected."})
            for second, frame in enumerate(frames):
                content.extend([{"type": "text", "text": f"clip {idx}, frame {second:.1f}s"}, _blok(frame, "image", "image/jpeg")])
        audio = out / "audio.wav"
        convert(["-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", str(audio)])
        content.extend([{"type": "text", "text": f"Full audio for clip {idx}, starts at clip 0s."}, _blok(audio, "audio", "audio/wav")])
    return content


def _oturum(cmd, cwd, content, timeout, *, dikis=None, kaynaklar=()):
    import buyuk_model as bm
    try:
        process = subprocess.Popen(cmd, cwd=str(cwd), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                   stderr=subprocess.DEVNULL, text=True, encoding="utf-8", errors="replace",
                                   creationflags=bm.CREATE_NO_WINDOW)
    except OSError as e:
        raise bm._GonderimOncesiHata("Antigravity CLI başlatılamadı") from e
    events = queue.Queue()
    def read():
        try:
            for line in process.stdout:
                try:
                    event = json.loads(line)
                except ValueError:
                    continue
                if isinstance(event, dict):  # banners/log noise that happens to be JSON (123, "x", [], null)
                    events.put(event)
        except (OSError, ValueError):
            pass
        finally:
            events.put(_EOF)
    reader = threading.Thread(target=read, daemon=True)
    reader.start()
    deadline = time.monotonic() + timeout
    messages = []
    denied = False
    writers = []
    def send(event):
        # A child that stops reading blocks a pipe write forever (the prompt is several MB). Write on a helper
        # thread and bound the wait by the same deadline; on expiry the child is killed, which breaks the pipe
        # and releases the writer (Windows and POSIX alike).
        data = json.dumps(event, ensure_ascii=False) + "\n"
        failure = []
        def write():
            try:
                process.stdin.write(data)
                process.stdin.flush()
            except BaseException as e:  # noqa: BLE001 - re-raised on the calling thread
                failure.append(e)
        writer = threading.Thread(target=write, daemon=True)
        writers.append(writer)
        writer.start()
        writer.join(max(0.0, deadline - time.monotonic()))
        if writer.is_alive():
            # Cleanup owns the kill: on Windows the parent must still exist for taskkill /T
            # to discover grandchildren holding stdin/stdout open.
            raise subprocess.TimeoutExpired("Antigravity ACP", timeout)
        if failure:
            raise bm.BuyukModelCliHatasi("Antigravity ACP girdisi yazılamadı") from failure[0]
    def call(number, method, params, *, nesne=True):
        nonlocal denied
        send({"jsonrpc": "2.0", "id": number, "method": method, "params": params})
        while True:
            left = deadline - time.monotonic()
            if left <= 0:
                raise subprocess.TimeoutExpired("Antigravity ACP", timeout)
            try:
                event = events.get(timeout=left)
            except queue.Empty as e:
                raise subprocess.TimeoutExpired("Antigravity ACP", timeout) from e
            if event is _EOF:
                raise bm.BuyukModelCliHatasi("Antigravity ACP yanıt vermeden kapandı")
            if event.get("id") == number and "method" not in event:
                if "error" in event:
                    # Only provider-owned RPC errors, never prompt/reply text, can start a cooldown.
                    error = event["error"]
                    if isinstance(error, dict) and isinstance(error.get("message"), str):
                        error = error["message"]
                    raise bm.BuyukModelCliHatasi("Antigravity ACP hatası",
                                                 cli_metni=error if isinstance(error, str) else "")
                if "result" not in event or (nesne and not isinstance(event["result"], dict)):
                    raise bm.BuyukModelCliHatasi(f"Antigravity ACP yanıtı bozuk ({method})")
                return _nesne(event["result"])
            if "id" in event and "method" in event:
                denied = True
                if event["method"] == "session/request_permission":
                    send({"jsonrpc": "2.0", "id": event["id"], "result": {"outcome": {"outcome": "cancelled"}}})
                else:
                    send({"jsonrpc": "2.0", "id": event["id"], "error": {"code": -32601, "message": "Tools disabled"}})
            elif event.get("method") == "session/update":
                update = _nesne(_nesne(event.get("params")).get("update"))
                kind = update.get("sessionUpdate")
                if kind in ("tool_call", "tool_call_update"):
                    denied = True
                    raise bm.BuyukModelHatasi("Antigravity araç kullanımı reddedildi")
                if kind == "agent_message_chunk":
                    block = _nesne(update.get("content"))
                    if block.get("type") == "text" and isinstance(block.get("text"), str):
                        messages.append(block["text"])
    try:
        init = call(1, "initialize", {"protocolVersion": 1, "clientCapabilities": {}})
        capabilities = _nesne(_nesne(init.get("agentCapabilities")).get("promptCapabilities"))
        for kind in ("image", "audio"):
            if any(c["type"] == kind for c in content) and capabilities.get(kind) is not True:
                raise bm.BuyukModelHatasi(f"Antigravity {kind} girdisini desteklemiyor")
        new = call(2, "session/new", {"cwd": str(cwd), "mcpServers": []})
        sid = new.get("sessionId")
        if not isinstance(sid, str) or not sid:
            raise bm.BuyukModelCliHatasi("Antigravity ACP oturum kimliği vermedi")
        # JSON-RPC allows a null result for these acknowledgements; nothing is read from them.
        call(3, "session/set_model", {"sessionId": sid, "modelId": "gemini-4-neon-low"}, nesne=False)
        call(4, "session/set_mode", {"sessionId": sid, "modeId": "plan"}, nesne=False)
        if dikis is not None:
            dikis(list(kaynaklar))
        result = call(5, "session/prompt", {"sessionId": sid, "prompt": content})
        if denied or result.get("stopReason") != "end_turn" or not "".join(messages).strip():
            raise bm.BuyukModelHatasi("Antigravity incelemesi tamamlanmadı")
        return "".join(messages), {"transport": "antigravity-acp", "model_id": "gemini-4-neon-low",
                                   "usage": result.get("usage", {})}
    finally:
        cleanup_deadline = time.monotonic() + 0.8
        def remaining():
            return max(0.0, cleanup_deadline - time.monotonic())

        # Kill the tree while its parent still exists. ACP helpers can inherit the pipes;
        # terminating only agy leaves both a leaked helper and a blocked reader behind.
        if os.name == "nt" and getattr(process, "pid", None) is not None:
            try:
                subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"],
                               stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                               timeout=min(0.4, remaining()), creationflags=bm.CREATE_NO_WINDOW)
            except (OSError, subprocess.TimeoutExpired):
                pass  # best effort: local process cleanup and pipe abandonment remain bounded
        try:
            process.kill()
            process.wait(timeout=min(0.1, remaining()))
        except (OSError, subprocess.TimeoutExpired):
            pass
        reader.join(timeout=min(0.1, remaining()))
        for writer in writers:
            writer.join(timeout=remaining())
        # Never close a buffered pipe under its live worker: close waits for that worker's
        # buffer lock, potentially forever if a surviving grandchild keeps the handle open.
        streams = [] if reader.is_alive() else [process.stdout]
        if not any(w.is_alive() for w in writers):
            streams.append(process.stdin)
        for stream in streams:
            try:
                stream.close()
            except (OSError, ValueError):
                pass


def calistir(prompt, *, medyalar, gorseller, timeout=240, dikis=None):
    cmd = [*komut(), "acp", "--stdio", "--sandbox", "--include-default-customizations=false"]
    sources = [*medyalar, *gorseller]
    if dikis is not None:
        dikis(sources)
    import buyuk_model as bm
    try:
        temp = tempfile.TemporaryDirectory(prefix="komixi-agy-", ignore_cleanup_errors=True)
    except OSError as e:
        raise bm._GonderimOncesiHata(f"Antigravity geçici dizini açılamadı ({type(e).__name__})") from e
    with temp as temp_dir:
        cwd = pathlib.Path(temp_dir)
        try:
            content = icerik_hazirla(prompt, medyalar, gorseller, cwd, timeout)
        except bm._GonderimOncesiHata:
            raise
        except (OSError, ValueError, subprocess.SubprocessError, bm.BuyukModelHatasi) as e:
            # Nothing has been spawned or sent yet: missing ffmpeg, unreadable files, a full temp disk.
            raise bm._GonderimOncesiHata(f"Antigravity medya hazırlanamadı ({type(e).__name__})") from e
        return _oturum(cmd, cwd, content, timeout, dikis=dikis, kaynaklar=sources)
