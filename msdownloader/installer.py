"""Sleek dark-slate Windows GUI Installer for MS Downloader (builds into MSDownloader-Setup.exe)."""

from __future__ import annotations

import argparse
import ctypes
import os
import shutil
import subprocess
import tempfile
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox
from typing import Callable

from msdownloader import (
    __app_name__,
    __app_slug__,
    __exe_name__,
    __host_exe_name__,
    __host_name__,
    __version__,
)
from msdownloader.browser_setup import (
    CHROMIUM_BROWSERS,
    FIREFOX_BROWSER,
    STARTUP_RUN_KEY,
    register_native_hosts,
)
from msdownloader.config import CREATE_NO_WINDOW, ConfigManager, get_bundle_dir, get_config_dir
from msdownloader.ui import theme


def _default_install_dir() -> Path:
    local_app = os.environ.get("LOCALAPPDATA")
    base = Path(local_app) if local_app else Path.home() / "AppData" / "Local"
    return base / "Programs" / __app_slug__


def _desktop_dir() -> Path:
    return Path.home() / "Desktop"


def _start_menu_dir() -> Path:
    appdata = os.environ.get("APPDATA")
    base = Path(appdata) if appdata else Path.home() / "AppData" / "Roaming"
    return base / "Microsoft" / "Windows" / "Start Menu" / "Programs"


def _create_shortcut(lnk_path: Path, target: Path, work_dir: Path, icon: Path, desc: str) -> bool:
    """Create a Windows .lnk shortcut using WScript.Shell (zero PowerShell window)."""
    if os.name != "nt":
        return False
    lnk_path.parent.mkdir(parents=True, exist_ok=True)

    def _q(val: Path | str) -> str:
        return str(val).replace('"', '""')

    vbs = (
        'Set ws = CreateObject("WScript.Shell")\r\n'
        f'Set sc = ws.CreateShortcut("{_q(lnk_path)}")\r\n'
        f'sc.TargetPath = "{_q(target)}"\r\n'
        f'sc.WorkingDirectory = "{_q(work_dir)}"\r\n'
        f'sc.Description = "{_q(desc)}"\r\n'
        f'sc.IconLocation = "{_q(icon)},0"\r\n'
        "sc.Save\r\n"
    )
    tmp_vbs = Path(tempfile.gettempdir()) / "msdownloader_mklnk.vbs"
    try:
        tmp_vbs.write_text(vbs, encoding="utf-8")
        proc = subprocess.run(
            ["cscript.exe", "//Nologo", str(tmp_vbs)],
            capture_output=True,
            timeout=15,
            creationflags=CREATE_NO_WINDOW,
        )
        return proc.returncode == 0 and lnk_path.exists()
    except (OSError, subprocess.SubprocessError):
        return False
    finally:
        tmp_vbs.unlink(missing_ok=True)


def _set_startup_for_exe(exe_path: Path) -> None:
    if os.name != "nt":
        return
    import winreg

    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, STARTUP_RUN_KEY) as key:
        winreg.SetValueEx(key, __app_name__, 0, winreg.REG_SZ, f'"{exe_path}" --background')


def _write_uninstaller(install_dir: Path, desktop_lnk: Path, start_menu_lnk: Path) -> Path:
    uninst = install_dir / f"Uninstall {__app_name__}.cmd"
    reg_deletes = "\r\n".join(
        f'reg delete "HKCU\\{entry["registry_key"]}" /f >nul 2>nul'
        for entry in [*CHROMIUM_BROWSERS, FIREFOX_BROWSER]
    )
    script = (
        "@echo off\r\n"
        f"echo Uninstalling {__app_name__}...\r\n"
        f"taskkill /IM {__exe_name__} /F >nul 2>nul\r\n"
        f"taskkill /IM {__host_exe_name__} /F >nul 2>nul\r\n"
        f'reg delete "HKCU\\{STARTUP_RUN_KEY}" /v "{__app_name__}" /f >nul 2>nul\r\n'
        f"{reg_deletes}\r\n"
        f'del /q "{desktop_lnk}" >nul 2>nul\r\n'
        f'del /q "{start_menu_lnk}" >nul 2>nul\r\n'
        "echo Removing installed files...\r\n"
        f'cd /d "%TEMP%" & start "" cmd /c "timeout /t 2 /nobreak >nul & rmdir /s /q "{install_dir}""\r\n'
        f"echo {__app_name__} has been uninstalled.\r\n"
        "pause\r\n"
    )
    uninst.write_text(script, encoding="utf-8")
    return uninst


