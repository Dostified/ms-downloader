"""Download engine: direct HTTP/HTTPS resumable downloader + non-DRM yt-dlp adapter."""

from __future__ import annotations

import json
import os
import re
import subprocess
import threading
import time
from pathlib import Path
from typing import Callable
from urllib.parse import unquote, urlparse

import requests

from msdownloader.config import (
    CREATE_NO_WINDOW,
    ConfigManager,
    detect_source_label,
    find_ffmpeg_path,
    find_js_runtime_args,
    find_ytdlp_command,
    is_adaptive_manifest_url,
    is_direct_media_url,
    is_valid_http_url,
    is_youtube_url,
    resolve_unique_path,
    sanitize_filename,
)
from msdownloader.models import (
    ACTIVE_STATUSES,
    QUALITY_LABELS,
    DownloadItem,
    DownloadStatus,
    VideoFormat,
    VideoInfo,
)
from msdownloader.store import DownloadStore

_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

_DRM_MARKERS = (
    "drm",
    "widevine",
    "playready",
    "fairplay",
    "encrypted",
    "protected",
)

_RESTRICTED_MARKERS = (
    ("members-only", "This video is members-only and cannot be downloaded."),
    ("join this channel", "This video is members-only and cannot be downloaded."),
    ("private video", "This video is private and cannot be downloaded."),
    ("video unavailable", "This video is unavailable."),
    (
        "not a bot",
        "YouTube blocked anonymous download from this network/IP ('confirm you're not a bot'). MS Downloader does not ask for your account cookies or password. Try again later or without a VPN/proxy, or download from sites serving direct video/audio streams.",
    ),
    (
        "sign in to confirm your age",
        "This video requires sign-in on YouTube. MS Downloader does not request your account cookies or password.",
    ),
    ("requires payment", "This video requires payment and cannot be downloaded."),
    ("has been removed", "This video has been removed."),
)

_SAFE_FORMAT_ID_RE = re.compile(r"^[A-Za-z0-9_.\-]{1,40}$")
_PERCENT_RE = re.compile(r"(\d+(?:\.\d+)?)\s*%")

_HEIGHT_PRESETS: dict[str, int] = {
    "2160p": 2160,
    "1440p": 1440,
    "1080p": 1080,
    "720p": 720,
    "480p": 480,
    "360p": 360,
    "240p": 240,
    "144p": 144,
}


def _ytdlp_utf8_env() -> dict[str, str]:
    env = os.environ.copy()
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUNBUFFERED"] = "1"
    return env


def _referer_args(url: str, page_url: str) -> list[str]:
    if page_url and is_valid_http_url(page_url) and not is_youtube_url(url):
        return ["--referer", page_url.strip()]
    return []


def classify_ytdlp_error(stderr: str) -> str:
    """Convert raw yt-dlp stderr into a concise, accurate user-facing message."""
    text = (stderr or "").replace("\ufffd", "'").strip()
    lower = text.lower()
    if any(marker in lower for marker in _DRM_MARKERS):
        return "DRM-protected or encrypted streams are not supported."
    for needle, msg in _RESTRICTED_MARKERS:
        if needle in lower:
            return msg
    for line in reversed(text.splitlines()):
        cleaned = line.strip()
        if cleaned.startswith("ERROR:"):
            return cleaned.replace("ERROR:", "", 1).strip()[:280]
    if text:
        return text.splitlines()[-1][:280]
    return "Download failed. Check the URL and network connection."


def _parse_optional_int(raw: str) -> int | None:
    value = raw.strip()
    if not value or value in ("NA", "None", "null"):
        return None
    try:
        return int(float(value))
    except ValueError:
        return None


def _parse_optional_float(raw: str) -> float:
    value = raw.strip()
    if not value or value in ("NA", "None", "null"):
        return 0.0
    try:
        return float(value)
    except ValueError:
        return 0.0


def _parse_percent_str(raw: str) -> float | None:
    match = _PERCENT_RE.search(raw or "")
    if not match:
        return None
    try:
        return max(0.0, min(100.0, float(match.group(1))))
    except ValueError:
        return None


def _build_ytdlp_format_args(quality: str, has_ffmpeg: bool) -> tuple[list[str], str]:
    """Build safe yt-dlp format selection flags and preferred extension."""
    q = (quality or "best_mp4").strip()

    if q.startswith("fmt:"):
        rest = q[4:].strip()
        parts = rest.split(":", 1)
        fmt_id = parts[0].strip()
        mode = parts[1].strip().lower() if len(parts) > 1 else ""
        if not _SAFE_FORMAT_ID_RE.match(fmt_id):
            raise ValueError("Invalid format identifier.")
        if mode == "audio":
            if has_ffmpeg:
                return ["-f", fmt_id, "-x", "--audio-format", "m4a"], "m4a"
            return ["-f", fmt_id], "m4a"
        if mode == "muxed":
            return ["-f", f"{fmt_id}/best"], "mp4"
        if has_ffmpeg:
            return [
                "-f",
                f"{fmt_id}+bestaudio[ext=m4a]/{fmt_id}+bestaudio/{fmt_id}/best",
                "--merge-output-format",
                "mp4",
            ], "mp4"
        return ["-f", f"{fmt_id}/best"], "mp4"

    if q == "audio_mp3":
        if has_ffmpeg:
            return [
                "-f",
                "bestaudio/best",
                "-x",
                "--audio-format",
                "mp3",
                "--audio-quality",
                "0",
            ], "mp3"
        return ["-f", "bestaudio[ext=m4a]/bestaudio/best"], "m4a"

    if q == "audio_m4a":
        if has_ffmpeg:
            return [
                "-f",
                "bestaudio[ext=m4a]/bestaudio/best",
                "-x",
                "--audio-format",
                "m4a",
            ], "m4a"
        return ["-f", "bestaudio[ext=m4a]/bestaudio/best"], "m4a"

    if q in _HEIGHT_PRESETS:
        h = _HEIGHT_PRESETS[q]
        if has_ffmpeg:
            selector = (
                f"bestvideo[height<={h}][ext=mp4]+bestaudio[ext=m4a]/"
                f"bestvideo[height<={h}]+bestaudio/"
                f"best[height<={h}][ext=mp4]/best[height<={h}]/best"
            )
            return ["-f", selector, "--merge-output-format", "mp4"], "mp4"
        return ["-f", f"best[height<={h}][ext=mp4]/best[height<={h}]/best"], "mp4"

    # Default: best_mp4
    if has_ffmpeg:
        return [
            "-f",
            "bestvideo[ext=mp4]+bestaudio[ext=m4a]/bestvideo+bestaudio/best[ext=mp4]/best",
            "--merge-output-format",
            "mp4",
        ], "mp4"
    return ["-f", "best[ext=mp4]/best"], "mp4"


