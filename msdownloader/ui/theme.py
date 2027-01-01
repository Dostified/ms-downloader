"""Modern dark-slate theme palette and ttk styling helpers."""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk

BG = "#0F172A"
SIDEBAR_BG = "#0B1120"
SURFACE = "#1E293B"
SURFACE_ALT = "#162032"
SURFACE_HOVER = "#263449"
BORDER = "#334155"
TEXT = "#F8FAFC"
TEXT_SOFT = "#CBD5E1"
MUTED = "#94A3B8"
ACCENT = "#0EA5E9"
ACCENT_GLOW = "#38BDF8"
ACCENT_HOVER = "#0284C7"
SUCCESS = "#10B981"
WARNING = "#F59E0B"
DANGER = "#EF4444"
PROGRESS_BG = "#0B1120"

FONT_FAMILY = "Segoe UI"


def configure_styles(root: tk.Tk) -> ttk.Style:
    """Apply cohesive dark-slate styles across ttk widgets."""
    root.configure(bg=BG)
    style = ttk.Style(root)
    style.theme_use("clam")

    style.configure(".", background=BG, foreground=TEXT, font=(FONT_FAMILY, 9))
    style.configure("TFrame", background=BG)
    style.configure("Surface.TFrame", background=SURFACE)
    style.configure("TLabel", background=BG, foreground=TEXT, font=(FONT_FAMILY, 9))
    style.configure("Surface.TLabel", background=SURFACE, foreground=TEXT, font=(FONT_FAMILY, 9))
    style.configure("Muted.TLabel", background=BG, foreground=MUTED, font=(FONT_FAMILY, 9))
    style.configure("SurfaceMuted.TLabel", background=SURFACE, foreground=MUTED, font=(FONT_FAMILY, 9))

    style.configure(
        "Treeview",
        background=SURFACE,
        foreground=TEXT,
        fieldbackground=SURFACE,
        borderwidth=0,
        rowheight=32,
        font=(FONT_FAMILY, 9),
    )
    style.map(
        "Treeview",
        background=[("selected", "#0C4A6E")],
        foreground=[("selected", "#F8FAFC")],
    )
    style.configure(
        "Treeview.Heading",
        background=SIDEBAR_BG,
        foreground=TEXT_SOFT,
        borderwidth=0,
        relief="flat",
        padding=(8, 7),
        font=(FONT_FAMILY, 9, "bold"),
    )
    style.map(
        "Treeview.Heading",
        background=[("active", SURFACE_HOVER)],
        foreground=[("active", TEXT)],
    )

    style.configure(
        "TCombobox",
        fieldbackground=SIDEBAR_BG,
        background=SURFACE_HOVER,
        foreground=TEXT,
        arrowcolor=TEXT_SOFT,
        bordercolor=BORDER,
        padding=4,
    )
    style.map(
        "TCombobox",
        fieldbackground=[("readonly", SIDEBAR_BG)],
        foreground=[("readonly", TEXT)],
        selectbackground=[("readonly", ACCENT)],
        selectforeground=[("readonly", TEXT)],
    )
    # Keep dropdown popout list readable on dark background
    root.option_add("*TCombobox*Listbox.background", SURFACE)
    root.option_add("*TCombobox*Listbox.foreground", TEXT)
    root.option_add("*TCombobox*Listbox.selectBackground", ACCENT)
    root.option_add("*TCombobox*Listbox.selectForeground", "#FFFFFF")

    style.configure(
        "TCheckbutton",
        background=SURFACE,
        foreground=TEXT,
        font=(FONT_FAMILY, 9),
    )
    style.map(
        "TCheckbutton",
        background=[("active", SURFACE)],
        foreground=[("active", TEXT)],
    )

    style.configure(
        "Vertical.TScrollbar",
        background=SURFACE_HOVER,
        troughcolor=SIDEBAR_BG,
        borderwidth=0,
        arrowcolor=MUTED,
    )
    return style


def make_button(
    parent: tk.Misc,
    text: str,
    command,
    *,
    variant: str = "secondary",
    padx: int = 12,
    pady: int = 6,
    font_size: int = 9,
    bold: bool = False,
) -> tk.Button:
    """Create a clean flat button with subtle hover feedback."""
    if variant == "primary":
        bg, hover, fg = ACCENT, ACCENT_HOVER, "#FFFFFF"
    elif variant == "success":
        bg, hover, fg = SUCCESS, "#059669", "#FFFFFF"
    elif variant == "danger":
        bg, hover, fg = "#7F1D1D", DANGER, "#FEE2E2"
    elif variant == "ghost":
        bg, hover, fg = SURFACE_ALT, SURFACE_HOVER, TEXT_SOFT
    else:
        bg, hover, fg = SURFACE_HOVER, "#334155", TEXT

    weight = "bold" if bold else "normal"
    btn = tk.Button(
        parent,
        text=text,
        command=command,
        bg=bg,
        fg=fg,
        activebackground=hover,
        activeforeground=fg,
        disabledforeground="#64748B",
        relief="flat",
        bd=0,
        padx=padx,
        pady=pady,
        cursor="hand2",
        font=(FONT_FAMILY, font_size, weight),
        highlightthickness=0,
    )

    def _enter(_e: tk.Event) -> None:
        if str(btn.cget("state")) != "disabled":
            btn.configure(bg=hover)

    def _leave(_e: tk.Event) -> None:
        btn.configure(bg=bg)

    btn.bind("<Enter>", _enter)
    btn.bind("<Leave>", _leave)
    return btn
