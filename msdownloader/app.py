"""MS Downloader desktop application entry point (GUI + system tray + IPC + watcher)."""

from __future__ import annotations

import argparse
import ctypes
import json
import os
import queue
import threading
import tkinter as tk
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

import pystray

from msdownloader import __app_name__, __token_header__
from msdownloader.browser_setup import ensure_all_assets
from msdownloader.clipboard_watcher import ClipboardWatcher
from msdownloader.config import ConfigManager, extract_youtube_id, get_config_dir
from msdownloader.downloader import DownloadManager, probe_video_info
from msdownloader.icons import draw_app_icon
from msdownloader.models import DownloadItem, format_bytes
from msdownloader.server import LocalBridgeServer
from msdownloader.store import DownloadStore
from msdownloader.ui.browser_setup_dialog import BrowserSetupDialog
from msdownloader.ui.download_dialog import DownloadDialog
from msdownloader.ui.floating_card import FloatingDownloadCard
from msdownloader.ui.main_window import MainWindow


def _enable_dpi_awareness() -> None:
    if os.name == "nt":
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            try:
                ctypes.windll.user32.SetProcessDPIAware()
            except Exception:
                pass


_NO_PROXY_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def _notify_existing_instance(port: int, token: str, show: bool) -> bool:
    """Return True if MS Downloader is already running on localhost."""
    try:
        with _NO_PROXY_OPENER.open(f"http://127.0.0.1:{port}/health", timeout=0.6) as resp:
            if resp.status != 200:
                return False
            data = json.loads(resp.read().decode("utf-8"))
            if data.get("app") != __app_name__:
                return False
    except (OSError, urllib.error.URLError, json.JSONDecodeError):
        return False

    if show:
        try:
            req = urllib.request.Request(
                f"http://127.0.0.1:{port}/api/show",
                data=b"{}",
                headers={"Content-Type": "application/json", __token_header__: token},
                method="POST",
            )
            _NO_PROXY_OPENER.open(req, timeout=1.0).close()
        except OSError:
            pass
    return True


