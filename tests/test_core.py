"""Automated unit & integration tests for MS Downloader core modules."""

from __future__ import annotations

import io
import json
import os
import shutil
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

# Keep tests strictly isolated from the user's real %APPDATA%\MS Downloader
_TEST_CFG_DIR = tempfile.mkdtemp(prefix="msdownloader_test_cfg_")
os.environ["MSDOWNLOADER_CONFIG_DIR"] = _TEST_CFG_DIR
os.environ["NO_PROXY"] = "127.0.0.1,localhost"
os.environ["no_proxy"] = "127.0.0.1,localhost"
_DIRECT_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))

from msdownloader import browser_setup, native_host  # noqa: E402
from msdownloader.clipboard_watcher import ClipboardWatcher, is_interesting_video_url  # noqa: E402
from msdownloader.config import (  # noqa: E402
    ConfigManager,
    detect_source_label,
    extract_youtube_id,
    is_adaptive_manifest_url,
    is_direct_media_url,
    is_valid_http_url,
    is_youtube_url,
    resolve_unique_path,
    sanitize_filename,
)
from msdownloader.downloader import (  # noqa: E402
    DownloadManager,
    _build_ytdlp_format_args,
    _guess_filename_from_url,
    classify_ytdlp_error,
    probe_video_info,
)
from msdownloader.models import (  # noqa: E402
    DownloadItem,
    DownloadStatus,
    VideoFormat,
    format_bytes,
    format_eta,
    format_size_progress,
)
from msdownloader.server import LocalBridgeServer  # noqa: E402
from msdownloader.store import DownloadStore  # noqa: E402


class _MockRangeServer:
    """Local HTTP server serving synthetic MP4 bytes with Range support."""

    def __init__(self, payload: bytes, filename: str = "sample.mp4") -> None:
        self.payload = payload
        self.filename = filename
        self.server: ThreadingHTTPServer | None = None
        self.thread: threading.Thread | None = None
        self.port = 0

    def start(self) -> str:
        payload = self.payload
        fname = self.filename

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args) -> None:  # noqa: A002
                return

            def do_HEAD(self) -> None:  # noqa: N802
                self.send_response(200)
                self.send_header("Content-Type", "video/mp4")
                self.send_header("Content-Length", str(len(payload)))
                self.send_header("Accept-Ranges", "bytes")
                self.send_header("Content-Disposition", f'attachment; filename="{fname}"')
                self.end_headers()

            def do_GET(self) -> None:  # noqa: N802
                rng = self.headers.get("Range", "")
                if rng.startswith("bytes="):
                    start_s = rng.split("=", 1)[1].split("-", 1)[0]
                    start = int(start_s) if start_s else 0
                    if start >= len(payload):
                        self.send_response(416)
                        self.send_header("Content-Range", f"bytes */{len(payload)}")
                        self.end_headers()
                        return
                    chunk = payload[start:]
                    self.send_response(206)
                    self.send_header("Content-Type", "video/mp4")
                    self.send_header("Content-Length", str(len(chunk)))
                    self.send_header("Content-Range", f"bytes {start}-{len(payload)-1}/{len(payload)}")
                    self.send_header("Accept-Ranges", "bytes")
                    self.end_headers()
                    self.wfile.write(chunk)
                    return
                self.send_response(200)
                self.send_header("Content-Type", "video/mp4")
                self.send_header("Content-Length", str(len(payload)))
                self.send_header("Accept-Ranges", "bytes")
                self.end_headers()
                self.wfile.write(payload)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = int(self.server.server_address[1])
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        return f"http://127.0.0.1:{self.port}/{self.filename}"

    def stop(self) -> None:
        if self.server:
            self.server.shutdown()
            self.server.server_close()
            self.server = None
        if self.thread:
            self.thread.join(timeout=2.0)


