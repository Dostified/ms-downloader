"""Configuration, path management, URL validation, and engine discovery."""

from __future__ import annotations

import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import threading
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from msdownloader import __app_name__, __app_slug__, __github_repo__

DEFAULT_PORT = 45821
CREATE_NO_WINDOW = 0x08000000 if os.name == "nt" else 0

_WIN_RESERVED = frozenset(
    {
        "CON",
        "PRN",
        "AUX",
        "NUL",
        *(f"COM{i}" for i in range(1, 10)),
        *(f"LPT{i}" for i in range(1, 10)),
    }
)

_YOUTUBE_HOSTS = frozenset(
    {
        "youtube.com",
        "www.youtube.com",
        "m.youtube.com",
        "music.youtube.com",
        "youtube-nocookie.com",
        "www.youtube-nocookie.com",
        "youtu.be",
    }
)

_DIRECT_VIDEO_EXTENSIONS = frozenset(
    {
        ".mp4",
        ".webm",
        ".mkv",
        ".mov",
        ".m4v",
        ".avi",
        ".flv",
        ".ogv",
        ".mp3",
        ".m4a",
        ".aac",
        ".ogg",
        ".opus",
        ".wav",
        ".flac",
    }
)


def get_project_root() -> Path:
    """Return the root directory of the MS Downloader repository or frozen executable folder."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def get_bundle_dir() -> Path:
    """Return PyInstaller _MEIPASS directory when frozen, otherwise the project root."""
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return Path(getattr(sys, "_MEIPASS"))
    return get_project_root()


def get_config_dir() -> Path:
    """Return the user-scoped configuration directory (supports env override)."""
    override = os.environ.get("MSDOWNLOADER_CONFIG_DIR") or os.environ.get("MSDOWNLOADER_CONFIG_DIR")
    if override:
        base = Path(override)
    elif os.name == "nt":
        appdata = os.environ.get("APPDATA")
        base = (Path(appdata) if appdata else Path.home() / "AppData" / "Roaming") / __app_slug__
    else:
        xdg = os.environ.get("XDG_CONFIG_HOME")
        base = (Path(xdg) if xdg else Path.home() / ".config") / __app_slug__.lower()
    base.mkdir(parents=True, exist_ok=True)
    return base


def get_default_download_dir() -> Path:
    return Path.home() / "Downloads" / __app_name__


def get_bin_dir() -> Path:
    path = get_config_dir() / "bin"
    path.mkdir(parents=True, exist_ok=True)
    return path


def get_config_path() -> Path:
    return get_config_dir() / "config.json"


def get_db_path() -> Path:
    return get_config_dir() / "downloads.db"


@dataclass
class AppConfig:
    download_dir: str = field(default_factory=lambda: str(get_default_download_dir()))
    port: int = DEFAULT_PORT
    auth_token: str = field(default_factory=lambda: secrets.token_urlsafe(32))
    max_concurrent: int = 3
    default_quality: str = "best_mp4"
    clipboard_monitor: bool = False
    minimize_to_tray: bool = True
    auto_show_dialog: bool = True
    show_floating_card: bool = True
    start_with_windows: bool = False
    extension_setup_dismissed: bool = False
    github_repo: str = field(default_factory=lambda: __github_repo__)
    chromium_extension_ids: list[str] = field(default_factory=list)

    def normalize(self) -> None:
        if not self.auth_token or len(self.auth_token) < 16:
            self.auth_token = secrets.token_urlsafe(32)
        if not (1024 <= int(self.port) <= 65535):
            self.port = DEFAULT_PORT
        self.max_concurrent = max(1, min(8, int(self.max_concurrent)))
        if not self.download_dir:
            self.download_dir = str(get_default_download_dir())
        cleaned_ids: list[str] = []
        for ext_id in self.chromium_extension_ids:
            value = str(ext_id).strip().lower()
            if re.fullmatch(r"[a-p]{32}", value) and value not in cleaned_ids:
                cleaned_ids.append(value)
        self.chromium_extension_ids = cleaned_ids


class ConfigManager:
    """Thread-safe loader and saver for AppConfig."""

    def __init__(self, path: Path | None = None) -> None:
        self._path = path or get_config_path()
        self._lock = threading.RLock()
        self.config = self._load()

    @property
    def path(self) -> Path:
        return self._path

    def _load(self) -> AppConfig:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        if not self._path.exists():
            cfg = AppConfig()
            self._write(cfg)
            return cfg
        try:
            raw: dict[str, Any] = json.loads(self._path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            cfg = AppConfig()
            self._write(cfg)
            return cfg
        valid_fields = {f.name for f in AppConfig.__dataclass_fields__.values()}  # type: ignore[attr-defined]
        filtered = {k: v for k, v in raw.items() if k in valid_fields}
        cfg = AppConfig(**filtered)
        cfg.normalize()
        # Persist immediately if token or defaults were backfilled
        if raw.get("auth_token") != cfg.auth_token or "port" not in raw:
            self._write(cfg)
        return cfg

    def _write(self, cfg: AppConfig) -> None:
        tmp = self._path.with_suffix(".tmp")
        tmp.write_text(json.dumps(asdict(cfg), indent=2), encoding="utf-8")
        os.replace(tmp, self._path)

    def save(self) -> None:
        with self._lock:
            self.config.normalize()
            self._write(self.config)

    def update(self, **kwargs: Any) -> AppConfig:
        with self._lock:
            for key, value in kwargs.items():
                if hasattr(self.config, key):
                    setattr(self.config, key, value)
            self.config.normalize()
            self._write(self.config)
            return self.config

    def regenerate_token(self) -> str:
        with self._lock:
            self.config.auth_token = secrets.token_urlsafe(32)
            self._write(self.config)
            return self.config.auth_token


def is_valid_http_url(url: str) -> bool:
    """Allow strictly http:// or https:// URLs with a valid hostname."""
    if not url or not isinstance(url, str):
        return False
    stripped = url.strip()
    if len(stripped) > 4096 or any(ch in stripped for ch in ("\r", "\n", "\x00")):
        return False
    try:
        parsed = urlparse(stripped)
    except ValueError:
        return False
    return parsed.scheme.lower() in ("http", "https") and bool(parsed.hostname)


