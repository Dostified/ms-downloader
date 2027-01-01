"""Loopback HTTP IPC bridge (127.0.0.1 only, constant-time token authenticated)."""

from __future__ import annotations

import hmac
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Callable

from msdownloader import __app_name__, __token_header__, __version__
from msdownloader.config import ConfigManager, get_engine_status, is_valid_http_url

_ALLOWED_ORIGIN_PREFIXES = (
    "chrome-extension://",
    "moz-extension://",
    "safari-web-extension://",
)

_MAX_BODY_BYTES = 128 * 1024


def _is_allowed_origin(origin: str) -> bool:
    if not origin:
        return True
    lower = origin.lower()
    return lower.startswith(_ALLOWED_ORIGIN_PREFIXES)


class LocalBridgeServer:
    """Thread-safe loopback server connecting the native host and paired browser extensions."""

    def __init__(
        self,
        config_manager: ConfigManager,
        *,
        on_video_request: Callable[[dict[str, Any]], dict[str, Any]],
        on_probe_request: Callable[[dict[str, Any]], dict[str, Any]] | None = None,
        on_show_window: Callable[[], None] | None = None,
        get_downloads: Callable[[], list[dict[str, Any]]] | None = None,
        host: str = "127.0.0.1",
        port: int | None = None,
    ) -> None:
        self._config_mgr = config_manager
        self._on_video_request = on_video_request
        self._on_probe_request = on_probe_request
        self._on_show_window = on_show_window
        self._get_downloads = get_downloads
        self._host = host
        self._requested_port = port if port is not None else config_manager.config.port
        self._server: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None
        self.actual_port: int = self._requested_port

    def _make_handler(self) -> type[BaseHTTPRequestHandler]:
        bridge = self

        class BridgeHandler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
                # Suppress noisy console logging in background app
                return

            def _send_cors_headers(self) -> None:
                origin = self.headers.get("Origin", "")
                if origin and _is_allowed_origin(origin):
                    self.send_header("Access-Control-Allow-Origin", origin)
                    self.send_header("Vary", "Origin")
                    self.send_header(
                        "Access-Control-Allow-Headers",
                        f"Content-Type, {__token_header__}",
                    )
                    self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")

            def _drain_unread_body(self) -> None:
                if getattr(self, "_body_consumed", False):
                    return
                try:
                    raw_len = int(self.headers.get("Content-Length", "0"))
                except ValueError:
                    return
                if 0 < raw_len <= _MAX_BODY_BYTES:
                    self._body_consumed = True
                    try:
                        self.rfile.read(raw_len)
                    except OSError:
                        pass

            def _send_json(self, code: int, payload: dict[str, Any]) -> None:
                if code >= 400:
                    self._drain_unread_body()
                body = json.dumps(payload).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                if code >= 400:
                    self.send_header("Connection", "close")
                    self.close_connection = True
                self._send_cors_headers()
                self.end_headers()
                self.wfile.write(body)

            def _check_origin(self) -> bool:
                origin = self.headers.get("Origin", "")
                if not _is_allowed_origin(origin):
                    self._send_json(403, {"ok": False, "error": "Origin not allowed."})
                    return False
                return True

            def _check_auth(self) -> bool:
                provided = self.headers.get(__token_header__, "")
                expected = bridge._config_mgr.config.auth_token
                if not provided or not hmac.compare_digest(provided, expected):
                    self._send_json(401, {"ok": False, "error": "Invalid or missing pairing token."})
                    return False
                return True

            def _read_json(self) -> dict[str, Any] | None:
                raw_len = self.headers.get("Content-Length", "0")
                try:
                    length = int(raw_len)
                except ValueError:
                    self._send_json(400, {"ok": False, "error": "Invalid Content-Length."})
                    return None
                if length < 0 or length > _MAX_BODY_BYTES:
                    self._send_json(413, {"ok": False, "error": "Payload too large."})
                    return None
                raw = self.rfile.read(length) if length > 0 else b"{}"
                self._body_consumed = True
                try:
                    parsed = json.loads(raw.decode("utf-8"))
                except (UnicodeDecodeError, json.JSONDecodeError):
                    self._send_json(400, {"ok": False, "error": "Malformed JSON."})
                    return None
                if not isinstance(parsed, dict):
                    self._send_json(400, {"ok": False, "error": "JSON object expected."})
                    return None
                return parsed

            def do_OPTIONS(self) -> None:  # noqa: N802
                if not self._check_origin():
                    return
                self.send_response(204)
                self._send_cors_headers()
                self.send_header("Content-Length", "0")
                self.end_headers()

            def do_GET(self) -> None:  # noqa: N802
                if not self._check_origin():
                    return
                path = self.path.split("?", 1)[0]
                if path == "/health":
                    engines = get_engine_status()
                    self._send_json(
                        200,
                        {
                            "ok": True,
                            "app": __app_name__,
                            "version": __version__,
                            "ytdlp_available": engines["ytdlp_available"],
                            "ffmpeg_available": engines["ffmpeg_available"],
                        },
                    )
                    return

                if not self._check_auth():
                    return

                if path == "/api/status":
                    engines = get_engine_status()
                    downloads = bridge._get_downloads() if bridge._get_downloads else []
                    self._send_json(
                        200,
                        {
                            "ok": True,
                            "app": __app_name__,
                            "version": __version__,
                            "port": bridge.actual_port,
                            "download_dir": bridge._config_mgr.config.download_dir,
                            "ytdlp_available": engines["ytdlp_available"],
                            "ffmpeg_available": engines["ffmpeg_available"],
                            "total_downloads": len(downloads),
                        },
                    )
                    return

                if path == "/api/downloads":
                    downloads = bridge._get_downloads() if bridge._get_downloads else []
                    self._send_json(200, {"ok": True, "downloads": downloads[:25]})
                    return

                self._send_json(404, {"ok": False, "error": "Not found."})

            def do_POST(self) -> None:  # noqa: N802
                if not self._check_origin():
                    return
                if not self._check_auth():
                    return
                path = self.path.split("?", 1)[0]

                if path == "/api/show":
                    if bridge._on_show_window:
                        bridge._on_show_window()
                    self._send_json(200, {"ok": True})
                    return

                if path == "/api/probe":
                    data = self._read_json()
                    if data is None:
                        return
                    url = str(data.get("url") or "").strip()
                    if not is_valid_http_url(url):
                        self._send_json(
                            400,
                            {"ok": False, "error": "Only valid http:// or https:// URLs are accepted."},
                        )
                        return
                    if not bridge._on_probe_request:
                        self._send_json(501, {"ok": False, "error": "Probing is unavailable."})
                        return
                    sanitized = {
                        "url": url,
                        "page_url": str(data.get("page_url") or "").strip()[:2048],
                    }
                    result = bridge._on_probe_request(sanitized)
                    self._send_json(200, {"ok": True, **result})
                    return

                if path == "/api/detect":
                    data = self._read_json()
                    if data is None:
                        return
                    url = str(data.get("url") or "").strip()
                    if not is_valid_http_url(url):
                        self._send_json(
                            400,
                            {"ok": False, "error": "Only valid http:// or https:// URLs are accepted."},
                        )
                        return
                    sanitized = {
                        "url": url,
                        "title": str(data.get("title") or "").strip()[:240],
                        "page_url": str(data.get("page_url") or "").strip()[:2048],
                        "browser": str(data.get("browser") or "").strip()[:40],
                        "quality": str(data.get("quality") or "").strip()[:60],
                        "quality_label": str(data.get("quality_label") or "").strip()[:80],
                        "action": str(data.get("action") or "dialog").strip().lower(),
                    }
                    result = bridge._on_video_request(sanitized)
                    self._send_json(200, {"ok": True, **result})
                    return

                self._send_json(404, {"ok": False, "error": "Not found."})

        return BridgeHandler

    def start(self) -> int:
        if self._server is not None:
            return self.actual_port
        self._server = ThreadingHTTPServer((self._host, self._requested_port), self._make_handler())
        self.actual_port = int(self._server.server_address[1])
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()
        return self.actual_port

    def stop(self) -> None:
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
            self._server = None
        if self._thread is not None:
            self._thread.join(timeout=2.0)
            self._thread = None