class TestConfigAndValidation(unittest.TestCase):
    def test_url_validation(self) -> None:
        self.assertTrue(is_valid_http_url("https://www.youtube.com/watch?v=dQw4w9WgXcQ"))
        self.assertTrue(is_valid_http_url("http://127.0.0.1:8080/video.mp4"))
        self.assertFalse(is_valid_http_url("file:///C:/secret.txt"))
        self.assertFalse(is_valid_http_url("javascript:alert(1)"))
        self.assertFalse(is_valid_http_url("https://example.com/\r\nbad"))
        self.assertFalse(is_valid_http_url(""))

    def test_youtube_and_direct_detection(self) -> None:
        self.assertTrue(is_youtube_url("https://www.youtube.com/watch?v=abc123def45"))
        self.assertTrue(is_youtube_url("https://youtu.be/abc123def45"))
        self.assertTrue(is_youtube_url("https://m.youtube.com/shorts/xyz7890"))
        self.assertTrue(is_youtube_url("https://www.youtube-nocookie.com/embed/xyz7890"))
        self.assertFalse(is_youtube_url("https://www.youtube.com/"))
        self.assertFalse(is_youtube_url("https://notyoutube.com/watch?v=abc123def45"))
        self.assertTrue(is_direct_media_url("https://cdn.example.com/clip.mp4?token=1"))
        self.assertTrue(is_direct_media_url("https://cdn.example.com/song.mp3"))
        self.assertTrue(is_direct_media_url("https://cdn.example.com/track.m4a"))
        self.assertTrue(is_direct_media_url("https://cdn.example.com/track.aac"))
        self.assertTrue(is_direct_media_url("https://cdn.example.com/track.flac"))
        self.assertTrue(is_direct_media_url("https://cdn.example.com/track.ogg"))
        self.assertTrue(is_direct_media_url("https://cdn.example.com/track.opus"))
        self.assertTrue(is_direct_media_url("https://cdn.example.com/track.wav"))
        self.assertFalse(is_direct_media_url("https://example.com/page.html"))
        self.assertTrue(is_adaptive_manifest_url("https://cdn.example.com/master.m3u8?auth=1"))
        self.assertTrue(is_adaptive_manifest_url("https://cdn.example.com/manifest.mpd"))
        self.assertFalse(is_adaptive_manifest_url("https://cdn.example.com/clip.mp4"))
        self.assertEqual(
            extract_youtube_id("https://www.youtube.com/watch?v=dQw4w9WgXcQ&t=42s"),
            "dQw4w9WgXcQ",
        )
        self.assertEqual(extract_youtube_id("https://youtu.be/dQw4w9WgXcQ"), "dQw4w9WgXcQ")
        self.assertEqual(extract_youtube_id("https://m.youtube.com/shorts/xyz7890?feature=share"), "xyz7890")
        self.assertEqual(detect_source_label("https://youtu.be/abc123def45"), "YouTube")

    def test_sanitize_filename_and_unique_path(self) -> None:
        self.assertEqual(sanitize_filename("../../evil:name?.mp4"), "evil_name_.mp4")
        self.assertEqual(sanitize_filename("CON.mp4"), "_CON.mp4")
        self.assertEqual(sanitize_filename("   "), "video")
        with tempfile.TemporaryDirectory() as tmp:
            p1 = resolve_unique_path(tmp, "demo.mp4")
            p1.write_bytes(b"1")
            p2 = resolve_unique_path(tmp, "demo.mp4")
            self.assertEqual(p2.name, "demo (1).mp4")

    def test_config_manager_persistence_and_token(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "config.json"
            mgr = ConfigManager(cfg_path)
            self.assertGreaterEqual(len(mgr.config.auth_token), 24)
            old_tok = mgr.config.auth_token
            mgr.update(
                max_concurrent=99,
                chromium_extension_ids=["a" * 32, "BAD!", "b" * 32],
            )
            reloaded = ConfigManager(cfg_path)
            self.assertEqual(reloaded.config.max_concurrent, 8)
            self.assertEqual(reloaded.config.chromium_extension_ids, ["a" * 32, "b" * 32])
            new_tok = reloaded.regenerate_token()
            self.assertNotEqual(old_tok, new_tok)

    def test_format_helpers_and_ytdlp_error_classification(self) -> None:
        self.assertEqual(format_bytes(512), "512 B")
        self.assertEqual(format_bytes(1024 * 1024 * 2.5), "2.5 MB")
        self.assertEqual(format_eta(125), "2m 05s")
        self.assertEqual(format_size_progress(5 * 1024 * 1024, 10 * 1024 * 1024), "5.0 MB / 10.0 MB")
        self.assertEqual(format_size_progress(10 * 1024 * 1024, 10 * 1024 * 1024, is_done=True), "10.0 MB")
        self.assertIn("DRM", classify_ytdlp_error("ERROR: This video is DRM protected (Widevine)"))
        self.assertIn("members-only", classify_ytdlp_error("ERROR: Join this channel to get access"))
        self.assertIn("private", classify_ytdlp_error("ERROR: Private video"))
        bot_msg = classify_ytdlp_error(
            "[youtube] vRjaGgDsWSo: Sign in to confirm you\ufffdre not a bot. Use --cookies-from-browser"
        )
        self.assertIn("does not ask for your account cookies", bot_msg)
        self.assertNotIn("\ufffd", bot_msg)
        self.assertNotIn("cookies.txt", bot_msg.lower())
        self.assertEqual(
            _guess_filename_from_url("https://cdn.example.com/stream", content_type="audio/flac"),
            "video.flac",
        )
        self.assertEqual(
            _guess_filename_from_url("https://cdn.example.com/stream", content_type="audio/aac"),
            "video.aac",
        )
        self.assertEqual(
            _guess_filename_from_url("https://cdn.example.com/stream", content_type="audio/ogg"),
            "video.ogg",
        )
        flags, ext = _build_ytdlp_format_args("720p", has_ffmpeg=True)
        self.assertEqual(ext, "mp4")
        self.assertIn("720", " ".join(flags))
        flags_4k, ext_4k = _build_ytdlp_format_args("2160p", has_ffmpeg=True)
        self.assertEqual(ext_4k, "mp4")
        self.assertIn("2160", " ".join(flags_4k))
        flags_mux, _ = _build_ytdlp_format_args("fmt:18:muxed", has_ffmpeg=True)
        self.assertEqual(flags_mux, ["-f", "18/best"])
        flags_mp3, ext_mp3 = _build_ytdlp_format_args("audio_mp3", has_ffmpeg=True)
        self.assertEqual(ext_mp3, "mp3")
        self.assertIn("mp3", flags_mp3)
        self.assertEqual(VideoFormat("18", "360p", has_audio=True).effective_key(), "fmt:18:muxed")
        self.assertEqual(VideoFormat("251", "Audio", is_audio_only=True).effective_key(), "fmt:251:audio")
        with self.assertRaises(ValueError):
            _build_ytdlp_format_args("fmt:bad;cmd!", has_ffmpeg=False)


class TestStoreAndDirectDownloader(unittest.TestCase):
    def test_store_crud_and_normalize_interrupted(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = DownloadStore(Path(tmp) / "downloads.db")
            try:
                item = DownloadItem(url="https://example.com/v.mp4", title="Demo", status=DownloadStatus.DOWNLOADING)
                store.upsert(item)
                store.normalize_interrupted_items()
                fetched = store.get(item.id)
                self.assertIsNotNone(fetched)
                self.assertEqual(fetched.status, DownloadStatus.PAUSED)
                done = DownloadItem(url="https://example.com/d.mp4", title="Done", status=DownloadStatus.COMPLETED)
                store.upsert(done)
                self.assertEqual(store.clear_completed(), 1)
                self.assertEqual(len(store.list_all()), 1)
            finally:
                store.close()

    def test_direct_http_probe_download_and_range_resume(self) -> None:
        payload = b"MSDOWNLOADER_MP4_DATA_" * 12000  # ~252 KB
        srv = _MockRangeServer(payload, filename="clip_test.mp4")
        url = srv.start()
        try:
            info = probe_video_info(url)
            self.assertTrue(info.is_direct)
            self.assertTrue(info.supports_range)
            self.assertEqual(info.total_bytes, len(payload))
            self.assertEqual(info.title, "clip_test.mp4")

            with tempfile.TemporaryDirectory() as tmp:
                cfg_mgr = ConfigManager(Path(tmp) / "config.json")
                cfg_mgr.update(download_dir=str(Path(tmp) / "dl"))
                store = DownloadStore(Path(tmp) / "db.sqlite")
                mgr = DownloadManager(cfg_mgr, store)
                try:
                    # Test fresh full download
                    item = mgr.enqueue(url, title="clip_test.mp4", save_dir=cfg_mgr.config.download_dir)
                    deadline = time.monotonic() + 8.0
                    while time.monotonic() < deadline:
                        cur = mgr.get_item(item.id)
                        if cur and cur.status == DownloadStatus.COMPLETED:
                            break
                        time.sleep(0.05)
                    cur = mgr.get_item(item.id)
                    self.assertIsNotNone(cur)
                    self.assertEqual(cur.status, DownloadStatus.COMPLETED)
                    self.assertEqual(Path(cur.filepath).read_bytes(), payload)

                    # Test HTTP Range resume from existing .part file
                    resume_path = Path(cfg_mgr.config.download_dir) / "resumed.mp4"
                    Path(f"{resume_path}.part").write_bytes(payload[:50000])
                    resumed = mgr.enqueue(
                        url,
                        title="resumed.mp4",
                        filename="resumed.mp4",
                        save_dir=cfg_mgr.config.download_dir,
                        start_paused=True,
                    )
                    # Force exact filepath so existing .part file is picked up
                    with mgr._lock:
                        mgr._items[resumed.id].filepath = str(resume_path)
                        store.upsert(mgr._items[resumed.id])
                    mgr.resume(resumed.id)
                    deadline = time.monotonic() + 8.0
                    while time.monotonic() < deadline:
                        cur2 = mgr.get_item(resumed.id)
                        if cur2 and cur2.status == DownloadStatus.COMPLETED:
                            break
                        time.sleep(0.05)
                    cur2 = mgr.get_item(resumed.id)
                    self.assertIsNotNone(cur2)
                    self.assertEqual(cur2.status, DownloadStatus.COMPLETED)
                    self.assertEqual(resume_path.read_bytes(), payload)
                finally:
                    mgr.shutdown()
                    store.close()
        finally:
            srv.stop()


class TestLocalBridgeAndNativeHost(unittest.TestCase):
    def test_bridge_auth_origin_and_detect(self) -> None:
        received: list[dict] = []
        with tempfile.TemporaryDirectory() as tmp:
            cfg_mgr = ConfigManager(Path(tmp) / "config.json")
            server = LocalBridgeServer(
                cfg_mgr,
                on_video_request=lambda req: (received.append(req) or {"mode": "dialog"}),
                on_probe_request=lambda req: {
                    "title": "Sample Probed",
                    "source": "YouTube",
                    "options": [
                        {"quality": "fmt:137", "label": "1080p (FHD) (MP4)", "is_audio_only": False},
                        {"quality": "audio_mp3", "label": "Audio Only (MP3)", "is_audio_only": True},
                    ],
                },
                get_downloads=lambda: [],
                port=0,
            )
            port = server.start()
            try:
                # 1. Health endpoint works unauthenticated
                with _DIRECT_OPENER.open(f"http://127.0.0.1:{port}/health", timeout=2) as resp:
                    self.assertEqual(resp.status, 200)
                    health = json.loads(resp.read().decode("utf-8"))
                    self.assertTrue(health["ok"])

                # 2. Protected endpoint rejects missing token
                req_no_tok = urllib.request.Request(
                    f"http://127.0.0.1:{port}/api/detect",
                    data=json.dumps({"url": "https://www.youtube.com/watch?v=abc123def45"}).encode(),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with self.assertRaises(urllib.error.HTTPError) as ctx:
                    _DIRECT_OPENER.open(req_no_tok, timeout=2)
                self.assertEqual(ctx.exception.code, 401)

                # 3. Rejects arbitrary webpage Origin even with token
                req_bad_origin = urllib.request.Request(
                    f"http://127.0.0.1:{port}/api/detect",
                    data=json.dumps({"url": "https://www.youtube.com/watch?v=abc123def45"}).encode(),
                    headers={
                        "Content-Type": "application/json",
                        "X-MSDownloader-Token": cfg_mgr.config.auth_token,
                        "Origin": "https://evil.example",
                    },
                    method="POST",
                )
                with self.assertRaises(urllib.error.HTTPError) as ctx:
                    _DIRECT_OPENER.open(req_bad_origin, timeout=2)
                self.assertEqual(ctx.exception.code, 403)

                # 4. Rejects non-http scheme
                req_bad_url = urllib.request.Request(
                    f"http://127.0.0.1:{port}/api/detect",
                    data=json.dumps({"url": "file:///C:/Windows/win.ini"}).encode(),
                    headers={
                        "Content-Type": "application/json",
                        "X-MSDownloader-Token": cfg_mgr.config.auth_token,
                    },
                    method="POST",
                )
                with self.assertRaises(urllib.error.HTTPError) as ctx:
                    _DIRECT_OPENER.open(req_bad_url, timeout=2)
                self.assertEqual(ctx.exception.code, 400)

                # 5. Accepts valid extension request with token
                req_ok = urllib.request.Request(
                    f"http://127.0.0.1:{port}/api/detect",
                    data=json.dumps(
                        {
                            "url": "https://www.youtube.com/watch?v=abc123def45",
                            "title": "Test Video",
                            "browser": "Chrome",
                            "action": "dialog",
                        }
                    ).encode(),
                    headers={
                        "Content-Type": "application/json",
                        "X-MSDownloader-Token": cfg_mgr.config.auth_token,
                        "Origin": "chrome-extension://" + ("a" * 32),
                    },
                    method="POST",
                )
                with _DIRECT_OPENER.open(req_ok, timeout=2) as resp:
                    body = json.loads(resp.read().decode("utf-8"))
                    self.assertTrue(body["ok"])
                self.assertEqual(len(received), 1)
                self.assertEqual(received[0]["title"], "Test Video")

                # 6. /api/probe endpoint works with valid token
                req_probe = urllib.request.Request(
                    f"http://127.0.0.1:{port}/api/probe",
                    data=json.dumps({"url": "https://www.youtube.com/watch?v=abc123def45"}).encode(),
                    headers={
                        "Content-Type": "application/json",
                        "X-MSDownloader-Token": cfg_mgr.config.auth_token,
                        "Origin": "chrome-extension://" + ("a" * 32),
                    },
                    method="POST",
                )
                with _DIRECT_OPENER.open(req_probe, timeout=2) as resp:
                    probe_body = json.loads(resp.read().decode("utf-8"))
                    self.assertTrue(probe_body["ok"])
                    self.assertEqual(len(probe_body["options"]), 2)

                # 7. Native host PING uses live bridge
                cfg_mgr.update(port=port)
                ping = native_host.handle_message({"type": "PING"}, cfg_mgr)
                self.assertTrue(ping["ok"])
                self.assertTrue(ping["app_running"])
            finally:
                server.stop()

    def test_native_message_binary_framing(self) -> None:
        sample = {"type": "PING", "nested": {"x": 42}}
        encoded = native_host.encode_native_message(sample)
        decoded = native_host.read_native_message(io.BytesIO(encoded))
        self.assertEqual(decoded, sample)


class TestClipboardAndExtensions(unittest.TestCase):
    def test_clipboard_watcher(self) -> None:
        self.assertTrue(is_interesting_video_url("https://www.youtube.com/watch?v=dQw4w9WgXcQ"))
        self.assertTrue(is_interesting_video_url("https://cdn.example.com/movie.mp4"))
        self.assertFalse(is_interesting_video_url("https://example.com/article"))
        self.assertFalse(is_interesting_video_url("two words https://youtu.be/abc123def45"))

        clip_state = ["https://www.youtube.com/watch?v=initial123"]
        seen: list[str] = []
        watcher = ClipboardWatcher(
            on_url_detected=seen.append,
            enabled=True,
            poll_interval=0.4,
            reader=lambda: clip_state[0],
        )
        watcher.start()
        try:
            time.sleep(0.55)
            # Initial clipboard value must NOT trigger
            self.assertEqual(seen, [])
            clip_state[0] = "https://www.youtube.com/watch?v=newvid4567"
            time.sleep(0.65)
            self.assertEqual(seen, ["https://www.youtube.com/watch?v=newvid4567"])
        finally:
            watcher.stop()

    def test_extension_manifests_and_icons(self) -> None:
        root = browser_setup.get_project_root()
        for folder in ("extension", "extension-firefox"):
            manifest_path = root / folder / "manifest.json"
            self.assertTrue(manifest_path.exists(), f"Missing {manifest_path}")
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            self.assertEqual(manifest["manifest_version"], 3)
            self.assertIn("nativeMessaging", manifest["permissions"])
            for dim in (16, 32, 48, 128):
                self.assertTrue((root / folder / "icons" / f"icon{dim}.png").exists())

        ff_manifest = json.loads((root / "extension-firefox" / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(
            ff_manifest["browser_specific_settings"]["gecko"]["id"],
            "msdownloader@local.app",
        )

        # Verify Chromium manifest key hashes deterministically to __chromium_ext_id__
        import base64
        import hashlib
        from msdownloader import __chromium_ext_id__

        cr_manifest = json.loads((root / "extension" / "manifest.json").read_text(encoding="utf-8"))
        raw_der = base64.b64decode(cr_manifest["key"])
        digest = hashlib.sha256(raw_der).hexdigest()[:32]
        computed_id = digest.translate(str.maketrans("0123456789abcdef", "abcdefghijklmnop"))
        self.assertEqual(computed_id, __chromium_ext_id__)

        # Native host manifest must include the permanent Chromium ID even when custom list is empty
        _, cr_json, _ = browser_setup._write_native_host_files([])
        host_data = json.loads(cr_json.read_text(encoding="utf-8"))
        self.assertIn(f"chrome-extension://{__chromium_ext_id__}/", host_data["allowed_origins"])


if __name__ == "__main__":
    unittest.main()


def tearDownModule() -> None:
    shutil.rmtree(_TEST_CFG_DIR, ignore_errors=True)