def _guess_filename_from_url(url: str, content_disposition: str = "", content_type: str = "") -> str:
    if content_disposition:
        match_utf8 = re.search(r"filename\*\s*=\s*UTF-8''([^;\r\n]+)", content_disposition, re.I)
        if match_utf8:
            return sanitize_filename(unquote(match_utf8.group(1)))
        match_plain = re.search(r'filename\s*=\s*"?([^";\r\n]+)"?', content_disposition, re.I)
        if match_plain:
            return sanitize_filename(match_plain.group(1))
    parsed = urlparse(url)
    base = unquote(os.path.basename(parsed.path or ""))
    if base and "." in base:
        return sanitize_filename(base)
    ext = "mp4"
    ct = (content_type or "").lower()
    if "webm" in ct:
        ext = "webm"
    elif "flac" in ct:
        ext = "flac"
    elif "wav" in ct or "x-wav" in ct or "wave" in ct:
        ext = "wav"
    elif "opus" in ct:
        ext = "opus"
    elif "ogg" in ct:
        ext = "ogg"
    elif "aac" in ct:
        ext = "aac"
    elif "mpeg" in ct or "mp3" in ct:
        ext = "mp3"
    elif "mp4" in ct or "m4a" in ct:
        ext = "m4a" if "audio" in ct else "mp4"
    elif "matroska" in ct:
        ext = "mkv"
    elif "quicktime" in ct:
        ext = "mov"
    return sanitize_filename(f"video.{ext}")


def _height_tag(height: int) -> str:
    if height >= 4320:
        return " (8K)"
    if height >= 2160:
        return " (4K)"
    if height >= 1440:
        return " (2K)"
    if height >= 1080:
        return " (FHD)"
    if height >= 720:
        return " (HD)"
    return ""


def _resolve_stream_stage(vcodec: str, acodec: str, quality: str) -> str:
    vc = (vcodec or "").strip().lower()
    ac = (acodec or "").strip().lower()
    has_v = bool(vc) and vc not in ("none", "na", "null")
    has_a = bool(ac) and ac not in ("none", "na", "null")
    if quality in ("audio_mp3", "audio_m4a") or quality.endswith(":audio"):
        return "Downloading Audio"
    if has_v and not has_a:
        return "Downloading Video"
    if has_a and not has_v:
        return "Downloading Audio"
    return "Downloading"


def _resolve_postprocess_stage(postprocessor: str, quality: str) -> str:
    pp = (postprocessor or "").lower()
    if "extractaudio" in pp:
        if quality == "audio_mp3":
            return "Converting to MP3..."
        if quality == "audio_m4a":
            return "Converting to M4A..."
        return "Extracting Audio..."
    if "merger" in pp:
        return "Merging Video & Audio..."
    if "videoconvert" in pp or "remux" in pp:
        return "Converting Video..."
    if "movefiles" in pp or "fixup" in pp:
        return "Finalizing File..."
    return "Processing..."


def _format_quality_label(quality: str) -> str:
    if quality in QUALITY_LABELS:
        return QUALITY_LABELS[quality]
    if quality.startswith("fmt:"):
        rest = quality[4:].split(":", 1)[0]
        return f"Format {rest}"
    return quality