class MSDownloaderApp:
    """Coordinates Tkinter GUI, pystray system tray, loopback server, downloads, and clipboard watcher."""

    def __init__(self, *, start_in_background: bool = False, open_section: str = "") -> None:
        self._cfg_mgr = ConfigManager()
        ensure_all_assets()

        self._ui_queue: queue.Queue[tuple[str, Any]] = queue.Queue()
        self._exiting = False
        self._tray_icon: pystray.Icon | None = None
        self._tray_ready = False
        self._open_dialogs: dict[str, DownloadDialog] = {}
        self._setup_dialog: BrowserSetupDialog | None = None

        self._store = DownloadStore()
        self._downloads = DownloadManager(
            self._cfg_mgr,
            self._store,
            on_update=lambda item: self._ui_queue.put(("download_update", item)),
        )
        self._clipboard = ClipboardWatcher(
            on_url_detected=lambda url: self._ui_queue.put(("clipboard_url", url)),
            enabled=self._cfg_mgr.config.clipboard_monitor,
        )
        self._bridge = LocalBridgeServer(
            self._cfg_mgr,
            on_video_request=self._handle_bridge_video_request,
            on_probe_request=self._handle_bridge_probe_request,
            on_show_window=lambda: self._ui_queue.put(("show_window", None)),
            get_downloads=lambda: [i.to_dict() for i in self._downloads.list_items()],
        )

        _enable_dpi_awareness()
        self._root = tk.Tk()
        ico_path = get_config_dir() / "msdownloader.ico"
        if ico_path.exists():
            try:
                self._root.iconbitmap(str(ico_path))
            except tk.TclError:
                pass

        self._floating_card = FloatingDownloadCard(
            self._root,
            on_open_app=self._show_window,
            on_pause=self._downloads.pause,
            on_resume=self._downloads.resume,
        )

        self._window = MainWindow(
            self._root,
            self._cfg_mgr,
            on_add_url=lambda: self.open_download_dialog(),
            on_open_setup_wizard=lambda: self.open_browser_setup_dialog(),
            on_pause=self._downloads.pause,
            on_resume=self._downloads.resume,
            on_cancel=self._downloads.cancel,
            on_delete=self._downloads.delete,
            on_clear_completed=self._clear_completed,
            on_clipboard_toggle=self._clipboard.set_enabled,
            on_close_request=self._handle_window_close,
        )
        self._window.sync_downloads(self._downloads.list_items())

        actual_port = self._bridge.start()
        if actual_port != self._cfg_mgr.config.port:
            self._cfg_mgr.update(port=actual_port)
        self._window.refresh_status_pills()
        self._clipboard.start()
        self._start_tray()

        if start_in_background:
            self._root.withdraw()
        else:
            if open_section:
                self._window.show_section(open_section)
            if (
                open_section == "browsers"
                or (
                    not self._cfg_mgr.config.chromium_extension_ids
                    and not self._cfg_mgr.config.extension_setup_dismissed
                )
            ):
                self._root.after(350, self.open_browser_setup_dialog)

        self._root.after(100, self._drain_ui_queue)

    def _handle_bridge_probe_request(self, req: dict[str, Any]) -> dict[str, Any]:
        info = probe_video_info(
            req["url"],
            page_url=req.get("page_url", ""),
        )
        options: list[dict[str, Any]] = []
        for fmt in info.formats:
            size_txt = f" · ~{format_bytes(fmt.filesize)}" if fmt.filesize else ""
            options.append(
                {
                    "quality": fmt.effective_key(),
                    "label": f"{fmt.label}{size_txt}",
                    "base_label": fmt.label,
                    "ext": fmt.ext,
                    "height": fmt.height,
                    "filesize": fmt.filesize,
                    "is_audio_only": fmt.is_audio_only,
                }
            )
        return {
            "title": info.title,
            "source": info.source,
            "duration": info.duration,
            "uploader": info.uploader,
            "total_bytes": info.total_bytes,
            "is_direct": info.is_direct,
            "is_drm": info.is_drm,
            "error": info.error,
            "options": options,
        }

    def _handle_bridge_video_request(self, req: dict[str, Any]) -> dict[str, Any]:
        action = req.get("action", "dialog")
        if action in ("download", "queue"):
            item = self._downloads.enqueue(
                req["url"],
                title=req.get("title", ""),
                page_url=req.get("page_url", ""),
                browser=req.get("browser", ""),
                quality=req.get("quality", ""),
                quality_label=req.get("quality_label", ""),
                start_paused=(action == "queue"),
            )
            if action == "download":
                self._ui_queue.put(("download_update", item))
            return {"mode": action, "id": item.id, "title": item.title}

        # Default IDM-style behavior: pop up the Download Video dialog
        if self._cfg_mgr.config.auto_show_dialog:
            self._ui_queue.put(("open_dialog", req))
            return {"mode": "dialog", "status": "opened"}
        item = self._downloads.enqueue(
            req["url"],
            title=req.get("title", ""),
            page_url=req.get("page_url", ""),
            browser=req.get("browser", ""),
            quality=req.get("quality", ""),
            quality_label=req.get("quality_label", ""),
        )
        self._ui_queue.put(("download_update", item))
        return {"mode": "download", "id": item.id, "title": item.title}

    def _start_tray(self) -> None:
        image = draw_app_icon(64)

        def _toggle_clipboard(icon: pystray.Icon, _item: pystray.MenuItem) -> None:
            new_state = not self._cfg_mgr.config.clipboard_monitor
            self._cfg_mgr.update(clipboard_monitor=new_state)
            self._clipboard.set_enabled(new_state)
            self._ui_queue.put(("refresh_pills", None))
            icon.update_menu()

        menu = pystray.Menu(
            pystray.MenuItem(
                f"Open {__app_name__}",
                lambda _i, _m: self._ui_queue.put(("show_window", None)),
                default=True,
            ),
            pystray.MenuItem(
                "Add Video URL...",
                lambda _i, _m: self._ui_queue.put(("open_dialog", {})),
            ),
            pystray.MenuItem(
                "Clipboard Monitor",
                _toggle_clipboard,
                checked=lambda _item: self._cfg_mgr.config.clipboard_monitor,
            ),
            pystray.MenuItem(
                "Connect Browsers",
                lambda _i, _m: self._ui_queue.put(("show_section", "browsers")),
            ),
            pystray.MenuItem(
                "Open Downloads Folder",
                lambda _i, _m: self._ui_queue.put(("open_folder", None)),
            ),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Exit", lambda _i, _m: self._ui_queue.put(("quit", None))),
        )
        self._tray_icon = pystray.Icon("MSDownloader", image, f"{__app_name__} (Running)", menu)

        def _run_tray() -> None:
            try:
                self._tray_ready = True
                assert self._tray_icon is not None
                self._tray_icon.run()
            except Exception:
                self._tray_ready = False
                self._tray_icon = None
                self._ui_queue.put(("show_window", None))

        threading.Thread(target=_run_tray, daemon=True).start()

    def _drain_ui_queue(self) -> None:
        if self._exiting:
            return
        while True:
            try:
                kind, payload = self._ui_queue.get_nowait()
            except queue.Empty:
                break
            if kind == "download_update" and isinstance(payload, DownloadItem):
                self._window.upsert_download(payload)
                self._floating_card.update(
                    payload, enabled=self._cfg_mgr.config.show_floating_card
                )
            elif kind == "show_window":
                self._show_window()
            elif kind == "show_section":
                self._show_window()
                self._window.show_section(str(payload))
            elif kind == "open_dialog":
                data = payload if isinstance(payload, dict) else {}
                self.open_download_dialog(
                    initial_url=data.get("url", ""),
                    initial_title=data.get("title", ""),
                    page_url=data.get("page_url", ""),
                    browser=data.get("browser", ""),
                )
            elif kind == "clipboard_url":
                self.open_download_dialog(initial_url=str(payload), browser="Clipboard")
            elif kind == "refresh_pills":
                self._window.refresh_status_pills()
            elif kind == "open_folder":
                target = Path(self._cfg_mgr.config.download_dir)
                target.mkdir(parents=True, exist_ok=True)
                if os.name == "nt":
                    os.startfile(str(target))  # type: ignore[attr-defined]
            elif kind == "quit":
                self.shutdown()
                return
        self._root.after(100, self._drain_ui_queue)

    def _show_window(self) -> None:
        self._root.deiconify()
        self._root.state("normal")
        self._root.lift()
        self._root.focus_force()

    def open_browser_setup_dialog(self) -> None:
        if self._exiting:
            return
        if self._setup_dialog is not None and self._setup_dialog.winfo_exists():
            self._setup_dialog.focus_existing()
            return
        self._show_window()
        self._setup_dialog = BrowserSetupDialog(
            self._root,
            self._cfg_mgr,
            on_done=lambda: self._window.show_section("browsers"),
            on_close=lambda: setattr(self, "_setup_dialog", None),
        )

    def open_download_dialog(
        self,
        *,
        initial_url: str = "",
        initial_title: str = "",
        page_url: str = "",
        browser: str = "",
    ) -> None:
        raw_url = initial_url.strip()
        yt_id = extract_youtube_id(raw_url)
        key = f"yt:{yt_id}" if yt_id else raw_url
        existing = self._open_dialogs.get(key)
        if existing is not None and existing.winfo_exists():
            existing.focus_existing()
            return

        cfg = self._cfg_mgr.config

        def _on_confirm(spec: dict[str, Any]) -> None:
            item = self._downloads.enqueue(
                spec["url"],
                title=spec["title"],
                filename=spec["filename"],
                save_dir=spec["save_dir"],
                quality=spec["quality"],
                quality_label=spec.get("quality_label", ""),
                page_url=spec["page_url"],
                browser=spec["browser"],
                engine=spec["engine"],
                start_paused=spec["start_paused"],
                total_bytes=spec["total_bytes"],
            )
            if not spec["start_paused"]:
                self._floating_card.update(item, enabled=cfg.show_floating_card)
            self._show_window()
            self._window.show_section("all")

        dlg = DownloadDialog(
            self._root,
            initial_url=initial_url,
            initial_title=initial_title,
            page_url=page_url,
            browser=browser,
            default_dir=cfg.download_dir,
            default_quality=cfg.default_quality,
            dialog_key=key,
            on_confirm=_on_confirm,
            on_open_settings=lambda: (self._show_window(), self._window.show_section("settings")),
            on_close=lambda k: self._open_dialogs.pop(k, None),
        )
        self._open_dialogs[key] = dlg

    def _clear_completed(self) -> None:
        self._downloads.clear_completed()
        self._window.sync_downloads(self._downloads.list_items())

    def _handle_window_close(self) -> None:
        if self._cfg_mgr.config.minimize_to_tray and self._tray_ready and self._tray_icon is not None:
            self._root.withdraw()
        else:
            self.shutdown()

    def shutdown(self) -> None:
        if self._exiting:
            return
        self._exiting = True
        self._floating_card.destroy()
        self._clipboard.stop()
        self._bridge.stop()
        self._downloads.shutdown()
        self._store.close()
        if self._tray_icon is not None:
            try:
                self._tray_icon.stop()
            except Exception:
                pass
        try:
            self._root.quit()
            self._root.destroy()
        except tk.TclError:
            pass

    def run(self) -> None:
        self._root.mainloop()


def main() -> None:
    parser = argparse.ArgumentParser(description="MS Downloader background video download manager")
    parser.add_argument("--background", action="store_true", help="Start hidden in the system tray")
    parser.add_argument("--open-browsers", action="store_true", help="Open directly on Connect Browsers")
    parser.add_argument("--native-host", action="store_true", help="Run as browser Native Messaging host")
    args = parser.parse_args()

    if args.native_host:
        from msdownloader.native_host import main as host_main

        host_main()
        return

    cfg_mgr = ConfigManager()
    if _notify_existing_instance(cfg_mgr.config.port, cfg_mgr.config.auth_token, show=not args.background):
        return

    app = MSDownloaderApp(
        start_in_background=args.background,
        open_section="browsers" if args.open_browsers else "",
    )
    app.run()


if __name__ == "__main__":
    main()
