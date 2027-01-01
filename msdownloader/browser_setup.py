"""Windows browser discovery, Native Messaging registration, and startup shortcut helpers."""

from __future__ import annotations

import json
import os
import shutil
import sys
from pathlib import Path
from typing import Any

from msdownloader import (
    __app_name__,
    __chromium_ext_id__,
    __firefox_ext_id__,
    __host_exe_name__,
    __host_name__,
)
from msdownloader.config import ConfigManager, get_bundle_dir, get_config_dir, get_project_root

# Official documented HKCU NativeMessagingHosts keys (per-user, no admin required)
CHROMIUM_BROWSERS: list[dict[str, Any]] = [
    {
        "id": "chrome",
        "name": "Google Chrome",
        "registry_key": rf"Software\Google\Chrome\NativeMessagingHosts\{__host_name__}",
        "executables": [
            r"%ProgramFiles%\Google\Chrome\Application\chrome.exe",
            r"%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe",
            r"%LocalAppData%\Google\Chrome\Application\chrome.exe",
        ],
        "extensions_url": "chrome://extensions",
    },
    {
        "id": "edge",
        "name": "Microsoft Edge",
        "registry_key": rf"Software\Microsoft\Edge\NativeMessagingHosts\{__host_name__}",
        "executables": [
            r"%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe",
            r"%ProgramFiles%\Microsoft\Edge\Application\msedge.exe",
        ],
        "extensions_url": "edge://extensions",
    },
    {
        "id": "brave",
        "name": "Brave Browser",
        "registry_key": rf"Software\BraveSoftware\Brave-Browser\NativeMessagingHosts\{__host_name__}",
        "executables": [
            r"%ProgramFiles%\BraveSoftware\Brave-Browser\Application\brave.exe",
            r"%ProgramFiles(x86)%\BraveSoftware\Brave-Browser\Application\brave.exe",
            r"%LocalAppData%\BraveSoftware\Brave-Browser\Application\brave.exe",
        ],
        "extensions_url": "brave://extensions",
    },
    {
        "id": "opera",
        "name": "Opera / Opera GX",
        "registry_key": rf"Software\Opera Software\Opera Stable\NativeMessagingHosts\{__host_name__}",
        "executables": [
            r"%LocalAppData%\Programs\Opera\opera.exe",
            r"%LocalAppData%\Programs\Opera GX\opera.exe",
            r"%ProgramFiles%\Opera\opera.exe",
        ],
        "extensions_url": "opera://extensions",
    },
    {
        "id": "vivaldi",
        "name": "Vivaldi",
        "registry_key": rf"Software\Vivaldi\NativeMessagingHosts\{__host_name__}",
        "executables": [
            r"%LocalAppData%\Vivaldi\Application\vivaldi.exe",
            r"%ProgramFiles%\Vivaldi\Application\vivaldi.exe",
        ],
        "extensions_url": "vivaldi://extensions",
    },
    {
        "id": "chromium",
        "name": "Chromium",
        "registry_key": rf"Software\Chromium\NativeMessagingHosts\{__host_name__}",
        "executables": [
            r"%LocalAppData%\Chromium\Application\chrome.exe",
            r"%ProgramFiles%\Chromium\Application\chrome.exe",
        ],
        "extensions_url": "chrome://extensions",
    },
]

FIREFOX_BROWSER: dict[str, Any] = {
    "id": "firefox",
    "name": "Mozilla Firefox",
    "registry_key": rf"Software\Mozilla\NativeMessagingHosts\{__host_name__}",
    "executables": [
        r"%ProgramFiles%\Mozilla Firefox\firefox.exe",
        r"%ProgramFiles(x86)%\Mozilla Firefox\firefox.exe",
        r"%LocalAppData%\Mozilla Firefox\firefox.exe",
    ],
    "extensions_url": "about:debugging#/runtime/this-firefox",
}

STARTUP_RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"


def sync_bundled_extensions() -> None:
    """When running as a frozen .exe, copy bundled browser extensions to %APPDATA%\\MS Downloader."""
    if not getattr(sys, "frozen", False):
        return
    bundle = get_bundle_dir()
    cfg_dir = get_config_dir()
    for folder in ("extension", "extension-firefox"):
        src = bundle / folder
        dst = cfg_dir / folder
        if src.is_dir():
            shutil.copytree(src, dst, dirs_exist_ok=True)


def get_chromium_extension_dir() -> Path:
    if getattr(sys, "frozen", False):
        target = get_config_dir() / "extension"
        if not (target / "manifest.json").exists():
            sync_bundled_extensions()
        return target
    return get_project_root() / "extension"


def get_firefox_extension_dir() -> Path:
    if getattr(sys, "frozen", False):
        target = get_config_dir() / "extension-firefox"
        if not (target / "manifest.json").exists():
            sync_bundled_extensions()
        return target
    return get_project_root() / "extension-firefox"