def probe_video_info(
    url: str,
    *,
    page_url: str = "",
) -> VideoInfo:
    """Inspect a URL using direct HTTP HEAD (for direct files) or yt-dlp JSON metadata."""
    clean_url = (url or "").strip()
    if not is_valid_http_url(clean_url):
        return VideoInfo(
            url=clean_url,
            title="Invalid URL",
            source="Unknown",
            error="Only http:// and https:// URLs are supported.",
        )

    source = detect_source_label(clean_url)
    has_ffmpeg = find_ffmpeg_path() is not None

    # Direct media file fast path (works with zero external dependencies)
    if (
        is_direct_media_url(clean_url)
        and not is_youtube_url(clean_url)
        and not is_adaptive_manifest_url(clean_url)
    ):
        req_headers = {"User-Agent": _USER_AGENT}
        if page_url and is_valid_http_url(page_url):
            req_headers["Referer"] = page_url.strip()
        try:
            with requests.head(
                clean_url,
                headers=req_headers,
                allow_redirects=True,
                timeout=10,
            ) as resp:
                status_code = resp.status_code
                headers = dict(resp.headers)
            if status_code >= 400:
                range_headers = {**req_headers, "Range": "bytes=0-0"}
                with requests.get(
                    clean_url,
                    headers=range_headers,
                    stream=True,
                    allow_redirects=True,
                    timeout=10,
                ) as get_resp:
                    headers = dict(get_resp.headers)
            total = _parse_optional_int(headers.get("Content-Length", ""))
            content_range = headers.get("Content-Range", "")
            if "/" in content_range:
                range_total = _parse_optional_int(content_range.rsplit("/", 1)[-1])
                if range_total:
                    total = range_total
            supports_range = (
                "bytes" in headers.get("Accept-Ranges", "").lower()
                or bool(content_range)
            )
            filename = _guess_filename_from_url(
                clean_url,
                headers.get("Content-Disposition", ""),
                headers.get("Content-Type", ""),
            )
            ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else "mp4"
            is_audio_file = ext in ("mp3", "m4a", "aac", "ogg", "opus", "wav", "flac")
            formats = [
                VideoFormat(
                    format_id="direct",
                    label=f"Original File ({ext.upper()})",
                    ext=ext,
                    filesize=total,
                    is_audio_only=is_audio_file,
                    has_audio=True,
                    quality_key="best_mp4",
                )
            ]
            if has_ffmpeg and ext != "mp3":
                formats.append(
                    VideoFormat(
                        format_id="audio_mp3",
                        label="Audio Only (MP3)",
                        ext="mp3",
                        is_audio_only=True,
                        has_audio=True,
                        quality_key="audio_mp3",
                    )
                )
            if has_ffmpeg and ext != "m4a":
                formats.append(
                    VideoFormat(
                        format_id="audio_m4a",
                        label="Audio Only (M4A)",
                        ext="m4a",
                        is_audio_only=True,
                        has_audio=True,
                        quality_key="audio_m4a",
                    )
                )
            return VideoInfo(
                url=clean_url,
                title=filename,
                source=source,
                total_bytes=total,
                is_direct=True,
                supports_range=supports_range,
                formats=formats,
            )
        except requests.RequestException as exc:
            return VideoInfo(
                url=clean_url,
                title=_guess_filename_from_url(clean_url),
                source=source,
                is_direct=True,
                error=f"Could not probe direct link: {exc}",
            )

    # Adaptive streaming / YouTube / any website metadata probe via yt-dlp
    ytdlp_cmd = find_ytdlp_command()
    if not ytdlp_cmd:
        return VideoInfo(
            url=clean_url,
            title="YouTube Video" if is_youtube_url(clean_url) else _guess_filename_from_url(clean_url),
            source=source,
            error=(
                "yt-dlp is not installed yet. Open Settings to install yt-dlp "
                "so YouTube and adaptive video streams can be fetched."
            ),
        )

    cmd = [
        *ytdlp_cmd,
        "--dump-single-json",
        "--no-playlist",
        "--no-warnings",
        "--no-color",
        "--encoding",
        "utf-8",
        *find_js_runtime_args(),
        *_referer_args(clean_url, page_url),
        "--",
        clean_url,
    ]
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=_ytdlp_utf8_env(),
            timeout=35,
            creationflags=CREATE_NO_WINDOW,
        )
    except subprocess.TimeoutExpired:
        return VideoInfo(
            url=clean_url,
            title="Video",
            source=source,
            error="Timed out while fetching video details.",
        )
    except OSError as exc:
        return VideoInfo(
            url=clean_url,
            title="Video",
            source=source,
            error=f"Could not launch yt-dlp: {exc}",
        )

    if proc.returncode != 0:
        msg = classify_ytdlp_error(proc.stderr)
        is_drm = "drm" in msg.lower() or "encrypted" in msg.lower()
        return VideoInfo(
            url=clean_url,
            title="",
            source=source,
            is_drm=is_drm,
            error=msg,
        )

    try:
        meta = json.loads(proc.stdout)
    except json.JSONDecodeError:
        return VideoInfo(
            url=clean_url,
            title="Video",
            source=source,
            error="Received invalid metadata from yt-dlp.",
        )

    raw_formats = meta.get("formats") or []
    non_drm_formats = [f for f in raw_formats if not f.get("has_drm")]
    if meta.get("drm") or (raw_formats and not non_drm_formats):
        return VideoInfo(
            url=clean_url,
            title=str(meta.get("title") or "Protected Video"),
            source=source,
            is_drm=True,
            error="DRM-protected or encrypted streams are not supported.",
        )

    duration_val = meta.get("duration")
    duration = int(duration_val) if isinstance(duration_val, (int, float)) else None

    # Find best audio size estimate so video-only streams show realistic combined sizes
    best_audio_size: int | None = None
    best_audio_abr = 0.0
    for fmt in non_drm_formats:
        vcodec = str(fmt.get("vcodec") or "none").lower()
        acodec = str(fmt.get("acodec") or "none").lower()
        if vcodec == "none" and acodec != "none":
            sz = fmt.get("filesize") or fmt.get("filesize_approx")
            abr = float(fmt.get("abr") or fmt.get("tbr") or 0.0)
            if abr >= best_audio_abr:
                best_audio_abr = abr
                if isinstance(sz, (int, float)) and sz > 0:
                    best_audio_size = int(sz)
                elif duration and abr > 0:
                    best_audio_size = int((abr * 1000 / 8) * duration)

    # Collect EVERY available resolution offered by the video
    best_by_key: dict[tuple[int, int], tuple[int, VideoFormat]] = {}
    any_audio_likely = False
    for fmt in non_drm_formats:
        fmt_id = str(fmt.get("format_id") or "").strip()
        if not fmt_id or not _SAFE_FORMAT_ID_RE.match(fmt_id):
            continue
        proto = str(fmt.get("protocol") or "").lower()
        note = str(fmt.get("format_note") or "").lower()
        if proto == "mhtml" or "storyboard" in note:
            continue
        raw_vcodec = fmt.get("vcodec")
        raw_acodec = fmt.get("acodec")
        vcodec = str(raw_vcodec).lower() if raw_vcodec is not None else ""
        acodec = str(raw_acodec).lower() if raw_acodec is not None else ""
        if acodec != "none":
            any_audio_likely = True

        height = fmt.get("height")
        # HLS/DASH manifests without CODECS= report vcodec=None and acodec=None while still providing height
        has_video = (vcodec and vcodec != "none") or (
            raw_vcodec is None and isinstance(height, int) and height >= 144
        )
        if not has_video:
            continue
        if not isinstance(height, int) or height < 144:
            continue
        # When acodec is None (unknown HLS/DASH muxed variant), treat as muxed
        is_muxed = acodec != "none"
        if not has_ffmpeg and not is_muxed:
            continue

        ext = str(fmt.get("ext") or "mp4").lower()
        fps_raw = fmt.get("fps")
        fps_bucket = 60 if isinstance(fps_raw, (int, float)) and fps_raw >= 50 else 30
        raw_size = fmt.get("filesize") or fmt.get("filesize_approx")
        size_int: int | None = int(raw_size) if isinstance(raw_size, (int, float)) and raw_size > 0 else None
        if size_int is None and duration and isinstance(fmt.get("tbr"), (int, float)) and fmt["tbr"] > 0:
            size_int = int((float(fmt["tbr"]) * 1000 / 8) * duration)
        if not is_muxed and size_int is not None and best_audio_size:
            size_int += best_audio_size

        # Prefer MP4 container, then muxed, then higher bitrate/size
        rank = (
            2 if ext == "mp4" else (1 if ext in ("webm", "mkv") else 0),
            1 if is_muxed else 0,
            1 if "avc" in vcodec or "h264" in vcodec else 0,
            int(float(fmt.get("tbr") or 0)),
        )
        key = (height, fps_bucket)
        existing = best_by_key.get(key)
        if existing is None or rank > existing[0]:
            fps_tag = f" {int(fps_raw)}fps" if fps_bucket == 60 and isinstance(fps_raw, (int, float)) else ""
            out_ext = "MP4" if (has_ffmpeg and not is_muxed) else ext.upper()
            q_key = f"fmt:{fmt_id}:muxed" if is_muxed else f"fmt:{fmt_id}"
            label = f"{height}p{_height_tag(height)}{fps_tag} ({out_ext})"
            best_by_key[key] = (
                rank[0] * 1000000 + rank[1] * 100000 + rank[2] * 10000 + rank[3],
                VideoFormat(
                    format_id=fmt_id,
                    label=label,
                    ext=out_ext.lower(),
                    height=height,
                    filesize=size_int,
                    fps=int(fps_raw) if isinstance(fps_raw, (int, float)) else None,
                    has_audio=is_muxed,
                    quality_key=q_key,
                ),
            )

    # Sort descending by resolution, then fps
    formats = [
        entry[1]
        for _, entry in sorted(best_by_key.items(), key=lambda kv: (kv[0][0], kv[0][1]), reverse=True)
    ]

    # Always include Audio Only (MP3) and Audio Only (M4A) options when audio exists or is unknown
    if any_audio_likely or not raw_formats:
        if has_ffmpeg:
            mp3_est = int((192 * 1000 / 8) * duration) if duration else best_audio_size
            formats.append(
                VideoFormat(
                    format_id="audio_mp3",
                    label="Audio Only (MP3)",
                    ext="mp3",
                    filesize=mp3_est,
                    is_audio_only=True,
                    has_audio=True,
                    quality_key="audio_mp3",
                )
            )
        formats.append(
            VideoFormat(
                format_id="audio_m4a",
                label="Audio Only (M4A)",
                ext="m4a",
                filesize=best_audio_size,
                is_audio_only=True,
                has_audio=True,
                quality_key="audio_m4a",
            )
        )

    return VideoInfo(
        url=clean_url,
        title=str(meta.get("title") or "Untitled Video"),
        source=source,
        duration=duration,
        uploader=str(meta.get("uploader") or meta.get("channel") or ""),
        thumbnail_url=str(meta.get("thumbnail") or ""),
        formats=formats,
    )


