# Contributing to MS Downloader

Thank you for helping improve **MS Downloader**!

## Project Structure

- `msdownloader/` — Desktop app, Tkinter dark floating UI, SQLite store, loopback IPC bridge, Native Messaging host, downloader engine, icon generator, and Windows GUI installer.
- `extension/` — Chromium Manifest V3 extension (Chrome, Edge, Brave, Opera, Vivaldi, Chromium) with a pinned public `"key"` for a permanent Extension ID.
- `extension-firefox/` — Firefox Manifest V3 extension (`msdownloader@local.app`).
- `assets/` — Brand banner, PNG icon, and multi-resolution Windows `.ico`.
- `tests/` — Unit and integration tests (`unittest`).

## Development Setup

```powershell
# Install Python dependencies
python -m pip install -r requirements.txt

# Optional: install yt-dlp and ffmpeg for local testing
python -m pip install yt-dlp imageio-ffmpeg

# Run MS Downloader from source
python -m msdownloader.app
```

## Checks Before Opening a Pull Request

```powershell
# Regenerate icons after changing msdownloader/icons.py
python -m msdownloader.icons

# Lint & tests
python -m pyflakes msdownloader tests
python -m unittest discover -s tests -v

# Check extension JS syntax
node --check extension/background.js
node --check extension/content.js
node --check extension/popup.js
```

> Keep `extension-firefox/` JS/HTML/CSS files synced with `extension/` (only `manifest.json` differs between Chromium and Firefox).

## Building Windows Executables

Place standalone `yt-dlp.exe` and `ffmpeg.exe` into `vendor/` (not committed to Git), then run:

```powershell
.\build_exe.bat
```

This outputs:
- `dist\MSDownloader-Setup.exe` — All-in-one GUI installer
- `dist\MSDownloader.exe` — Standalone desktop app
- `dist\msdownloader_host.exe` — Browser Native Messaging host
- `dist\bin\yt-dlp.exe` & `dist\bin\ffmpeg.exe` — Bundled engines

## Ground Rules

- Do **not** add DRM circumvention (Widevine, PlayReady, FairPlay), paid/private video scraping, CAPTCHA/anti-bot bypasses, or automatic browser cookie/password harvesting.
- Do **not** commit private signing keys, `cookies.txt`, `config.json`, or large compiled binaries to Git.
