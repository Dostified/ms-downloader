"""Compact dark floating progress card (IDM-style bottom-right status toast)."""

from __future__ import annotations

import os
import subprocess
import tkinter as tk
from pathlib import Path
from typing import Callable

from msdownloader import __app_name__
from msdownloader.models import (
    ACTIVE_STATUSES,
    DownloadItem,
    DownloadStatus,
    format_bytes,
    format_eta,
    format_size_progress,
    format_speed,
)
from msdownloader.ui import theme


class FloatingDownloadCard:
    """Borderless dark floating card pinned at the bottom-right while downloads run."""

    CARD_W = 360
    CARD_H = 132

    def __init__(
        self,
        master: tk.Tk,
        *,
        on_open_app: Callable[[], None],
        on_pause: Callable[[str], None],
        on_resume: Callable[[str], None],
    ) -> None:
        self._master = master
        self._on_open_app = on_open_app
        self._on_pause = on_pause
        self._on_resume = on_resume
        self._win: tk.Toplevel | None = None
        self._current_item: DownloadItem | None = None
        self._dismissed_ids: set[str] = set()
        self._hide_timer: str | None = None
        self._drag_origin: tuple[int, int] | None = None
        self._custom_pos: tuple[int, int] | None = None

    def _ensure_window(self) -> tk.Toplevel:
        if self._win is not None and self._win.winfo_exists():
            return self._win

        win = tk.Toplevel(self._master)
        win.overrideredirect(True)
        win.attributes("-topmost", True)
        win.configure(bg=theme.ACCENT_GLOW)
        self._win = win

        card = tk.Frame(win, bg=theme.BG, padx=14, pady=12)
        card.pack(fill="both", expand=True, padx=1, pady=1)

        # Header (draggable)
        hdr = tk.Frame(card, bg=theme.BG, cursor="fleur")
        hdr.pack(fill="x")
        badge = tk.Label(
            hdr,
            text=f"↓  {__app_name__}",
            bg=theme.BG,
            fg=theme.ACCENT_GLOW,
            font=(theme.FONT_FAMILY, 8, "bold"),
            cursor="fleur",
        )
        badge.pack(side="left")

        self._status_pill = tk.Label(
            hdr,
            text="Downloading",
            bg="#0C4A6E",
            fg="#7DD3FC",
            padx=7,
            pady=1,
            font=(theme.FONT_FAMILY, 7, "bold"),
        )
        self._status_pill.pack(side="left", padx=(8, 0))

        close_btn = tk.Label(
            hdr,
            text="✕",
            bg=theme.BG,
            fg=theme.MUTED,
            padx=4,
            cursor="hand2",
            font=(theme.FONT_FAMILY, 9, "bold"),
        )
        close_btn.pack(side="right")
        close_btn.bind("<Button-1>", lambda _e: self.dismiss())
        close_btn.bind("<Enter>", lambda _e: close_btn.configure(fg=theme.TEXT))
        close_btn.bind("<Leave>", lambda _e: close_btn.configure(fg=theme.MUTED))

        for w in (hdr, badge):
            w.bind("<ButtonPress-1>", self._start_drag)
            w.bind("<B1-Motion>", self._do_drag)

        # File title
        self._title_lbl = tk.Label(
            card,
            text="",
            bg=theme.BG,
            fg=theme.TEXT,
            anchor="w",
            font=(theme.FONT_FAMILY, 9, "bold"),
        )
        self._title_lbl.pack(fill="x", pady=(6, 6))

        # Sleek canvas progress bar
        self._bar = tk.Canvas(
            card, height=8, bg=theme.PROGRESS_BG, highlightthickness=0, bd=0
        )
        self._bar.pack(fill="x", pady=(0, 6))
        self._bar_fill = self._bar.create_rectangle(0, 0, 0, 8, fill=theme.ACCENT, width=0)
        self._last_pct = 0.0
        self._bar.bind("<Configure>", lambda _e: self._draw_bar())

        # Meta + actions row
        bottom = tk.Frame(card, bg=theme.BG)
        bottom.pack(fill="x")
        self._meta_lbl = tk.Label(
            bottom,
            text="0% · —",
            bg=theme.BG,
            fg=theme.MUTED,
            anchor="w",
            font=(theme.FONT_FAMILY, 8),
        )
        self._meta_lbl.pack(side="left", fill="x", expand=True)

        self._btn_action = theme.make_button(
            bottom, "Pause", self._on_primary_action, variant="secondary", padx=9, pady=2, font_size=8
        )
        self._btn_action.pack(side="right", padx=(6, 0))
        theme.make_button(
            bottom, "Open", self._on_open_app, variant="ghost", padx=8, pady=2, font_size=8
        ).pack(side="right")

        self._position(win)
        return win

    def _position(self, win: tk.Toplevel) -> None:
        win.update_idletasks()
        w = max(self.CARD_W, win.winfo_reqwidth())
        h = max(self.CARD_H, win.winfo_reqheight())
        if self._custom_pos is not None:
            x, y = self._custom_pos
        else:
            sw = win.winfo_screenwidth()
            sh = win.winfo_screenheight()
            x = max(12, sw - w - 20)
            y = max(12, sh - h - 62)
        win.geometry(f"{w}x{h}+{x}+{y}")

    def _start_drag(self, event: tk.Event) -> None:
        if self._win is not None:
            self._drag_origin = (event.x_root - self._win.winfo_x(), event.y_root - self._win.winfo_y())

    def _do_drag(self, event: tk.Event) -> None:
        if self._win is not None and self._drag_origin is not None:
            x = event.x_root - self._drag_origin[0]
            y = event.y_root - self._drag_origin[1]
            self._custom_pos = (x, y)
            self._win.geometry(f"+{x}+{y}")

    def update(self, item: DownloadItem, *, enabled: bool = True) -> None:
        if not enabled:
            self.hide()
            return
        if item.id in self._dismissed_ids and item.status in ACTIVE_STATUSES:
            return
        if item.status == DownloadStatus.CANCELLED:
            if self._current_item and self._current_item.id == item.id:
                self.hide()
            return

        if self._hide_timer and self._win and self._win.winfo_exists():
            try:
                self._win.after_cancel(self._hide_timer)
            except tk.TclError:
                pass
            self._hide_timer = None

        self._current_item = item
        win = self._ensure_window()
        win.deiconify()

        title = item.title or item.filename or "Video"
        if len(title) > 44:
            title = title[:41] + "..."
        self._title_lbl.configure(text=title)

        bar_w = max(10, self._bar.winfo_width() or (self.CARD_W - 30))
        pct = max(0.0, min(100.0, item.progress))
        self._last_pct = pct
        fill_color = theme.ACCENT
        size_prog = format_size_progress(
            item.downloaded_bytes,
            item.total_bytes,
            is_done=(item.status == DownloadStatus.COMPLETED),
        )
        if item.status == DownloadStatus.COMPLETED:
            fill_color = theme.SUCCESS
            self._status_pill.configure(text="Completed", bg="#064E3B", fg="#6EE7B7")
            self._meta_lbl.configure(text=f"Saved · {format_bytes(item.total_bytes or item.downloaded_bytes)}")
            self._btn_action.configure(text="Folder")
            self._hide_timer = win.after(6500, self.hide)
        elif item.status == DownloadStatus.FAILED:
            fill_color = theme.DANGER
            self._status_pill.configure(text="Failed", bg="#7F1D1D", fg="#FCA5A5")
            self._meta_lbl.configure(text=(item.error or "Download failed")[:38])
            self._btn_action.configure(text="Retry")
        elif item.status == DownloadStatus.PAUSED:
            fill_color = theme.WARNING
            self._status_pill.configure(text="Paused", bg="#78350F", fg="#FCD34D")
            self._meta_lbl.configure(text=f"{pct:.1f}% · {size_prog} · Paused")
            self._btn_action.configure(text="Resume")
        elif item.status == DownloadStatus.PROBING:
            self._status_pill.configure(text="Connecting", bg="#0C4A6E", fg="#7DD3FC")
            self._meta_lbl.configure(text=f"{item.stage or 'Preparing download...'} · {item.quality_label}")
            self._btn_action.configure(text="Pause")
        elif item.status == DownloadStatus.MERGING:
            self._status_pill.configure(text="Processing", bg="#4C1D95", fg="#DDD6FE")
            self._meta_lbl.configure(text=item.stage or "Merging HD video & audio...")
            self._btn_action.configure(text="Pause")
        else:
            stage_label = item.stage or "Downloading"
            self._status_pill.configure(text=stage_label, bg="#0C4A6E", fg="#7DD3FC")
            parts = [f"{pct:.1f}%"]
            if size_prog != "—":
                parts.append(size_prog)
            if item.speed > 0:
                parts.append(format_speed(item.speed))
            if item.eta is not None and item.eta >= 0:
                parts.append(f"ETA {format_eta(item.eta)}")
            self._meta_lbl.configure(text=" · ".join(parts))
            self._btn_action.configure(text="Pause")

        self._bar.itemconfigure(self._bar_fill, fill=fill_color)
        self._bar.coords(self._bar_fill, 0, 0, int(bar_w * (pct / 100.0)), 8)
        self._position(win)

    def _draw_bar(self) -> None:
        if hasattr(self, "_bar") and self._bar.winfo_exists():
            w = max(10, self._bar.winfo_width())
            self._bar.coords(self._bar_fill, 0, 0, int(w * (self._last_pct / 100.0)), 8)

    def _on_primary_action(self) -> None:
        item = self._current_item
        if not item:
            return
        if item.status == DownloadStatus.COMPLETED:
            target = item.filepath or item.save_dir
            if target and Path(target).exists() and os.name == "nt":
                if Path(target).is_file():
                    subprocess.Popen(["explorer", "/select,", target])
                else:
                    os.startfile(target)  # type: ignore[attr-defined]
            elif item.save_dir and os.name == "nt":
                os.startfile(item.save_dir)  # type: ignore[attr-defined]
            self.hide()
        elif item.status in (DownloadStatus.PAUSED, DownloadStatus.FAILED):
            self._dismissed_ids.discard(item.id)
            self._on_resume(item.id)
        else:
            self._on_pause(item.id)

    def dismiss(self) -> None:
        if self._current_item:
            self._dismissed_ids.add(self._current_item.id)
        self.hide()

    def hide(self) -> None:
        if self._win is not None and self._win.winfo_exists():
            self._win.withdraw()

    def destroy(self) -> None:
        if self._win is not None and self._win.winfo_exists():
            try:
                self._win.destroy()
            except tk.TclError:
                pass
            self._win = None