def _locate_payload() -> tuple[Path, Path, Path | None, Path | None, Path | None, Path | None]:
    bundle = get_bundle_dir()
    payload = bundle / "payload"
    if not payload.is_dir():
        payload = Path(__file__).resolve().parent.parent / "dist" / "payload"
    app_exe = payload / __exe_name__
    host_exe = payload / __host_exe_name__
    ico = payload / "msdownloader.ico"
    ext_cr = payload / "extension"
    ext_ff = payload / "extension-firefox"
    bin_dir = payload / "bin"
    return (
        app_exe,
        host_exe,
        ico if ico.exists() else None,
        ext_cr if ext_cr.is_dir() else None,
        ext_ff if ext_ff.is_dir() else None,
        bin_dir if bin_dir.is_dir() else None,
    )


def perform_install(
    install_dir: Path,
    *,
    auto_start: bool = True,
    desktop_shortcut: bool = True,
    start_menu_shortcut: bool = True,
    register_browsers: bool = True,
    touch_system: bool = True,
    progress: Callable[[str], None] | None = None,
) -> dict[str, str]:
    def _step(msg: str) -> None:
        if progress:
            progress(msg)

    app_src, host_src, ico_src, ext_cr_src, ext_ff_src, bin_src = _locate_payload()
    if not app_src.exists() or not host_src.exists():
        raise FileNotFoundError(
            f"Installer payload is missing {__exe_name__} or {__host_exe_name__} (looked near {app_src})."
        )

    if touch_system and os.name == "nt":
        _step(f"Stopping any running {__app_name__} instance...")
        subprocess.run(
            ["taskkill", "/IM", __exe_name__, "/F"],
            capture_output=True,
            creationflags=CREATE_NO_WINDOW,
        )

    _step(f"Installing files to {install_dir}...")
    install_dir.mkdir(parents=True, exist_ok=True)
    dst_app = install_dir / __exe_name__
    dst_host = install_dir / __host_exe_name__
    dst_ico = install_dir / "msdownloader.ico"
    shutil.copy2(app_src, dst_app)
    shutil.copy2(host_src, dst_host)
    if ico_src:
        shutil.copy2(ico_src, dst_ico)

    # Copy bundled yt-dlp.exe & ffmpeg.exe so zero extra downloads are required!
    if bin_src:
        _step("Installing bundled yt-dlp & ffmpeg engines...")
        shutil.copytree(bin_src, install_dir / "bin", dirs_exist_ok=True)

    # Copy browser extensions & fresh icon both into install_dir and %APPDATA%\MSDownloader
    cfg_dir = get_config_dir()
    if ico_src:
        shutil.copy2(ico_src, cfg_dir / "msdownloader.ico")
    if ext_cr_src:
        shutil.copytree(ext_cr_src, install_dir / "extension", dirs_exist_ok=True)
        shutil.copytree(ext_cr_src, cfg_dir / "extension", dirs_exist_ok=True)
    if ext_ff_src:
        shutil.copytree(ext_ff_src, install_dir / "extension-firefox", dirs_exist_ok=True)
        shutil.copytree(ext_ff_src, cfg_dir / "extension-firefox", dirs_exist_ok=True)

    desktop_lnk = _desktop_dir() / f"{__app_name__}.lnk"
    start_menu_lnk = _start_menu_dir() / f"{__app_name__}.lnk"
    icon_target = dst_ico if dst_ico.exists() else dst_app

    if touch_system:
        cfg_mgr = ConfigManager()
        cfg_mgr.update(start_with_windows=auto_start)

        if desktop_shortcut:
            _step("Creating Desktop shortcut...")
            _create_shortcut(desktop_lnk, dst_app, install_dir, icon_target, f"{__app_name__} Video Manager")
        if start_menu_shortcut:
            _step("Creating Start Menu shortcut...")
            _create_shortcut(
                start_menu_lnk, dst_app, install_dir, icon_target, f"{__app_name__} Video Manager"
            )
        if auto_start:
            _step("Enabling automatic background startup on Windows sign-in...")
            _set_startup_for_exe(dst_app)
        if register_browsers:
            _step("Registering browser Native Messaging hosts...")
            register_native_hosts(cfg_mgr, host_exe_override=dst_host)

    _step("Creating uninstaller...")
    uninst = _write_uninstaller(install_dir, desktop_lnk, start_menu_lnk)
    _step("Installation complete!")
    return {
        "app_exe": str(dst_app),
        "host_exe": str(dst_host),
        "uninstaller": str(uninst),
        "bin_dir": str(install_dir / "bin"),
        "extension_chromium": str(cfg_dir / "extension"),
        "extension_firefox": str(cfg_dir / "extension-firefox"),
        "host_name": __host_name__,
    }


