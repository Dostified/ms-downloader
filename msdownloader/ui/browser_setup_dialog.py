"""First-run floating dark card guiding users to install the extension for Chrome / all browsers."""

from __future__ import annotations

import os
import re
import subprocess
import sys
import tkinter as tk
from typing import Callable

from msdownloader import __app_name__
from msdownloader.browser_setup import (
    detect_browsers,
    get_chromium_extension_dir,
    get_firefox_extension_dir,
    open_browser_extensions_page,
    register_native_hosts,
)
from msdownloader.config import ConfigManager, get_config_dir
from msdownloader.ui import theme


class BrowserSetupDialog(tk.Toplevel):
    """Floating dark card popup to guide extension installation on selected browsers."""

    def __init__(
        self,
        master: tk.Misc,
        config_manager: ConfigManager,
        *,
        on_done: Callable[[], None] | None = None,
        on_close: Callable[[], None] | None = None,
    ) -> None:
        super().__init__(master)
        self._cfg_mgr = config_manager
        self._on_done = on_done
        self._on_close = on_close
        self._closed = False
        self._browsers = detect_browsers()
        self._installed = [b for b in self._browsers if b["installed"]]
        self._vars: dict[str, tk.BooleanVar] = {}

        self.title(f"{__app_name__} — Install Browser Extension")
        self.configure(bg=theme.ACCENT_GLOW)
        self.resizable(True, False)
        self.protocol("WM_DELETE_WINDOW", self._dismiss)
        self.bind("<Escape>", lambda _e: self._dismiss())

        ico_path = get_config_dir() / "msdownloader.ico"
        if ico_path.exists():
            try:
                self.iconbitmap(str(ico_path))
            except tk.TclError:
                pass

        self._dont_show_var = tk.BooleanVar(value=self._cfg_mgr.config.extension_setup_dismissed)
        self._ext_id_var = tk.StringVar()
        self._status_var = tk.StringVar(
            value="Select your browser(s) above and click Install to begin."
        )

        self._build_ui()
        self._update_install_button_label()
        self._fit_and_center()

        self.lift()
        self.attributes("-topmost", True)
        self.after(280, lambda: self.winfo_exists() and self.attributes("-topmost", False))
        self.focus_force()

    def focus_existing(self) -> None:
        if self.winfo_exists():
            self.deiconify()
            self.lift()
            self.attributes("-topmost", True)
            self.after(220, lambda: self.winfo_exists() and self.attributes("-topmost", False))
            self.focus_force()

    def _fit_and_center(self) -> None:
        self.update_idletasks()
        sw = self.winfo_screenwidth()
        sh = self.winfo_screenheight()
        target_w = min(sw - 48, max(650, self.winfo_reqwidth() + 22))
        target_h = min(sh - 80, max(480, self.winfo_reqheight() + 14))
        self.minsize(600, target_h)
        x = max(0, (sw - target_w) // 2)
        y = max(0, (sh - target_h) // 3)
        self.geometry(f"{target_w}x{target_h}+{x}+{y}")

    def _build_ui(self) -> None:
        shell = tk.Frame(self, bg=theme.BG, padx=18, pady=14)
        shell.pack(fill="both", expand=True, padx=1, pady=1)

        # Header card
        hdr = tk.Frame(
            shell,
            bg=theme.SIDEBAR_BG,
            padx=14,
            pady=10,
            highlightthickness=1,
            highlightbackground=theme.BORDER,
        )
        hdr.pack(fill="x", pady=(0, 9))
        tk.Label(
            hdr,
            text="↓  Install Extension for Chrome / All Browsers",
            bg=theme.SIDEBAR_BG,
            fg=theme.TEXT,
            font=(theme.FONT_FAMILY, 13, "bold"),
        ).pack(anchor="w")
        tk.Label(
            hdr,
            text="Choose which browser(s) you want to connect. Modern browsers require one quick confirmation click to enable local extensions.",
            bg=theme.SIDEBAR_BG,
            fg=theme.MUTED,
            wraplength=590,
            justify="left",
            font=(theme.FONT_FAMILY, 8),
        ).pack(anchor="w", pady=(3, 0))

        # Pack footer FIRST so action buttons are always visible at every DPI
        footer = tk.Frame(shell, bg=theme.BG, pady=4)
        footer.pack(fill="x", side="bottom", pady=(10, 0))

        tk.Checkbutton(
            footer,
            text="Don't show again",
            variable=self._dont_show_var,
            bg=theme.BG,
            fg=theme.MUTED,
            selectcolor=theme.SIDEBAR_BG,
            activebackground=theme.BG,
            activeforeground=theme.TEXT,
            font=(theme.FONT_FAMILY, 8),
        ).pack(side="left")

        self._btn_install = theme.make_button(
            footer,
            "Install for Selected Browsers",
            self._install_selected,
            variant="primary",
            padx=18,
            pady=8,
            bold=True,
        )
        self._btn_install.pack(side="right", padx=(8, 0))

        theme.make_button(
            footer,
            "Open Folder",
            self._open_extension_folder,
            variant="secondary",
            padx=12,
            pady=8,
        ).pack(side="right", padx=(8, 0))

        theme.make_button(
            footer,
            "Later",
            self._dismiss,
            variant="ghost",
            padx=12,
            pady=8,
        ).pack(side="right")

        tk.Frame(shell, bg=theme.BORDER, height=1).pack(fill="x", side="bottom", pady=(10, 0))

        # Browser selection card
        b_card = tk.Frame(
            shell,
            bg=theme.SURFACE,
            highlightthickness=1,
            highlightbackground=theme.BORDER,
            padx=14,
            pady=11,
        )
        b_card.pack(fill="x", pady=(0, 10))

        b_head = tk.Frame(b_card, bg=theme.SURFACE)
        b_head.pack(fill="x", pady=(0, 6))
        tk.Label(
            b_head,
            text="1. SELECT BROWSER(S)",
            bg=theme.SURFACE,
            fg=theme.MUTED,
            font=(theme.FONT_FAMILY, 8, "bold"),
        ).pack(side="left")

        theme.make_button(
            b_head, "Select All", self._select_all, variant="ghost", padx=8, pady=2, font_size=8
        ).pack(side="right", padx=(4, 0))
        theme.make_button(
            b_head, "Chrome Only", self._select_chrome_only, variant="ghost", padx=8, pady=2, font_size=8
        ).pack(side="right", padx=(4, 0))

        if self._installed:
            for b in self._installed:
                var = tk.BooleanVar(value=True)
                var.trace_add("write", lambda *_a: self._update_install_button_label())
                self._vars[b["id"]] = var

                row = tk.Frame(b_card, bg=theme.SURFACE_ALT, padx=10, pady=3)
                row.pack(fill="x", pady=1)
                tk.Checkbutton(
                    row,
                    text=b["name"],
                    variable=var,
                    bg=theme.SURFACE_ALT,
                    fg=theme.TEXT,
                    selectcolor=theme.SIDEBAR_BG,
                    activebackground=theme.SURFACE_ALT,
                    activeforeground=theme.TEXT,
                    font=(theme.FONT_FAMILY, 9, "bold"),
                ).pack(side="left")

                status_tag = "Host Registered" if b["registered"] else "Will Register"
                status_fg = theme.SUCCESS if b["registered"] else theme.WARNING
                tk.Label(
                    row,
                    text=status_tag,
                    bg=theme.SURFACE_ALT,
                    fg=status_fg,
                    font=(theme.FONT_FAMILY, 8),
                ).pack(side="left", padx=(10, 0))

                theme.make_button(
                    row,
                    "Install",
                    lambda info=b: self._install_single(info),
                    variant="secondary",
                    padx=9,
                    pady=2,
                    font_size=8,
                ).pack(side="right")
        else:
            tk.Label(
                b_card,
                text="No supported browsers were auto-detected. Click Open Folder below to load the extension manually.",
                bg=theme.SURFACE,
                fg=theme.WARNING,
                font=(theme.FONT_FAMILY, 8),
                wraplength=580,
                justify="left",
            ).pack(anchor="w")

        # Instructions card
        inst = tk.Frame(
            shell,
            bg=theme.SURFACE,
            highlightthickness=1,
            highlightbackground=theme.BORDER,
            padx=14,
            pady=10,
        )
        inst.pack(fill="x", pady=(0, 10))
        tk.Label(
            inst,
            text="2. QUICK STEPS AFTER CLICKING INSTALL",
            bg=theme.SURFACE,
            fg=theme.MUTED,
            font=(theme.FONT_FAMILY, 8, "bold"),
        ).pack(anchor="w", pady=(0, 4))

        steps_text = (
            "• Chrome / Edge / Brave / Opera / Vivaldi: Turn ON Developer mode → click Load unpacked → press Ctrl + V → Select Folder.\n"
            "• Firefox: Click Install next to Firefox (copies manifest.json) → click Load Temporary Add-on… → press Ctrl + V.\n"
            "• Pairing is AUTOMATIC thanks to MS Downloader's permanent built-in Extension ID — just reload the extension once if upgrading."
        )
        tk.Label(
            inst,
            text=steps_text,
            bg=theme.SURFACE,
            fg=theme.TEXT_SOFT,
            justify="left",
            wraplength=590,
            font=(theme.FONT_FAMILY, 8),
        ).pack(anchor="w")

        # Extension ID pairing card
        pair = tk.Frame(
            shell,
            bg=theme.SURFACE,
            highlightthickness=1,
            highlightbackground=theme.BORDER,
            padx=14,
            pady=10,
        )
        pair.pack(fill="x", pady=(0, 8))
        tk.Label(
            pair,
            text="3. OPTIONAL: CUSTOM EXTENSION ID (BUILT-IN ID PAIRS AUTOMATICALLY)",
            bg=theme.SURFACE,
            fg=theme.MUTED,
            font=(theme.FONT_FAMILY, 8, "bold"),
        ).pack(anchor="w", pady=(0, 5))

        prow = tk.Frame(pair, bg=theme.SURFACE)
        prow.pack(fill="x")
        tk.Entry(
            prow,
            textvariable=self._ext_id_var,
            bg=theme.SIDEBAR_BG,
            fg=theme.TEXT,
            insertbackground=theme.TEXT,
            relief="flat",
            highlightthickness=1,
            highlightbackground=theme.BORDER,
            highlightcolor=theme.ACCENT_GLOW,
            font=("Consolas", 9),
        ).pack(side="left", fill="x", expand=True, ipady=5, padx=(0, 8))
        theme.make_button(
            prow,
            "Pair & Finish",
            self._pair_and_finish,
            variant="success",
            padx=12,
            pady=5,
            bold=True,
        ).pack(side="right")

        self._status_lbl = tk.Label(
            shell,
            textvariable=self._status_var,
            bg=theme.BG,
            fg="#7DD3FC",
            justify="left",
            wraplength=600,
            font=(theme.FONT_FAMILY, 8),
        )
        self._status_lbl.pack(anchor="w", pady=(2, 0))

    def _selected_browsers(self) -> list[dict]:
        return [b for b in self._installed if self._vars.get(b["id"]) and self._vars[b["id"]].get()]

    def _update_install_button_label(self) -> None:
        if not hasattr(self, "_btn_install"):
            return
        sel = self._selected_browsers()
        if not sel:
            self._btn_install.configure(text="Select a Browser", state="disabled")
        elif len(sel) == 1:
            short = sel[0]["name"].replace("Google ", "").replace("Microsoft ", "").replace("Mozilla ", "")
            self._btn_install.configure(text=f"Install for {short}", state="normal")
        elif len(sel) == len(self._installed):
            self._btn_install.configure(text=f"Install for All Browsers ({len(sel)})", state="normal")
        else:
            self._btn_install.configure(text=f"Install for Selected ({len(sel)})", state="normal")

    def _select_all(self) -> None:
        for var in self._vars.values():
            var.set(True)

    def _select_chrome_only(self) -> None:
        has_chrome = "chrome" in self._vars
        for bid, var in self._vars.items():
            var.set(bid == "chrome" if has_chrome else False)

    def _copy_text(self, value: str) -> None:
        self.clipboard_clear()
        self.clipboard_append(value)
        self.update_idletasks()

    def _open_extension_folder(self) -> None:
        target = str(get_chromium_extension_dir())
        try:
            if os.name == "nt":
                os.startfile(target)  # type: ignore[attr-defined]
            elif sys.platform == "darwin":
                subprocess.Popen(["open", target])
            else:
                subprocess.Popen(["xdg-open", target])
        except OSError:
            pass
        self._copy_text(target)
        self._status_lbl.configure(fg=theme.SUCCESS)
        self._status_var.set(f"Opened folder and copied path: {target}")

    def _install_single(self, info: dict) -> None:
        try:
            register_native_hosts(self._cfg_mgr)
        except Exception:
            pass

        if info["is_firefox"]:
            clip_target = str(get_firefox_extension_dir() / "manifest.json")
            hint = "Copied Firefox manifest.json path → click 'Load Temporary Add-on…' and press Ctrl+V."
        else:
            clip_target = str(get_chromium_extension_dir())
            hint = "Copied extension folder path → turn ON Developer mode → click 'Load unpacked' → press Ctrl+V."
        self._copy_text(clip_target)
        ok, msg = open_browser_extensions_page(info["id"])
        self._status_lbl.configure(fg=theme.SUCCESS if ok else theme.DANGER)
        self._status_var.set(f"{msg} {hint}" if ok else msg)
        if self._on_done:
            self._on_done()

    def _install_selected(self) -> None:
        selected = self._selected_browsers()
        if not selected:
            return
        try:
            register_native_hosts(self._cfg_mgr)
        except Exception as exc:
            self._status_lbl.configure(fg=theme.DANGER)
            self._status_var.set(f"Could not register Native Messaging host: {exc}")
            return

        has_chromium = any(not b["is_firefox"] for b in selected)
        clip_target = (
            str(get_chromium_extension_dir())
            if has_chromium
            else str(get_firefox_extension_dir() / "manifest.json")
        )
        self._copy_text(clip_target)

        opened: list[str] = []
        for b in selected:
            ok, _ = open_browser_extensions_page(b["id"])
            if ok:
                opened.append(b["name"])

        if opened:
            self._status_lbl.configure(fg=theme.SUCCESS)
            extra = (
                "Turn ON Developer mode → Load unpacked → press Ctrl+V (for Firefox, click Install next to Firefox to copy manifest.json)."
                if has_chromium
                else "Click 'Load Temporary Add-on…' and press Ctrl+V."
            )
            self._status_var.set(
                f"Registered host & opened: {', '.join(opened)}. Path copied! {extra}"
            )
        else:
            self._status_lbl.configure(fg=theme.WARNING)
            self._status_var.set("Host registered, but could not launch the selected browser(s).")

        if self._on_done:
            self._on_done()

    def _pair_and_finish(self) -> None:
        raw = self._ext_id_var.get().strip().lower()
        if not re.fullmatch(r"[a-p]{32}", raw):
            self._status_lbl.configure(fg=theme.DANGER)
            self._status_var.set("Invalid Chromium Extension ID — copy all 32 letters (a–p) from the extension popup.")
            return
        ids = list(self._cfg_mgr.config.chromium_extension_ids)
        if raw not in ids:
            ids.append(raw)
        self._cfg_mgr.update(chromium_extension_ids=ids, extension_setup_dismissed=True)
        try:
            register_native_hosts(self._cfg_mgr)
        except Exception as exc:
            self._status_lbl.configure(fg=theme.DANGER)
            self._status_var.set(f"Saved ID, but failed to register host: {exc}")
            return
        if self._on_done:
            self._on_done()
        self._finish_close()

    def _dismiss(self) -> None:
        if self._dont_show_var.get():
            self._cfg_mgr.update(extension_setup_dismissed=True)
        self._finish_close()

    def _finish_close(self) -> None:
        if self._closed:
            return
        self._closed = True
        if self._on_close:
            self._on_close()
        self.destroy()
