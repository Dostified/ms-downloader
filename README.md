<div align="center">
  <img src="assets/msdownloader-banner.png" alt="MS Downloader Banner" width="820" />

  <p>
    <strong>Open-Source Background Video &amp; Music Download Manager for Windows &amp; All Major Browsers</strong>
  </p>

  <p>
    <img alt="License: MIT" src="https://img.shields.io/badge/License-MIT-0ea5e9.svg" />
    <img alt="Platform: Windows" src="https://img.shields.io/badge/Platform-Windows-10b981.svg" />
    <img alt="Version" src="https://img.shields.io/badge/Version-1.6.0-38bdf8.svg" />
  </p>
</div>

---

**MS Downloader** is a lightweight, open-source Windows desktop download manager with a dark floating card UI. It runs quietly in the system tray, connects to **Google Chrome, Microsoft Edge, Brave, Opera / Opera GX, Vivaldi, Chromium, and Mozilla Firefox**, bundles `yt-dlp.exe` and `ffmpeg.exe` inside its installer, and never asks for your account password or `cookies.txt`.

## Features

- **Dark Floating Card UI**:
  - Floating capture card (`DownloadDialog`) with dynamic DPI-safe sizing, preview thumbnail, every actual non-DRM resolution offered by the video (up to 4K/8K, 60fps tags), and one-click **Audio Only (MP3 / M4A)**.
  - Draggable bottom-right **Floating Progress Card** showing real-time stages (`Connecting...`, `Downloading Video`, `Downloading Audio`, `Merging Video & Audio...`, `Converting to MP3...`, `Completed`), `downloaded / total` bytes, live speed, ETA, and Pause/Resume/Folder controls.
  - First-run **Install Extension for Chrome / All Browsers** wizard card with quick browser selection and 3-step setup guide.
- **All-Site Video & Music Capture**:
  - Manifest V3 browser extensions (`extension/` & `extension-firefox/`) inject a sleek Shadow DOM floating **Download** button over YouTube and HTML5 `<video>` / `<audio>` players.
  - Passive `webRequest` observer detects direct videos and music (`MP4`, `WebM`, `MKV`, `MOV`, `MP3`, `M4A`, `AAC`, `OGG`, `OPUS`, `WAV`, `FLAC`) as well as non-DRM HLS (`.m3u8`) and DASH (`.mpd`) streams.
- **Automatic Native Messaging Pairing**:
  - Pinned public `"key"` in `extension/manifest.json` ensures a permanent Chromium Extension ID (`emkoaihklgefnhhnankdjkdmpkfjmmnb`) and Firefox ID (`msdownloader@local.app`) — pre-registered automatically during installation.
- **Built-In Resumable Engine + Bundled Tools**:
  - Resumable `.part` + HTTP `Range` downloader for direct links, plus `yt-dlp` and `ffmpeg` bundled inside the installer for adaptive streams, HD merging, and MP3 extraction.
- **Open-Source GitHub Releases Updater (Windows & Android)**:
  - Windows app checks `releases/latest` and downloads only Windows `.exe` assets (verifying SHA-256 digests when published).
  - Android companion app ([`android/`](android/)) shares the exact same dark floating card design and **MS Downloader** icon, features a clean **2-view UI** (**Download** + **Downloaded**), supports Share-to-MS Downloader, and checks `releases/latest` for Android `.apk` assets only.
- **All-in-One Installer (`MSDownloader-Setup.exe`)**:
  - Installs per-user under `%LocalAppData%\Programs\MSDownloader` (no admin prompt), registers Native Messaging for all detected browsers, adds Desktop & Start Menu shortcuts, configures silent startup in the system tray, and includes an uninstaller.

## Quick Start (End Users)

1. Download or build **`dist\MSDownloader-Setup.exe`** and run it.
2. When the **Install Extension for Chrome / All Browsers** popup appears:
   - Select **Chrome** or **All Browsers** and click **Install**.
   - In Chrome/Edge/Brave/Opera/Vivaldi: turn ON **Developer mode** → **Load unpacked** → press **Ctrl + V** → select folder.
   - In Firefox: click **Install** next to Firefox → **Load Temporary Add-on…** → press **Ctrl + V**.
3. Open any supported video or music page and click the floating **Download** button.

*(After upgrading from an earlier version, click **Reload** once on MS Downloader in your browser's extensions page.)*

## Run or Build From Source

```powershell
# Install Python dependencies (tkinter is included with Python on Windows)
python -m pip install -r requirements.txt

# Run from source
python -m msdownloader.app

# Run automated tests
python -m unittest discover -s tests -v
```

To build the all-in-one Windows installer (`dist\MSDownloader-Setup.exe`), place standalone `yt-dlp.exe` and `ffmpeg.exe` in `vendor\` (see [CONTRIBUTING.md](CONTRIBUTING.md)) and run:

```powershell
.\build_exe.bat
```

## Contributing & Open Source

Contributions are welcome! See [CONTRIBUTING.md](CONTRIBUTING.md) for guidelines and architecture notes.

## Usage & Privacy Notice

- **MS Downloader** never asks for your account password or `cookies.txt` and never reads browser cookies, history, or passwords.
- **MS Downloader** explicitly does **not** support DRM-protected streams (Widevine, PlayReady, FairPlay), paid/rental videos, private videos, members-only content, or anti-bot/sign-in verification gates.
- Download only content you own or have permission to save, and respect applicable copyright laws and site terms of service.

## License

Licensed under the [MIT License](LICENSE).