def ensure_all_assets() -> None:
    """Ensure app icon and PNG icons for both Chromium and Firefox extensions exist."""
    from msdownloader.icons import ensure_app_ico, ensure_extension_icons

    if getattr(sys, "frozen", False):
        sync_bundled_extensions()
    ico_path = get_config_dir() / "msdownloader.ico"
    if not ico_path.exists():
        ensure_app_ico(ico_path)
    for ext_dir in (get_chromium_extension_dir(), get_firefox_extension_dir()):
        if ext_dir.exists():
            icons_dir = ext_dir / "icons"
            if not all((icons_dir / f"icon{d}.png").exists() for d in (16, 32, 48, 128)):
                ensure_extension_icons(icons_dir)


def _find_browser_executable(entry: dict[str, Any]) -> str:
    for pattern in entry["executables"]:
        expanded = os.path.expandvars(pattern)
        if Path(expanded).exists():
            return expanded
    if entry["id"] == "chrome":
        found = shutil.which("chrome")
        if found:
            return found
    if entry["id"] == "firefox":
        found = shutil.which("firefox")
        if found:
            return found
    return ""


def _browser_is_installed(entry: dict[str, Any]) -> bool:
    return bool(_find_browser_executable(entry))


def open_browser_extensions_page(browser_id: str) -> tuple[bool, str]:
    """Launch an installed browser directly to its extensions management page."""
    import subprocess

    target_entry = next(
        (b for b in [*CHROMIUM_BROWSERS, FIREFOX_BROWSER] if b["id"] == browser_id),
        None,
    )
    if not target_entry:
        return False, "Unknown browser."
    exe = _find_browser_executable(target_entry)
    if not exe:
        return False, f"{target_entry['name']} executable was not found."
    url = target_entry["extensions_url"]
    try:
        subprocess.Popen([exe, url], close_fds=True)
        return True, f"Opened {target_entry['name']} ({url})."
    except OSError as exc:
        return False, f"Could not launch {target_entry['name']}: {exc}"


def _is_registry_key_registered(subkey: str) -> bool:
    if os.name != "nt":
        return False
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, subkey, 0, winreg.KEY_READ) as key:
            val, _ = winreg.QueryValueEx(key, None)
            return bool(val) and Path(str(val)).exists()
    except OSError:
        return False


def detect_browsers() -> list[dict[str, Any]]:
    """Return status for all supported Chromium-based browsers and Firefox."""
    results: list[dict[str, Any]] = []
    for entry in [*CHROMIUM_BROWSERS, FIREFOX_BROWSER]:
        results.append(
            {
                "id": entry["id"],
                "name": entry["name"],
                "installed": bool(exe := _find_browser_executable(entry)),
                "executable": exe,
                "registered": _is_registry_key_registered(entry["registry_key"]),
                "extensions_url": entry["extensions_url"],
                "is_firefox": entry["id"] == "firefox",
            }
        )
    return results


def _write_native_host_files(
    chromium_ext_ids: list[str],
    *,
    host_exe_override: Path | None = None,
) -> tuple[Path, Path, Path]:
    cfg_dir = get_config_dir()
    cfg_dir.mkdir(parents=True, exist_ok=True)
    host_script = get_project_root() / "msdownloader" / "native_host.py"
    launcher = cfg_dir / "msdownloader_host.cmd"

    if host_exe_override is not None and host_exe_override.exists():
        cmd_content = f'@echo off\r\n"{host_exe_override}"\r\n'
    elif getattr(sys, "frozen", False):
        host_exe = Path(sys.executable).resolve().with_name(__host_exe_name__)
        bin_host_exe = cfg_dir / "bin" / __host_exe_name__
        if host_exe.exists():
            cmd_content = f'@echo off\r\n"{host_exe}"\r\n'
        elif bin_host_exe.exists():
            cmd_content = f'@echo off\r\n"{bin_host_exe}"\r\n'
        else:
            cmd_content = f'@echo off\r\n"{sys.executable}" --native-host\r\n'
    else:
        py_exe = Path(sys.executable).resolve()
        if py_exe.name.lower() == "pythonw.exe":
            candidate = py_exe.with_name("python.exe")
            if candidate.exists():
                py_exe = candidate
        cmd_content = f'@echo off\r\n"{py_exe}" -u "{host_script}"\r\n'

    launcher.write_text(cmd_content, encoding="utf-8")

    # Chromium Native Messaging manifest — ALWAYS include the permanent built-in Extension ID
    all_ids: list[str] = [__chromium_ext_id__]
    for ext_id in chromium_ext_ids:
        if ext_id not in all_ids:
            all_ids.append(ext_id)
    allowed_origins = [f"chrome-extension://{ext_id}/" for ext_id in all_ids]
    chromium_manifest = {
        "name": __host_name__,
        "description": "MS Downloader Desktop Video Download Manager Native Bridge",
        "path": str(launcher),
        "type": "stdio",
        "allowed_origins": allowed_origins,
    }
    chromium_json = cfg_dir / f"{__host_name__}.chromium.json"
    chromium_json.write_text(json.dumps(chromium_manifest, indent=2), encoding="utf-8")

    # Firefox Native Messaging manifest (fixed gecko ID)
    firefox_manifest = {
        "name": __host_name__,
        "description": "MS Downloader Desktop Video Download Manager Native Bridge",
        "path": str(launcher),
        "type": "stdio",
        "allowed_extensions": [__firefox_ext_id__],
    }
    firefox_json = cfg_dir / f"{__host_name__}.firefox.json"
    firefox_json.write_text(json.dumps(firefox_manifest, indent=2), encoding="utf-8")

    return launcher, chromium_json, firefox_json


