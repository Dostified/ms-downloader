/* MS Downloader content script — sleek dark floating download card on YouTube & any video site. */
(() => {
  if (window.__msDownloaderLoaded) return;
  window.__msDownloaderLoaded = true;

  const api = typeof browser !== "undefined" && browser.runtime ? browser : chrome;
  const HOST_ID = "msdownloader-floating-host";

  let dismissedUrl = "";
  let menuOpen = false;
  let activeVideoInfo = null;
  let anchorElement = null;
  let lastReportedKey = "";
  let lastUrl = location.href;
  let sniffedMedia = [];
  let lastSniffFetch = 0;

  /** Cache probed resolutions per URL so reopening the menu is instant. */
  const probeCache = new Map();
  let probeToken = 0;

  const FALLBACK_OPTIONS = [
    { quality: "best_mp4", label: "Best Video (MP4)", ext: "mp4", is_audio_only: false },
    { quality: "2160p", label: "2160p 4K (MP4)", ext: "mp4", is_audio_only: false },
    { quality: "1440p", label: "1440p 2K (MP4)", ext: "mp4", is_audio_only: false },
    { quality: "1080p", label: "1080p Full HD (MP4)", ext: "mp4", is_audio_only: false },
    { quality: "720p", label: "720p HD (MP4)", ext: "mp4", is_audio_only: false },
    { quality: "480p", label: "480p SD (MP4)", ext: "mp4", is_audio_only: false },
    { quality: "360p", label: "360p Compact (MP4)", ext: "mp4", is_audio_only: false },
    { quality: "audio_mp3", label: "Audio Only (MP3)", ext: "mp3", is_audio_only: true },
    { quality: "audio_m4a", label: "Audio Only (M4A)", ext: "m4a", is_audio_only: true },
  ];

  /** Create Shadow DOM overlay so site stylesheets never break the button. */
  const host = document.createElement("div");
  host.id = HOST_ID;
  host.style.cssText =
    "position:fixed;top:-9999px;left:-9999px;z-index:2147483646;pointer-events:none;margin:0;padding:0;border:0;";
  const shadow = host.attachShadow({ mode: "closed" });

  shadow.innerHTML = `
    <style>
      :host { all: initial; }
      .wrap {
        position: relative;
        font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
        pointer-events: auto;
        user-select: none;
      }
      .pill {
        display: inline-flex;
        align-items: center;
        gap: 6px;
        background: rgba(15, 23, 42, 0.92);
        color: #f8fafc;
        border: 1px solid rgba(56, 189, 248, 0.72);
        border-radius: 999px;
        padding: 6px 10px 6px 12px;
        font-size: 12px;
        font-weight: 600;
        line-height: 1;
        cursor: pointer;
        box-shadow: 0 6px 18px rgba(0, 0, 0, 0.42);
        backdrop-filter: blur(8px);
        transition: background 0.15s ease, transform 0.12s ease, border-color 0.15s ease;
      }
      .pill:hover {
        background: rgba(14, 165, 233, 0.96);
        border-color: #7dd3fc;
        transform: translateY(-1px);
      }
      .pill svg {
        width: 14px;
        height: 14px;
        flex-shrink: 0;
      }
      .dismiss {
        display: inline-flex;
        align-items: center;
        justify-content: center;
        width: 16px;
        height: 16px;
        border-radius: 50%;
        margin-left: 2px;
        color: rgba(226, 232, 240, 0.85);
        font-size: 13px;
        line-height: 1;
      }
      .dismiss:hover {
        background: rgba(255, 255, 255, 0.22);
        color: #ffffff;
      }
      .menu {
        position: absolute;
        top: calc(100% + 7px);
        right: 0;
        width: 280px;
        max-height: 360px;
        overflow-y: auto;
        background: #0f172a;
        border: 1px solid #38bdf8;
        border-radius: 12px;
        padding: 7px;
        box-shadow: 0 16px 40px rgba(0, 0, 0, 0.58);
        display: none;
        flex-direction: column;
        gap: 2px;
        scrollbar-width: thin;
        scrollbar-color: #334155 #0f172a;
      }
      .menu::-webkit-scrollbar {
        width: 7px;
      }
      .menu::-webkit-scrollbar-track {
        background: #0f172a;
        border-radius: 0 12px 12px 0;
      }
      .menu::-webkit-scrollbar-thumb {
        background: #334155;
        border-radius: 999px;
      }
      .menu::-webkit-scrollbar-thumb:hover {
        background: #475569;
      }
      .menu.open { display: flex; }
      .menu-header {
        display: flex;
        align-items: center;
        justify-content: space-between;
        padding: 4px 8px 3px;
      }
      .menu-title {
        font-size: 10px;
        letter-spacing: 0.06em;
        text-transform: uppercase;
        color: #38bdf8;
        font-weight: 700;
      }
      .menu-src {
        font-size: 9.5px;
        color: #94a3b8;
        max-width: 140px;
        overflow: hidden;
        text-overflow: ellipsis;
        white-space: nowrap;
      }
      .menu button {
        all: unset;
        display: flex;
        align-items: center;
        justify-content: space-between;
        gap: 8px;
        padding: 7px 9px;
        border-radius: 7px;
        color: #f1f5f9;
        font-size: 12px;
        font-weight: 500;
        cursor: pointer;
        line-height: 1.25;
      }
      .menu button:hover {
        background: #1e293b;
        color: #38bdf8;
      }
      .menu button.primary-row {
        background: rgba(14, 165, 233, 0.14);
        border: 1px solid rgba(56, 189, 248, 0.35);
      }
      .menu button.primary-row:hover {
        background: rgba(14, 165, 233, 0.28);
      }
      .badge {
        font-size: 9.5px;
        color: #10b981;
        font-weight: 700;
        flex-shrink: 0;
        text-transform: uppercase;
      }
      .badge.audio { color: #a78bfa; }
      .sep {
        height: 1px;
        background: #1e293b;
        margin: 4px 4px;
      }
      .section-lbl {
        font-size: 9.5px;
        color: #64748b;
        text-transform: uppercase;
        letter-spacing: 0.05em;
        padding: 3px 9px 1px;
        font-weight: 700;
      }
      .status-row {
        padding: 6px 9px;
        font-size: 11px;
        color: #94a3b8;
        line-height: 1.35;
      }
      .status-row.error {
        color: #fca5a5;
        background: rgba(127, 29, 29, 0.35);
        border: 1px solid rgba(239, 68, 68, 0.45);
        border-radius: 7px;
        margin: 2px 4px 4px;
      }
      .toast {
        position: absolute;
        top: calc(100% + 7px);
        right: 0;
        background: #0f172a;
        color: #e2e8f0;
        border: 1px solid #10b981;
        border-radius: 9px;
        padding: 8px 12px;
        font-size: 11.5px;
        max-width: 280px;
        line-height: 1.35;
        box-shadow: 0 10px 26px rgba(0, 0, 0, 0.52);
        display: none;
      }
      .toast.error { border-color: #ef4444; color: #fecaca; }
      .toast.show { display: block; }
    </style>
    <div class="wrap" id="sc-wrap">
      <div class="pill" id="sc-pill" title="Download this video with MS Downloader">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round">
          <path d="M12 3v12"></path>
          <path d="m7 10 5 5 5-5"></path>
          <path d="M5 20h14"></path>
        </svg>
        <span id="sc-label">Download</span>
        <span class="dismiss" id="sc-close" title="Hide for this video">&times;</span>
      </div>
      <div class="menu" id="sc-menu"></div>
      <div class="toast" id="sc-toast"></div>
    </div>
  `;

  const wrapEl = shadow.getElementById("sc-wrap");
  const pillEl = shadow.getElementById("sc-pill");
  const closeEl = shadow.getElementById("sc-close");
  const menuEl = shadow.getElementById("sc-menu");
  const toastEl = shadow.getElementById("sc-toast");
  let toastTimer = null;

  // Prevent clicks/taps inside the floating card from pausing/seeking the underlying video player
  ["pointerdown", "mousedown", "pointerup", "mouseup", "dblclick"].forEach((evtName) => {
    wrapEl.addEventListener(evtName, (evt) => {
      evt.stopPropagation();
    });
  });

  function showToast(text, isError = false) {
    toastEl.textContent = text;
    toastEl.className = isError ? "toast error show" : "toast show";
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => {
      toastEl.className = "toast";
    }, isError ? 5200 : 2800);
  }

  function closeMenu() {
    menuOpen = false;
    menuEl.classList.remove("open");
  }

  function sendRuntimeMessage(payload) {
    return new Promise((resolve) => {
      try {
        const maybe = api.runtime.sendMessage(payload, (resp) => {
          const err = api.runtime.lastError;
          if (err) resolve({ ok: false, error: err.message });
          else resolve(resp || { ok: false, error: "No response from extension." });
        });
        if (maybe && typeof maybe.then === "function") {
          maybe
            .then((resp) => resolve(resp || { ok: false }))
            .catch((err) => resolve({ ok: false, error: String(err) }));
        }
      } catch (err) {
        resolve({ ok: false, error: String(err) });
      }
    });
  }

  async function triggerDownload(action, quality, qualityLabel = "") {
    closeMenu();
    if (!activeVideoInfo) return;
    showToast(action === "download" ? `Starting ${qualityLabel || quality || "download"}...` : "Opening MS Downloader...");
    const res = await sendRuntimeMessage({
      type: "SEND_VIDEO",
      url: activeVideoInfo.url,
      title: activeVideoInfo.title,
      pageUrl: location.href,
      quality: quality || "",
      qualityLabel: qualityLabel || "",
      action,
    });
    if (res && res.ok) {
      showToast(
        action === "download"
          ? `Downloading: ${res.title || activeVideoInfo.title || "Video"}`
          : "Opened capture card in MS Downloader."
      );
    } else {
      showToast((res && res.error) || "Open MS Downloader to connect this browser.", true);
    }
  }

  function makeMenuButton(label, badgeText, badgeClass, onClick, extraClass = "") {
    const btn = document.createElement("button");
    if (extraClass) btn.className = extraClass;
    const lblSpan = document.createElement("span");
    lblSpan.textContent = label;
    btn.appendChild(lblSpan);
    if (badgeText) {
      const b = document.createElement("span");
      b.className = badgeClass ? `badge ${badgeClass}` : "badge";
      b.textContent = badgeText;
      btn.appendChild(b);
    }
    btn.addEventListener("click", (evt) => {
      evt.preventDefault();
      evt.stopPropagation();
      onClick();
    });
    return btn;
  }

  function renderMenu({ loading = false, error = "", options = null, source = "", title = "" }) {
    menuEl.innerHTML = "";

    const header = document.createElement("div");
    header.className = "menu-header";
    const hTitle = document.createElement("div");
    hTitle.className = "menu-title";
    hTitle.textContent = "MS Downloader";
    const hSrc = document.createElement("div");
    hSrc.className = "menu-src";
    hSrc.textContent = source || (activeVideoInfo && activeVideoInfo.source) || "Video";
    header.appendChild(hTitle);
    header.appendChild(hSrc);
    menuEl.appendChild(header);

    menuEl.appendChild(
      makeMenuButton(
        "Choose Quality & Save...",
        "CARD",
        "",
        () => triggerDownload("dialog", "", ""),
        "primary-row"
      )
    );

    const sep = document.createElement("div");
    sep.className = "sep";
    menuEl.appendChild(sep);

    if (loading) {
      const row = document.createElement("div");
      row.className = "status-row";
      row.textContent = "Checking available resolutions...";
      menuEl.appendChild(row);
    }

    if (error) {
      const errRow = document.createElement("div");
      errRow.className = "status-row error";
      errRow.textContent = error;
      menuEl.appendChild(errRow);
    }

    const list = Array.isArray(options) && options.length > 0 ? options : FALLBACK_OPTIONS;
    const videoOpts = list.filter((o) => !o.is_audio_only);
    const audioOpts = list.filter((o) => o.is_audio_only);

    if (videoOpts.length > 0) {
      const vLbl = document.createElement("div");
      vLbl.className = "section-lbl";
      vLbl.textContent = options && options.length > 0 ? "Available Video Qualities" : "Quick Video Presets";
      menuEl.appendChild(vLbl);
      for (const opt of videoOpts) {
        const badge = (opt.ext || "").toUpperCase();
        menuEl.appendChild(
          makeMenuButton(opt.label, badge, "", () =>
            triggerDownload("download", opt.quality, opt.base_label || opt.label)
          )
        );
      }
    }

    if (audioOpts.length > 0) {
      const aSep = document.createElement("div");
      aSep.className = "sep";
      menuEl.appendChild(aSep);
      const aLbl = document.createElement("div");
      aLbl.className = "section-lbl";
      aLbl.textContent = "Audio Only";
      menuEl.appendChild(aLbl);
      for (const opt of audioOpts) {
        const badge = (opt.ext || "AUDIO").toUpperCase();
        menuEl.appendChild(
          makeMenuButton(opt.label, badge, "audio", () =>
            triggerDownload("download", opt.quality, opt.base_label || opt.label)
          )
        );
      }
    }

    if (title && activeVideoInfo) {
      activeVideoInfo.title = title;
    }
  }

  async function openMenuAndProbe() {
    menuOpen = true;
    menuEl.classList.add("open");
    if (!activeVideoInfo) return;

    const targetUrl = activeVideoInfo.url;
    const cached = probeCache.get(targetUrl);
    if (cached && Date.now() - cached.at < 60000) {
      renderMenu({
        loading: false,
        error: cached.data.error || "",
        options: cached.data.options || [],
        source: cached.data.source || activeVideoInfo.source,
        title: cached.data.title || activeVideoInfo.title,
      });
      return;
    }

    renderMenu({ loading: true, source: activeVideoInfo.source });
    const myToken = ++probeToken;
    const resp = await sendRuntimeMessage({
      type: "PROBE_VIDEO",
      url: targetUrl,
      pageUrl: location.href,
    });
    if (myToken !== probeToken || !menuOpen) return;

    if (resp && resp.ok) {
      probeCache.set(targetUrl, { at: Date.now(), data: resp });
      renderMenu({
        loading: false,
        error: resp.error || "",
        options: resp.options || [],
        source: resp.source || activeVideoInfo.source,
        title: resp.title || activeVideoInfo.title,
      });
    } else {
      renderMenu({
        loading: false,
        error: (resp && resp.error) || "Could not inspect video formats from MS Downloader.",
        options: null,
        source: activeVideoInfo.source,
      });
    }
  }

  pillEl.addEventListener("click", (evt) => {
    evt.preventDefault();
    evt.stopPropagation();
    if (evt.target === closeEl) {
      if (activeVideoInfo) dismissedUrl = activeVideoInfo.url;
      closeMenu();
      hideOverlay();
      return;
    }
    if (menuOpen) {
      closeMenu();
    } else {
      openMenuAndProbe();
    }
  });

  document.addEventListener("click", (evt) => {
    if (menuOpen && evt.target !== host) closeMenu();
  });

  function isYouTubeHost() {
    const h = location.hostname.toLowerCase();
    return (
      h === "youtube.com" ||
      h.endsWith(".youtube.com") ||
      h === "youtube-nocookie.com" ||
      h.endsWith(".youtube-nocookie.com")
    );
  }

  function cleanYouTubeTitle() {
    let raw = document.title || "";
    raw = raw.replace(/^\(\d+\)\s*/, "").replace(/\s*-\s*YouTube$/i, "").trim();
    const h1 =
      document.querySelector("ytd-watch-metadata h1 yt-formatted-string") ||
      document.querySelector("h1.ytd-watch-metadata") ||
      document.querySelector("#title h1");
    if (h1 && h1.textContent && h1.textContent.trim()) {
      return h1.textContent.trim();
    }
    return raw || "YouTube Video";
  }

  function getYouTubeVideoEntry() {
    if (!isYouTubeHost()) return null;
    const p = location.pathname || "";
    const params = new URLSearchParams(location.search || "");
    let videoUrl = "";
    if (p === "/watch" && params.get("v")) {
      videoUrl = `https://www.youtube.com/watch?v=${params.get("v")}`;
    } else if (p.startsWith("/shorts/") && p.split("/")[2]) {
      const id = p.split("/")[2].split("?")[0];
      videoUrl = `https://www.youtube.com/shorts/${id}`;
    } else if (p.startsWith("/live/") && p.split("/")[2]) {
      const id = p.split("/")[2].split("?")[0];
      videoUrl = `https://www.youtube.com/live/${id}`;
    } else if (p.startsWith("/embed/") && p.split("/")[2]) {
      const id = p.split("/")[2].split("?")[0];
      videoUrl = `https://www.youtube.com/watch?v=${id}`;
    }
    if (!videoUrl) return null;

    let el =
      document.querySelector("#movie_player") ||
      document.querySelector("ytd-reel-video-renderer[is-active] video") ||
      document.querySelector("video");
    if (el) {
      const r = el.getBoundingClientRect();
      if (r.width < 160 || r.height < 100) el = null;
    }
    return {
      url: videoUrl,
      title: cleanYouTubeTitle(),
      source: "YouTube",
      element: el,
    };
  }

  async function refreshSniffedMedia() {
    const now = Date.now();
    if (now - lastSniffFetch < 2500) return;
    lastSniffFetch = now;
    const resp = await sendRuntimeMessage({ type: "GET_SNIFFED_MEDIA" });
    if (resp && resp.ok && Array.isArray(resp.media)) {
      sniffedMedia = resp.media;
    }
  }

  function getGenericSiteMedia() {
    const found = [];
    const seen = new Set();
    const videos = document.querySelectorAll("video");

    for (const vid of videos) {
      // Explicitly skip DRM-protected media elements
      if (vid.mediaKeys !== null && vid.mediaKeys !== undefined) continue;
      const rect = vid.getBoundingClientRect();
      if (rect.width < 200 || rect.height < 120) continue;

      const candidates = [];
      if (vid.currentSrc) candidates.push(vid.currentSrc);
      if (vid.src) candidates.push(vid.src);
      vid.querySelectorAll("source[src]").forEach((s) => candidates.push(s.src));

      let matchedDirect = "";
      for (const rawSrc of candidates) {
        if (rawSrc && (rawSrc.startsWith("http://") || rawSrc.startsWith("https://"))) {
          matchedDirect = rawSrc;
          break;
        }
      }

      if (matchedDirect && !seen.has(matchedDirect)) {
        seen.add(matchedDirect);
        const fileName = matchedDirect.split("?")[0].split("/").pop() || "";
        found.push({
          url: matchedDirect,
          title: (document.title || fileName || "Web Video").trim(),
          source: "Direct Video",
          element: vid,
        });
        continue;
      }

      // Handle blob:/MSE/HLS/DASH video players on ANY website (news, sports, course, regional video sites, etc.)
      if (sniffedMedia.length > 0) {
        const best =
          sniffedMedia.find((m) => m.isMaster) ||
          sniffedMedia.find((m) => m.isManifest) ||
          sniffedMedia.find((m) => !m.isAudio) ||
          sniffedMedia[0];
        if (best && best.url && !seen.has(best.url)) {
          seen.add(best.url);
          found.push({
            url: best.url,
            title: (document.title || best.title || "Streaming Video").trim(),
            source: best.source || "Stream",
            element: vid,
          });
          continue;
        }
      }

      // Fallback: let yt-dlp inspect the page URL for any supported site
      const pageUrl = location.href;
      if ((pageUrl.startsWith("http://") || pageUrl.startsWith("https://")) && !seen.has(pageUrl)) {
        seen.add(pageUrl);
        found.push({
          url: pageUrl,
          title: (document.title || "Web Video").trim(),
          source: location.hostname.replace(/^www\./, "") || "Web Video",
          element: vid,
        });
      }
    }

    // Also detect HTML5 <audio> music players (for Tamil & other music sites without <video>)
    const audios = document.querySelectorAll("audio");
    for (const aud of audios) {
      if (aud.mediaKeys !== null && aud.mediaKeys !== undefined) continue;
      const candidates = [];
      if (aud.currentSrc) candidates.push(aud.currentSrc);
      if (aud.src) candidates.push(aud.src);
      aud.querySelectorAll("source[src]").forEach((s) => candidates.push(s.src));

      let matchedAudio = "";
      for (const rawSrc of candidates) {
        if (rawSrc && (rawSrc.startsWith("http://") || rawSrc.startsWith("https://"))) {
          matchedAudio = rawSrc;
          break;
        }
      }
      if (!matchedAudio || seen.has(matchedAudio)) continue;
      seen.add(matchedAudio);
      const rect = aud.getBoundingClientRect();
      const visible = rect.width >= 160 && rect.height >= 24;
      const fileName = matchedAudio.split("?")[0].split("#")[0].split("/").pop() || "Audio";
      let cleanTitle = fileName;
      try {
        cleanTitle = decodeURIComponent(fileName);
      } catch (_err) {
        // Ignore bad percent encoding
      }
      found.push({
        url: matchedAudio,
        title: (document.title ? `${document.title} — ${cleanTitle}` : cleanTitle).slice(0, 140),
        source: "Audio",
        element: visible ? aud : null,
      });
    }

    return found;
  }

  function ensureHostMounted() {
    const parent = document.fullscreenElement || document.documentElement;
    if (host.parentNode !== parent) {
      parent.appendChild(host);
    }
  }

  function hideOverlay() {
    host.style.top = "-9999px";
    host.style.left = "-9999px";
  }

  function positionOverlay() {
    if (!activeVideoInfo || !anchorElement || !document.body.contains(anchorElement)) {
      hideOverlay();
      return;
    }
    if (activeVideoInfo.url === dismissedUrl) {
      hideOverlay();
      return;
    }
    const rect = anchorElement.getBoundingClientRect();
    const isAudioEl = anchorElement.tagName && anchorElement.tagName.toLowerCase() === "audio";
    const minH = isAudioEl ? 24 : 100;
    if (
      rect.width < 160 ||
      rect.height < minH ||
      rect.bottom < 20 ||
      rect.top > window.innerHeight - 20 ||
      rect.right < 20 ||
      rect.left > window.innerWidth - 20
    ) {
      hideOverlay();
      return;
    }
    ensureHostMounted();
    const minTop = isYouTubeHost() && !document.fullscreenElement ? 62 : 10;
    const offsetTop = isAudioEl ? Math.max(2, (rect.height - 28) / 2) : 12;
    const top = Math.max(minTop, Math.min(window.innerHeight - 46, rect.top + offsetTop));
    const rightGap = Math.max(12, window.innerWidth - rect.right + 12);
    host.style.top = `${Math.round(top)}px`;
    host.style.left = "auto";
    host.style.right = `${Math.round(rightGap)}px`;
  }

  function scanAndSync() {
    if (location.href !== lastUrl) {
      lastUrl = location.href;
      dismissedUrl = "";
      sniffedMedia = [];
      closeMenu();
    }

    const yt = getYouTubeVideoEntry();
    if (!yt && (document.querySelector("video") || document.querySelector("audio"))) {
      refreshSniffedMedia();
    }
    const entries = yt ? [yt] : getGenericSiteMedia();

    const serializable = entries.map(({ url, title, source }) => ({ url, title, source }));
    const reportKey = JSON.stringify(serializable);
    if (reportKey !== lastReportedKey) {
      lastReportedKey = reportKey;
      sendRuntimeMessage({ type: "REPORT_VIDEOS", videos: serializable });
    }

    const primary = entries.find((e) => e.element) || null;
    if (primary) {
      activeVideoInfo = { url: primary.url, title: primary.title, source: primary.source };
      anchorElement = primary.element;
      positionOverlay();
    } else {
      activeVideoInfo = null;
      anchorElement = null;
      hideOverlay();
    }
  }

  window.addEventListener("yt-navigate-finish", () => setTimeout(scanAndSync, 250));
  window.addEventListener("popstate", () => setTimeout(scanAndSync, 250));
  window.addEventListener("resize", positionOverlay, { passive: true });
  window.addEventListener("scroll", positionOverlay, { passive: true });
  document.addEventListener("fullscreenchange", () => setTimeout(positionOverlay, 100));

  scanAndSync();
  setInterval(scanAndSync, 1000);
})();
