package org.msdownloader.app

import java.util.UUID

enum class DownloadStatus {
    QUEUED,
    DOWNLOADING,
    PAUSED,
    COMPLETED,
    FAILED,
}

data class FormatOption(
    val id: String,
    val label: String,
    val badge: String,
    val formatSelector: String,
    val isAudio: Boolean = false,
    val audioFormat: String = "",
    val sizeHint: Long = -1L,
    val height: Int = 0,
    val isDirect: Boolean = false,
)

data class MediaProbeResult(
    val title: String = "",
    val durationSeconds: Long = -1L,
    val site: String = "",
    val isDirect: Boolean = false,
    val options: List<FormatOption> = defaultFormatPresets(),
    val error: String = "",
)

data class DownloadTask(
    val id: String = UUID.randomUUID().toString().take(12),
    val url: String,
    val title: String,
    val filename: String,
    val pageUrl: String = "",
    val qualityLabel: String = "",
    val isYtDlp: Boolean = false,
    val formatSelector: String = "",
    val isAudio: Boolean = false,
    val audioFormat: String = "",
    val status: DownloadStatus = DownloadStatus.QUEUED,
    val stage: String = "Queued",
    val progress: Float = 0f,
    val downloadedBytes: Long = 0L,
    val totalBytes: Long = -1L,
    val speedBytesPerSec: Long = 0L,
    val etaSeconds: Long = -1L,
    val contentUri: String = "",
    val mimeType: String = "application/octet-stream",
    val error: String = "",
    val createdAt: Long = System.currentTimeMillis(),
)

data class AndroidUpdateInfo(
    val available: Boolean,
    val currentVersion: String,
    val latestVersion: String = "",
    val assetName: String = "",
    val downloadUrl: String = "",
    val assetSize: Long = -1L,
    val expectedSha256: String = "",
    val error: String = "",
)

fun videoQualitySelector(height: Int): String =
    "bestvideo[height<=$height][ext=mp4]+bestaudio[ext=m4a]/bestvideo[height<=$height]+bestaudio/best[height<=$height]/best"

fun defaultFormatPresets(): List<FormatOption> = listOf(
    FormatOption(
        id = "best",
        label = "Best Video (MP4)",
        badge = "MP4",
        formatSelector = "bestvideo[ext=mp4]+bestaudio[ext=m4a]/bestvideo+bestaudio/best[ext=mp4]/best",
    ),
    FormatOption(
        id = "h_1080",
        label = "1080p Full HD",
        badge = "MP4",
        formatSelector = videoQualitySelector(1080),
        height = 1080,
    ),
    FormatOption(
        id = "h_720",
        label = "720p HD",
        badge = "MP4",
        formatSelector = videoQualitySelector(720),
        height = 720,
    ),
    FormatOption(
        id = "h_480",
        label = "480p SD",
        badge = "MP4",
        formatSelector = videoQualitySelector(480),
        height = 480,
    ),
    FormatOption(
        id = "h_360",
        label = "360p Compact",
        badge = "MP4",
        formatSelector = videoQualitySelector(360),
        height = 360,
    ),
    FormatOption(
        id = "audio_mp3",
        label = "Audio Only (MP3)",
        badge = "MP3",
        formatSelector = "bestaudio/best",
        isAudio = true,
        audioFormat = "mp3",
    ),
    FormatOption(
        id = "audio_m4a",
        label = "Audio Only (M4A)",
        badge = "M4A",
        formatSelector = "bestaudio[ext=m4a]/bestaudio/best",
        isAudio = true,
        audioFormat = "m4a",
    ),
)

fun qualityLabelForHeight(height: Int): String = when {
    height >= 4320 -> "${height}p 8K"
    height >= 2160 -> "${height}p 4K"
    height >= 1440 -> "${height}p 2K"
    height >= 1080 -> "${height}p Full HD"
    height >= 720 -> "${height}p HD"
    height >= 480 -> "${height}p SD"
    height >= 360 -> "${height}p Compact"
    else -> "${height}p"
}

fun formatBytes(bytes: Long): String {
    if (bytes <= 0L) return "â€”"
    var value = bytes.toDouble()
    val units = arrayOf("B", "KB", "MB", "GB", "TB")
    var idx = 0
    while (value >= 1024.0 && idx < units.lastIndex) {
        value /= 1024.0
        idx++
    }
    return if (idx == 0) "${value.toLong()} ${units[idx]}" else String.format("%.1f %s", value, units[idx])
}

fun formatSpeed(bytesPerSec: Long): String =
    if (bytesPerSec <= 0L) "â€”" else "${formatBytes(bytesPerSec)}/s"

fun formatEta(seconds: Long): String {
    if (seconds < 0L) return "â€”"
    val hrs = seconds / 3600
    val mins = (seconds % 3600) / 60
    val secs = seconds % 60
    return when {
        hrs > 0 -> String.format("%dh %02dm", hrs, mins)
        mins > 0 -> String.format("%dm %02ds", mins, secs)
        else -> "${secs}s"
    }
}

fun formatDuration(seconds: Long): String {
    if (seconds <= 0L) return ""
    val hrs = seconds / 3600
    val mins = (seconds % 3600) / 60
    val secs = seconds % 60
    return if (hrs > 0) String.format("%d:%02d:%02d", hrs, mins, secs) else String.format("%d:%02d", mins, secs)
}

fun isValidHttpUrl(url: String): Boolean {
    val trimmed = url.trim()
    return (trimmed.startsWith("http://", ignoreCase = true) ||
        trimmed.startsWith("https://", ignoreCase = true)) &&
        !trimmed.contains('\n') && !trimmed.contains('\r')
}

