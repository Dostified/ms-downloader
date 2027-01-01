/* MS Downloader toolbar popup logic — fetches real available resolutions & MP3. */
const api = typeof browser !== "undefined" && browser.runtime ? browser : chrome;

const statusBar = document.getElementById("status-bar");
const statusText = document.getElementById("status-text");
const videoList = document.getElementById("video-list");
const extIdInput = document.getElementById("ext-id");
const tokenInput = document.getElementById("pairing-token");
const portInput = document.getElementById("bridge-port");
const setupMsg = document.getElementById("setup-msg");

const FALLBACK_OPTS = [
  { quality: "best_mp4", label: "Best Video (MP4)", base_label: "Best Video (MP4)" },
  { quality: "2160p", label: "2160p 4K (MP4)", base_label: "2160p 4K (MP4)" },
  { quality: "1440p", label: "1440p 2K (MP4)", base_label: "1440p 2K (MP4)" },
  { quality: "1080p", label: "1080p Full HD (MP4)", base_label: "1080p Full HD (MP4)" },
  { quality: "720p", label: "720p HD (MP4)", base_label: "720p HD (MP4)" },
  { quality: "480p", label: "480p SD (MP4)", base_label: "480p SD (MP4)" },
  { quality: "360p", label: "360p Compact (MP4)", base_label: "360p Compact (MP4)" },
  { quality: "audio_mp3", label: "Audio Only (MP3)", base_label: "Audio Only (MP3)" },
  { quality: "audio_m4a", label: "Audio Only (M4A)", base_label: "Audio Only (M4A)" },
];

function sendMsg(payload) {
  return new Promise((resolve) => {
    try {
      const maybe = api.runtime.sendMessage(payload, (resp) => {
        if (api.runtime.lastError) resolve({ ok: false, error: api.runtime.lastError.message });
        else resolve(resp || { ok: false });
      });
      if (maybe && typeof maybe.then === "function") {
        maybe.then((r) => resolve(r || { ok: false })).catch((e) => resolve({ ok: false, error: String(e) }));
      }
    } catch (err) {
      resolve({ ok: false, error: String(err) });
    }
  });
}

function getActiveTab() {
  return new Promise((resolve) => {
    try {
      const maybe = api.tabs.query({ active: true, currentWindow: true }, (tabs) => resolve((tabs && tabs[0]) || null));
      if (maybe && typeof maybe.then === "function") {
        maybe.then((tabs) => resolve((tabs && tabs[0]) || null)).catch(() => resolve(null));
      }
    } catch (_err) {
      resolve(null);
    }
  });
}

function isYouTubeUrl(url) {
  try {
    const u = new URL(url);
    const h = u.hostname.toLowerCase();
    const isYt = h === "youtube.com" || h.endsWith(".youtube.com") || h === "youtu.be";
    if (!isYt) return false;
    return (
      (u.pathname === "/watch" && u.searchParams.get("v")) ||
      u.pathname.startsWith("/shorts/") ||
      u.pathname.startsWith("/live/")
    );
  } catch (_err) {
    return false;
  }
}

function fillSelectOptions(sel, options) {
  sel.innerHTML = "";
  const d = document.createElement("option");
  d.value = "dialog";
  d.textContent = "Choose quality in card...";
  d.dataset.label = "";
  sel.appendChild(d);

  const list = Array.isArray(options) && options.length > 0 ? options : FALLBACK_OPTS;
  for (const opt of list) {
    const o = document.createElement("option");
    o.value = opt.quality;
    o.textContent = opt.label;
    o.dataset.label = opt.base_label || opt.label;
    sel.appendChild(o);
  }
}