class _TaskControl:
    """Thread-safe cancellation/pause control handle for one running download."""

    def __init__(self) -> None:
        self.pause_event = threading.Event()
        self.cancel_event = threading.Event()
        self._lock = threading.Lock()
        self._proc: subprocess.Popen[str] | None = None

    def set_proc(self, proc: subprocess.Popen[str] | None) -> None:
        with self._lock:
            self._proc = proc

    def terminate_proc(self) -> None:
        with self._lock:
            proc = self._proc
        if proc and proc.poll() is None:
            try:
                proc.terminate()
                proc.wait(timeout=2.0)
            except (OSError, subprocess.SubprocessError):
                try:
                    proc.kill()
                except OSError:
                    pass

    def request_pause(self) -> None:
        self.pause_event.set()
        self.terminate_proc()

    def request_cancel(self) -> None:
        self.cancel_event.set()
        self.terminate_proc()


class DownloadManager:
    """Coordinates concurrent direct HTTP and yt-dlp downloads with pause/resume/cancel."""

    def __init__(
        self,
        config_manager: ConfigManager,
        store: DownloadStore,
        on_update: Callable[[DownloadItem], None] | None = None,
    ) -> None:
        self._config_mgr = config_manager
        self._store = store
        self._on_update = on_update
        self._lock = threading.RLock()
        self._items: dict[str, DownloadItem] = {}
        self._controls: dict[str, _TaskControl] = {}
        self._active_ids: set[str] = set()
        self._stop_event = threading.Event()
        self._wake_event = threading.Event()

        self._store.normalize_interrupted_items()
        for item in self._store.list_all():
            self._items[item.id] = item

        self._dispatcher = threading.Thread(target=self._dispatch_loop, daemon=True)
        self._dispatcher.start()

    def _emit(self, item: DownloadItem, persist: bool = True) -> None:
        if persist:
            self._store.upsert(item)
        if self._on_update:
            try:
                self._on_update(DownloadItem.from_dict(item.to_dict()))
            except Exception:
                pass

    def list_items(self) -> list[DownloadItem]:
        with self._lock:
            return sorted(
                (DownloadItem.from_dict(i.to_dict()) for i in self._items.values()),
                key=lambda x: x.created_at,
                reverse=True,
            )

    def get_item(self, item_id: str) -> DownloadItem | None:
        with self._lock:
            item = self._items.get(item_id)
            return DownloadItem.from_dict(item.to_dict()) if item else None

    def enqueue(
        self,
        url: str,
        *,
        title: str = "",
        filename: str = "",
        save_dir: str = "",
        quality: str = "",
        quality_label: str = "",
        page_url: str = "",
        browser: str = "",
        engine: str = "auto",
        start_paused: bool = False,
        total_bytes: int | None = None,
    ) -> DownloadItem:
        clean_url = (url or "").strip()
        if not is_valid_http_url(clean_url):
            raise ValueError("Only http:// and https:// URLs are allowed.")

        cfg = self._config_mgr.config
        chosen_quality = (quality or cfg.default_quality or "best_mp4").strip()
        q_label = quality_label.strip() or _format_quality_label(chosen_quality)
        target_dir = save_dir or cfg.download_dir
        Path(target_dir).mkdir(parents=True, exist_ok=True)

        resolved_engine = engine
        if resolved_engine == "auto":
            if (
                is_direct_media_url(clean_url)
                and not is_youtube_url(clean_url)
                and not is_adaptive_manifest_url(clean_url)
            ):
                resolved_engine = "direct"
            else:
                resolved_engine = "ytdlp"

        display_title = (title or "").strip()
        if not display_title:
            if resolved_engine == "direct":
                display_title = _guess_filename_from_url(clean_url)
            else:
                display_title = "YouTube Video" if is_youtube_url(clean_url) else "Web Video"

        safe_filename = sanitize_filename(filename or display_title)
        if resolved_engine == "direct" and "." not in safe_filename:
            safe_filename = _guess_filename_from_url(clean_url)

        item = DownloadItem(
            url=clean_url,
            page_url=page_url if is_valid_http_url(page_url) else "",
            title=display_title,
            filename=safe_filename,
            save_dir=str(target_dir),
            quality=chosen_quality,
            quality_label=q_label,
            source=detect_source_label(clean_url),
            browser=browser[:40],
            engine=resolved_engine,
            status=DownloadStatus.PAUSED if start_paused else DownloadStatus.QUEUED,
            stage="Paused" if start_paused else "Queued",
            total_bytes=total_bytes,
        )
        with self._lock:
            self._items[item.id] = item
        self._emit(item)
        self._wake_event.set()
        return DownloadItem.from_dict(item.to_dict())

    def pause(self, item_id: str) -> None:
        with self._lock:
            item = self._items.get(item_id)
            if not item:
                return
            ctrl = self._controls.get(item_id)
            if item.status == DownloadStatus.QUEUED:
                item.status = DownloadStatus.PAUSED
                item.stage = "Paused"
                item.speed = 0.0
                item.eta = None
                self._emit(item)
                return
            if ctrl and item.status in ACTIVE_STATUSES:
                ctrl.request_pause()

    def resume(self, item_id: str) -> None:
        with self._lock:
            item = self._items.get(item_id)
            if not item:
                return
            if item.status in (DownloadStatus.PAUSED, DownloadStatus.FAILED, DownloadStatus.CANCELLED):
                item.status = DownloadStatus.QUEUED
                item.stage = "Queued"
                item.error = ""
                item.speed = 0.0
                item.eta = None
                self._emit(item)
                self._wake_event.set()

    def cancel(self, item_id: str) -> None:
        with self._lock:
            item = self._items.get(item_id)
            if not item:
                return
            ctrl = self._controls.get(item_id)
            if ctrl and item.status in ACTIVE_STATUSES:
                ctrl.request_cancel()
                return
            item.status = DownloadStatus.CANCELLED
            item.stage = "Cancelled"
            item.speed = 0.0
            item.eta = None
            self._cleanup_part_files(item)
            self._emit(item)

    def delete(self, item_id: str, remove_file: bool = False) -> None:
        self.cancel(item_id)
        with self._lock:
            item = self._items.pop(item_id, None)
        if not item:
            return
        if remove_file and item.filepath:
            try:
                Path(item.filepath).unlink(missing_ok=True)
            except OSError:
                pass
        self._store.delete(item_id)

    def clear_completed(self) -> int:
        removed = self._store.clear_completed()
        with self._lock:
            for key in [
                k
                for k, v in self._items.items()
                if v.status in (DownloadStatus.COMPLETED, DownloadStatus.CANCELLED)
            ]:
                self._items.pop(key, None)
        return removed

    def shutdown(self) -> None:
        self._stop_event.set()
        self._wake_event.set()
        with self._lock:
            controls = list(self._controls.values())
        for ctrl in controls:
            ctrl.request_pause()
        self._dispatcher.join(timeout=3.0)

    def _cleanup_part_files(self, item: DownloadItem) -> None:
        if item.filepath:
            part = Path(f"{item.filepath}.part")
            try:
                part.unlink(missing_ok=True)
            except OSError:
                pass

    def _dispatch_loop(self) -> None:
        while not self._stop_event.is_set():
            started_any = False
            with self._lock:
                max_workers = max(1, self._config_mgr.config.max_concurrent)
                while len(self._active_ids) < max_workers:
                    queued = [
                        item
                        for item in self._items.values()
                        if item.status == DownloadStatus.QUEUED and item.id not in self._active_ids
                    ]
                    if not queued:
                        break
                    queued.sort(key=lambda x: x.created_at)
                    next_item = queued[0]
                    next_item.status = DownloadStatus.PROBING
                    next_item.stage = "Connecting..."
                    next_item.error = ""
                    ctrl = _TaskControl()
                    self._active_ids.add(next_item.id)
                    self._controls[next_item.id] = ctrl
                    self._emit(next_item)
                    thread = threading.Thread(
                        target=self._run_item,
                        args=(next_item, ctrl),
                        daemon=True,
                    )
                    thread.start()
                    started_any = True
            if not started_any:
                self._wake_event.wait(timeout=0.5)
                self._wake_event.clear()

    def _run_item(self, item: DownloadItem, ctrl: _TaskControl) -> None:
        try:
            if item.engine == "direct":
                self._download_direct(item, ctrl)
            else:
                self._download_ytdlp(item, ctrl)
        except Exception as exc:
            if ctrl.cancel_event.is_set():
                item.status = DownloadStatus.CANCELLED
                item.stage = "Cancelled"
                item.speed = 0.0
                item.eta = None
                self._cleanup_part_files(item)
            elif ctrl.pause_event.is_set():
                item.status = DownloadStatus.PAUSED
                item.stage = "Paused"
                item.speed = 0.0
                item.eta = None
            else:
                item.status = DownloadStatus.FAILED
                item.stage = "Failed"
                item.speed = 0.0
                item.eta = None
                item.error = str(exc)[:280]
            self._emit(item)
        finally:
            with self._lock:
                self._active_ids.discard(item.id)
                self._controls.pop(item.id, None)
            self._wake_event.set()

    def _convert_direct_audio(
        self,
        item: DownloadItem,
        source_path: Path,
        ctrl: _TaskControl,
    ) -> Path:
        ffmpeg_path = find_ffmpeg_path()
        if not ffmpeg_path:
            return source_path
        want_mp3 = item.quality == "audio_mp3"
        target_ext = "mp3" if want_mp3 else "m4a"
        if source_path.suffix.lower() == f".{target_ext}":
            return source_path

        out_path = resolve_unique_path(source_path.parent, f"{source_path.stem}.{target_ext}")
        item.status = DownloadStatus.MERGING
        item.stage = "Converting to MP3..." if want_mp3 else "Converting to M4A..."
        item.speed = 0.0
        item.eta = None
        self._emit(item)

        if want_mp3:
            cmd = [
                ffmpeg_path,
                "-y",
                "-i",
                str(source_path),
                "-vn",
                "-codec:a",
                "libmp3lame",
                "-q:a",
                "0",
                str(out_path),
            ]
        else:
            cmd = [
                ffmpeg_path,
                "-y",
                "-i",
                str(source_path),
                "-vn",
                "-c:a",
                "aac",
                "-b:a",
                "192k",
                str(out_path),
            ]
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            creationflags=CREATE_NO_WINDOW,
        )
        ctrl.set_proc(proc)
        try:
            _, stderr = proc.communicate()
        finally:
            ctrl.set_proc(None)

        if ctrl.cancel_event.is_set():
            out_path.unlink(missing_ok=True)
            raise InterruptedError("cancelled")
        if ctrl.pause_event.is_set():
            out_path.unlink(missing_ok=True)
            raise InterruptedError("paused")
        if proc.returncode != 0 or not out_path.exists():
            out_path.unlink(missing_ok=True)
            raise RuntimeError(
                f"Audio conversion failed: {(stderr or '').strip().splitlines()[-1][:200] if stderr else 'ffmpeg error'}"
            )
        source_path.unlink(missing_ok=True)
        return out_path

    def _download_direct(self, item: DownloadItem, ctrl: _TaskControl) -> None:
        save_dir = Path(item.save_dir or self._config_mgr.config.download_dir)
        save_dir.mkdir(parents=True, exist_ok=True)
        if not item.filepath:
            target = resolve_unique_path(save_dir, item.filename or _guess_filename_from_url(item.url))
            item.filepath = str(target)
            item.filename = target.name
        final_path = Path(item.filepath)
        part_path = Path(f"{final_path}.part")

        existing = part_path.stat().st_size if part_path.exists() else 0
        headers = {"User-Agent": _USER_AGENT}
        if item.page_url:
            headers["Referer"] = item.page_url
        if existing > 0:
            headers["Range"] = f"bytes={existing}-"

        item.status = DownloadStatus.DOWNLOADING
        item.stage = "Downloading"
        self._emit(item)

        with requests.get(
            item.url,
            headers=headers,
            stream=True,
            allow_redirects=True,
            timeout=(15, 60),
        ) as resp:
            if resp.status_code == 416 and existing > 0:
                os.replace(part_path, final_path)
            else:
                resp.raise_for_status()

                if resp.status_code == 206:
                    mode = "ab"
                    downloaded = existing
                    content_range = resp.headers.get("Content-Range", "")
                    total = None
                    if "/" in content_range:
                        total = _parse_optional_int(content_range.rsplit("/", 1)[-1])
                    if total is None:
                        rem = _parse_optional_int(resp.headers.get("Content-Length", ""))
                        total = (existing + rem) if rem is not None else item.total_bytes
                else:
                    mode = "wb"
                    downloaded = 0
                    total = _parse_optional_int(resp.headers.get("Content-Length", ""))
                    cd = resp.headers.get("Content-Disposition", "")
                    if cd and final_path.stem.startswith("video"):
                        guessed = _guess_filename_from_url(
                            item.url, cd, resp.headers.get("Content-Type", "")
                        )
                        new_target = resolve_unique_path(save_dir, guessed)
                        final_path = new_target
                        part_path = Path(f"{final_path}.part")
                        item.filepath = str(final_path)
                        item.filename = final_path.name
                        item.title = final_path.name

                item.total_bytes = total
                item.downloaded_bytes = downloaded
                last_emit = 0.0
                last_persist = time.monotonic()
                speed_ema = 0.0
                prev_bytes = downloaded
                prev_time = time.monotonic()

                with open(part_path, mode) as fh:
                    for chunk in resp.iter_content(chunk_size=131072):
                        if ctrl.cancel_event.is_set():
                            raise InterruptedError("cancelled")
                        if ctrl.pause_event.is_set():
                            raise InterruptedError("paused")
                        if not chunk:
                            continue
                        fh.write(chunk)
                        downloaded += len(chunk)
                        now = time.monotonic()
                        dt = now - prev_time
                        if dt >= 0.2 or last_emit == 0.0:
                            instant_speed = (downloaded - prev_bytes) / max(dt, 0.001)
                            speed_ema = (
                                instant_speed
                                if speed_ema <= 0
                                else (0.35 * instant_speed + 0.65 * speed_ema)
                            )
                            prev_bytes = downloaded
                            prev_time = now
                            item.downloaded_bytes = downloaded
                            item.speed = speed_ema
                            if total and total > 0:
                                item.progress = min(99.5, (downloaded / total) * 100.0)
                                if speed_ema > 0:
                                    item.eta = int(max(0, total - downloaded) / speed_ema)
                            if last_emit == 0.0 or (now - last_emit >= 0.25):
                                should_persist = (now - last_persist) >= 2.0
                                self._emit(item, persist=should_persist)
                                last_emit = now
                                if should_persist:
                                    last_persist = now

                os.replace(part_path, final_path)

        if item.quality in ("audio_mp3", "audio_m4a") and find_ffmpeg_path():
            final_path = self._convert_direct_audio(item, final_path, ctrl)

        item.filepath = str(final_path)
        item.filename = final_path.name
        size = final_path.stat().st_size
        item.downloaded_bytes = size
        item.total_bytes = size
        item.progress = 100.0
        item.speed = 0.0
        item.eta = 0
        item.status = DownloadStatus.COMPLETED
        item.stage = "Completed"
        item.completed_at = time.time()
        self._emit(item)

    def _download_ytdlp(self, item: DownloadItem, ctrl: _TaskControl) -> None:
        ytdlp_cmd = find_ytdlp_command()
        if not ytdlp_cmd:
            raise RuntimeError(
                "yt-dlp is not installed. Open Settings to install yt-dlp for YouTube downloads."
            )

        ffmpeg_path = find_ffmpeg_path()
        has_ffmpeg = ffmpeg_path is not None
        format_args, preferred_ext = _build_ytdlp_format_args(item.quality, has_ffmpeg)

        save_dir = Path(item.save_dir or self._config_mgr.config.download_dir)
        save_dir.mkdir(parents=True, exist_ok=True)

        # Build safe output template without letting title contain path separators or %(...) templates
        if item.filename and item.filename not in ("Untitled Video", "YouTube Video", "Web Video"):
            base_stem = Path(sanitize_filename(item.filename)).stem.replace("%", "_")
            out_tmpl = str(save_dir / f"{base_stem}.%(ext)s")
        else:
            out_tmpl = str(save_dir / "%(title).120B [%(id)s].%(ext)s")

        cmd = [
            *ytdlp_cmd,
            "--no-playlist",
            "--no-color",
            "--encoding",
            "utf-8",
            "--continue",
            "--part",
            "--windows-filenames",
            "--progress",
            "--no-simulate",
            "--newline",
            "--progress-delta",
            "0.2",
            *find_js_runtime_args(),
            *_referer_args(item.url, item.page_url),
            "--progress-template",
            (
                "download:MSD_PROG|%(progress.downloaded_bytes)s|"
                "%(progress.total_bytes)s|%(progress.total_bytes_estimate)s|"
                "%(progress.speed)s|%(progress.eta)s|%(progress._percent_str)s|"
                "%(progress.fragment_index)s|%(progress.fragment_count)s|"
                "%(progress.filename)s|%(info.vcodec)s|%(info.acodec)s"
            ),
            "--progress-template",
            "postprocess:MSD_POST|%(progress.status)s|%(progress.postprocessor)s",
            "--print",
            "before_dl:MSD_TITLE|%(title)s",
            "--print",
            "after_move:MSD_DONE|%(filepath)s",
            *format_args,
        ]
        if has_ffmpeg and ffmpeg_path:
            cmd.extend(["--ffmpeg-location", ffmpeg_path])
        cmd.extend(["-o", out_tmpl, "--", item.url])

        item.status = DownloadStatus.PROBING
        item.stage = "Connecting..."
        item.progress = 0.0
        item.speed = 0.0
        item.eta = None
        self._emit(item)

        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
            env=_ytdlp_utf8_env(),
            creationflags=CREATE_NO_WINDOW,
        )
        ctrl.set_proc(proc)

        stderr_lines: list[str] = []
        state_lock = threading.Lock()
        final_filepath_box = [""]

        def _handle_post_line(line: str) -> None:
            parts = line.split("|", 2)
            if len(parts) < 3:
                return
            status_word = parts[1].strip().lower()
            pp_name = parts[2].strip()
            if status_word in ("started", "processing"):
                with state_lock:
                    item.status = DownloadStatus.MERGING
                    item.stage = _resolve_postprocess_stage(pp_name, item.quality)
                    item.speed = 0.0
                    item.eta = None
                    if item.progress < 99.0:
                        item.progress = 99.0
                    self._emit(item, persist=False)

        def _drain_stderr() -> None:
            if not proc.stderr:
                return
            for raw_err in proc.stderr:
                err_line = raw_err.strip()
                if not err_line:
                    continue
                if err_line.startswith("MSD_POST|"):
                    _handle_post_line(err_line)
                elif "[Merger]" in err_line or "[ExtractAudio]" in err_line or "[VideoConvertor]" in err_line:
                    with state_lock:
                        item.status = DownloadStatus.MERGING
                        item.stage = _resolve_postprocess_stage(err_line, item.quality)
                        item.speed = 0.0
                        item.eta = None
                        self._emit(item, persist=False)
                else:
                    stderr_lines.append(err_line)

        err_thread = threading.Thread(target=_drain_stderr, daemon=True)
        err_thread.start()

        last_emit = 0.0
        last_persist = time.monotonic()
        last_file = ""
        speed_ema = 0.0
        prev_bytes = 0
        prev_time = time.monotonic()
        try:
            assert proc.stdout is not None
            for raw_line in proc.stdout:
                line = raw_line.strip()
                if not line:
                    continue
                if line.startswith("MSD_TITLE|"):
                    fetched_title = line.split("|", 1)[1].strip()
                    if fetched_title and fetched_title != "NA":
                        with state_lock:
                            item.title = fetched_title
                            if not item.filename or item.filename in (
                                "YouTube Video",
                                "Web Video",
                                "Untitled Video",
                            ):
                                item.filename = sanitize_filename(f"{fetched_title}.{preferred_ext}")
                            item.status = DownloadStatus.DOWNLOADING
                            item.stage = "Starting..."
                            self._emit(item, persist=True)
                elif line.startswith("MSD_POST|"):
                    _handle_post_line(line)
                elif line.startswith("MSD_PROG|"):
                    parts = line.split("|", 11)
                    if len(parts) == 12:
                        dl_bytes = _parse_optional_int(parts[1]) or 0
                        total = _parse_optional_int(parts[2]) or _parse_optional_int(parts[3])
                        speed = _parse_optional_float(parts[4])
                        eta = _parse_optional_int(parts[5])
                        pct_str = parts[6]
                        frag_idx = _parse_optional_int(parts[7])
                        frag_cnt = _parse_optional_int(parts[8])
                        fname = parts[9].strip()
                        vcodec = parts[10].strip()
                        acodec = parts[11].strip()

                        now = time.monotonic()
                        stream_changed = bool(fname and fname != "NA" and fname != last_file)
                        if stream_changed:
                            last_file = fname
                            prev_bytes = dl_bytes
                            prev_time = now
                            speed_ema = 0.0
                        else:
                            dt = now - prev_time
                            if dt >= 0.25 and dl_bytes >= prev_bytes:
                                inst = (dl_bytes - prev_bytes) / dt
                                speed_ema = inst if speed_ema <= 0 else (0.35 * inst + 0.65 * speed_ema)
                                prev_bytes = dl_bytes
                                prev_time = now

                        if speed <= 0 and speed_ema > 0:
                            speed = speed_ema

                        pct: float | None = None
                        if total and total > 0:
                            pct = min(99.5, (dl_bytes / total) * 100.0)
                        elif frag_idx and frag_cnt and frag_cnt > 0:
                            pct = min(99.5, (frag_idx / frag_cnt) * 100.0)
                        else:
                            pct = _parse_percent_str(pct_str)

                        if eta is None and total and total > dl_bytes and speed > 0:
                            eta = int((total - dl_bytes) / speed)

                        with state_lock:
                            if fname and fname != "NA":
                                item.filepath = fname
                                item.filename = os.path.basename(fname)
                            item.downloaded_bytes = dl_bytes
                            if total and total > 0:
                                item.total_bytes = total
                            if pct is not None:
                                item.progress = min(99.5, max(0.0, pct))
                            item.speed = speed
                            item.eta = eta
                            item.status = DownloadStatus.DOWNLOADING
                            item.stage = _resolve_stream_stage(vcodec, acodec, item.quality)
                            if last_emit == 0.0 or stream_changed or (now - last_emit >= 0.25):
                                should_persist = (now - last_persist) >= 2.0
                                self._emit(item, persist=should_persist)
                                last_emit = now
                                if should_persist:
                                    last_persist = now
                elif line.startswith("MSD_DONE|"):
                    done_path = line.split("|", 1)[1].strip()
                    if done_path and done_path != "NA":
                        final_filepath_box[0] = done_path
                        with state_lock:
                            item.filepath = done_path
                            item.filename = os.path.basename(done_path)
                elif "[Merger]" in line or "[ExtractAudio]" in line or "[VideoConvertor]" in line:
                    with state_lock:
                        item.status = DownloadStatus.MERGING
                        item.stage = _resolve_postprocess_stage(line, item.quality)
                        item.speed = 0.0
                        item.eta = None
                        self._emit(item, persist=False)
        finally:
            rc = proc.wait()
            err_thread.join(timeout=2.0)
            ctrl.set_proc(None)

        if ctrl.cancel_event.is_set():
            raise InterruptedError("cancelled")
        if ctrl.pause_event.is_set():
            raise InterruptedError("paused")

        if rc != 0:
            raise RuntimeError(classify_ytdlp_error("\n".join(stderr_lines)))

        final_filepath = final_filepath_box[0] or item.filepath
        if not final_filepath or not Path(final_filepath).exists():
            raise RuntimeError(
                classify_ytdlp_error("\n".join(stderr_lines))
                if stderr_lines
                else "Download ended without saving an output file."
            )

        size = Path(final_filepath).stat().st_size
        item.filepath = final_filepath
        item.filename = os.path.basename(final_filepath)
        item.downloaded_bytes = size
        item.total_bytes = size
        item.progress = 100.0
        item.speed = 0.0
        item.eta = 0
        item.status = DownloadStatus.COMPLETED
        item.stage = "Completed"
        item.completed_at = time.time()
        self._emit(item)