fun isManifestUrl(url: String): Boolean {
    val path = url.substringBefore('?').substringBefore('#').lowercase()
    return path.endsWith(".m3u8") || path.endsWith(".mpd")
}

fun isDirectMediaUrl(url: String): Boolean {
    val path = url.substringBefore('?').substringBefore('#').lowercase()
    val exts = listOf(
        ".mp4", ".webm", ".mkv", ".mov", ".m4v", ".ogv", ".avi",
        ".mp3", ".m4a", ".aac", ".ogg", ".opus", ".wav", ".flac",
    )
    return exts.any { path.endsWith(it) }
}

fun isYouTubePageUrl(url: String): Boolean {
    val low = url.lowercase()
    return low.contains("://youtube.com/watch") ||
        low.contains("://www.youtube.com/watch") ||
        low.contains("://m.youtube.com/watch") ||
        low.contains("://youtube.com/shorts/") ||
        low.contains("://m.youtube.com/shorts/") ||
        low.contains("://www.youtube.com/shorts/") ||
        low.contains("://youtu.be/")
}

fun siteLabelForUrl(url: String): String {
    val low = url.lowercase()
    return when {
        low.contains("youtube.com") || low.contains("youtu.be") -> "YouTube"
        low.contains("vimeo.com") -> "Vimeo"
        low.contains("instagram.com") -> "Instagram"
        low.contains("facebook.com") || low.contains("fb.watch") -> "Facebook"
        low.contains("twitter.com") || low.contains("x.com") -> "X / Twitter"
        low.contains("reddit.com") -> "Reddit"
        low.contains("dailymotion.com") -> "Dailymotion"
        isManifestUrl(url) -> "HLS / DASH Stream"
        isDirectMediaUrl(url) -> "Direct Media"
        else -> "Web Video"
    }
}

fun cleanVideoUrl(rawUrl: String): String {
    val trimmed = rawUrl.trim()
    val low = trimmed.lowercase()
    if (low.contains("youtube.com/watch") || low.contains("m.youtube.com/watch")) {
        val vParam = Regex("[?&]v=([A-Za-z0-9_-]{6,})").find(trimmed)?.groupValues?.getOrNull(1)
        if (!vParam.isNullOrBlank()) {
            return "https://www.youtube.com/watch?v=$vParam"
        }
    }
    if (low.contains("instagram.com/reel/") || low.contains("instagram.com/p/") || low.contains("instagram.com/tv/")) {
        return trimmed.substringBefore('?')
    }
    if (low.contains("facebook.com/") || low.contains("fb.watch/")) {
        // Keep query params for facebook.com/watch?v=..., strip tracking params like ?mibextid=...
        return if (low.contains("watch")) {
            val vParam = Regex("[?&]v=([0-9]+)").find(trimmed)?.groupValues?.getOrNull(1)
            if (!vParam.isNullOrBlank()) "https://www.facebook.com/watch/?v=$vParam" else trimmed
        } else {
            trimmed.substringBefore('?')
        }
    }
    return trimmed
}

fun friendlyYtDlpError(raw: String): String {
    val cleaned = raw
        .replace('\uFFFD', '\'')
        .replace(Regex("\u001B\\[[;\\d]*m"), "")
        .trim()
    val low = cleaned.lowercase()
    return when {
        low.contains("drm") || low.contains("widevine") || low.contains("fairplay") || low.contains("playready") ->
            "This video is DRM-protected and cannot be downloaded."
        low.contains("private video") || low.contains("members-only") || low.contains("join this channel") ||
            low.contains("paid") || low.contains("requires payment") ->
            "This video is private, paid, or members-only."
        low.contains("not a bot") || low.contains("sign in to confirm") ->
            "YouTube requested bot verification on this network. MS Downloader never bypasses bot checks or asks for account cookies. Try again later or switch networks."
        low.contains("video unavailable") || low.contains("not available") ->
            "This video is unavailable or restricted in your region."
        low.contains("no video formats") || low.contains("unsupported url") ->
            "No downloadable non-DRM media was found at this URL."
        low.contains("403") || low.contains("forbidden") ->
            "YouTube returned HTTP 403 Forbidden. Updating yt-dlp automatically â€” tap Retry to resume from saved progress."
        low.contains("unable to resolve host") || low.contains("failed to connect") || low.contains("timed out") ->
            "Network error while fetching video info. Check your internet connection and retry."
        cleaned.isNotBlank() -> cleaned.lineSequence().firstOrNull { it.contains("ERROR", ignoreCase = true) }
            ?.replace(Regex("^ERROR:\\s*"), "")
            ?.take(220)
            ?: cleaned.take(220)
        else -> "Could not fetch video details."
    }
}

fun sanitizeFilename(raw: String, fallback: String = "download.mp4"): String {
    val base = raw.replace('\\', '/').substringAfterLast('/').trim()
    val cleaned = base.replace(Regex("[<>:\"/\\\\|?*\\x00-\\x1f]"), "_").trim(' ', '.')
    return if (cleaned.isNotEmpty()) cleaned.take(120) else fallback
}

fun guessMimeType(filename: String, fallback: String = "application/octet-stream"): String {
    val ext = filename.substringAfterLast('.', "").lowercase()
    return when (ext) {
        "mp4", "m4v" -> "video/mp4"
        "webm" -> "video/webm"
        "mkv" -> "video/x-matroska"
        "mov" -> "video/quicktime"
        "ogv" -> "video/ogg"
        "mp3" -> "audio/mpeg"
        "m4a" -> "audio/mp4"
        "aac" -> "audio/aac"
        "ogg", "opus" -> "audio/ogg"
        "wav" -> "audio/wav"
        "flac" -> "audio/flac"
        else -> fallback
    }
}