function renderVideos(videos, pageUrl) {
  videoList.innerHTML = "";
  if (!videos || videos.length === 0) {
    const empty = document.createElement("div");
    empty.className = "empty";
    empty.textContent = "No video or music detected yet on this tab. Play a video or audio track on any website to detect it here.";
    videoList.appendChild(empty);
    return;
  }

  for (const vid of videos) {
    const card = document.createElement("div");
    card.className = "video-card";

    const title = document.createElement("div");
    title.className = "video-title";
    title.textContent = vid.title || "Video";

    const meta = document.createElement("div");
    meta.className = "video-meta";
    meta.textContent = vid.source || "Video";

    const controls = document.createElement("div");
    controls.className = "card-controls";

    const sel = document.createElement("select");
    fillSelectOptions(sel, FALLBACK_OPTS);

    const btn = document.createElement("button");
    btn.className = "btn-primary";
    btn.textContent = "Download";
    btn.addEventListener("click", async () => {
      const mode = sel.value;
      const chosenOpt = sel.options[sel.selectedIndex];
      const qLabel = chosenOpt && chosenOpt.dataset ? chosenOpt.dataset.label || "" : "";
      btn.disabled = true;
      btn.textContent = "Sending...";
      const res = await sendMsg({
        type: "SEND_VIDEO",
        url: vid.url,
        title: vid.title,
        pageUrl,
        action: mode === "dialog" ? "dialog" : "download",
        quality: mode === "dialog" ? "" : mode,
        qualityLabel: mode === "dialog" ? "" : qLabel,
      });
      if (res && res.ok) {
        btn.textContent = "Started!";
        setTimeout(() => {
          btn.disabled = false;
          btn.textContent = "Download";
        }, 1600);
      } else {
        btn.disabled = false;
        btn.textContent = "Download";
        statusBar.className = "status-bar status-err";
        statusText.textContent = (res && res.error) || "Could not connect to MS Downloader.";
      }
    });

    controls.appendChild(sel);
    controls.appendChild(btn);
    card.appendChild(title);
    card.appendChild(meta);
    card.appendChild(controls);
    videoList.appendChild(card);

    // Probe real resolutions automatically for the first video card
    if (vid === videos[0]) {
      meta.textContent = `${vid.source || "Video"} · Checking qualities...`;
      sendMsg({ type: "PROBE_VIDEO", url: vid.url, pageUrl }).then((probe) => {
        if (probe && probe.ok && Array.isArray(probe.options) && probe.options.length > 0) {
          if (probe.title) {
            title.textContent = probe.title;
            vid.title = probe.title;
          }
          fillSelectOptions(sel, probe.options);
          sel.selectedIndex = 1; // Default to highest actual video resolution
          meta.textContent = `${probe.source || vid.source || "Video"} · ${probe.options.length} options ready`;
        } else if (probe && probe.error) {
          meta.textContent = `${vid.source || "Video"} · ${probe.error.slice(0, 64)}`;
        } else {
          meta.textContent = vid.source || "Video";
        }
      });
    }
  }
}

async function init() {
  extIdInput.value = api.runtime.id || "";
  const settings = await sendMsg({ type: "GET_SETTINGS" });
  if (settings && settings.ok) {
    portInput.value = settings.bridgePort || 45821;
    tokenInput.value = settings.pairingToken || "";
  }

  const ping = await sendMsg({ type: "PING_APP" });
  if (ping && ping.ok && ping.app_running) {
    statusBar.className = "status-bar status-ok";
    const engine = ping.ytdlp_available ? "yt-dlp + ffmpeg ready" : "yt-dlp missing (Settings)";
    statusText.textContent = `Connected (${ping.via || "bridge"}) · ${engine}`;
  } else if (ping && ping.app_running) {
    statusBar.className = "status-bar status-warn";
    statusText.textContent = "App running — pair Extension ID or token below.";
  } else {
    statusBar.className = "status-bar status-err";
    statusText.textContent = (ping && ping.error) || "MS Downloader desktop app not running.";
  }

  const tab = await getActiveTab();
  if (!tab) {
    renderVideos([], "");
    return;
  }
  const tabResp = await sendMsg({ type: "GET_TAB_VIDEOS", tabId: tab.id });
  let videos = (tabResp && tabResp.videos) || [];
  if (videos.length === 0 && tab.url && isYouTubeUrl(tab.url)) {
    videos = [
      {
        url: tab.url,
        title: (tab.title || "YouTube Video").replace(/\s*-\s*YouTube$/i, ""),
        source: "YouTube",
      },
    ];
  }
  renderVideos(videos, tab.url || "");
}

document.getElementById("btn-open-app").addEventListener("click", async () => {
  await sendMsg({ type: "OPEN_APP" });
});

document.getElementById("btn-copy-id").addEventListener("click", async () => {
  try {
    await navigator.clipboard.writeText(extIdInput.value);
    setupMsg.textContent = "Extension ID copied!";
  } catch (_err) {
    extIdInput.select();
    document.execCommand("copy");
    setupMsg.textContent = "Extension ID selected.";
  }
});

document.getElementById("btn-save-pair").addEventListener("click", async () => {
  await sendMsg({
    type: "SAVE_SETTINGS",
    bridgePort: Number(portInput.value) || 45821,
    pairingToken: tokenInput.value.trim(),
  });
  setupMsg.textContent = "Saved! Re-checking connection...";
  init();
});

init();
