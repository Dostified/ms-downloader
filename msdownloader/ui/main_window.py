"""Main MS Downloader IDM-style manager window (Downloads, Connect Browsers, Settings)."""

from __future__ import annotations

import os
import re
import subprocess
import sys
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from typing import Callable

from msdownloader import __app_name__, __version__
from msdownloader.browser_setup import (
    detect_browsers,
    get_chromium_extension_dir,
    get_firefox_extension_dir,
    open_browser_extensions_page,
    register_native_hosts,
    set_windows_startup,
    unregister_native_hosts,
)
from msdownloader.config import CREATE_NO_WINDOW, ConfigManager, get_engine_status
from msdownloader.models import (
    ACTIVE_STATUSES,
    QUALITY_PRESETS,
    DownloadItem,
    DownloadStatus,
    format_eta,
    format_size_progress,
    format_speed,
)
from msdownloader.ui import theme

_STATUS_TEXT = {
    DownloadStatus.QUEUED: "Queued",
    DownloadStatus.PROBING: "Connecting...",
    DownloadStatus.DOWNLOADING: "Downloading",
    DownloadStatus.MERGING: "Merging...",
    DownloadStatus.PAUSED: "Paused",
    DownloadStatus.COMPLETED: "Completed",
    DownloadStatus.FAILED: "Failed",
    DownloadStatus.CANCELLED: "Cancelled",
}