def extract_youtube_id(url: str) -> str:
    """Return canonical YouTube video ID if URL is a YouTube video link, else ''."""
    if not is_valid_http_url(url):
        return ""
    parsed = urlparse(url.strip())
    host = (parsed.hostname or "").lower()
    if host not in _YOUTUBE_HOSTS:
        return ""
    path = parsed.path or "/"
    if host == "youtu.be":
        vid = path.strip("/").split("/", 1)[0]
        return vid if len(vid) >= 6 else ""
    if path == "/watch":
        vals = parse_qs(parsed.query).get("v")
        return vals[0] if vals and len(vals[0]) >= 6 else ""
    for prefix in ("/shorts/", "/live/", "/embed/"):
        if path.startswith(prefix):
            vid = path[len(prefix) :].split("/", 1)[0].strip()
            return vid if len(vid) >= 4 else ""
    return ""


def is_youtube_url(url: str) -> bool:
    """Return True if URL points to a YouTube watch, shorts, live, or embed page."""
    return bool(extract_youtube_id(url))


def is_adaptive_manifest_url(url: str) -> bool:
    """Return True if URL points to an HLS (.m3u8) or DASH (.mpd) manifest."""
    if not is_valid_http_url(url):
        return False
    path = urlparse(url.strip()).path.lower()
    return path.endswith(".m3u8") or path.endswith(".mpd")


def find_js_runtime_args() -> list[str]:
    """Pass explicit deno or node JS runtime path to yt-dlp when installed."""
    deno_path = shutil.which("deno")
    if deno_path:
        return ["--js-runtimes", f"deno:{deno_path}"]
    node_path = shutil.which("node")
    if node_path:
        return ["--js-runtimes", f"node:{node_path}"]
    return []


def is_direct_media_url(url: str) -> bool:
    """Return True if URL path ends with a direct video/audio file extension."""
    if not is_valid_http_url(url):
        return False
    path = urlparse(url.strip()).path.lower()
    return any(path.endswith(ext) for ext in _DIRECT_VIDEO_EXTENSIONS)


def sanitize_filename(name: str, default: str = "video", max_len: int = 140) -> str:
    """Sanitize a filename safely for Windows/POSIX without path traversal."""
    cleaned = os.path.basename(str(name or "").replace("\\", "/"))
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" .")
    if not cleaned:
        cleaned = default
    stem, dot, ext = cleaned.rpartition(".")
    if not dot:
        stem, ext = cleaned, ""
    if stem.upper() in _WIN_RESERVED:
        stem = f"_{stem}"
    if ext:
        ext = re.sub(r"[^A-Za-z0-9]", "", ext)[:10]
        allowed_stem = max(8, max_len - len(ext) - 1)
        cleaned = f"{stem[:allowed_stem].rstrip(' .')}.{ext}"
    else:
        cleaned = stem[:max_len].rstrip(" .")
    return cleaned or default