def _enable_dpi() -> None:
    if os.name == "nt":
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            pass


class InstallerWindow:
    def __init__(self) -> None:
        _enable_dpi()
        self.root = tk.Tk()
        self.root.title(f"{__app_name__} v{__version__} Setup")
        self.root.configure(bg=theme.ACCENT_GLOW)
        self.root.resizable(False, False)
        theme.configure_styles(self.root)

        _, _, ico_src, _, _, _ = _locate_payload()
        if ico_src and ico_src.exists():
            try:
                self.root.iconbitmap(str(ico_src))
            except tk.TclError:
                pass

        self._dir_var = tk.StringVar(value=str(_default_install_dir()))
        self._startup_var = tk.BooleanVar(value=True)
        self._desktop_var = tk.BooleanVar(value=True)
        self._startmenu_var = tk.BooleanVar(value=True)
        self._browsers_var = tk.BooleanVar(value=True)
        self._open_browsers_var = tk.BooleanVar(value=True)
        self._launch_var = tk.BooleanVar(value=True)
        self._status_var = tk.StringVar(
            value=(
                "yt-dlp & ffmpeg are bundled inside — zero extra downloads.\n"
                "Note: Chrome/Edge/Brave/Firefox require one confirmation click to enable local extensions."
            )
        )
        self._installed_exe: Path | None = None

        self._build_ui()
        self._fit_and_center()

    def _fit_and_center(self) -> None:
        self.root.update_idletasks()
        w = max(560, self.root.winfo_reqwidth() + 20)
        h = max(460, self.root.winfo_reqheight() + 20)
        sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        self.root.geometry(f"{w}x{h}+{max(0, (sw - w)//2)}+{max(0, (sh - h)//3)}")

    def _build_ui(self) -> None:
        shell = tk.Frame(self.root, bg=theme.BG)
        shell.pack(fill="both", expand=True, padx=1, pady=1)

        header = tk.Frame(shell, bg=theme.SIDEBAR_BG, padx=22, pady=18)
        header.pack(fill="x")
        tk.Label(
            header,
            text=f"↓  Install {__app_name__}",
            bg=theme.SIDEBAR_BG,
            fg=theme.TEXT,
            font=(theme.FONT_FAMILY, 16, "bold"),
        ).pack(anchor="w")
        tk.Label(
            header,
            text=f"Version {__version__} · All-in-one dark floating download manager (yt-dlp + ffmpeg included)",
            bg=theme.SIDEBAR_BG,
            fg=theme.MUTED,
            font=(theme.FONT_FAMILY, 9),
        ).pack(anchor="w", pady=(3, 0))

        body = tk.Frame(shell, bg=theme.BG, padx=22, pady=16)
        body.pack(fill="both", expand=True)

        # Pack footer FIRST so Install/Cancel are never cut off at high DPI
        footer = tk.Frame(body, bg=theme.BG)
        footer.pack(fill="x", side="bottom", pady=(12, 0))
        self._btn_cancel = theme.make_button(
            footer, "Cancel", self.root.destroy, variant="ghost", padx=14, pady=9
        )
        self._btn_cancel.pack(side="left")
        self._btn_install = theme.make_button(
            footer,
            f"Install {__app_name__}",
            self._start_install,
            variant="primary",
            padx=20,
            pady=9,
            bold=True,
        )
        self._btn_install.pack(side="right")

        tk.Label(
            body,
            text="INSTALL LOCATION",
            bg=theme.BG,
            fg=theme.MUTED,
            font=(theme.FONT_FAMILY, 8, "bold"),
        ).pack(anchor="w")
        row = tk.Frame(body, bg=theme.BG)
        row.pack(fill="x", pady=(4, 14))
        tk.Entry(
            row,
            textvariable=self._dir_var,
            bg=theme.SURFACE,
            fg=theme.TEXT,
            insertbackground=theme.TEXT,
            relief="flat",
            highlightthickness=1,
            highlightbackground=theme.BORDER,
            font=(theme.FONT_FAMILY, 9),
        ).pack(side="left", fill="x", expand=True, ipady=6, padx=(0, 8))
        theme.make_button(row, "Browse...", self._browse, padx=10, pady=5).pack(side="right")

        opts = tk.Frame(
            body, bg=theme.SURFACE, highlightthickness=1, highlightbackground=theme.BORDER, padx=14, pady=12
        )
        opts.pack(fill="x", pady=(0, 14))
        for text, var in (
            ("Run automatically in background every time Windows starts", self._startup_var),
            ("Register Native Messaging for Chrome, Edge, Brave, Opera, Vivaldi & Firefox", self._browsers_var),
            ("Open Connect Browsers guide after install (load extension in 2 clicks)", self._open_browsers_var),
            ("Create Desktop shortcut", self._desktop_var),
            ("Create Start Menu shortcut", self._startmenu_var),
            (f"Launch {__app_name__} after installation", self._launch_var),
        ):
            tk.Checkbutton(
                opts,
                text=text,
                variable=var,
                bg=theme.SURFACE,
                fg=theme.TEXT,
                selectcolor=theme.SIDEBAR_BG,
                activebackground=theme.SURFACE,
                activeforeground=theme.TEXT,
                font=(theme.FONT_FAMILY, 9),
                anchor="w",
            ).pack(anchor="w", pady=2)

        self._status_lbl = tk.Label(
            body,
            textvariable=self._status_var,
            bg=theme.BG,
            fg=theme.TEXT_SOFT,
            wraplength=500,
            justify="left",
            font=(theme.FONT_FAMILY, 8),
        )
        self._status_lbl.pack(anchor="w")

    def _browse(self) -> None:
        chosen = filedialog.askdirectory(initialdir=self._dir_var.get() or str(Path.home()))
        if chosen:
            self._dir_var.set(str(Path(chosen) / __app_slug__))

    def _start_install(self) -> None:
        if self._installed_exe is not None:
            if self._launch_var.get() and self._installed_exe.exists():
                launch_cmd = [str(self._installed_exe)]
                if self._open_browsers_var.get():
                    launch_cmd.append("--open-browsers")
                subprocess.Popen(
                    launch_cmd,
                    cwd=str(self._installed_exe.parent),
                    creationflags=CREATE_NO_WINDOW,
                )
            self.root.destroy()
            return

        install_dir = Path(self._dir_var.get().strip())
        self._btn_install.configure(state="disabled", text="Installing...")
        self._btn_cancel.configure(state="disabled")

        def _worker() -> None:
            try:
                res = perform_install(
                    install_dir,
                    auto_start=self._startup_var.get(),
                    desktop_shortcut=self._desktop_var.get(),
                    start_menu_shortcut=self._startmenu_var.get(),
                    register_browsers=self._browsers_var.get(),
                    touch_system=True,
                    progress=lambda msg: self.root.after(0, lambda m=msg: self._status_var.set(m)),
                )
                self.root.after(0, lambda: self._on_done(res))
            except Exception as exc:
                self.root.after(0, lambda e=exc: self._on_error(e))

        threading.Thread(target=_worker, daemon=True).start()

    def _on_done(self, res: dict[str, str]) -> None:
        self._installed_exe = Path(res["app_exe"])
        self._status_lbl.configure(fg=theme.SUCCESS)
        self._status_var.set(
            f"Installed to {self._installed_exe.parent} (with yt-dlp & ffmpeg bundled)!\n"
            f"Browser extensions extracted to %APPDATA%\\{__app_slug__}\\extension.\n"
            f"Open Connect Browsers inside {__app_name__} to finish loading the extension."
        )
        self._btn_install.configure(state="normal", text="Finish & Launch" if self._launch_var.get() else "Finish")
        self._btn_cancel.configure(state="normal", text="Close")

    def _on_error(self, exc: Exception) -> None:
        self._status_lbl.configure(fg=theme.DANGER)
        self._status_var.set(f"Install failed: {exc}")
        self._btn_install.configure(state="normal", text=f"Install {__app_name__}")
        self._btn_cancel.configure(state="normal")
        messagebox.showerror("Install Failed", str(exc), parent=self.root)

    def run(self) -> None:
        self.root.mainloop()


def main() -> None:
    parser = argparse.ArgumentParser(description=f"{__app_name__} Installer")
    parser.add_argument("--silent", action="store_true", help="Install without GUI")
    parser.add_argument("--install-dir", type=str, default="", help="Override install folder")
    parser.add_argument("--no-registry", action="store_true", help="Skip registry/shortcuts")
    parser.add_argument("--no-launch", action="store_true", help="Do not launch after silent install")
    args = parser.parse_args()

    if args.silent:
        target = Path(args.install_dir) if args.install_dir else _default_install_dir()
        res = perform_install(
            target,
            touch_system=not args.no_registry,
            progress=lambda m: print(m),
        )
        if not args.no_launch and not args.no_registry:
            subprocess.Popen(
                [res["app_exe"], "--background"],
                cwd=str(target),
                creationflags=CREATE_NO_WINDOW,
            )
        return

    InstallerWindow().run()


if __name__ == "__main__":
    main()
