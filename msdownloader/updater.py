"""GitHub Releases updater for MS Downloader (Windows assets only, HTTPS + SHA-256 verified)."""

from __future__ import annotations

import hashlib
import re
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlparse

import requests

from msdownloader import __app_name__, __version__

_REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
_ALLOWED_DOWNLOAD_HOSTS = frozenset(
    {
        "github.com",
        "objects.githubusercontent.com",
        "release-assets.githubusercontent.com",
        "github-releases.githubusercontent.com",
    }
)


@dataclass
class UpdateInfo:
    available: bool
    current_version: str
    latest_version: str = ""
    release_name: str = ""
    release_url: str = ""
    notes: str = ""
    asset_name: str = ""
    download_url: str = ""
    asset_size: int | None = None
    expected_sha256: str = ""
    error: str = ""


def is_valid_github_repo(repo: str) -> bool:
    """Validate 'owner/repo' strictly (no URLs or traversal)."""
    cleaned = (repo or "").strip()
    if not cleaned or ".." in cleaned:
        return False
    return bool(_REPO_RE.match(cleaned))


def parse_semver(version: str) -> tuple[int, ...]:
    """Extract numeric version tuple (handles 'v1.6.0', 'windows-v1.7.0-beta', etc.)."""
    cleaned = (version or "").strip()
    match = re.search(r"(\d+(?:\.\d+)+)", cleaned)
    if not match:
        match = re.search(r"(\d+)", cleaned)
    if not match:
        return (0,)
    return tuple(int(part) for part in match.group(1).split("."))


def is_newer_version(latest: str, current: str) -> bool:
    lat = list(parse_semver(latest))
    cur = list(parse_semver(current))
    width = max(len(lat), len(cur))
    lat.extend([0] * (width - len(lat)))
    cur.extend([0] * (width - len(cur)))
    return tuple(lat) > tuple(cur)


def is_trusted_github_url(url: str) -> bool:
    try:
        parsed = urlparse((url or "").strip())
    except ValueError:
        return False
    if parsed.scheme.lower() != "https":
        return False
    host = (parsed.hostname or "").lower()
    return host in _ALLOWED_DOWNLOAD_HOSTS or host.endswith(".githubusercontent.com")


