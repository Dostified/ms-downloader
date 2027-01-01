/* MS Downloader background script — compatible with Chromium MV3 and Firefox MV3. */
const HOST_NAME = "com.msdownloader.host";
const TOKEN_HEADER = "X-MSDownloader-Token";
const DEFAULT_PORT = 45821;
const api = typeof browser !== "undefined" && browser.runtime ? browser : chrome;

/** @type {Map<number, Array<object>>} */
const tabVideos = new Map();
/** @type {Map<number, Array<object>>} */
const tabSniffed = new Map();

const MEDIA_EXT_RE = /\.(mp4|webm|mkv|mov|m4v|ogv|flv|avi|mp3|m4a|aac|ogg|opus|wav|flac|m3u8|mpd)(\?|#|$)/i;
const AUDIO_EXT_RE = /\.(mp3|m4a|aac|ogg|opus|wav|flac)(\?|#|$)/i;
const IGNORE_URL_RE = /(googlevideo\.com|doubleclick\.net|googlesyndication\.com|widevine|playready|fairplay|\/license|\/drm|\.(ts|m4s|cmfv|cmfa|vtt|srt|jpg|jpeg|png|webp|gif|svg|css|js)(\?|#|$))/i;

function detectBrowserName() {
  const ua = navigator.userAgent || "";
  if (ua.includes("Edg/")) return "Edge";
  if (ua.includes("OPR/") || ua.includes("Opera")) return "Opera";
  if (ua.includes("Vivaldi/")) return "Vivaldi";
  if (ua.includes("Brave")) return "Brave";
  if (ua.includes("Firefox/")) return "Firefox";
  if (ua.includes("Chrome/")) return "Chrome";
  return "Browser";
}

function sendNative(payload) {
  return new Promise((resolve) => {
    try {
      const maybePromise = api.runtime.sendNativeMessage(HOST_NAME, payload, (response) => {
        const lastErr = api.runtime.lastError;
        if (lastErr) {
          resolve({ ok: false, error: lastErr.message || "Native messaging error", nativeError: true });
        } else {
          resolve(response || { ok: false, error: "Empty response from native host" });
        }
      });
      if (maybePromise && typeof maybePromise.then === "function") {
        maybePromise
          .then((resp) => resolve(resp || { ok: false, error: "Empty response" }))
          .catch((err) =>
            resolve({ ok: false, error: err && err.message ? err.message : String(err), nativeError: true })
          );
      }
    } catch (err) {
      resolve({ ok: false, error: err && err.message ? err.message : String(err), nativeError: true });
    }
  });
}

function storageGet(keys) {
  return new Promise((resolve) => {
    try {
      const maybe = api.storage.local.get(keys, (items) => resolve(items || {}));
      if (maybe && typeof maybe.then === "function") {
        maybe.then((items) => resolve(items || {})).catch(() => resolve({}));
      }
    } catch (_err) {
      resolve({});
    }
  });
}

function storageSet(obj) {
  return new Promise((resolve) => {
    try {
      const maybe = api.storage.local.set(obj, () => resolve());
      if (maybe && typeof maybe.then === "function") {
        maybe.then(() => resolve()).catch(() => resolve());
      }
    } catch (_err) {
      resolve();
    }
  });
}

async function httpBridgeRequest(path, method = "GET", body = null) {
  const cfg = await storageGet(["bridgePort", "pairingToken"]);
  const port = Number(cfg.bridgePort) || DEFAULT_PORT;
  const token = String(cfg.pairingToken || "").trim();
  const headers = { Accept: "application/json" };
  if (body !== null) headers["Content-Type"] = "application/json";
  if (token) headers[TOKEN_HEADER] = token;

  try {
    const resp = await fetch(`http://127.0.0.1:${port}${path}`, {
      method,
      headers,
      body: body !== null ? JSON.stringify(body) : undefined,
    });
    const data = await resp.json().catch(() => ({}));
    if (!resp.ok) {
      return { ok: false, status: resp.status, error: data.error || `HTTP ${resp.status}` };
    }
    return { ok: true, status: resp.status, ...data };
  } catch (_err) {
    return { ok: false, status: 0, error: "Desktop app is not running." };
  }
}

async function sendToDesktop(message) {
  const nativeResp = await sendNative(message);
  if (nativeResp && (nativeResp.ok || (!nativeResp.nativeError && nativeResp.error))) {
    // If native host genuinely replied (even with a probe error like DRM/sign-in), trust it directly
    if (nativeResp.ok || message.type === "PROBE_VIDEO") {
      return { ...nativeResp, via: "native" };
    }
  }

  // Fallback to authenticated loopback bridge when user configured pairing token
  const cfg = await storageGet(["pairingToken"]);
  if (cfg.pairingToken) {
    if (message.type === "PING") {
      const health = await httpBridgeRequest("/api/status", "GET");
      return {
        ok: health.ok,
        app_running: health.ok,
        ytdlp_available: Boolean(health.ytdlp_available),
        ffmpeg_available: Boolean(health.ffmpeg_available),
        version: health.version || "",
        via: "loopback",
        error: health.ok ? "" : health.error,
      };
    }
    if (message.type === "OPEN_APP") {
      const res = await httpBridgeRequest("/api/show", "POST", {});
      return { ...res, via: "loopback" };
    }
    if (message.type === "PROBE_VIDEO") {
      const res = await httpBridgeRequest("/api/probe", "POST", {
        url: message.url,
        page_url: message.page_url || "",
      });
      return { ...res, via: "loopback" };
    }
    if (message.type === "VIDEO_REQUEST") {
      const res = await httpBridgeRequest("/api/detect", "POST", {
        url: message.url,
        title: message.title || "",
        page_url: message.page_url || "",
        browser: message.browser || detectBrowserName(),
        quality: message.quality || "",
        quality_label: message.quality_label || "",
        action: message.action || "dialog",
      });
      return { ...res, via: "loopback" };
    }
  }

  if (message.type === "PING") {
    const health = await httpBridgeRequest("/health", "GET");
    return {
      ok: false,
      app_running: health.ok,
      ytdlp_available: Boolean(health.ytdlp_available),
      ffmpeg_available: Boolean(health.ffmpeg_available),
      version: health.version || "",
      error: health.ok
        ? "MS Downloader is running, but this extension is not paired yet. Copy the Extension ID below into Connect Browsers, or paste the Pairing Token."
        : nativeResp.error || "MS Downloader is not running or not registered.",
    };
  }

  if (nativeResp && nativeResp.nativeError && /forbidden/i.test(String(nativeResp.error || ""))) {
    return {
      ok: false,
      error:
        "Extension needs a quick Reload after updating MS Downloader (or paste your Extension ID in Connect Browsers).",
    };
  }

  return {
    ok: false,
    error:
      nativeResp.error ||
      "Connect this extension in MS Downloader → Connect Browsers (register Extension ID or enter Pairing Token).",
  };
}

function mergeTabVideos(tabId) {
  const reported = tabVideos.get(tabId) || [];
  const sniffed = tabSniffed.get(tabId) || [];
  const out = [];
  const seen = new Set();
  for (const item of [...reported, ...sniffed]) {
    if (item && item.url && !seen.has(item.url)) {
      seen.add(item.url);
      out.push(item);
    }
  }
  return out;
}

function updateBadge(tabId) {
  if (typeof tabId !== "number" || tabId < 0) return;
  const count = mergeTabVideos(tabId).length;
  const actionApi = api.action || api.browserAction;
  if (!actionApi) return;
  try {
    actionApi.setBadgeText({ tabId, text: count > 0 ? String(count) : "" });
    if (count > 0 && actionApi.setBadgeBackgroundColor) {
      actionApi.setBadgeBackgroundColor({ tabId, color: "#0EA5E9" });
    }
  } catch (_err) {
    // Ignore tabs closed mid-update
  }
}

// Passive non-blocking observer for direct video files & HLS/DASH manifests on any website
if (api.webRequest && api.webRequest.onHeadersReceived) {
  try {
    api.webRequest.onHeadersReceived.addListener(
      (details) => {
        if (!details || details.tabId < 0) return;
        const url = String(details.url || "");
        if (!url.startsWith("http://") && !url.startsWith("https://")) return;
        if (IGNORE_URL_RE.test(url)) return;

        let contentType = "";
        let contentLength = 0;
        let dispositionName = "";
        const headers = details.responseHeaders || [];
        for (const h of headers) {
          const name = String(h.name || "").toLowerCase();
          if (name === "content-type") contentType = String(h.value || "").toLowerCase();
          else if (name === "content-length") contentLength = Number(h.value || 0) || 0;
          else if (name === "content-disposition") {
            const val = String(h.value || "");
            const mUtf8 = val.match(/filename\*\s*=\s*UTF-8''([^;\r\n]+)/i);
            const mPlain = val.match(/filename\s*=\s*"?([^";\r\n]+)"?/i);
            dispositionName = (mUtf8 && mUtf8[1]) || (mPlain && mPlain[1]) || "";
          }
        }

        const isManifest =
          /\.(m3u8|mpd)(\?|#|$)/i.test(url) ||
          contentType.includes("mpegurl") ||
          contentType.includes("dash+xml");
        const isAudio =
          !isManifest &&
          (AUDIO_EXT_RE.test(url) || contentType.startsWith("audio/"));
        const isDirectMedia =
          !isManifest &&
          (MEDIA_EXT_RE.test(url) ||
            contentType.startsWith("video/") ||
            contentType.startsWith("audio/"));

        if (!isManifest && !isDirectMedia) return;
        // Skip tiny UI sound effects / 1-byte probes while keeping short music clips
        const minBytes = isAudio ? 40000 : 120000;
        if (!isManifest && contentLength > 0 && contentLength < minBytes) return;
        // Skip ranged chunk requests (e.g. byte ranges inside MSE players)
        if (/(&|\?)(range|bytestart|sq)=/i.test(url)) return;

        const list = tabSniffed.get(details.tabId) || [];
        if (list.some((x) => x.url === url)) return;
        const urlName = url.split("?")[0].split("#")[0].split("/").pop() || (isAudio ? "Audio" : "Stream");
        let title = dispositionName || urlName;
        try {
          title = decodeURIComponent(title);
        } catch (_err) {
          // Keep raw filename if not valid percent-encoding
        }
        const isMaster = isManifest && /master|index|playlist/i.test(url);
        const entry = {
          url,
          title: title.slice(0, 120),
          source: isManifest ? "Stream" : isAudio ? "Audio" : "Direct Video",
          size: contentLength > 0 ? contentLength : null,
          isManifest,
          isMaster,
          isAudio,
          contentType,
          pageUrl: details.documentUrl || details.initiator || "",
        };
        if (isMaster) {
          list.unshift(entry);
        } else {
          // Keep master manifests ahead of individual sub-playlists / small clips
          const firstNonMaster = list.findIndex((x) => !x.isMaster);
          if (firstNonMaster >= 0) list.splice(firstNonMaster, 0, entry);
          else list.push(entry);
        }
        tabSniffed.set(details.tabId, list.slice(0, 12));
        updateBadge(details.tabId);
      },
      { urls: ["http://*/*", "https://*/*"], types: ["media", "xmlhttprequest", "other"] },
      ["responseHeaders"]
    );
  } catch (_err) {
    // Some browsers restrict listener options; gracefully skip sniffing
  }
}

api.tabs.onRemoved.addListener((tabId) => {
  tabVideos.delete(tabId);
  tabSniffed.delete(tabId);
});

api.tabs.onUpdated.addListener((tabId, changeInfo) => {
  if (changeInfo.status === "loading" && changeInfo.url) {
    tabVideos.delete(tabId);
    tabSniffed.delete(tabId);
    updateBadge(tabId);
  }
});

// Context menu: right-click any YouTube/video page or link to send to MS Downloader
if (api.runtime.onInstalled) {
  api.runtime.onInstalled.addListener(() => {
    try {
      api.contextMenus.removeAll(() => {
        api.contextMenus.create({
          id: "msdownloader-download-page",
          title: "Download video with MS Downloader",
          contexts: ["page", "video", "link"],
        });
      });
    } catch (_err) {
      // Ignore if contextMenus unavailable
    }
  });
}

if (api.contextMenus && api.contextMenus.onClicked) {
  api.contextMenus.onClicked.addListener((info, tab) => {
    const targetUrl = info.srcUrl || info.linkUrl || info.pageUrl || (tab && tab.url) || "";
    if (!targetUrl.startsWith("http://") && !targetUrl.startsWith("https://")) return;
    sendToDesktop({
      type: "VIDEO_REQUEST",
      url: targetUrl,
      title: (tab && tab.title) || "",
      page_url: info.pageUrl || (tab && tab.url) || "",
      browser: detectBrowserName(),
      action: "dialog",
    });
  });
}

api.runtime.onMessage.addListener((msg, sender, sendResponse) => {
  if (!msg || typeof msg !== "object") return false;

  if (msg.type === "REPORT_VIDEOS") {
    const tabId = sender && sender.tab ? sender.tab.id : -1;
    if (tabId >= 0) {
      const existing = tabVideos.get(tabId) || [];
      const incoming = Array.isArray(msg.videos) ? msg.videos : [];
      const frameKey = sender.frameId || 0;
      const kept = existing.filter((item) => item.frameId !== frameKey);
      const merged = [...kept];
      const seenUrls = new Set(merged.map((v) => v.url));
      for (const vid of incoming) {
        if (vid && typeof vid.url === "string" && !seenUrls.has(vid.url)) {
          seenUrls.add(vid.url);
          merged.push({ ...vid, frameId: frameKey });
        }
      }
      tabVideos.set(tabId, merged);
      updateBadge(tabId);
    }
    sendResponse({ ok: true });
    return false;
  }

  if (msg.type === "GET_SNIFFED_MEDIA") {
    const tabId = sender && sender.tab ? sender.tab.id : Number(msg.tabId);
    sendResponse({ ok: true, media: tabSniffed.get(tabId) || [] });
    return false;
  }

  if (msg.type === "GET_TAB_VIDEOS") {
    const tabId = Number(msg.tabId);
    sendResponse({ ok: true, videos: mergeTabVideos(tabId) });
    return false;
  }

  if (msg.type === "GET_SETTINGS") {
    storageGet(["bridgePort", "pairingToken"]).then((cfg) => {
      sendResponse({
        ok: true,
        bridgePort: Number(cfg.bridgePort) || DEFAULT_PORT,
        pairingToken: String(cfg.pairingToken || ""),
      });
    });
    return true;
  }

  if (msg.type === "SAVE_SETTINGS") {
    storageSet({
      bridgePort: Number(msg.bridgePort) || DEFAULT_PORT,
      pairingToken: String(msg.pairingToken || "").trim(),
    }).then(() => sendResponse({ ok: true }));
    return true;
  }

  if (msg.type === "PING_APP") {
    sendToDesktop({ type: "PING" }).then((res) => sendResponse(res));
    return true;
  }

  if (msg.type === "OPEN_APP") {
    sendToDesktop({ type: "OPEN_APP" }).then((res) => sendResponse(res));
    return true;
  }

  if (msg.type === "PROBE_VIDEO") {
    sendToDesktop({
      type: "PROBE_VIDEO",
      url: String(msg.url || "").trim(),
      page_url: String(msg.pageUrl || (sender && sender.tab ? sender.tab.url : "") || "").trim(),
    }).then((res) => sendResponse(res));
    return true;
  }

  if (msg.type === "SEND_VIDEO") {
    sendToDesktop({
      type: "VIDEO_REQUEST",
      url: String(msg.url || "").trim(),
      title: String(msg.title || "").trim(),
      page_url: String(msg.pageUrl || (sender && sender.tab ? sender.tab.url : "") || "").trim(),
      browser: detectBrowserName(),
      quality: String(msg.quality || "").trim(),
      quality_label: String(msg.qualityLabel || "").trim(),
      action: String(msg.action || "dialog").trim(),
    }).then((res) => sendResponse(res));
    return true;
  }

  return false;
});
