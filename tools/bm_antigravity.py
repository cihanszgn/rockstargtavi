"""Subscription Neon via ACP. Inline media only; all tool requests are denied.

The caller owns budget reservations and the source-proof seam. No API key is used.
"""
from __future__ import annotations

import base64
import json
import mimetypes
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


def _blok(path, kind, mime=None):
    import buyuk_model as bm
    data = path.read_bytes()
    if not data or len(data) > 32 * 1024 * 1024:
        raise bm._GonderimOncesiHata("Antigravity medya boyutu geçersiz")
    return {"type": kind, "mimeType": mime or mimetypes.guess_type(path.name)[0],
            "data": base64.b64encode(data).decode("ascii")}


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
    except (FileNotFoundError, PermissionError) as e:
        raise bm._GonderimOncesiHata("Antigravity CLI başlatılamadı") from e
    events = queue.Queue()
    def read():
        try:
            for line in process.stdout:
                try:
                    events.put(json.loads(line))
                except ValueError:
                    pass
        finally:
            events.put(None)
    reader = threading.Thread(target=read, daemon=True)
    reader.start()
    deadline = time.monotonic() + timeout
    messages = []
    denied = False
    def send(event):
        process.stdin.write(json.dumps(event, ensure_ascii=False) + "\n")
        process.stdin.flush()
    def call(number, method, params):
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
            if event is None:
                raise bm.BuyukModelCliHatasi("Antigravity ACP yanıt vermeden kapandı")
            if event.get("id") == number and "method" not in event:
                if "error" in event:
                    # Only provider-owned RPC errors, never prompt/reply text, can start a cooldown.
                    error = str(event["error"].get("message", "ACP error"))
                    raise bm.BuyukModelCliHatasi("Antigravity ACP hatası", cli_metni=error)
                return event.get("result", {})
            if "id" in event and "method" in event:
                denied = True
                if event["method"] == "session/request_permission":
                    send({"jsonrpc": "2.0", "id": event["id"], "result": {"outcome": {"outcome": "cancelled"}}})
                else:
                    send({"jsonrpc": "2.0", "id": event["id"], "error": {"code": -32601, "message": "Tools disabled"}})
            elif event.get("method") == "session/update":
                update = event.get("params", {}).get("update", {})
                kind = update.get("sessionUpdate")
                if kind in ("tool_call", "tool_call_update"):
                    denied = True
                    raise bm.BuyukModelHatasi("Antigravity araç kullanımı reddedildi")
                if kind == "agent_message_chunk":
                    block = update.get("content", {})
                    if block.get("type") == "text":
                        messages.append(block.get("text", ""))
    try:
        init = call(1, "initialize", {"protocolVersion": 1, "clientCapabilities": {}})
        capabilities = init.get("agentCapabilities", {}).get("promptCapabilities", {})
        for kind in ("image", "audio"):
            if any(c["type"] == kind for c in content) and capabilities.get(kind) is not True:
                raise bm.BuyukModelHatasi(f"Antigravity {kind} girdisini desteklemiyor")
        new = call(2, "session/new", {"cwd": str(cwd), "mcpServers": []})
        sid = new["sessionId"]
        call(3, "session/set_model", {"sessionId": sid, "modelId": "gemini-4-neon-low"})
        call(4, "session/set_mode", {"sessionId": sid, "modeId": "plan"})
        if dikis is not None:
            dikis(list(kaynaklar))
        result = call(5, "session/prompt", {"sessionId": sid, "prompt": content})
        if denied or result.get("stopReason") != "end_turn" or not "".join(messages).strip():
            raise bm.BuyukModelHatasi("Antigravity incelemesi tamamlanmadı")
        return "".join(messages), {"transport": "antigravity-acp", "model_id": "gemini-4-neon-low",
                                   "usage": result.get("usage", {})}
    finally:
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)
        reader.join(timeout=1)
        process.stdin.close()
        process.stdout.close()


def calistir(prompt, *, medyalar, gorseller, timeout=240, dikis=None):
    cmd = [*komut(), "acp", "--stdio", "--sandbox", "--include-default-customizations=false"]
    sources = [*medyalar, *gorseller]
    if dikis is not None:
        dikis(sources)
    with tempfile.TemporaryDirectory(prefix="komixi-agy-", ignore_cleanup_errors=True) as temp:
        cwd = pathlib.Path(temp)
        content = icerik_hazirla(prompt, medyalar, gorseller, cwd, timeout)
        return _oturum(cmd, cwd, content, timeout, dikis=dikis, kaynaklar=sources)
