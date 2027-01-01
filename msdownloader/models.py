"""Data models, status constants, quality presets, and formatting helpers."""

from __future__ import annotations

import time
import uuid
from dataclasses import asdict, dataclass, field
from typing import Any


class DownloadStatus:
    QUEUED = "queued"
    PROBING = "probing"
    DOWNLOADING = "downloading"
    MERGING = "merging"
    PAUSED = "paused"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


ACTIVE_STATUSES = frozenset(
    {DownloadStatus.PROBING, DownloadStatus.DOWNLOADING, DownloadStatus.MERGING}
)

QUALITY_PRESETS: list[tuple[str, str]] = [
    ("best_mp4", "Best Video (MP4)"),
    ("2160p", "2160p 4K (MP4)"),
    ("1440p", "1440p 2K (MP4)"),
    ("1080p", "1080p Full HD (MP4)"),
    ("720p", "720p HD (MP4)"),
    ("480p", "480p SD (MP4)"),
    ("360p", "360p Compact (MP4)"),
    ("240p", "240p Low (MP4)"),
    ("144p", "144p Data Saver (MP4)"),
    ("audio_mp3", "Audio Only (MP3)"),
    ("audio_m4a", "Audio Only (M4A)"),
]

QUALITY_LABELS: dict[str, str] = dict(QUALITY_PRESETS)


def format_bytes(num_bytes: float | int | None) -> str:
    if num_bytes is None or num_bytes < 0:
        return "—"
    value = float(num_bytes)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if value < 1024.0 or unit == "TB":
            if unit == "B":
                return f"{int(value)} {unit}"
            return f"{value:.1f} {unit}"
        value /= 1024.0
    return f"{value:.1f} TB"


def format_size_progress(downloaded: int | None, total: int | None, is_done: bool = False) -> str:
    """Format '18.4 / 42.7 MB' while downloading, or '42.7 MB' when completed."""
    if is_done:
        return format_bytes(total or downloaded or None)
    if total and total > 0:
        dl = max(0, downloaded or 0)
        return f"{format_bytes(dl)} / {format_bytes(total)}"
    if downloaded and downloaded > 0:
        return format_bytes(downloaded)
    return "—"


def format_speed(bytes_per_sec: float | None) -> str:
    if not bytes_per_sec or bytes_per_sec <= 0:
        return "—"
    return f"{format_bytes(bytes_per_sec)}/s"


def format_eta(seconds: float | int | None) -> str:
    if seconds is None or seconds < 0:
        return "—"
    total = int(seconds)
    if total >= 3600:
        hours, rem = divmod(total, 3600)
        mins, secs = divmod(rem, 60)
        return f"{hours}h {mins:02d}m {secs:02d}s"
    if total >= 60:
        mins, secs = divmod(total, 60)
        return f"{mins}m {secs:02d}s"
    return f"{total}s"


def format_duration(seconds: float | int | None) -> str:
    if seconds is None or seconds <= 0:
        return ""
    total = int(seconds)
    hours, rem = divmod(total, 3600)
    mins, secs = divmod(rem, 60)
    if hours:
        return f"{hours}:{mins:02d}:{secs:02d}"
    return f"{mins}:{secs:02d}"


@dataclass
class VideoFormat:
    format_id: str
    label: str
    ext: str = "mp4"
    height: int | None = None
    filesize: int | None = None
    fps: int | None = None
    is_audio_only: bool = False
    has_audio: bool = False
    is_drm: bool = False
    quality_key: str = ""

    def effective_key(self) -> str:
        if self.quality_key:
            return self.quality_key
        if self.format_id == "direct":
            return "best_mp4"
        if self.is_audio_only:
            return f"fmt:{self.format_id}:audio"
        if self.has_audio:
            return f"fmt:{self.format_id}:muxed"
        return f"fmt:{self.format_id}"


@dataclass
class VideoInfo:
    url: str
    title: str
    source: str
    duration: int | None = None
    uploader: str = ""
    thumbnail_url: str = ""
    total_bytes: int | None = None
    is_direct: bool = False
    is_drm: bool = False
    supports_range: bool = False
    formats: list[VideoFormat] = field(default_factory=list)
    error: str = ""


@dataclass
class DownloadItem:
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])
    url: str = ""
    page_url: str = ""
    title: str = "Untitled Video"
    filename: str = ""
    save_dir: str = ""
    filepath: str = ""
    quality: str = "best_mp4"
    quality_label: str = "Best Video (MP4)"
    source: str = "Web"
    browser: str = ""
    engine: str = "auto"  # "ytdlp" | "direct" | "auto"
    status: str = DownloadStatus.QUEUED
    stage: str = ""
    progress: float = 0.0
    downloaded_bytes: int = 0
    total_bytes: int | None = None
    speed: float = 0.0
    eta: int | None = None
    error: str = ""
    created_at: float = field(default_factory=time.time)
    completed_at: float | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "DownloadItem":
        valid = {f.name for f in cls.__dataclass_fields__.values()}  # type: ignore[attr-defined]
        filtered = {k: v for k, v in data.items() if k in valid}
        return cls(**filtered)
