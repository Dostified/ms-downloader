"""IDM-style dark floating card 'Download Video' dialog with dynamic DPI-safe sizing."""

from __future__ import annotations

import io
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, ttk
from typing import Callable

import requests
from PIL import Image, ImageTk

from msdownloader import __app_name__
from msdownloader.config import (
    detect_source_label,
    get_config_dir,
    is_direct_media_url,
    is_valid_http_url,
    is_youtube_url,
    sanitize_filename,
)
from msdownloader.downloader import probe_video_info
from msdownloader.models import (
    QUALITY_PRESETS,
    VideoInfo,
    format_bytes,
    format_duration,
)
from msdownloader.ui import theme


class DownloadDialog(tk.Toplevel):
    """Floating dark card dialog shown when adding a URL or clicking Download in a browser."""

    def __init__(
        self,
        master: tk.Misc,
        *,
        initial_url: str = "",
        initial_title: str = "",
        page_url: str = "",
        browser: str = "",
        default_dir: str = "",
        default_quality: str = "best_mp4",
        dialog_key: str = "",
        on_confirm: Callable[[dict], None],
        on_open_settings: Callable[[], None] | None = None,
        on_close: Callable[[str], None] | None = None,
    ) -> None:
        super().__init__(master)
        self._on_confirm = on_confirm
        self._on_open_settings = on_open_settings
        self._on_close = on_close
        self._initial_url_key = dialog_key or initial_url.strip()
        self._page_url = page_url
        self._browser = browser
        self._probe_seq = 0
        self._closed = False
        self._thumb_photo: ImageTk.PhotoImage | None = None
        self._probed_info: VideoInfo | None = None
        self._quality_map: dict[str, tuple[str, str]] = {}

        self.title(f"{__app_name__} — Download Video")
        self.configure(bg=theme.ACCENT_GLOW)
        self.resizable(True, False)
        self.protocol("WM_DELETE_WINDOW", self._on_cancel)
        self.bind("<Escape>", lambda _e: self._on_cancel())

        ico_path = get_config_dir() / "msdownloader.ico"
        if ico_path.exists():
            try:
                self.iconbitmap(str(ico_path))
            except tk.TclError:
                pass

        self._url_var = tk.StringVar(value=initial_url.strip())
        self._title_var = tk.StringVar(value=initial_title.strip())
        self._dir_var = tk.StringVar(value=default_dir)
        self._quality_label_var = tk.StringVar()
        self._source_var = tk.StringVar(
            value=detect_source_label(initial_url) if initial_url else "Paste Video Link"
        )
        self._status_var = tk.StringVar(
            value="Enter a YouTube or direct video URL and click Fetch Info."
        )

        self._build_ui(default_quality)
        self._fit_and_center()

        # Surface cleanly above the browser without permanently sticking on top
        self.lift()
        self.attributes("-topmost", True)
        self.after(260, lambda: self.winfo_exists() and self.attributes("-topmost", False))
        self.focus_force()

        if is_valid_http_url(initial_url):
            self._start_probe(initial_url.strip())

    def focus_existing(self) -> None:
        if self.winfo_exists():
            self.deiconify()
            self.lift()
            self.attributes("-topmost", True)
            self.after(220, lambda: self.winfo_exists() and self.attributes("-topmost", False))
            self.focus_force()

    def _fit_and_center(self) -> None:
        """Compute exact required size dynamically so buttons are NEVER cut off at any DPI."""
        self.update_idletasks()
        sw = self.winfo_screenwidth()
        sh = self.winfo_screenheight()
        target_w = min(sw - 48, max(620, self.winfo_reqwidth() + 24))
        target_h = min(sh - 80, max(470, self.winfo_reqheight() + 22))
        self.minsize(580, target_h)
        x = max(0, (sw - target_w) // 2)
        y = max(0, (sh - target_h) // 3)
        self.geometry(f"{target_w}x{target_h}+{x}+{y}")

    def _build_ui(self, default_quality: str) -> None:
        # Outer 1px glowing floating card shell
        outer = tk.Frame(self, bg=theme.BG, padx=20, pady=18)
        outer.pack(fill="both", expand=True, padx=1, pady=1)

        # Header card strip
        hdr = tk.Frame(
            outer,
            bg=theme.SIDEBAR_BG,
            padx=14,
            pady=11,
            highlightthickness=1,
            highlightbackground=theme.BORDER,
        )
        hdr.pack(fill="x", pady=(0, 14))

        left_hdr = tk.Frame(hdr, bg=theme.SIDEBAR_BG)
        left_hdr.pack(side="left")
        tk.Label(
            left_hdr,
            text="↓  Download Video",
            bg=theme.SIDEBAR_BG,
            fg=theme.TEXT,
            font=(theme.FONT_FAMILY, 13, "bold"),
        ).pack(anchor="w")
        tk.Label(
            left_hdr,
            text=f"{__app_name__} · Floating Capture Card",
            bg=theme.SIDEBAR_BG,
            fg=theme.MUTED,
            font=(theme.FONT_FAMILY, 8),
        ).pack(anchor="w", pady=(1, 0))

        if self._browser:
            tk.Label(
                hdr,
                text=f"via {self._browser}",
                bg=theme.SURFACE,
                fg=theme.TEXT_SOFT,
                padx=8,
                pady=3,
                font=(theme.FONT_FAMILY, 8),
            ).pack(side="right", padx=(6, 0))

        self._source_badge = tk.Label(
            hdr,
            textvariable=self._source_var,
            bg="#0C4A6E",
            fg="#7DD3FC",
            padx=9,
            pady=3,
            font=(theme.FONT_FAMILY, 8, "bold"),
        )
        self._source_badge.pack(side="right")

        # Action footer packed FIRST at bottom so it ALWAYS reserves space regardless of DPI
        footer = tk.Frame(outer, bg=theme.BG, pady=4)
        footer.pack(fill="x", side="bottom", pady=(14, 0))

        self._btn_download = theme.make_button(
            footer,
            "Download Now",
            lambda: self._submit(start_paused=False),
            variant="primary",
            padx=20,
            pady=9,
            bold=True,
        )
        self._btn_download.pack(side="right", padx=(8, 0))
        self._btn_queue = theme.make_button(
            footer,
            "Add to Queue",
            lambda: self._submit(start_paused=True),
            variant="secondary",
            padx=14,
            pady=9,
        )
        self._btn_queue.pack(side="right", padx=(8, 0))
        theme.make_button(footer, "Cancel", self._on_cancel, variant="ghost", padx=14, pady=9).pack(
            side="left"
        )

        # Separator above footer
        tk.Frame(outer, bg=theme.BORDER, height=1).pack(fill="x", side="bottom", pady=(12, 0))

        # URL input row
        tk.Label(
            outer, text="VIDEO URL", bg=theme.BG, fg=theme.MUTED, font=(theme.FONT_FAMILY, 8, "bold")
        ).pack(anchor="w")
        url_row = tk.Frame(outer, bg=theme.BG)
        url_row.pack(fill="x", pady=(4, 12))
        self._url_entry = tk.Entry(
            url_row,
            textvariable=self._url_var,
            bg=theme.SURFACE,
            fg=theme.TEXT,
            insertbackground=theme.TEXT,
            relief="flat",
            highlightthickness=1,
            highlightbackground=theme.BORDER,
            highlightcolor=theme.ACCENT_GLOW,
            font=(theme.FONT_FAMILY, 9),
        )
        self._url_entry.pack(side="left", fill="x", expand=True, ipady=6, padx=(0, 8))
        theme.make_button(url_row, "Fetch Info", self._on_fetch_clicked, pady=6, padx=12).pack(
            side="right"
        )

        # Elevated preview floating card
        card = tk.Frame(
            outer,
            bg=theme.SURFACE,
            highlightthickness=1,
            highlightbackground=theme.BORDER,
            padx=12,
            pady=12,
        )
        card.pack(fill="x", pady=(0, 12))

        self._thumb_label = tk.Label(
            card,
            text="No Preview",
            bg=theme.SIDEBAR_BG,
            fg=theme.MUTED,
            width=19,
            height=5,
            font=(theme.FONT_FAMILY, 8),
        )
        self._thumb_label.pack(side="left", padx=(0, 12))

        info_col = tk.Frame(card, bg=theme.SURFACE)
        info_col.pack(side="left", fill="both", expand=True)

        tk.Label(
            info_col,
            text="SAVE AS (FILE / TITLE)",
            bg=theme.SURFACE,
            fg=theme.MUTED,
            font=(theme.FONT_FAMILY, 8, "bold"),
        ).pack(anchor="w")
        self._title_entry = tk.Entry(
            info_col,
            textvariable=self._title_var,
            bg=theme.SIDEBAR_BG,
            fg=theme.TEXT,
            insertbackground=theme.TEXT,
            relief="flat",
            highlightthickness=1,
            highlightbackground=theme.BORDER,
            highlightcolor=theme.ACCENT_GLOW,
            font=(theme.FONT_FAMILY, 9),
        )
        self._title_entry.pack(fill="x", ipady=5, pady=(3, 8))

        self._status_label = tk.Label(
            info_col,
            textvariable=self._status_var,
            bg=theme.SURFACE,
            fg=theme.TEXT_SOFT,
            justify="left",
            wraplength=390,
            font=(theme.FONT_FAMILY, 8),
        )
        self._status_label.pack(anchor="w")

        self._fix_btn = theme.make_button(
            info_col,
            "Open Settings (Update yt-dlp / Engines)",
            self._open_fix_settings,
            variant="secondary",
            padx=10,
            pady=4,
            font_size=8,
        )

        # Quality selector card row
        tk.Label(
            outer,
            text="QUALITY / FORMAT",
            bg=theme.BG,
            fg=theme.MUTED,
            font=(theme.FONT_FAMILY, 8, "bold"),
        ).pack(anchor="w")
        self._quality_combo = ttk.Combobox(
            outer, textvariable=self._quality_label_var, state="readonly", font=(theme.FONT_FAMILY, 9)
        )
        self._quality_combo.pack(fill="x", pady=(4, 12))
        self._populate_quality_options(None, default_quality)

        # Save folder row
        tk.Label(
            outer,
            text="SAVE TO FOLDER",
            bg=theme.BG,
            fg=theme.MUTED,
            font=(theme.FONT_FAMILY, 8, "bold"),
        ).pack(anchor="w")
        dir_row = tk.Frame(outer, bg=theme.BG)
        dir_row.pack(fill="x", pady=(4, 0))
        tk.Entry(
            dir_row,
            textvariable=self._dir_var,
            bg=theme.SURFACE,
            fg=theme.TEXT,
            insertbackground=theme.TEXT,
            relief="flat",
            highlightthickness=1,
            highlightbackground=theme.BORDER,
            highlightcolor=theme.ACCENT_GLOW,
            font=(theme.FONT_FAMILY, 9),
        ).pack(side="left", fill="x", expand=True, ipady=6, padx=(0, 8))
        theme.make_button(dir_row, "Browse...", self._on_browse, pady=6, padx=12).pack(side="right")

    def _populate_quality_options(self, info: VideoInfo | None, preferred_key: str = "best_mp4") -> None:
        self._quality_map.clear()
        labels: list[str] = []

        if info and info.formats:
            # Show EVERY real resolution + MP3/M4A option offered by this video first
            for fmt in info.formats:
                size_txt = f" · ~{format_bytes(fmt.filesize)}" if fmt.filesize else ""
                display = f"{fmt.label}{size_txt}"
                if display not in self._quality_map:
                    self._quality_map[display] = (fmt.effective_key(), fmt.label)
                    labels.append(display)
            if not info.is_direct:
                for key, label in QUALITY_PRESETS:
                    if label not in self._quality_map and key == "best_mp4":
                        self._quality_map[label] = (key, label)
                        labels.insert(0, label)
        else:
            for key, label in QUALITY_PRESETS:
                self._quality_map[label] = (key, label)
                labels.append(label)

        self._quality_combo["values"] = labels
        selected = labels[0] if labels else ""
        for lbl, (key, _base) in self._quality_map.items():
            if key == preferred_key:
                selected = lbl
                break
        self._quality_label_var.set(selected)

    def _on_fetch_clicked(self) -> None:
        url = self._url_var.get().strip()
        if not is_valid_http_url(url):
            self._status_var.set("Please enter a valid http:// or https:// URL.")
            self._status_label.configure(fg=theme.DANGER)
            return
        self._start_probe(url)

    def _start_probe(self, url: str) -> None:
        self._probe_seq += 1
        seq = self._probe_seq
        self._source_var.set(detect_source_label(url))
        self._status_label.configure(fg=theme.TEXT_SOFT)
        self._status_var.set("Fetching video details...")
        self._btn_download.configure(state="normal")
        self._btn_queue.configure(state="normal")
        self._fix_btn.pack_forget()

        def _worker() -> None:
            info = probe_video_info(url, page_url=self._page_url)
            thumb_bytes: bytes | None = None
            if info.thumbnail_url and is_valid_http_url(info.thumbnail_url):
                try:
                    resp = requests.get(info.thumbnail_url, timeout=6)
                    if resp.status_code == 200 and len(resp.content) < 4 * 1024 * 1024:
                        thumb_bytes = resp.content
                except requests.RequestException:
                    pass
            if not self._closed:
                self.after(0, lambda: self._apply_probe_result(seq, info, thumb_bytes))

        threading.Thread(target=_worker, daemon=True).start()

    def _apply_probe_result(self, seq: int, info: VideoInfo, thumb_bytes: bytes | None) -> None:
        if self._closed or seq != self._probe_seq:
            return
        self._probed_info = info
        self._source_var.set(info.source)

        if info.error:
            self._status_label.configure(fg=theme.DANGER)
            self._status_var.set(info.error)
            low_err = info.error.lower()
            if self._on_open_settings and "yt-dlp" in low_err:
                self._fix_btn.pack(anchor="w", pady=(7, 0))
            if info.is_drm:
                self._btn_download.configure(state="disabled")
                self._btn_queue.configure(state="disabled")
        else:
            self._fix_btn.pack_forget()
            details: list[str] = []
            if info.uploader:
                details.append(info.uploader)
            dur = format_duration(info.duration)
            if dur:
                details.append(dur)
            if info.total_bytes:
                details.append(format_bytes(info.total_bytes))
            if info.is_direct and info.supports_range:
                details.append("Resumable")
            self._status_label.configure(fg=theme.SUCCESS)
            self._status_var.set(" • ".join(details) if details else "Ready to download.")

        if info.title and (
            not self._title_var.get().strip()
            or self._title_var.get().strip() in ("YouTube Video", "Web Video")
        ):
            self._title_var.set(info.title)
        elif info.title and not info.error and not info.title.startswith("Unavailable"):
            self._title_var.set(info.title)

        current_entry = self._quality_map.get(self._quality_label_var.get())
        current_key = current_entry[0] if current_entry else "best_mp4"
        self._populate_quality_options(info, current_key)

        if thumb_bytes:
            try:
                pil_img = Image.open(io.BytesIO(thumb_bytes)).convert("RGB")
                pil_img.thumbnail((152, 92), Image.Resampling.LANCZOS)
                self._thumb_photo = ImageTk.PhotoImage(pil_img)
                self._thumb_label.configure(image=self._thumb_photo, text="", width=152, height=92)
            except Exception:
                pass
        # Re-fit cleanly if multi-line status wrapped
        self.update_idletasks()
        cur_w = self.winfo_width()
        req_h = self.winfo_reqheight() + 18
        if req_h > self.winfo_height():
            self.geometry(f"{cur_w}x{min(self.winfo_screenheight() - 80, req_h)}")

    def _on_browse(self) -> None:
        chosen = filedialog.askdirectory(initialdir=self._dir_var.get() or str(Path.home()))
        if chosen:
            self._dir_var.set(chosen)

    def _submit(self, *, start_paused: bool) -> None:
        url = self._url_var.get().strip()
        if not is_valid_http_url(url):
            self._status_label.configure(fg=theme.DANGER)
            self._status_var.set("Please enter a valid http:// or https:// URL.")
            return
        save_dir = self._dir_var.get().strip()
        if not save_dir:
            self._status_label.configure(fg=theme.DANGER)
            self._status_var.set("Please choose a destination folder.")
            return

        title = self._title_var.get().strip() or ("YouTube Video" if is_youtube_url(url) else "Video")
        entry = self._quality_map.get(self._quality_label_var.get())
        quality_key, quality_label = entry if entry else ("best_mp4", "Best Video (MP4)")
        engine = "direct" if (is_direct_media_url(url) and not is_youtube_url(url)) else "ytdlp"
        total = self._probed_info.total_bytes if self._probed_info else None

        self._on_confirm(
            {
                "url": url,
                "title": title,
                "filename": sanitize_filename(title),
                "save_dir": save_dir,
                "quality": quality_key,
                "quality_label": quality_label,
                "page_url": self._page_url,
                "browser": self._browser,
                "engine": engine,
                "start_paused": start_paused,
                "total_bytes": total,
            }
        )
        self._finish_close()

    def _open_fix_settings(self) -> None:
        cb = self._on_open_settings
        self._finish_close()
        if cb:
            cb()

    def _finish_close(self) -> None:
        if self._closed:
            return
        self._closed = True
        if self._on_close:
            self._on_close(self._initial_url_key)
        self.destroy()

    def _on_cancel(self) -> None:
        self._finish_close()
