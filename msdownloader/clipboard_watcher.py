"""Optional background clipboard monitor for video URLs (works with any browser)."""

from __future__ import annotations

import os
import threading
from typing import Callable

from msdownloader.config import is_direct_media_url, is_valid_http_url, is_youtube_url


def read_clipboard_text() -> str:
    """Safely read plain Unicode text from the Windows clipboard without touching Tk."""
    if os.name == "nt":
        try:
            import win32clipboard
            import win32con

            win32clipboard.OpenClipboard()
            try:
                if win32clipboard.IsClipboardFormatAvailable(win32con.CF_UNICODETEXT):
                    value = win32clipboard.GetClipboardData(win32con.CF_UNICODETEXT)
                    return str(value) if value is not None else ""
            finally:
                win32clipboard.CloseClipboard()
        except Exception:
            return ""
    return ""


def is_interesting_video_url(text: str) -> bool:
    """Return True if copied text is a single YouTube or direct media URL."""
    if not text:
        return False
    stripped = text.strip()
    if any(ch.isspace() for ch in stripped):
        return False
    if not is_valid_http_url(stripped):
        return False
    return is_youtube_url(stripped) or is_direct_media_url(stripped)


class ClipboardWatcher:
    """Polls the clipboard on a daemon thread only while enabled."""

    def __init__(
        self,
        on_url_detected: Callable[[str], None],
        *,
        enabled: bool = False,
        poll_interval: float = 1.0,
        reader: Callable[[], str] = read_clipboard_text,
    ) -> None:
        self._callback = on_url_detected
        self._poll_interval = max(0.4, poll_interval)
        self._reader = reader
        self._enabled = False
        self._last_text = ""
        self._stop_event = threading.Event()
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        if enabled:
            self.set_enabled(True)

    @property
    def enabled(self) -> bool:
        return self._enabled

    def start(self) -> None:
        if self._thread is not None:
            return
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def set_enabled(self, enabled: bool) -> None:
        with self._lock:
            if enabled and not self._enabled:
                # Snapshot current clipboard so enabling doesn't fire on stale text
                self._last_text = self._reader().strip()
            self._enabled = bool(enabled)

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread is not None:
            self._thread.join(timeout=2.0)
            self._thread = None

    def _run(self) -> None:
        while not self._stop_event.wait(self._poll_interval):
            with self._lock:
                if not self._enabled:
                    continue
                last = self._last_text
            current = self._reader().strip()
            if not current or current == last:
                continue
            with self._lock:
                self._last_text = current
            if is_interesting_video_url(current):
                try:
                    self._callback(current)
                except Exception:
                    pass
