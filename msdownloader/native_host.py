"""Browser Native Messaging Host (Chrome, Edge, Brave, Opera, Vivaldi, Firefox).

Speaks the official uint32 little-endian + UTF-8 JSON protocol over stdin/stdout,
and forwards video requests to the authenticated MS Downloader loopback server,
auto-launching the desktop app in the background if it is not yet running.
"""

from __future__ import annotations

import json
import os
import struct
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

# Ensure package import works even when browser launches this file directly
_ROOT = str(Path(__file__).resolve().parent.parent)
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from msdownloader import __exe_name__, __token_header__  # noqa: E402
from msdownloader.config import CREATE_NO_WINDOW, ConfigManager, is_valid_http_url  # noqa: E402

_MAX_MESSAGE_BYTES = 1024 * 1024


def _set_binary_stdio() -> None:
    if os.name == "nt":
        import msvcrt

        msvcrt.setmode(sys.stdin.fileno(), os.O_BINARY)
        msvcrt.setmode(sys.stdout.fileno(), os.O_BINARY)


def read_native_message(stream: Any = None) -> dict[str, Any] | None:
    """Read a single length-prefixed JSON message from a binary stream."""
    source = stream if stream is not None else sys.stdin.buffer
    header = source.read(4)
    if not header or len(header) < 4:
        return None
    length = struct.unpack("<I", header)[0]
    if length == 0 or length > _MAX_MESSAGE_BYTES:
        return None
    payload = source.read(length)
    if len(payload) < length:
        return None
    data = json.loads(payload.decode("utf-8"))
    return data if isinstance(data, dict) else None


def encode_native_message(message: dict[str, Any]) -> bytes:
    encoded = json.dumps(message, separators=(",", ":")).encode("utf-8")
    return struct.pack("<I", len(encoded)) + encoded


def write_native_message(message: dict[str, Any], stream: Any = None) -> None:
    sink = stream if stream is not None else sys.stdout.buffer
    sink.write(encode_native_message(message))
    sink.flush()


_NO_PROXY_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def _http_json(
    port: int,
    method: str,
    path: str,
    token: str = "",
    payload: dict[str, Any] | None = None,
    timeout: float = 3.0,
) -> tuple[int, dict[str, Any]]:
    url = f"http://127.0.0.1:{port}{path}"
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    headers = {"Accept": "application/json"}
    if data is not None:
        headers["Content-Type"] = "application/json"
    if token:
        headers[__token_header__] = token
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with _NO_PROXY_OPENER.open(req, timeout=timeout) as resp:
            body = resp.read().decode("utf-8")
            return resp.status, json.loads(body) if body else {}
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        try:
            parsed = json.loads(body)
        except json.JSONDecodeError:
            parsed = {"ok": False, "error": body or str(exc)}
        return exc.code, parsed
    except (OSError, urllib.error.URLError, json.JSONDecodeError):
        return 0, {}


def _launch_app_background() -> None:
    exe = Path(sys.executable).resolve()
    cwd = _ROOT
    if getattr(sys, "frozen", False):
        # When running as msdownloader_host.exe, launch sibling MSDownloader.exe
        sibling = exe.with_name(__exe_name__)
        target = sibling if sibling.exists() else exe
        cmd = [str(target), "--background"]
        cwd = str(target.parent)
    else:
        if os.name == "nt" and exe.name.lower() == "python.exe":
            pyw = exe.with_name("pythonw.exe")
            if pyw.exists():
                exe = pyw
        cmd = [str(exe), "-m", "msdownloader.app", "--background"]
    creation = CREATE_NO_WINDOW
    if os.name == "nt":
        creation |= getattr(subprocess, "DETACHED_PROCESS", 0)
        creation |= getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    try:
        subprocess.Popen(
            cmd,
            cwd=cwd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=creation,
            close_fds=True,
        )
    except OSError:
        pass