class MainWindow:
    """Modern dark-slate desktop window hosting the downloads table, browser setup, and settings."""

    def __init__(
        self,
        root: tk.Tk,
        config_manager: ConfigManager,
        *,
        on_add_url: Callable[[], None],
        on_pause: Callable[[str], None],
        on_resume: Callable[[str], None],
        on_cancel: Callable[[str], None],
        on_delete: Callable[[str, bool], None],
        on_clear_completed: Callable[[], None],
        on_clipboard_toggle: Callable[[bool], None],
        on_close_request: Callable[[], None],
        on_open_setup_wizard: Callable[[], None] | None = None,
    ) -> None:
        self.root = root
        self._cfg_mgr = config_manager
        self._on_add_url = on_add_url
        self._on_open_setup_wizard = on_open_setup_wizard
        self._on_pause = on_pause
        self._on_resume = on_resume
        self._on_cancel = on_cancel
        self._on_delete = on_delete
        self._on_clear_completed = on_clear_completed
        self._on_clipboard_toggle = on_clipboard_toggle
        self._on_close_request = on_close_request

        self._active_section = "all"
        self._items_cache: dict[str, DownloadItem] = {}
        self._nav_buttons: dict[str, tk.Button] = {}
        self._token_visible = False
        self._engine_busy = False

        self.root.title(f"{__app_name__} — Video Download Manager")
        self.root.geometry("1080x660")
        self.root.minsize(900, 560)
        self.root.protocol("WM_DELETE_WINDOW", self._on_close_request)

        theme.configure_styles(self.root)
        self._build_layout()
        self.refresh_status_pills()
        self.show_section("all")

    def _build_layout(self) -> None:
        # Top toolbar
        toolbar = tk.Frame(
            self.root,
            bg=theme.SIDEBAR_BG,
            height=54,
            highlightthickness=1,
            highlightbackground=theme.BORDER,
        )
        toolbar.pack(fill="x", side="top")
        toolbar.pack_propagate(False)

        left_bar = tk.Frame(toolbar, bg=theme.SIDEBAR_BG)
        left_bar.pack(side="left", padx=14, pady=9)

        theme.make_button(
            left_bar, "+ Add URL", self._on_add_url, variant="primary", padx=14, pady=6, bold=True
        ).pack(side="left", padx=(0, 8))
        theme.make_button(
            left_bar, "Resume", self._resume_selected, padx=11, pady=6
        ).pack(side="left", padx=(0, 5))
        theme.make_button(
            left_bar, "Pause", self._pause_selected, padx=11, pady=6
        ).pack(side="left", padx=(0, 5))
        theme.make_button(
            left_bar, "Cancel", self._cancel_selected, padx=11, pady=6
        ).pack(side="left", padx=(0, 8))
        theme.make_button(
            left_bar, "Open Folder", self._open_download_dir, variant="ghost", padx=11, pady=6
        ).pack(side="left")

        right_bar = tk.Frame(toolbar, bg=theme.SIDEBAR_BG)
        right_bar.pack(side="right", padx=14)

        self._pill_clip = tk.Label(
            right_bar,
            text="Clipboard: Off",
            bg=theme.SURFACE,
            fg=theme.MUTED,
            padx=9,
            pady=4,
            cursor="hand2",
            font=(theme.FONT_FAMILY, 8, "bold"),
        )
        self._pill_clip.pack(side="right", padx=(6, 0))
        self._pill_clip.bind("<Button-1>", lambda _e: self._toggle_clipboard_quick())

        self._pill_ytdlp = tk.Label(
            right_bar,
            text="yt-dlp: Checking",
            bg=theme.SURFACE,
            fg=theme.WARNING,
            padx=9,
            pady=4,
            cursor="hand2",
            font=(theme.FONT_FAMILY, 8, "bold"),
        )
        self._pill_ytdlp.pack(side="right", padx=(6, 0))
        self._pill_ytdlp.bind("<Button-1>", lambda _e: self.show_section("settings"))

        self._pill_bridge = tk.Label(
            right_bar,
            text=f"Bridge: {self._cfg_mgr.config.port}",
            bg="#064E3B",
            fg="#6EE7B7",
            padx=9,
            pady=4,
            cursor="hand2",
            font=(theme.FONT_FAMILY, 8, "bold"),
        )
        self._pill_bridge.pack(side="right")
        self._pill_bridge.bind("<Button-1>", lambda _e: self.show_section("browsers"))

        # Main horizontal body
        body = tk.Frame(self.root, bg=theme.BG)
        body.pack(fill="both", expand=True)

        # Left sidebar
        sidebar = tk.Frame(
            body,
            bg=theme.SIDEBAR_BG,
            width=205,
            highlightthickness=1,
            highlightbackground=theme.BORDER,
        )
        sidebar.pack(side="left", fill="y")
        sidebar.pack_propagate(False)

        brand = tk.Frame(sidebar, bg=theme.SIDEBAR_BG, padx=16, pady=16)
        brand.pack(fill="x")
        tk.Label(
            brand,
            text=f"↓  {__app_name__}",
            bg=theme.SIDEBAR_BG,
            fg=theme.TEXT,
            font=(theme.FONT_FAMILY, 13, "bold"),
        ).pack(anchor="w")
        tk.Label(
            brand,
            text=f"Background Manager v{__version__}",
            bg=theme.SIDEBAR_BG,
            fg=theme.MUTED,
            font=(theme.FONT_FAMILY, 8),
        ).pack(anchor="w", pady=(2, 0))

        self._add_nav_item(sidebar, "all", "All Downloads")
        self._add_nav_item(sidebar, "active", "Downloading")
        self._add_nav_item(sidebar, "completed", "Completed")
        self._add_nav_item(sidebar, "paused", "Paused / Failed")

        tk.Frame(sidebar, bg=theme.BORDER, height=1).pack(fill="x", padx=14, pady=12)

        self._add_nav_item(sidebar, "browsers", "Connect Browsers")
        self._add_nav_item(sidebar, "settings", "Settings")

        # Content stack
        self._content = tk.Frame(body, bg=theme.BG)
        self._content.pack(side="left", fill="both", expand=True)

        self._views: dict[str, tk.Frame] = {}
        self._build_downloads_view()
        self._build_browsers_view()
        self._build_settings_view()

        # Bottom status bar
        statusbar = tk.Frame(
            self.root,
            bg=theme.SIDEBAR_BG,
            height=28,
            highlightthickness=1,
            highlightbackground=theme.BORDER,
        )
        statusbar.pack(fill="x", side="bottom")
        statusbar.pack_propagate(False)

        self._footer_left = tk.Label(
            statusbar,
            text="Ready",
            bg=theme.SIDEBAR_BG,
            fg=theme.MUTED,
            font=(theme.FONT_FAMILY, 8),
        )
        self._footer_left.pack(side="left", padx=12)

        self._footer_right = tk.Label(
            statusbar,
            text=f"Folder: {self._cfg_mgr.config.download_dir}",
            bg=theme.SIDEBAR_BG,
            fg=theme.MUTED,
            font=(theme.FONT_FAMILY, 8),
        )
        self._footer_right.pack(side="right", padx=12)

    def _add_nav_item(self, parent: tk.Misc, key: str, label: str) -> None:
        btn = tk.Button(
            parent,
            text=f"  {label}",
            anchor="w",
            command=lambda: self.show_section(key),
            bg=theme.SIDEBAR_BG,
            fg=theme.TEXT_SOFT,
            activebackground=theme.SURFACE,
            activeforeground=theme.TEXT,
            relief="flat",
            bd=0,
            padx=14,
            pady=9,
            cursor="hand2",
            font=(theme.FONT_FAMILY, 9),
            highlightthickness=0,
        )
        btn.pack(fill="x", padx=8, pady=1)
        self._nav_buttons[key] = btn

    # ── Downloads view ──────────────────────────────────────────────────
    def _build_downloads_view(self) -> None:
        frame = tk.Frame(self._content, bg=theme.BG, padx=16, pady=14)
        self._views["downloads"] = frame

        header = tk.Frame(frame, bg=theme.BG)
        header.pack(fill="x", pady=(0, 10))
        self._downloads_heading = tk.Label(
            header,
            text="All Downloads",
            bg=theme.BG,
            fg=theme.TEXT,
            font=(theme.FONT_FAMILY, 13, "bold"),
        )
        self._downloads_heading.pack(side="left")

        theme.make_button(
            header, "Clear Completed", self._on_clear_completed, variant="ghost", padx=10, pady=4, font_size=8
        ).pack(side="right")

        # Sleek floating stat cards strip
        stats_row = tk.Frame(frame, bg=theme.BG)
        stats_row.pack(fill="x", pady=(0, 12))
        self._stat_labels: dict[str, tk.Label] = {}
        for idx, (skey, stitle, saccent) in enumerate(
            (
                ("active", "ACTIVE", theme.ACCENT_GLOW),
                ("queued", "QUEUED", theme.WARNING),
                ("completed", "COMPLETED", theme.SUCCESS),
                ("speed", "LIVE SPEED", "#A78BFA"),
            )
        ):
            card = tk.Frame(
                stats_row,
                bg=theme.SURFACE,
                highlightthickness=1,
                highlightbackground=theme.BORDER,
                padx=14,
                pady=10,
            )
            card.pack(side="left", fill="x", expand=True, padx=(0 if idx == 0 else 8, 0))
            tk.Frame(card, bg=saccent, height=2).pack(fill="x", pady=(0, 6))
            tk.Label(
                card,
                text=stitle,
                bg=theme.SURFACE,
                fg=theme.MUTED,
                font=(theme.FONT_FAMILY, 7, "bold"),
            ).pack(anchor="w")
            val_lbl = tk.Label(
                card,
                text="0" if skey != "speed" else "—",
                bg=theme.SURFACE,
                fg=theme.TEXT,
                font=(theme.FONT_FAMILY, 14, "bold"),
            )
            val_lbl.pack(anchor="w", pady=(1, 0))
            self._stat_labels[skey] = val_lbl

        table_wrap = tk.Frame(
            frame, bg=theme.SURFACE, highlightthickness=1, highlightbackground=theme.BORDER
        )
        table_wrap.pack(fill="both", expand=True)

        columns = ("name", "quality", "size", "progress", "speed", "eta", "status", "source")
        self._tree = ttk.Treeview(table_wrap, columns=columns, show="headings", selectmode="browse")

        specs = [
            ("name", "File / Video Title", 250, "w"),
            ("quality", "Quality", 120, "center"),
            ("size", "Size", 125, "e"),
            ("progress", "Progress", 72, "e"),
            ("speed", "Speed", 88, "e"),
            ("eta", "ETA", 70, "center"),
            ("status", "Status", 135, "center"),
            ("source", "Source", 86, "center"),
        ]
        for col, title, width, anchor in specs:
            self._tree.heading(col, text=title)
            self._tree.column(col, width=width, minwidth=60, anchor=anchor)

        self._tree.tag_configure("even", background=theme.SURFACE)
        self._tree.tag_configure("odd", background=theme.SURFACE_ALT)
        self._tree.tag_configure("completed", foreground="#6EE7B7")
        self._tree.tag_configure("failed", foreground="#FCA5A5")
        self._tree.tag_configure("paused", foreground="#FCD34D")

        vsb = ttk.Scrollbar(table_wrap, orient="vertical", command=self._tree.yview)
        self._tree.configure(yscrollcommand=vsb.set)
        self._tree.pack(side="left", fill="both", expand=True)
        vsb.pack(side="right", fill="y")

        self._tree.bind("<Double-1>", lambda _e: self._open_selected_file())
        self._tree.bind("<Button-3>", self._show_context_menu)

        self._ctx_menu = tk.Menu(
            self.root,
            tearoff=0,
            bg=theme.SURFACE,
            fg=theme.TEXT,
            activebackground=theme.ACCENT,
            activeforeground="#FFFFFF",
            bd=0,
        )
        self._ctx_menu.add_command(label="Open File", command=self._open_selected_file)
        self._ctx_menu.add_command(label="Open Containing Folder", command=self._open_selected_folder)
        self._ctx_menu.add_separator()
        self._ctx_menu.add_command(label="Resume / Retry", command=self._resume_selected)
        self._ctx_menu.add_command(label="Pause", command=self._pause_selected)
        self._ctx_menu.add_command(label="Cancel", command=self._cancel_selected)
        self._ctx_menu.add_separator()
        self._ctx_menu.add_command(label="Copy URL", command=self._copy_selected_url)
        self._ctx_menu.add_command(label="Remove from List", command=lambda: self._delete_selected(False))
        self._ctx_menu.add_command(
            label="Remove & Delete File", command=lambda: self._delete_selected(True)
        )

    # ── Connect Browsers view ───────────────────────────────────────────
    def _build_browsers_view(self) -> None:
        outer = tk.Frame(self._content, bg=theme.BG)
        self._views["browsers"] = outer

        canvas = tk.Canvas(outer, bg=theme.BG, highlightthickness=0, bd=0)
        sb = ttk.Scrollbar(outer, orient="vertical", command=canvas.yview)
        inner = tk.Frame(canvas, bg=theme.BG, padx=20, pady=16)

        inner.bind(
            "<Configure>",
            lambda _e: canvas.configure(scrollregion=canvas.bbox("all")),
        )
        win_id = canvas.create_window((0, 0), window=inner, anchor="nw")
        canvas.bind(
            "<Configure>",
            lambda e: canvas.itemconfigure(win_id, width=e.width),
        )
        canvas.configure(yscrollcommand=sb.set)
        canvas.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")

        tk.Label(
            inner,
            text="Connect Browsers",
            bg=theme.BG,
            fg=theme.TEXT,
            font=(theme.FONT_FAMILY, 13, "bold"),
        ).pack(anchor="w")
        tk.Label(
            inner,
            text="Use MS Downloader's official browser extension + Native Messaging bridge to add an IDM-style floating Download card on YouTube and HTML5 videos across every browser.",
            bg=theme.BG,
            fg=theme.MUTED,
            wraplength=760,
            justify="left",
            font=(theme.FONT_FAMILY, 9),
        ).pack(anchor="w", pady=(3, 14))

        # Action bar
        act_card = tk.Frame(
            inner, bg=theme.SURFACE, highlightthickness=1, highlightbackground=theme.BORDER, padx=14, pady=12
        )
        act_card.pack(fill="x", pady=(0, 12))

        self._browser_status_msg = tk.Label(
            act_card,
            text=(
                "Native Messaging hosts register automatically for Chrome, Edge, Brave, Opera, Vivaldi, Chromium, and Firefox.\n"
                "Note: Modern browsers block silent local installation of unsigned extensions — click 'Install Extension' below to open each browser's page with the path copied."
            ),
            bg=theme.SURFACE,
            fg=theme.TEXT_SOFT,
            justify="left",
            wraplength=760,
            font=(theme.FONT_FAMILY, 8),
        )
        self._browser_status_msg.pack(anchor="w", pady=(0, 10))

        btn_row = tk.Frame(act_card, bg=theme.SURFACE)
        btn_row.pack(fill="x")
        if self._on_open_setup_wizard:
            theme.make_button(
                btn_row,
                "Install Extension Wizard",
                self._on_open_setup_wizard,
                variant="primary",
                padx=14,
                pady=7,
                bold=True,
            ).pack(side="left", padx=(0, 8))
        theme.make_button(
            btn_row,
            "Register All Browsers",
            self._register_browsers,
            variant="secondary" if self._on_open_setup_wizard else "primary",
            padx=14,
            pady=7,
            bold=not bool(self._on_open_setup_wizard),
        ).pack(side="left", padx=(0, 8))
        theme.make_button(
            btn_row,
            "Open All Installed Browsers",
            self._open_all_installed_browsers,
            variant="success",
            padx=12,
            pady=7,
        ).pack(side="left", padx=(0, 8))
        theme.make_button(
            btn_row, "Unregister", self._unregister_browsers, variant="danger", padx=12, pady=7
        ).pack(side="left", padx=(0, 8))
        theme.make_button(
            btn_row, "Refresh Status", self._refresh_browser_list, padx=12, pady=7
        ).pack(side="left")

        # Extension folders card
        ext_card = tk.Frame(
            inner, bg=theme.SURFACE, highlightthickness=1, highlightbackground=theme.BORDER, padx=14, pady=12
        )
        ext_card.pack(fill="x", pady=(0, 12))
        tk.Label(
            ext_card,
            text="1. Load Extension in Your Browser",
            bg=theme.SURFACE,
            fg=theme.TEXT,
            font=(theme.FONT_FAMILY, 10, "bold"),
        ).pack(anchor="w", pady=(0, 6))

        self._make_path_row(
            ext_card,
            "Chromium (Chrome / Edge / Brave / Opera / Vivaldi):",
            str(get_chromium_extension_dir()),
        )
        self._make_path_row(
            ext_card,
            "Firefox (about:debugging → Load Temporary Add-on → manifest.json):",
            str(get_firefox_extension_dir()),
        )

        # Chromium Extension ID & Pairing Token card
        pair_card = tk.Frame(
            inner, bg=theme.SURFACE, highlightthickness=1, highlightbackground=theme.BORDER, padx=14, pady=12
        )
        pair_card.pack(fill="x", pady=(0, 12))
        tk.Label(
            pair_card,
            text="2. Pair Chromium Extension ID (or use Pairing Token)",
            bg=theme.SURFACE,
            fg=theme.TEXT,
            font=(theme.FONT_FAMILY, 10, "bold"),
        ).pack(anchor="w", pady=(0, 6))

        tk.Label(
            pair_card,
            text="After loading unpacked in Chrome/Edge/Brave, click the MS Downloader extension icon → Copy Extension ID, paste it here, and click Add & Register:",
            bg=theme.SURFACE,
            fg=theme.MUTED,
            wraplength=760,
            justify="left",
            font=(theme.FONT_FAMILY, 8),
        ).pack(anchor="w", pady=(0, 6))

        id_row = tk.Frame(pair_card, bg=theme.SURFACE)
        id_row.pack(fill="x", pady=(0, 6))
        self._ext_id_var = tk.StringVar()
        tk.Entry(
            id_row,
            textvariable=self._ext_id_var,
            bg=theme.SIDEBAR_BG,
            fg=theme.TEXT,
            insertbackground=theme.TEXT,
            relief="flat",
            highlightthickness=1,
            highlightbackground=theme.BORDER,
            font=(theme.FONT_FAMILY, 9),
        ).pack(side="left", fill="x", expand=True, ipady=5, padx=(0, 8))
        theme.make_button(
            id_row, "Add & Register", self._add_extension_id, variant="success", padx=12, pady=5
        ).pack(side="left", padx=(0, 6))
        theme.make_button(id_row, "Clear IDs", self._clear_extension_ids, padx=10, pady=5).pack(
            side="left"
        )

        self._saved_ids_label = tk.Label(
            pair_card, text="", bg=theme.SURFACE, fg="#7DD3FC", font=(theme.FONT_FAMILY, 8)
        )
        self._saved_ids_label.pack(anchor="w", pady=(0, 10))

        # Optional Pairing Token
        tk.Label(
            pair_card,
            text="Optional Pairing Token (paste into Extension Popup → Browser Connection if you prefer direct loopback):",
            bg=theme.SURFACE,
            fg=theme.MUTED,
            font=(theme.FONT_FAMILY, 8),
        ).pack(anchor="w", pady=(0, 4))
        tok_row = tk.Frame(pair_card, bg=theme.SURFACE)
        tok_row.pack(fill="x")
        self._token_var = tk.StringVar(value=self._masked_token())
        tk.Entry(
            tok_row,
            textvariable=self._token_var,
            state="readonly",
            readonlybackground=theme.SIDEBAR_BG,
            fg=theme.TEXT,
            relief="flat",
            highlightthickness=1,
            highlightbackground=theme.BORDER,
            font=("Consolas", 9),
        ).pack(side="left", fill="x", expand=True, ipady=5, padx=(0, 8))
        theme.make_button(tok_row, "Show/Hide", self._toggle_token_visibility, padx=10, pady=5).pack(
            side="left", padx=(0, 5)
        )
        theme.make_button(tok_row, "Copy Token", self._copy_token, padx=10, pady=5).pack(
            side="left", padx=(0, 5)
        )
        theme.make_button(tok_row, "Regenerate", self._regen_token, variant="ghost", padx=10, pady=5).pack(
            side="left"
        )

        # Detected browsers table card
        list_card = tk.Frame(
            inner, bg=theme.SURFACE, highlightthickness=1, highlightbackground=theme.BORDER, padx=14, pady=12
        )
        list_card.pack(fill="x", pady=(0, 12))
        tk.Label(
            list_card,
            text="Detected Browsers on This PC",
            bg=theme.SURFACE,
            fg=theme.TEXT,
            font=(theme.FONT_FAMILY, 10, "bold"),
        ).pack(anchor="w", pady=(0, 8))
        self._browser_rows_frame = tk.Frame(list_card, bg=theme.SURFACE)
        self._browser_rows_frame.pack(fill="x")

        self._refresh_browser_list()

    def _make_path_row(self, parent: tk.Misc, label_text: str, path_text: str) -> None:
        tk.Label(
            parent, text=label_text, bg=theme.SURFACE, fg=theme.MUTED, font=(theme.FONT_FAMILY, 8)
        ).pack(anchor="w", pady=(4, 2))
        row = tk.Frame(parent, bg=theme.SURFACE)
        row.pack(fill="x", pady=(0, 6))
        var = tk.StringVar(value=path_text)
        tk.Entry(
            row,
            textvariable=var,
            state="readonly",
            readonlybackground=theme.SIDEBAR_BG,
            fg=theme.TEXT_SOFT,
            relief="flat",
            highlightthickness=1,
            highlightbackground=theme.BORDER,
            font=("Consolas", 8),
        ).pack(side="left", fill="x", expand=True, ipady=5, padx=(0, 8))
        theme.make_button(
            row, "Copy Path", lambda p=path_text: self._copy_text(p), padx=10, pady=4, font_size=8
        ).pack(side="left", padx=(0, 5))
        theme.make_button(
            row, "Open Folder", lambda p=path_text: self._open_path(p), padx=10, pady=4, font_size=8
        ).pack(side="left")

    # ── Settings view ───────────────────────────────────────────────────
    def _build_settings_view(self) -> None:
        outer = tk.Frame(self._content, bg=theme.BG)
        self._views["settings"] = outer

        canvas = tk.Canvas(outer, bg=theme.BG, highlightthickness=0, bd=0)
        sb = ttk.Scrollbar(outer, orient="vertical", command=canvas.yview)
        inner = tk.Frame(canvas, bg=theme.BG, padx=20, pady=16)

        inner.bind(
            "<Configure>",
            lambda _e: canvas.configure(scrollregion=canvas.bbox("all")),
        )
        win_id = canvas.create_window((0, 0), window=inner, anchor="nw")
        canvas.bind("<Configure>", lambda e: canvas.itemconfigure(win_id, width=e.width))
        canvas.configure(yscrollcommand=sb.set)
        canvas.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")

        tk.Label(
            inner,
            text="Settings & Download Engine",
            bg=theme.BG,
            fg=theme.TEXT,
            font=(theme.FONT_FAMILY, 13, "bold"),
        ).pack(anchor="w", pady=(0, 12))

        cfg = self._cfg_mgr.config
        gen = tk.Frame(
            inner, bg=theme.SURFACE, highlightthickness=1, highlightbackground=theme.BORDER, padx=14, pady=12
        )
        gen.pack(fill="x", pady=(0, 12))

        tk.Label(
            gen, text="Default Download Folder", bg=theme.SURFACE, fg=theme.MUTED, font=(theme.FONT_FAMILY, 8, "bold")
        ).pack(anchor="w")
        drow = tk.Frame(gen, bg=theme.SURFACE)
        drow.pack(fill="x", pady=(3, 10))
        self._set_dir_var = tk.StringVar(value=cfg.download_dir)
        tk.Entry(
            drow,
            textvariable=self._set_dir_var,
            bg=theme.SIDEBAR_BG,
            fg=theme.TEXT,
            insertbackground=theme.TEXT,
            relief="flat",
            highlightthickness=1,
            highlightbackground=theme.BORDER,
            font=(theme.FONT_FAMILY, 9),
        ).pack(side="left", fill="x", expand=True, ipady=5, padx=(0, 8))
        theme.make_button(drow, "Browse...", self._browse_default_dir, padx=10, pady=5).pack(side="left")

        grid = tk.Frame(gen, bg=theme.SURFACE)
        grid.pack(fill="x", pady=(0, 10))
        tk.Label(
            grid, text="Default Quality", bg=theme.SURFACE, fg=theme.MUTED, font=(theme.FONT_FAMILY, 8, "bold")
        ).grid(row=0, column=0, sticky="w", padx=(0, 16))
        tk.Label(
            grid,
            text="Max Concurrent Downloads",
            bg=theme.SURFACE,
            fg=theme.MUTED,
            font=(theme.FONT_FAMILY, 8, "bold"),
        ).grid(row=0, column=1, sticky="w")

        self._q_label_to_key = {lbl: k for k, lbl in QUALITY_PRESETS}
        self._q_key_to_label = dict(QUALITY_PRESETS)
        self._set_quality_var = tk.StringVar(
            value=self._q_key_to_label.get(cfg.default_quality, QUALITY_PRESETS[0][1])
        )
        ttk.Combobox(
            grid,
            textvariable=self._set_quality_var,
            values=[lbl for _, lbl in QUALITY_PRESETS],
            state="readonly",
            width=26,
        ).grid(row=1, column=0, sticky="w", pady=(3, 0), padx=(0, 16))

        self._set_conc_var = tk.StringVar(value=str(cfg.max_concurrent))
        ttk.Combobox(
            grid,
            textvariable=self._set_conc_var,
            values=[str(i) for i in range(1, 9)],
            state="readonly",
            width=10,
        ).grid(row=1, column=1, sticky="w", pady=(3, 0))

        self._set_clip_var = tk.BooleanVar(value=cfg.clipboard_monitor)
        self._set_tray_var = tk.BooleanVar(value=cfg.minimize_to_tray)
        self._set_dialog_var = tk.BooleanVar(value=cfg.auto_show_dialog)
        self._set_card_var = tk.BooleanVar(value=cfg.show_floating_card)
        self._set_startup_var = tk.BooleanVar(value=cfg.start_with_windows)

        ttk.Checkbutton(
            gen,
            text="Monitor clipboard for copied YouTube / direct video URLs (works with any browser)",
            variable=self._set_clip_var,
        ).pack(anchor="w", pady=2)
        ttk.Checkbutton(
            gen,
            text="Minimize to system tray when closing window (keep running in background)",
            variable=self._set_tray_var,
        ).pack(anchor="w", pady=2)
        ttk.Checkbutton(
            gen,
            text="Show floating 'Download Video' card when triggered from browser extension",
            variable=self._set_dialog_var,
        ).pack(anchor="w", pady=2)
        ttk.Checkbutton(
            gen,
            text="Show floating dark progress card in bottom-right corner during downloads",
            variable=self._set_card_var,
        ).pack(anchor="w", pady=2)
        ttk.Checkbutton(
            gen,
            text="Start MS Downloader silently in the background when Windows starts",
            variable=self._set_startup_var,
        ).pack(anchor="w", pady=2)

        save_row = tk.Frame(gen, bg=theme.SURFACE)
        save_row.pack(fill="x", pady=(10, 0))
        theme.make_button(
            save_row, "Save Settings", self._save_settings, variant="primary", padx=16, pady=6, bold=True
        ).pack(side="left")
        self._save_msg = tk.Label(save_row, text="", bg=theme.SURFACE, fg=theme.SUCCESS, font=(theme.FONT_FAMILY, 8))
        self._save_msg.pack(side="left", padx=12)

        # Engine card
        eng = tk.Frame(
            inner, bg=theme.SURFACE, highlightthickness=1, highlightbackground=theme.BORDER, padx=14, pady=12
        )
        eng.pack(fill="x", pady=(0, 12))
        tk.Label(
            eng,
            text="YouTube & Streaming Engines (yt-dlp & ffmpeg)",
            bg=theme.SURFACE,
            fg=theme.TEXT,
            font=(theme.FONT_FAMILY, 10, "bold"),
        ).pack(anchor="w", pady=(0, 4))
        tk.Label(
            eng,
            text="Direct video and music downloads (MP4, WebM, MP3, M4A, AAC, OGG, FLAC, WAV) work out of the box. yt-dlp & ffmpeg are bundled for streaming sites, HD merging, and MP3 conversion.",
            bg=theme.SURFACE,
            fg=theme.MUTED,
            wraplength=760,
            justify="left",
            font=(theme.FONT_FAMILY, 8),
        ).pack(anchor="w", pady=(0, 8))

        self._engine_status_lbl = tk.Label(
            eng, text="", bg=theme.SURFACE, fg=theme.TEXT_SOFT, justify="left", font=(theme.FONT_FAMILY, 9)
        )
        self._engine_status_lbl.pack(anchor="w", pady=(0, 10))

        ebtn = tk.Frame(eng, bg=theme.SURFACE)
        ebtn.pack(fill="x")
        yt_btn_text = "Update yt-dlp"
        self._btn_install_ytdlp = theme.make_button(
            ebtn, yt_btn_text, self._install_ytdlp, variant="success", padx=12, pady=6
        )
        self._btn_install_ytdlp.pack(side="left", padx=(0, 8))
        self._btn_install_ffmpeg = theme.make_button(
            ebtn, "Install ffmpeg (winget)", self._install_ffmpeg, padx=12, pady=6
        )
        self._btn_install_ffmpeg.pack(side="left", padx=(0, 8))
        theme.make_button(ebtn, "Recheck", self.refresh_status_pills, variant="ghost", padx=10, pady=6).pack(
            side="left"
        )

        self._engine_log_lbl = tk.Label(
            eng, text="", bg=theme.SURFACE, fg="#7DD3FC", wraplength=760, justify="left", font=(theme.FONT_FAMILY, 8)
        )
        self._engine_log_lbl.pack(anchor="w", pady=(8, 0))

        # GitHub Releases Updater card (Windows assets only)
        upd = tk.Frame(
            inner, bg=theme.SURFACE, highlightthickness=1, highlightbackground=theme.BORDER, padx=14, pady=12
        )
        upd.pack(fill="x", pady=(0, 12))
        tk.Label(
            upd,
            text=f"GitHub Updates (MS Downloader v{__version__} — Windows)",
            bg=theme.SURFACE,
            fg=theme.TEXT,
            font=(theme.FONT_FAMILY, 10, "bold"),
        ).pack(anchor="w", pady=(0, 3))
        tk.Label(
            upd,
            text="Check your GitHub Releases repository for newer Windows installers (.exe only — ignores Android .apk files) and verify SHA-256 digests when provided.",
            bg=theme.SURFACE,
            fg=theme.MUTED,
            wraplength=760,
            justify="left",
            font=(theme.FONT_FAMILY, 8),
        ).pack(anchor="w", pady=(0, 6))

        urow = tk.Frame(upd, bg=theme.SURFACE)
        urow.pack(fill="x", pady=(0, 6))
        tk.Label(
            urow, text="GitHub repo (owner/repo):", bg=theme.SURFACE, fg=theme.TEXT_SOFT, font=(theme.FONT_FAMILY, 8)
        ).pack(side="left", padx=(0, 8))
        self._set_repo_var = tk.StringVar(value=cfg.github_repo)
        tk.Entry(
            urow,
            textvariable=self._set_repo_var,
            bg=theme.SIDEBAR_BG,
            fg=theme.TEXT,
            insertbackground=theme.TEXT,
            relief="flat",
            highlightthickness=1,
            highlightbackground=theme.BORDER,
            font=("Consolas", 9),
        ).pack(side="left", fill="x", expand=True, ipady=4, padx=(0, 8))
        self._btn_check_update = theme.make_button(
            urow, "Check for Updates", self._check_github_update, variant="primary", padx=12, pady=5
        )
        self._btn_check_update.pack(side="left", padx=(0, 6))
        self._btn_install_update = theme.make_button(
            urow, "Download & Install", self._download_and_install_update, variant="success", padx=12, pady=5
        )
        self._pending_update = None

        self._update_status_lbl = tk.Label(
            upd,
            text="Enter your GitHub repo (e.g. yourname/ms-downloader) to enable direct GitHub updates.",
            bg=theme.SURFACE,
            fg=theme.MUTED,
            wraplength=760,
            justify="left",
            font=(theme.FONT_FAMILY, 8),
        )
        self._update_status_lbl.pack(anchor="w")

        # Usage notice
        note = tk.Frame(
            inner, bg=theme.SURFACE_ALT, highlightthickness=1, highlightbackground=theme.BORDER, padx=14, pady=10
        )
        note.pack(fill="x")
        tk.Label(
            note,
            text="Usage Notice: MS Downloader does not support DRM-protected, paid, private, or members-only videos and never reads browser cookies or passwords. Download only content you own or have permission to save, and respect copyright and site terms of service.",
            bg=theme.SURFACE_ALT,
            fg=theme.MUTED,
            wraplength=760,
            justify="left",
            font=(theme.FONT_FAMILY, 8),
        ).pack(anchor="w")

    # ── View switching & state refresh ──────────────────────────────────
    def show_section(self, key: str) -> None:
        self._active_section = key
        for nav_key, btn in self._nav_buttons.items():
            if nav_key == key:
                btn.configure(bg=theme.SURFACE, fg=theme.TEXT, font=(theme.FONT_FAMILY, 9, "bold"))
            else:
                btn.configure(bg=theme.SIDEBAR_BG, fg=theme.TEXT_SOFT, font=(theme.FONT_FAMILY, 9))

        for view in self._views.values():
            view.pack_forget()

        if key == "browsers":
            self._refresh_browser_list()
            self._views["browsers"].pack(fill="both", expand=True)
        elif key == "settings":
            self.refresh_status_pills()
            self._views["settings"].pack(fill="both", expand=True)
        else:
            headings = {
                "all": "All Downloads",
                "active": "Downloading & Queued",
                "completed": "Completed",
                "paused": "Paused / Failed",
            }
            self._downloads_heading.configure(text=headings.get(key, "Downloads"))
            self._views["downloads"].pack(fill="both", expand=True)
            self._render_downloads()

    def refresh_status_pills(self) -> None:
        cfg = self._cfg_mgr.config
        self._pill_bridge.configure(text=f"Bridge: {cfg.port}")
        if cfg.clipboard_monitor:
            self._pill_clip.configure(text="Clipboard: On", bg="#064E3B", fg="#6EE7B7")
        else:
            self._pill_clip.configure(text="Clipboard: Off", bg=theme.SURFACE, fg=theme.MUTED)

        engines = get_engine_status()
        if engines["ytdlp_available"]:
            self._pill_ytdlp.configure(text="yt-dlp: Ready", bg="#064E3B", fg="#6EE7B7")
        else:
            self._pill_ytdlp.configure(text="yt-dlp: Missing", bg="#78350F", fg="#FCD34D")

        if hasattr(self, "_engine_status_lbl"):
            yt_line = (
                f"yt-dlp: Ready (bundled / found at {engines['ytdlp_command']})"
                if engines["ytdlp_available"]
                else "yt-dlp: Not installed (click button below to install)"
            )
            ff_line = (
                f"ffmpeg: Ready (bundled / found at {engines['ffmpeg_path']})"
                if engines["ffmpeg_available"]
                else "ffmpeg: Not installed (optional — recommended for 1080p+ MP4 & MP3)"
            )
            self._engine_status_lbl.configure(text=f"{yt_line}\n{ff_line}")
        if hasattr(self, "_footer_right"):
            self._footer_right.configure(text=f"Folder: {cfg.download_dir}")

    def sync_downloads(self, items: list[DownloadItem]) -> None:
        self._items_cache = {item.id: item for item in items}
        self._render_downloads()

    def upsert_download(self, item: DownloadItem) -> None:
        self._items_cache[item.id] = item
        self._render_downloads()

    def _filtered_items(self) -> list[DownloadItem]:
        items = sorted(self._items_cache.values(), key=lambda x: x.created_at, reverse=True)
        sec = self._active_section
        if sec == "active":
            return [i for i in items if i.status in ACTIVE_STATUSES or i.status == DownloadStatus.QUEUED]
        if sec == "completed":
            return [i for i in items if i.status == DownloadStatus.COMPLETED]
        if sec == "paused":
            return [
                i
                for i in items
                if i.status in (DownloadStatus.PAUSED, DownloadStatus.FAILED, DownloadStatus.CANCELLED)
            ]
        return items

    def _render_downloads(self) -> None:
        all_items = list(self._items_cache.values())
        active_items = [i for i in all_items if i.status in ACTIVE_STATUSES]
        queued_count = sum(1 for i in all_items if i.status == DownloadStatus.QUEUED)
        total_speed = sum(i.speed for i in active_items)

        self._footer_left.configure(
            text=(
                f"Active: {len(active_items)}  ·  Queued: {queued_count}  ·  "
                f"Total: {len(all_items)}  ·  Speed: {format_speed(total_speed)}"
            )
        )

        done_count = sum(1 for i in all_items if i.status == DownloadStatus.COMPLETED)
        if hasattr(self, "_stat_labels"):
            self._stat_labels["active"].configure(text=str(len(active_items)))
            self._stat_labels["queued"].configure(text=str(queued_count))
            self._stat_labels["completed"].configure(text=str(done_count))
            self._stat_labels["speed"].configure(text=format_speed(total_speed))

        # Update sidebar badge counts
        counts = {
            "all": len(all_items),
            "active": len(active_items) + queued_count,
            "completed": sum(1 for i in all_items if i.status == DownloadStatus.COMPLETED),
            "paused": sum(
                1
                for i in all_items
                if i.status in (DownloadStatus.PAUSED, DownloadStatus.FAILED, DownloadStatus.CANCELLED)
            ),
        }
        base_labels = {
            "all": "All Downloads",
            "active": "Downloading",
            "completed": "Completed",
            "paused": "Paused / Failed",
        }
        for key, label in base_labels.items():
            cnt = counts[key]
            suffix = f"  ({cnt})" if cnt else ""
            self._nav_buttons[key].configure(text=f"  {label}{suffix}")

        selected = self._tree.selection()
        selected_id = selected[0] if selected else None

        existing = set(self._tree.get_children())
        visible = self._filtered_items()
        visible_ids = [i.id for i in visible]

        # Remove items no longer visible
        for iid in existing - set(visible_ids):
            self._tree.delete(iid)

        for idx, item in enumerate(visible):
            stripe = "even" if idx % 2 == 0 else "odd"
            tags: tuple[str, ...] = (stripe,)
            if item.status == DownloadStatus.COMPLETED:
                tags = (stripe, "completed")
            elif item.status == DownloadStatus.FAILED:
                tags = (stripe, "failed")
            elif item.status == DownloadStatus.PAUSED:
                tags = (stripe, "paused")

            status_txt = item.stage or _STATUS_TEXT.get(item.status, item.status.title())
            if item.status == DownloadStatus.FAILED and item.error:
                status_txt = f"Failed: {item.error[:28]}"

            size_txt = format_size_progress(
                item.downloaded_bytes,
                item.total_bytes,
                is_done=(item.status == DownloadStatus.COMPLETED),
            )
            prog_txt = f"{item.progress:.1f}%"
            values = (
                item.title or item.filename,
                item.quality_label,
                size_txt,
                prog_txt,
                format_speed(item.speed),
                format_eta(item.eta) if item.status in ACTIVE_STATUSES else "—",
                status_txt,
                item.source,
            )
            if self._tree.exists(item.id):
                self._tree.item(item.id, values=values, tags=tags)
                self._tree.move(item.id, "", idx)
            else:
                self._tree.insert("", idx, iid=item.id, values=values, tags=tags)

        if selected_id and self._tree.exists(selected_id):
            self._tree.selection_set(selected_id)

    # ── Selection & Context Menu Actions ────────────────────────────────
    def _selected_id(self) -> str | None:
        sel = self._tree.selection()
        return sel[0] if sel else None

    def _pause_selected(self) -> None:
        iid = self._selected_id()
        if iid:
            self._on_pause(iid)

    def _resume_selected(self) -> None:
        iid = self._selected_id()
        if iid:
            self._on_resume(iid)

    def _cancel_selected(self) -> None:
        iid = self._selected_id()
        if iid:
            self._on_cancel(iid)

    def _delete_selected(self, remove_file: bool) -> None:
        iid = self._selected_id()
        if not iid:
            return
        if remove_file:
            ok = messagebox.askyesno(
                "Delete File", "Remove this entry and delete the downloaded file from disk?", parent=self.root
            )
            if not ok:
                return
        self._on_delete(iid, remove_file)
        self._items_cache.pop(iid, None)
        self._render_downloads()

    def _copy_selected_url(self) -> None:
        iid = self._selected_id()
        item = self._items_cache.get(iid) if iid else None
        if item:
            self._copy_text(item.url)

    def _open_selected_file(self) -> None:
        iid = self._selected_id()
        item = self._items_cache.get(iid) if iid else None
        if item and item.filepath and Path(item.filepath).exists():
            self._open_path(item.filepath)

    def _open_selected_folder(self) -> None:
        iid = self._selected_id()
        item = self._items_cache.get(iid) if iid else None
        if not item:
            self._open_download_dir()
            return
        if item.filepath and Path(item.filepath).exists():
            if os.name == "nt":
                subprocess.Popen(["explorer", "/select,", item.filepath])
                return
        self._open_path(item.save_dir or self._cfg_mgr.config.download_dir)

    def _open_download_dir(self) -> None:
        target = Path(self._cfg_mgr.config.download_dir)
        target.mkdir(parents=True, exist_ok=True)
        self._open_path(str(target))

    def _show_context_menu(self, event: tk.Event) -> None:
        row = self._tree.identify_row(event.y)
        if row:
            self._tree.selection_set(row)
            self._ctx_menu.tk_popup(event.x_root, event.y_root)

    # ── Browser Setup Actions ───────────────────────────────────────────
    def _refresh_browser_list(self) -> None:
        for child in self._browser_rows_frame.winfo_children():
            child.destroy()

        browsers = detect_browsers()
        for info in browsers:
            row = tk.Frame(self._browser_rows_frame, bg=theme.SURFACE_ALT, padx=10, pady=6)
            row.pack(fill="x", pady=2)
            tk.Label(
                row,
                text=info["name"],
                bg=theme.SURFACE_ALT,
                fg=theme.TEXT,
                width=22,
                anchor="w",
                font=(theme.FONT_FAMILY, 9, "bold"),
            ).pack(side="left")

            inst_txt = "Installed" if info["installed"] else "Not detected"
            inst_fg = theme.SUCCESS if info["installed"] else theme.MUTED
            tk.Label(
                row, text=inst_txt, bg=theme.SURFACE_ALT, fg=inst_fg, width=14, anchor="w", font=(theme.FONT_FAMILY, 8)
            ).pack(side="left")

            reg_txt = "Host Registered" if info["registered"] else "Not registered"
            reg_fg = "#7DD3FC" if info["registered"] else theme.WARNING
            tk.Label(
                row, text=reg_txt, bg=theme.SURFACE_ALT, fg=reg_fg, width=16, anchor="w", font=(theme.FONT_FAMILY, 8)
            ).pack(side="left")

            url_hint = info["extensions_url"]
            if info["installed"]:
                theme.make_button(
                    row,
                    "Install Extension",
                    lambda b=info: self._guide_install_browser(b),
                    variant="primary",
                    padx=10,
                    pady=3,
                    font_size=8,
                ).pack(side="right", padx=(6, 0))
            theme.make_button(
                row,
                f"Copy {url_hint}",
                lambda u=url_hint: self._copy_text(u),
                variant="ghost",
                padx=8,
                pady=3,
                font_size=8,
            ).pack(side="right")

        ids = self._cfg_mgr.config.chromium_extension_ids
        if ids:
            self._saved_ids_label.configure(
                text=f"Built-in permanent ID auto-registered + custom IDs: {', '.join(ids)}"
            )
        else:
            from msdownloader import __chromium_ext_id__

            self._saved_ids_label.configure(
                text=f"Auto-paired! Built-in permanent Chromium ID ({__chromium_ext_id__}) & Firefox ID are always registered."
            )

    def _guide_install_browser(self, info: dict) -> None:
        ext_dir = str(get_firefox_extension_dir() if info["is_firefox"] else get_chromium_extension_dir())
        if info["is_firefox"]:
            clip_target = str(Path(ext_dir) / "manifest.json")
            steps = "Copied manifest.json path → click 'Load Temporary Add-on' and press Ctrl+V."
        else:
            clip_target = ext_dir
            steps = "Copied extension folder path → turn on Developer mode → click 'Load unpacked' and press Ctrl+V."
        self._copy_text(clip_target)
        ok, msg = open_browser_extensions_page(info["id"])
        self._browser_status_msg.configure(
            text=f"{msg} {steps}" if ok else msg,
            fg=theme.SUCCESS if ok else theme.DANGER,
        )

    def _open_all_installed_browsers(self) -> None:
        ext_dir = str(get_chromium_extension_dir())
        self._copy_text(ext_dir)
        opened: list[str] = []
        for info in detect_browsers():
            if info["installed"]:
                ok, _ = open_browser_extensions_page(info["id"])
                if ok:
                    opened.append(info["name"])
        if opened:
            self._open_path(ext_dir)
            self._browser_status_msg.configure(
                text=(
                    f"Opened extensions page in: {', '.join(opened)}. "
                    "Chromium folder path copied! In each browser: enable Developer mode → Load unpacked → paste (Ctrl+V)."
                ),
                fg=theme.SUCCESS,
            )
        else:
            self._browser_status_msg.configure(
                text="No supported browsers were detected on this PC.", fg=theme.WARNING
            )

    def _register_browsers(self) -> None:
        try:
            res = register_native_hosts(self._cfg_mgr)
            self._browser_status_msg.configure(
                text=f"Registered native messaging host for {len(res['registered_browsers'])} browsers.",
                fg=theme.SUCCESS,
            )
            self._refresh_browser_list()
        except Exception as exc:
            self._browser_status_msg.configure(text=f"Registration error: {exc}", fg=theme.DANGER)

    def _unregister_browsers(self) -> None:
        removed = unregister_native_hosts()
        self._browser_status_msg.configure(
            text=f"Removed {len(removed)} browser host registration(s).", fg=theme.WARNING
        )
        self._refresh_browser_list()

    def _add_extension_id(self) -> None:
        raw = self._ext_id_var.get().strip().lower()
        if not re.fullmatch(r"[a-p]{32}", raw):
            self._browser_status_msg.configure(
                text="Invalid Chromium Extension ID (must be 32 letters a–p).", fg=theme.DANGER
            )
            return
        ids = list(self._cfg_mgr.config.chromium_extension_ids)
        if raw not in ids:
            ids.append(raw)
        self._cfg_mgr.update(chromium_extension_ids=ids)
        self._ext_id_var.set("")
        self._register_browsers()

    def _clear_extension_ids(self) -> None:
        self._cfg_mgr.update(chromium_extension_ids=[])
        self._register_browsers()

    def _masked_token(self) -> str:
        tok = self._cfg_mgr.config.auth_token
        return tok if self._token_visible else ("•" * min(32, len(tok)))

    def _toggle_token_visibility(self) -> None:
        self._token_visible = not self._token_visible
        self._token_var.set(self._masked_token())

    def _copy_token(self) -> None:
        self._copy_text(self._cfg_mgr.config.auth_token)
        self._browser_status_msg.configure(text="Pairing token copied to clipboard.", fg=theme.SUCCESS)

    def _regen_token(self) -> None:
        self._cfg_mgr.regenerate_token()
        self._token_var.set(self._masked_token())
        self._browser_status_msg.configure(
            text="Generated new token. Re-save it in any extension using manual loopback pairing.",
            fg=theme.WARNING,
        )

    # ── Settings Actions ────────────────────────────────────────────────
    def _browse_default_dir(self) -> None:
        chosen = filedialog.askdirectory(initialdir=self._set_dir_var.get() or str(Path.home()))
        if chosen:
            self._set_dir_var.set(chosen)

    def _toggle_clipboard_quick(self) -> None:
        new_val = not self._cfg_mgr.config.clipboard_monitor
        self._cfg_mgr.update(clipboard_monitor=new_val)
        self._set_clip_var.set(new_val)
        self._on_clipboard_toggle(new_val)
        self.refresh_status_pills()

    def _save_settings(self) -> None:
        folder = self._set_dir_var.get().strip()
        if folder:
            Path(folder).mkdir(parents=True, exist_ok=True)
        q_key = self._q_label_to_key.get(self._set_quality_var.get(), "best_mp4")
        conc = int(self._set_conc_var.get() or "3")
        clip = bool(self._set_clip_var.get())
        tray = bool(self._set_tray_var.get())
        dialog = bool(self._set_dialog_var.get())
        card = bool(self._set_card_var.get())
        startup = bool(self._set_startup_var.get())
        repo = self._set_repo_var.get().strip() if hasattr(self, "_set_repo_var") else self._cfg_mgr.config.github_repo

        self._cfg_mgr.update(
            download_dir=folder,
            default_quality=q_key,
            max_concurrent=conc,
            clipboard_monitor=clip,
            minimize_to_tray=tray,
            auto_show_dialog=dialog,
            show_floating_card=card,
            start_with_windows=startup,
            github_repo=repo,
        )
        self._on_clipboard_toggle(clip)
        set_windows_startup(startup)
        self.refresh_status_pills()
        self._save_msg.configure(text="Settings saved ✓")
        self.root.after(2600, lambda: self._save_msg.winfo_exists() and self._save_msg.configure(text=""))

    def _install_ytdlp(self) -> None:
        if self._engine_busy:
            return
        self._engine_busy = True
        self._btn_install_ytdlp.configure(state="disabled")
        self._engine_log_lbl.configure(text="Installing / updating yt-dlp via pip...", fg="#7DD3FC")

        def _worker() -> None:
            from msdownloader.config import find_ytdlp_command

            existing_yt = find_ytdlp_command()
            if existing_yt and len(existing_yt) == 1 and existing_yt[0].lower().endswith("yt-dlp.exe"):
                cmd = [existing_yt[0], "-U"]
            elif getattr(sys, "frozen", False):
                import shutil

                if shutil.which("winget"):
                    cmd = [
                        "winget",
                        "install",
                        "--id",
                        "yt-dlp.yt-dlp",
                        "-e",
                        "--accept-source-agreements",
                        "--accept-package-agreements",
                    ]
                elif shutil.which("python"):
                    cmd = ["python", "-m", "pip", "install", "-U", "yt-dlp"]
                elif shutil.which("py"):
                    cmd = ["py", "-3", "-m", "pip", "install", "-U", "yt-dlp"]
                else:
                    self.root.after(
                        0,
                        lambda: self._finish_engine_job(
                            False,
                            "Neither winget nor Python was found. Download yt-dlp.exe from GitHub into %APPDATA%\\MSDownloader\\bin.",
                        ),
                    )
                    return
            else:
                cmd = [sys.executable, "-m", "pip", "install", "-U", "yt-dlp"]
            try:
                proc = subprocess.run(
                    cmd,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=180,
                    creationflags=CREATE_NO_WINDOW,
                )
                ok = proc.returncode == 0
                summary = (
                    "yt-dlp installed / updated successfully! (Restart MS Downloader if PATH changed.)"
                    if ok
                    else (proc.stderr or proc.stdout or "Installer exited with an error.").strip().splitlines()[-1][:220]
                )
            except Exception as exc:
                ok = False
                summary = f"Failed to install yt-dlp: {exc}"
            self.root.after(0, lambda: self._finish_engine_job(ok, summary))

        threading.Thread(target=_worker, daemon=True).start()

    def _install_ffmpeg(self) -> None:
        if self._engine_busy:
            return
        self._engine_busy = True
        self._btn_install_ffmpeg.configure(state="disabled")
        self._engine_log_lbl.configure(text="Installing ffmpeg via winget...", fg="#7DD3FC")

        def _worker() -> None:
            cmd = [
                "winget",
                "install",
                "--id",
                "Gyan.FFmpeg",
                "-e",
                "--accept-source-agreements",
                "--accept-package-agreements",
            ]
            try:
                proc = subprocess.run(
                    cmd,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=300,
                    creationflags=CREATE_NO_WINDOW,
                )
                ok = proc.returncode == 0
                summary = (
                    "ffmpeg installed! Restart MS Downloader if PATH has not refreshed yet."
                    if ok
                    else (proc.stderr or proc.stdout or "winget exited with an error.").strip().splitlines()[-1][:220]
                )
            except Exception as exc:
                ok = False
                summary = f"Could not run winget: {exc}"
            self.root.after(0, lambda: self._finish_engine_job(ok, summary))

        threading.Thread(target=_worker, daemon=True).start()

    def _finish_engine_job(self, ok: bool, summary: str) -> None:
        self._engine_busy = False
        self._btn_install_ytdlp.configure(state="normal")
        self._btn_install_ffmpeg.configure(state="normal")
        self._engine_log_lbl.configure(text=summary, fg=theme.SUCCESS if ok else theme.DANGER)
        self.refresh_status_pills()

    # ── GitHub Releases Updater Actions ─────────────────────────────────
    def _check_github_update(self) -> None:
        repo = self._set_repo_var.get().strip()
        self._cfg_mgr.update(github_repo=repo)
        self._pending_update = None
        self._btn_install_update.pack_forget()
        self._btn_check_update.configure(state="disabled")
        self._update_status_lbl.configure(text="Checking GitHub Releases...", fg="#7DD3FC")

        def _worker() -> None:
            from msdownloader.updater import check_for_windows_update

            info = check_for_windows_update(repo, current_version=__version__)
            self.root.after(0, lambda: self._on_update_checked(info))

        threading.Thread(target=_worker, daemon=True).start()

    def _on_update_checked(self, info) -> None:
        self._btn_check_update.configure(state="normal")
        if info.error:
            self._update_status_lbl.configure(text=info.error, fg=theme.WARNING)
            return
        if info.available:
            self._pending_update = info
            digest_note = " · SHA-256 verified" if info.expected_sha256 else ""
            self._update_status_lbl.configure(
                text=f"Update available: {info.latest_version} ({info.asset_name}){digest_note}",
                fg=theme.SUCCESS,
            )
            self._btn_install_update.pack(side="left")
        else:
            self._update_status_lbl.configure(
                text=f"You're up to date! (Current: v{__version__}, Latest: {info.latest_version or __version__})",
                fg=theme.SUCCESS,
            )

    def _download_and_install_update(self) -> None:
        info = self._pending_update
        if not info:
            return
        if not messagebox.askyesno(
            "Install Update",
            f"Download and launch {info.asset_name} ({info.latest_version}) from GitHub Releases?",
            parent=self.root,
        ):
            return
        self._btn_install_update.configure(state="disabled")
        self._btn_check_update.configure(state="disabled")
        self._update_status_lbl.configure(text=f"Downloading {info.asset_name}...", fg="#7DD3FC")

        def _worker() -> None:
            from msdownloader.updater import download_windows_update

            try:
                def _prog(done: int, total: int | None) -> None:
                    if total and total > 0:
                        pct = (done / total) * 100.0
                        msg = f"Downloading {info.asset_name}: {pct:.1f}%"
                    else:
                        msg = f"Downloading {info.asset_name}: {done // 1024} KB"
                    self.root.after(0, lambda m=msg: self._update_status_lbl.configure(text=m))

                exe_path = download_windows_update(info, on_progress=_prog)
                self.root.after(0, lambda p=exe_path: self._launch_downloaded_update(p))
            except Exception as exc:
                self.root.after(0, lambda e=exc: self._on_update_download_failed(e))

        threading.Thread(target=_worker, daemon=True).start()

    def _launch_downloaded_update(self, exe_path: Path) -> None:
        self._update_status_lbl.configure(
            text=f"Verified & downloaded {exe_path.name}. Launching installer...",
            fg=theme.SUCCESS,
        )
        try:
            subprocess.Popen([str(exe_path)], creationflags=CREATE_NO_WINDOW)
        except OSError as exc:
            self._on_update_download_failed(exc)
            return
        self._btn_check_update.configure(state="normal")
        self._btn_install_update.configure(state="normal")

    def _on_update_download_failed(self, exc: Exception) -> None:
        self._btn_check_update.configure(state="normal")
        self._btn_install_update.configure(state="normal")
        self._update_status_lbl.configure(text=f"Update failed: {exc}", fg=theme.DANGER)

    # ── Utility helpers ─────────────────────────────────────────────────
    def _copy_text(self, value: str) -> None:
        self.root.clipboard_clear()
        self.root.clipboard_append(value)
        self.root.update_idletasks()

    def _open_path(self, path: str) -> None:
        try:
            if os.name == "nt":
                os.startfile(path)  # type: ignore[attr-defined]
            elif sys.platform == "darwin":
                subprocess.Popen(["open", path])
            else:
                subprocess.Popen(["xdg-open", path])
        except OSError:
            pass