def detect_source_label(url: str) -> str:
    """Return a clean human-readable source name for a URL."""
    if is_youtube_url(url):
        return "YouTube"
    if not is_valid_http_url(url):
        return "Unknown"
    host = (urlparse(url).hostname or "").lower()
    if host.startswith("www."):
        host = host[4:]
    if is_direct_media_url(url):
        return f"Direct ({host})" if host else "Direct"
    return host or "Web"


def _find_python_executable(windowed: bool = False) -> str:
    exe = Path(sys.executable)
    if windowed and os.name == "nt" and exe.name.lower() == "python.exe":
        candidate = exe.with_name("pythonw.exe")
        if candidate.exists():
            return str(candidate)
    return str(exe)


def _candidate_bin_dirs() -> list[Path]:
    """Search bundled, installed, vendor, and user bin dirs before PATH."""
    dirs = [
        get_project_root() / "bin",
        get_bundle_dir() / "bin",
        get_project_root() / "vendor",
        get_bin_dir(),
    ]
    unique: list[Path] = []
    for d in dirs:
        if d not in unique:
            unique.append(d)
    return unique


def find_ytdlp_command() -> list[str] | None:
    """Locate bundled yt-dlp.exe, user bin copy, PATH binary, or Python module."""
    for folder in _candidate_bin_dirs():
        for name in ("yt-dlp.exe", "yt-dlp"):
            candidate = folder / name
            if candidate.is_file():
                return [str(candidate)]
    system_path = shutil.which("yt-dlp")
    if system_path:
        return [system_path]
    if not getattr(sys, "frozen", False):
        try:
            proc = subprocess.run(
                [_find_python_executable(False), "-c", "import yt_dlp"],
                capture_output=True,
                timeout=3,
                creationflags=CREATE_NO_WINDOW,
            )
            if proc.returncode == 0:
                return [_find_python_executable(False), "-m", "yt_dlp"]
        except (OSError, subprocess.SubprocessError):
            pass
    return None


def find_ffmpeg_path() -> str | None:
    """Locate bundled ffmpeg.exe, user bin copy, PATH binary, or imageio-ffmpeg binary."""
    for folder in _candidate_bin_dirs():
        for name in ("ffmpeg.exe", "ffmpeg"):
            candidate = folder / name
            if candidate.is_file():
                return str(candidate)
    sys_ff = shutil.which("ffmpeg")
    if sys_ff:
        return sys_ff
    try:
        import imageio_ffmpeg  # type: ignore[import-not-found]

        ff = imageio_ffmpeg.get_ffmpeg_exe()
        if ff and Path(ff).is_file():
            return str(ff)
    except Exception:
        pass
    return None


def get_engine_status() -> dict[str, Any]:
    """Return discovery info for yt-dlp and ffmpeg."""
    ytdlp_cmd = find_ytdlp_command()
    ffmpeg_path = find_ffmpeg_path()
    return {
        "ytdlp_available": ytdlp_cmd is not None,
        "ytdlp_command": " ".join(ytdlp_cmd) if ytdlp_cmd else "",
        "ffmpeg_available": ffmpeg_path is not None,
        "ffmpeg_path": ffmpeg_path or "",
        "python_executable": _find_python_executable(False),
        "pythonw_executable": _find_python_executable(True),
    }


def resolve_unique_path(directory: str | Path, filename: str) -> Path:
    """Return a non-colliding file path inside directory."""
    target_dir = Path(directory)
    target_dir.mkdir(parents=True, exist_ok=True)
    safe = sanitize_filename(filename)
    candidate = target_dir / safe
    if not candidate.exists():
        return candidate
    stem, dot, ext = safe.rpartition(".")
    if not dot:
        stem, ext = safe, ""
    for counter in range(1, 10000):
        suffix = f" ({counter})"
        name = f"{stem}{suffix}.{ext}" if ext else f"{stem}{suffix}"
        next_candidate = target_dir / name
        if not next_candidate.exists():
            return next_candidate
    return target_dir / f"{stem}_{secrets.token_hex(4)}{('.' + ext) if ext else ''}"