def _ensure_app_running(port: int, wait_seconds: float = 8.0) -> tuple[bool, dict[str, Any]]:
    status, data = _http_json(port, "GET", "/health", timeout=0.7)
    if status == 200 and data.get("ok"):
        return True, data
    _launch_app_background()
    deadline = time.monotonic() + wait_seconds
    while time.monotonic() < deadline:
        time.sleep(0.25)
        status, data = _http_json(port, "GET", "/health", timeout=0.7)
        if status == 200 and data.get("ok"):
            return True, data
    return False, {}


def handle_message(msg: dict[str, Any], cfg_mgr: ConfigManager) -> dict[str, Any]:
    cfg = cfg_mgr.config
    msg_type = str(msg.get("type") or "").upper()

    if msg_type == "PING":
        code, health = _http_json(cfg.port, "GET", "/health", timeout=0.8)
        return {
            "ok": True,
            "app_running": code == 200 and bool(health.get("ok")),
            "port": cfg.port,
            "ytdlp_available": bool(health.get("ytdlp_available")),
            "ffmpeg_available": bool(health.get("ffmpeg_available")),
            "version": health.get("version", ""),
        }

    if msg_type == "OPEN_APP":
        running, _ = _ensure_app_running(cfg.port)
        if not running:
            return {"ok": False, "error": "Could not start MS Downloader desktop app."}
        code, resp = _http_json(cfg.port, "POST", "/api/show", token=cfg.auth_token, payload={})
        return {"ok": code == 200, **resp}

    if msg_type == "LIST_DOWNLOADS":
        code, resp = _http_json(cfg.port, "GET", "/api/downloads", token=cfg.auth_token, timeout=1.5)
        if code == 200:
            return resp
        return {"ok": False, "error": "MS Downloader desktop app is not running."}

    if msg_type == "PROBE_VIDEO":
        url = str(msg.get("url") or "").strip()
        if not is_valid_http_url(url):
            return {"ok": False, "error": "Invalid video URL."}
        running, _ = _ensure_app_running(cfg.port)
        if not running:
            return {"ok": False, "error": "Could not start MS Downloader desktop app."}
        payload = {
            "url": url,
            "page_url": str(msg.get("page_url") or "").strip()[:2048],
        }
        code, resp = _http_json(
            cfg.port, "POST", "/api/probe", token=cfg.auth_token, payload=payload, timeout=40.0
        )
        if code == 200:
            return resp
        return {"ok": False, "error": resp.get("error", f"Bridge returned HTTP {code}.")}

    if msg_type == "VIDEO_REQUEST":
        url = str(msg.get("url") or "").strip()
        if not is_valid_http_url(url):
            return {"ok": False, "error": "Invalid video URL."}
        running, _ = _ensure_app_running(cfg.port)
        if not running:
            return {"ok": False, "error": "Could not start MS Downloader desktop app."}
        payload = {
            "url": url,
            "title": str(msg.get("title") or "").strip()[:240],
            "page_url": str(msg.get("page_url") or "").strip()[:2048],
            "browser": str(msg.get("browser") or "").strip()[:40],
            "quality": str(msg.get("quality") or "").strip()[:60],
            "quality_label": str(msg.get("quality_label") or "").strip()[:80],
            "action": str(msg.get("action") or "dialog").strip().lower(),
        }
        code, resp = _http_json(
            cfg.port, "POST", "/api/detect", token=cfg.auth_token, payload=payload, timeout=5.0
        )
        if code == 200:
            return resp
        return {"ok": False, "error": resp.get("error", f"Bridge returned HTTP {code}.")}

    return {"ok": False, "error": f"Unknown message type: {msg_type}"}


def main() -> None:
    _set_binary_stdio()
    cfg_mgr = ConfigManager()
    while True:
        try:
            message = read_native_message()
        except Exception:
            break
        if message is None:
            break
        try:
            reply = handle_message(message, cfg_mgr)
        except Exception as exc:
            reply = {"ok": False, "error": str(exc)[:200]}
        write_native_message(reply)


if __name__ == "__main__":
    main()