def select_windows_asset(assets: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Pick the best Windows installer/executable asset (strictly ignoring Android .apk files)."""
    candidates: list[tuple[int, dict[str, Any]]] = []
    for asset in assets or []:
        name = str(asset.get("name") or "")
        low = name.lower()
        if low.endswith(".apk") or "android" in low or "linux" in low or "macos" in low or "darwin" in low:
            continue
        if not low.endswith(".exe"):
            continue
        score = 0
        if "msdownloader-setup" in low:
            score = 100
        elif "setup" in low or "installer" in low:
            score = 80
        elif "windows" in low or "win" in low:
            score = 60
        elif "msdownloader" in low:
            score = 40
        else:
            continue
        candidates.append((score, asset))
    if not candidates:
        return None
    candidates.sort(key=lambda pair: pair[0], reverse=True)
    return candidates[0][1]


def _extract_sha256_digest(asset: dict[str, Any]) -> str:
    raw = str(asset.get("digest") or "").strip().lower()
    if raw.startswith("sha256:") and len(raw) == 71:
        return raw.split(":", 1)[1]
    return ""


def check_for_windows_update(
    repo: str,
    *,
    current_version: str = __version__,
    timeout: float = 12.0,
) -> UpdateInfo:
    """Query GitHub Releases API for the latest Windows release of MS Downloader."""
    cleaned = (repo or "").strip().removeprefix("https://github.com/").strip("/")
    if not is_valid_github_repo(cleaned):
        return UpdateInfo(
            available=False,
            current_version=current_version,
            error="Enter your GitHub repository in Settings as owner/repo (for example: myname/ms-downloader).",
        )

    api_url = f"https://api.github.com/repos/{cleaned}/releases/latest"
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": f"{__app_name__.replace(' ', '')}/{current_version}",
    }
    try:
        resp = requests.get(api_url, headers=headers, timeout=timeout)
    except requests.RequestException as exc:
        return UpdateInfo(
            available=False,
            current_version=current_version,
            error=f"Could not reach GitHub: {exc}",
        )

    if resp.status_code == 404:
        return UpdateInfo(
            available=False,
            current_version=current_version,
            error=f"No published releases found at github.com/{cleaned}.",
        )
    if resp.status_code != 200:
        return UpdateInfo(
            available=False,
            current_version=current_version,
            error=f"GitHub returned HTTP {resp.status_code}.",
        )

    try:
        data = resp.json()
    except ValueError:
        return UpdateInfo(
            available=False,
            current_version=current_version,
            error="GitHub returned invalid release metadata.",
        )

    tag = str(data.get("tag_name") or data.get("name") or "").strip()
    release_url = str(data.get("html_url") or f"https://github.com/{cleaned}/releases")
    notes = str(data.get("body") or "").strip()[:1000]
    asset = select_windows_asset(data.get("assets") or [])

    if not tag:
        return UpdateInfo(
            available=False,
            current_version=current_version,
            release_url=release_url,
            error="Latest GitHub release is missing a version tag.",
        )

    newer = is_newer_version(tag, current_version)
    if not newer:
        return UpdateInfo(
            available=False,
            current_version=current_version,
            latest_version=tag,
            release_name=str(data.get("name") or tag),
            release_url=release_url,
            notes=notes,
        )

    if not asset:
        return UpdateInfo(
            available=False,
            current_version=current_version,
            latest_version=tag,
            release_name=str(data.get("name") or tag),
            release_url=release_url,
            notes=notes,
            error=f"Found release {tag}, but it has no Windows installer (.exe) asset.",
        )

    dl_url = str(asset.get("browser_download_url") or "").strip()
    if not is_trusted_github_url(dl_url):
        return UpdateInfo(
            available=False,
            current_version=current_version,
            latest_version=tag,
            release_url=release_url,
            error="Release download URL is not a trusted GitHub HTTPS host.",
        )

    size_raw = asset.get("size")
    return UpdateInfo(
        available=True,
        current_version=current_version,
        latest_version=tag,
        release_name=str(data.get("name") or tag),
        release_url=release_url,
        notes=notes,
        asset_name=str(asset.get("name") or "MSDownloader-Setup.exe"),
        download_url=dl_url,
        asset_size=int(size_raw) if isinstance(size_raw, (int, float)) else None,
        expected_sha256=_extract_sha256_digest(asset),
    )


def download_windows_update(
    info: UpdateInfo,
    *,
    on_progress: Callable[[int, int | None], None] | None = None,
    dest_dir: Path | None = None,
) -> Path:
    """Download a verified Windows installer asset from GitHub Releases."""
    if not is_trusted_github_url(info.download_url):
        raise ValueError("Refusing to download update from an untrusted URL.")

    target_dir = dest_dir or (Path(tempfile.gettempdir()) / "MSDownloader-Update")
    target_dir.mkdir(parents=True, exist_ok=True)
    safe_name = Path(info.asset_name or "MSDownloader-Setup.exe").name
    if not safe_name.lower().endswith(".exe"):
        safe_name = "MSDownloader-Setup.exe"
    final_path = target_dir / safe_name
    part_path = target_dir / f"{safe_name}.part"

    sha = hashlib.sha256()
    downloaded = 0
    with requests.get(
        info.download_url,
        headers={"User-Agent": f"{__app_name__.replace(' ', '')}/{info.current_version}"},
        stream=True,
        allow_redirects=True,
        timeout=(15, 120),
    ) as resp:
        resp.raise_for_status()
        if not is_trusted_github_url(resp.url):
            raise ValueError("Update redirected to an untrusted host.")
        total_hdr = resp.headers.get("Content-Length")
        total = int(total_hdr) if total_hdr and total_hdr.isdigit() else info.asset_size
        with open(part_path, "wb") as fh:
            for chunk in resp.iter_content(chunk_size=131072):
                if not chunk:
                    continue
                fh.write(chunk)
                sha.update(chunk)
                downloaded += len(chunk)
                if on_progress:
                    on_progress(downloaded, total)

    if info.expected_sha256:
        actual = sha.hexdigest().lower()
        if actual != info.expected_sha256.lower():
            part_path.unlink(missing_ok=True)
            raise RuntimeError("Update integrity check failed (SHA-256 mismatch).")

    part_path.replace(final_path)
    return final_path