def register_native_hosts(
    config_manager: ConfigManager,
    *,
    host_exe_override: Path | None = None,
) -> dict[str, Any]:
    """Write host manifests and register per-user HKCU NativeMessagingHosts keys."""
    cfg = config_manager.config
    launcher, chromium_json, firefox_json = _write_native_host_files(
        cfg.chromium_extension_ids, host_exe_override=host_exe_override
    )

    registered: list[str] = []
    if os.name == "nt":
        import winreg

        for entry in CHROMIUM_BROWSERS:
            with winreg.CreateKey(winreg.HKEY_CURRENT_USER, entry["registry_key"]) as key:
                winreg.SetValueEx(key, None, 0, winreg.REG_SZ, str(chromium_json))
            registered.append(entry["name"])

        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, FIREFOX_BROWSER["registry_key"]) as key:
            winreg.SetValueEx(key, None, 0, winreg.REG_SZ, str(firefox_json))
        registered.append(FIREFOX_BROWSER["name"])
    else:
        # Write Firefox native host manifest to standard user path on non-Windows
        ff_dir = Path.home() / ".mozilla" / "native-messaging-hosts"
        ff_dir.mkdir(parents=True, exist_ok=True)
        shutil.copy2(firefox_json, ff_dir / f"{__host_name__}.json")
        registered.append(FIREFOX_BROWSER["name"])

    return {
        "ok": True,
        "launcher": str(launcher),
        "chromium_manifest": str(chromium_json),
        "firefox_manifest": str(firefox_json),
        "allowed_chromium_ids": list(cfg.chromium_extension_ids),
        "registered_browsers": registered,
    }


def unregister_native_hosts() -> list[str]:
    """Remove per-user HKCU NativeMessagingHosts keys registered by MS Downloader."""
    removed: list[str] = []
    if os.name != "nt":
        return removed
    import winreg

    for entry in [*CHROMIUM_BROWSERS, FIREFOX_BROWSER]:
        try:
            winreg.DeleteKey(winreg.HKEY_CURRENT_USER, entry["registry_key"])
            removed.append(entry["name"])
        except FileNotFoundError:
            pass
        except OSError:
            pass
    return removed


def set_windows_startup(enabled: bool) -> bool:
    """Enable or disable launching MS Downloader in the tray on Windows sign-in."""
    if os.name != "nt":
        return False
    import winreg

    try:
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, STARTUP_RUN_KEY) as key:
            if enabled:
                if getattr(sys, "frozen", False):
                    cmd = f'"{sys.executable}" --background'
                else:
                    py_exe = Path(sys.executable).resolve()
                    pyw = py_exe.with_name("pythonw.exe")
                    runner = pyw if pyw.exists() else py_exe
                    root = get_project_root()
                    cmd = f'"{runner}" -m msdownloader.app --background'
                    # Store launcher script if present so working dir resolves reliably
                    vbs = root / "launch_silent.vbs"
                    if vbs.exists():
                        cmd = f'wscript.exe "{vbs}"'
                winreg.SetValueEx(key, __app_name__, 0, winreg.REG_SZ, cmd)
            else:
                try:
                    winreg.DeleteValue(key, __app_name__)
                except FileNotFoundError:
                    pass
        return True
    except OSError:
        return False


def main() -> None:
    action = sys.argv[1].lower() if len(sys.argv) > 1 else "status"
    cfg_mgr = ConfigManager()
    ensure_all_assets()
    if action == "install":
        extra_ids = sys.argv[2:]
        if extra_ids:
            merged = list(cfg_mgr.config.chromium_extension_ids) + extra_ids
            cfg_mgr.update(chromium_extension_ids=merged)
        res = register_native_hosts(cfg_mgr)
        print(json.dumps(res, indent=2))
    elif action == "uninstall":
        removed = unregister_native_hosts()
        print(json.dumps({"ok": True, "removed": removed}, indent=2))
    else:
        print(
            json.dumps(
                {
                    "browsers": detect_browsers(),
                    "chromium_extension_dir": str(get_chromium_extension_dir()),
                    "firefox_extension_dir": str(get_firefox_extension_dir()),
                    "allowed_chromium_ids": cfg_mgr.config.chromium_extension_ids,
                },
                indent=2,
            )
        )


if __name__ == "__main__":
    main()
