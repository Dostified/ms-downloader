package org.msdownloader.app

import android.content.ContentValues
import android.content.Context
import android.net.Uri
import android.os.Build
import android.os.Environment
import android.provider.MediaStore
import android.provider.OpenableColumns
import com.yausername.youtubedl_android.YoutubeDL
import com.yausername.youtubedl_android.YoutubeDLRequest
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.io.FileOutputStream
import java.io.RandomAccessFile
import java.net.HttpURLConnection
import java.net.URL
import java.util.concurrent.ConcurrentHashMap
import java.util.concurrent.atomic.AtomicBoolean

/**
 * Dual download engine:
 *  - Fast resumable HTTP/HTTPS downloader for direct video & music files.
 *  - Bundled yt-dlp + FFmpeg (youtubedl-android) for YouTube, HLS/DASH, and 1,000+ public non-DRM sites.
 * Saves finished files cleanly into Downloads/MS Downloader without sign-in or cookies.
 */
class DownloadEngine(private val context: Context) {
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    private val prefs = context.getSharedPreferences("msdownloader_prefs", Context.MODE_PRIVATE)
    private val partDir = File(context.filesDir, "downloads").apply { mkdirs() }
    private val ytTmpDir = File(context.filesDir, "ytdlp_tmp").apply { mkdirs() }
    private val flags = ConcurrentHashMap<String, Pair<AtomicBoolean, AtomicBoolean>>() // pause, cancel
    private val cancelledYtIds = ConcurrentHashMap.newKeySet<String>()

    private val _tasks = MutableStateFlow(loadTasks())
    val tasks: StateFlow<List<DownloadTask>> = _tasks.asStateFlow()

    /** Immediately saves any shared document/file URI into Downloads/MS Downloader and adds it to the list. */
    suspend fun saveSharedUris(uris: List<Uri>): List<DownloadTask> = withContext(Dispatchers.IO) {
        val saved = mutableListOf<DownloadTask>()
        val resolver = context.contentResolver
        for (uri in uris) {
            runCatching {
                var displayName = ""
                var reportedSize = -1L
                resolver.query(uri, arrayOf(OpenableColumns.DISPLAY_NAME, OpenableColumns.SIZE), null, null, null)?.use { c ->
                    if (c.moveToFirst()) {
                        val nameIdx = c.getColumnIndex(OpenableColumns.DISPLAY_NAME)
                        val sizeIdx = c.getColumnIndex(OpenableColumns.SIZE)
                        if (nameIdx >= 0 && !c.isNull(nameIdx)) displayName = c.getString(nameIdx)
                        if (sizeIdx >= 0 && !c.isNull(sizeIdx)) reportedSize = c.getLong(sizeIdx)
                    }
                }
                val rawMime = resolver.getType(uri).orEmpty().ifBlank { "application/octet-stream" }
                val cleanName = sanitizeFilename(
                    displayName.ifBlank { "shared_${System.currentTimeMillis()}" },
                    "shared_file",
                )
                val ext = cleanName.substringAfterLast('.', "").uppercase().ifBlank { "FILE" }
                val isAudio = rawMime.startsWith("audio/")

                val tempFile = File(partDir, "shared_${System.currentTimeMillis()}_${cleanName.take(40)}")
                var copied = 0L
                resolver.openInputStream(uri)?.use { input ->
                    FileOutputStream(tempFile).use { out ->
                        copied = input.copyTo(out)
                    }
                } ?: return@runCatching

                val finalSize = if (copied > 0L) copied else reportedSize
                val savedUri = publishToDownloads(tempFile, cleanName, guessMimeType(cleanName, rawMime))
                tempFile.delete()

                val task = DownloadTask(
                    url = uri.toString(),
                    title = cleanName.substringBeforeLast('.').ifBlank { cleanName },
                    filename = cleanName,
                    qualityLabel = ext,
                    isAudio = isAudio,
                    status = DownloadStatus.COMPLETED,
                    stage = "Saved",
                    progress = 100f,
                    downloadedBytes = finalSize,
                    totalBytes = finalSize,
                    contentUri = savedUri.toString(),
                    mimeType = guessMimeType(cleanName, rawMime),
                )
                _tasks.update { listOf(task) + it }
                saved += task
            }
        }
        if (saved.isNotEmpty()) saveTasks()
        saved
    }

    /** Automatically inspects a URL to return title, duration, and all available non-DRM resolutions + MP3/M4A. */
    suspend fun probeMedia(url: String, fallbackTitle: String = ""): MediaProbeResult = withContext(Dispatchers.IO) {
        val cleanUrl = cleanVideoUrl(url)
        if (!isValidHttpUrl(cleanUrl)) {
            return@withContext MediaProbeResult(
                title = fallbackTitle,
                site = "Invalid URL",
                options = defaultFormatPresets(),
                error = "Please enter a valid http:// or https:// URL.",
            )
        }

        // Fast path for direct non-manifest media files (.mp4, .mp3, .m4a, etc.)
        if (isDirectMediaUrl(cleanUrl) && !isManifestUrl(cleanUrl)) {
            val guessed = guessFilename(cleanUrl, fallbackTitle)
            val ext = guessed.substringAfterLast('.', "mp4").uppercase()
            val isAudio = guessMimeType(guessed).startsWith("audio/")
            return@withContext MediaProbeResult(
                title = guessed.substringBeforeLast('.').ifBlank { fallbackTitle.ifBlank { "Media" } },
                site = "Direct Media",
                isDirect = true,
                options = listOf(
                    FormatOption(
                        id = "direct",
                        label = if (isAudio) "Direct Audio ($ext)" else "Direct File ($ext)",
                        badge = ext,
                        formatSelector = "",
                        isAudio = isAudio,
                        audioFormat = if (isAudio) ext.lowercase() else "",
                        isDirect = true,
                    ),
                ),
            )
        }

        val ready = MSDownloaderApplication.ensureEngineReady(context)
        if (ready.isFailure) {
            return@withContext MediaProbeResult(
                title = fallbackTitle,
                site = siteLabelForUrl(cleanUrl),
                options = defaultFormatPresets(),
                error = "Download engine is still initializing: ${MSDownloaderApplication.lastInitError()}",
            )
        }

        runCatching {
            val request = YoutubeDLRequest(cleanUrl).apply {
                addOption("--no-playlist")
                addOption("--no-warnings")
                addOption("--socket-timeout", "20")
                addOption("--encoding", "utf-8")
            }
            val info = YoutubeDL.getInstance().getInfo(request)
            val formats = info.formats.orEmpty()

            // Refuse DRM-only streams cleanly
            val nonDrmFormats = formats.filterNot { isFormatDrm(it) }
            if (formats.isNotEmpty() && nonDrmFormats.isEmpty()) {
                return@withContext MediaProbeResult(
                    title = info.title ?: fallbackTitle,
                    site = siteLabelForUrl(cleanUrl),
                    options = emptyList(),
                    error = "This video is DRM-protected and cannot be downloaded.",
                )
            }

            // Collect best approximate file size per distinct video height
            val sizeByHeight = linkedMapOf<Int, Long>()
            var bestAudioSize = -1L
            for (fmt in nonDrmFormats) {
                val ext = fmt.ext.orEmpty().lowercase()
                if (ext == "mhtml" || ext == "srt" || ext == "vtt") continue
                val vcodec = fmt.vcodec.orEmpty().lowercase()
                val acodec = fmt.acodec.orEmpty().lowercase()
                val height = fmt.height
                val size = readFormatSize(fmt)

                val isVideo = height >= 144 && vcodec != "none"
                val isAudioOnly = (vcodec == "none" || vcodec.isEmpty()) && acodec != "none" && acodec.isNotEmpty()

                if (isVideo) {
                    val prev = sizeByHeight[height] ?: -1L
                    if (size > prev) sizeByHeight[height] = size
                } else if (isAudioOnly && size > bestAudioSize) {
                    bestAudioSize = size
                }
            }

            val options = mutableListOf<FormatOption>()
            options += FormatOption(
                id = "best",
                label = "Best Video (MP4)",
                badge = "MP4",
                formatSelector = "bestvideo[ext=mp4]+bestaudio[ext=m4a]/bestvideo+bestaudio/best[ext=mp4]/best",
            )

            val sortedHeights = sizeByHeight.keys.sortedDescending()
            if (sortedHeights.isNotEmpty()) {
                for (h in sortedHeights) {
                    val vSize = sizeByHeight[h] ?: -1L
                    val approxTotal = when {
                        vSize > 0 && bestAudioSize > 0 -> vSize + bestAudioSize
                        vSize > 0 -> vSize
                        else -> -1L
                    }
                    options += FormatOption(
                        id = "h_$h",
                        label = qualityLabelForHeight(h),
                        badge = "MP4",
                        formatSelector = videoQualitySelector(h),
                        sizeHint = approxTotal,
                        height = h,
                    )
                }
            } else {
                // Keep quick video presets if manifest didn't enumerate heights explicitly
                options += defaultFormatPresets().filter { !it.isAudio && it.id != "best" }
            }

            options += FormatOption(
                id = "audio_mp3",
                label = "Audio Only (MP3)",
                badge = "MP3",
                formatSelector = "bestaudio/best",
                isAudio = true,
                audioFormat = "mp3",
                sizeHint = bestAudioSize,
            )
            options += FormatOption(
                id = "audio_m4a",
                label = "Audio Only (M4A)",
                badge = "M4A",
                formatSelector = "bestaudio[ext=m4a]/bestaudio/best",
                isAudio = true,
                audioFormat = "m4a",
                sizeHint = bestAudioSize,
            )

            MediaProbeResult(
                title = (info.title ?: fallbackTitle).trim(),
                durationSeconds = info.duration.toLong(),
                site = siteLabelForUrl(cleanUrl),
                isDirect = false,
                options = options,
            )
        }.getOrElse { err ->
            MediaProbeResult(
                title = fallbackTitle,
                site = siteLabelForUrl(cleanUrl),
                options = defaultFormatPresets(),
                error = friendlyYtDlpError(err.message.orEmpty()),
            )
        }
    }

    /** Enqueues either a direct HTTP download or a yt-dlp + FFmpeg download depending on the URL & chosen format. */
    fun enqueueMedia(
        url: String,
        title: String,
        pageUrl: String = "",
        option: FormatOption? = null,
    ): DownloadTask {
        val cleanUrl = cleanVideoUrl(url)
        val useDirect = (option?.isDirect == true) || (isDirectMediaUrl(cleanUrl) && !isManifestUrl(cleanUrl) && option == null)

        val chosen = option ?: if (useDirect) {
            FormatOption(id = "direct", label = "Direct File", badge = "", formatSelector = "", isDirect = true)
        } else {
            defaultFormatPresets().first()
        }

        val ext = when {
            useDirect -> guessFilename(cleanUrl, title).substringAfterLast('.', "mp4")
            chosen.isAudio && chosen.audioFormat.isNotBlank() -> chosen.audioFormat
            else -> "mp4"
        }
        val cleanTitle = title.ifBlank { siteLabelForUrl(cleanUrl) }.trim()
        val inferredName = if (useDirect) {
            guessFilename(cleanUrl, cleanTitle)
        } else {
            "${sanitizeFilename(cleanTitle, "video").substringBeforeLast('.')}.$ext"
        }

        val task = DownloadTask(
            url = cleanUrl,
            title = cleanTitle,
            filename = inferredName,
            pageUrl = pageUrl,
            qualityLabel = if (useDirect) ext.uppercase() else "${chosen.label.substringBefore(" (")} ${chosen.badge}".trim(),
            isYtDlp = !useDirect,
            formatSelector = chosen.formatSelector,
            isAudio = chosen.isAudio,
            audioFormat = chosen.audioFormat,
            mimeType = guessMimeType(inferredName),
            status = DownloadStatus.QUEUED,
            stage = "Starting...",
        )
        _tasks.update { listOf(task) + it }
        saveTasks()
        DownloadService.start(context)
        if (task.isYtDlp) startYtDlpWorker(task.id) else startDirectWorker(task.id)
        return task
    }

    fun pause(id: String) {
        val task = _tasks.value.firstOrNull { it.id == id } ?: return
        if (task.isYtDlp) {
            cancelledYtIds.add(id)
            runCatching { YoutubeDL.getInstance().destroyProcessById(id) }
            updateTask(id) {
                it.copy(status = DownloadStatus.PAUSED, stage = "Stopped", speedBytesPerSec = 0L, etaSeconds = -1L)
            }
        } else {
            flags[id]?.first?.set(true)
            updateTask(id) {
                if (it.status == DownloadStatus.QUEUED || it.status == DownloadStatus.DOWNLOADING) {
                    it.copy(status = DownloadStatus.PAUSED, stage = "Paused", speedBytesPerSec = 0L, etaSeconds = -1L)
                } else it
            }
        }
    }

    fun resume(id: String) {
        val existing = _tasks.value.firstOrNull { it.id == id } ?: return
        if (existing.status == DownloadStatus.COMPLETED) return
        cancelledYtIds.remove(id)
        updateTask(id) {
            it.copy(status = DownloadStatus.QUEUED, stage = "Resuming...", error = "")
        }
        DownloadService.start(context)
        if (existing.isYtDlp) startYtDlpWorker(id) else startDirectWorker(id)
    }

    fun cancel(id: String) {
        val task = _tasks.value.firstOrNull { it.id == id }
        if (task?.isYtDlp == true) {
            cancelledYtIds.add(id)
            runCatching { YoutubeDL.getInstance().destroyProcessById(id) }
            File(ytTmpDir, id).deleteRecursively()
        } else {
            flags[id]?.second?.set(true)
            File(partDir, "$id.part").delete()
        }
        updateTask(id) {
            it.copy(status = DownloadStatus.FAILED, stage = "Cancelled", speedBytesPerSec = 0L, etaSeconds = -1L, error = "Cancelled by user")
        }
    }

    fun delete(id: String) {
        val task = _tasks.value.firstOrNull { it.id == id }
        if (task?.isYtDlp == true) {
            cancelledYtIds.add(id)
            runCatching { YoutubeDL.getInstance().destroyProcessById(id) }
            File(ytTmpDir, id).deleteRecursively()
        } else {
            flags[id]?.second?.set(true)
            File(partDir, "$id.part").delete()
        }
        if (task != null && task.contentUri.isNotBlank()) {
            runCatching {
                val uri = Uri.parse(task.contentUri)
                if (uri.scheme == "content") {
                    context.contentResolver.delete(uri, null, null)
                } else if (uri.scheme == "file" && uri.path != null) {
                    File(uri.path!!).delete()
                }
            }
        }
        _tasks.update { list -> list.filterNot { it.id == id } }
        saveTasks()
    }

    private fun startYtDlpWorker(id: String) {
        cancelledYtIds.remove(id)
        scope.launch {
            val task = _tasks.value.firstOrNull { it.id == id } ?: return@launch
            // Reuse jobDir so --continue resumes partial downloads after pause or HTTP 403 retry!
            val jobDir = File(ytTmpDir, task.id).apply { mkdirs() }
            try {
                updateTask(id) { it.copy(status = DownloadStatus.DOWNLOADING, stage = "Preparing...", error = "") }
                val ready = MSDownloaderApplication.ensureEngineReady(context)
                if (ready.isFailure) {
                    throw IllegalStateException("Engine failed to initialize: ${MSDownloaderApplication.lastInitError()}")
                }
                if (cancelledYtIds.contains(id)) return@launch

                updateTask(id) { it.copy(stage = "Connecting...") }
                val stem = sanitizeFilename(task.title.ifBlank { "media" }, "media").substringBeforeLast('.')
                val outTemplate = "${jobDir.absolutePath}/$stem.%(ext)s"
                val targetUrl = cleanVideoUrl(task.url)

                fun buildRequest(): YoutubeDLRequest = YoutubeDLRequest(targetUrl).apply {
                    addOption("--no-playlist")
                    addOption("--continue")
                    addOption("--newline")
                    addOption("--no-warnings")
                    addOption("--no-mtime")
                    addOption("--retries", "10")
                    addOption("--fragment-retries", "10")
                    addOption("--file-access-retries", "5")
                    addOption("--http-chunk-size", "10M")
                    addOption("--socket-timeout", "25")
                    addOption("--encoding", "utf-8")
                    addOption("-o", outTemplate)
                    if (task.isAudio) {
                        val fmt = task.audioFormat.ifBlank { "mp3" }
                        addOption("-f", task.formatSelector.ifBlank { "bestaudio/best" })
                        addOption("-x")
                        addOption("--audio-format", fmt)
                        if (fmt == "mp3") addOption("--audio-quality", "0")
                    } else {
                        val selector = task.formatSelector.ifBlank {
                            "bestvideo[ext=mp4]+bestaudio[ext=m4a]/bestvideo+bestaudio/best[ext=mp4]/best"
                        }
                        addOption("-f", selector)
                        addOption("--merge-output-format", "mp4")
                    }
                }

                var lastEmit = 0L
                var streamPass = 0
                var lastStage = if (task.isAudio) "Downloading Audio" else "Downloading Video"
                var lastTotal = task.totalBytes
                var lastSpeed = 0L

                val callback: (Float, Long, String?) -> Unit = { progress, etaInSeconds, line ->
                    if (!cancelledYtIds.contains(id)) {
                        val text = line.orEmpty()
                        val low = text.lowercase()

                        when {
                            low.contains("[merger]") || low.contains("merging formats") -> {
                                lastStage = "Merging..."
                            }
                            low.contains("[extractaudio]") -> {
                                lastStage = "Converting ${task.audioFormat.ifBlank { "MP3" }.uppercase()}..."
                            }
                            low.contains("[fixup") -> {
                                lastStage = "Finalizing..."
                            }
                            low.contains("[download] destination:") -> {
                                streamPass++
                                lastStage = when {
                                    task.isAudio -> "Downloading Audio"
                                    streamPass >= 2 -> "Downloading Audio"
                                    else -> "Downloading Video"
                                }
                            }
                        }

                        parseBytesFromYtLine(TOTAL_SIZE_REGEX.find(text))?.let { lastTotal = it }
                        parseBytesFromYtLine(SPEED_REGEX.find(text))?.let { lastSpeed = it }

                        val pct = when {
                            progress >= 0f -> progress.coerceIn(0f, 99.5f)
                            else -> _tasks.value.firstOrNull { it.id == id }?.progress ?: 0f
                        }
                        val now = System.currentTimeMillis()
                        if (now - lastEmit >= 200L || low.contains("[merger]") || low.contains("[extractaudio]")) {
                            lastEmit = now
                            val dlBytes = if (lastTotal > 0L) ((lastTotal * pct) / 100.0).toLong() else 0L
                            updateTask(id, persist = false) {
                                it.copy(
                                    status = DownloadStatus.DOWNLOADING,
                                    stage = lastStage,
                                    progress = pct,
                                    downloadedBytes = dlBytes,
                                    totalBytes = lastTotal,
                                    speedBytesPerSec = lastSpeed,
                                    etaSeconds = etaInSeconds,
                                )
                            }
                        }
                    }
                }

                // Attempt download; if HTTP 403 occurs, update yt-dlp once and retry seamlessly.
                var attempt = 0
                while (true) {
                    try {
                        YoutubeDL.getInstance().execute(buildRequest(), task.id, callback)
                        break
                    } catch (e: Exception) {
                        val msg = e.message.orEmpty()
                        val is403 = msg.contains("403") || msg.contains("Forbidden", ignoreCase = true)
                        if (attempt == 0 && is403 && !cancelledYtIds.contains(id)) {
                            attempt++
                            updateTask(id, persist = false) {
                                it.copy(stage = "Updating engine & retrying...", speedBytesPerSec = 0L)
                            }
                            MSDownloaderApplication.ensureYtDlpUpdated(context, force = true)
                            if (cancelledYtIds.contains(id)) return@launch
                            streamPass = 0
                            continue
                        }
                        throw e
                    }
                }

                if (cancelledYtIds.contains(id)) {
                    jobDir.deleteRecursively()
                    return@launch
                }

                updateTask(id, persist = false) { it.copy(stage = "Saving...", progress = 99.5f) }
                val ignoredExts = setOf("part", "ytdl", "temp", "webp", "jpg", "jpeg", "png", "json", "description", "srt", "vtt")
                val produced = jobDir.listFiles()
                    ?.filter { it.isFile && it.length() > 0L && it.extension.lowercase() !in ignoredExts }
                    ?.maxByOrNull { it.length() }
                    ?: throw IllegalStateException("Download finished but no output media file was created.")

                val finalExt = produced.extension.ifBlank { if (task.isAudio) task.audioFormat.ifBlank { "mp3" } else "mp4" }
                val finalName = sanitizeFilename("$stem.$finalExt", produced.name)
                val finalMime = guessMimeType(finalName, if (task.isAudio) "audio/mpeg" else "video/mp4")
                val finalSize = produced.length()
                val savedUri = publishToDownloads(produced, finalName, finalMime)
                jobDir.deleteRecursively()

                updateTask(id) {
                    it.copy(
                        filename = finalName,
                        mimeType = finalMime,
                        status = DownloadStatus.COMPLETED,
                        stage = "Completed",
                        progress = 100f,
                        downloadedBytes = finalSize,
                        totalBytes = finalSize,
                        speedBytesPerSec = 0L,
                        etaSeconds = 0L,
                        contentUri = savedUri.toString(),
                        error = "",
                    )
                }
            } catch (exc: Exception) {
                // Keep jobDir/.part so tapping Retry resumes where it stopped!
                if (!cancelledYtIds.contains(id)) {
                    updateTask(id) {
                        it.copy(
                            status = DownloadStatus.FAILED,
                            stage = "Failed",
                            speedBytesPerSec = 0L,
                            etaSeconds = -1L,
                            error = friendlyYtDlpError(exc.message.orEmpty()),
                        )
                    }
                }
            } finally {
                cancelledYtIds.remove(id)
            }
        }
    }

    private fun startDirectWorker(id: String) {
        val pauseFlag = AtomicBoolean(false)
        val cancelFlag = AtomicBoolean(false)
        flags[id] = pauseFlag to cancelFlag

        scope.launch {
            val task = _tasks.value.firstOrNull { it.id == id } ?: return@launch
            val partFile = File(partDir, "${task.id}.part")
            var conn: HttpURLConnection? = null
            try {
                val existingBytes = if (partFile.exists()) partFile.length() else 0L
                updateTask(id) { it.copy(status = DownloadStatus.DOWNLOADING, stage = "Connecting...") }

                conn = (URL(task.url).openConnection() as HttpURLConnection).apply {
                    connectTimeout = 15000
                    readTimeout = 60000
                    instanceFollowRedirects = true
                    setRequestProperty(
                        "User-Agent",
                        "Mozilla/5.0 (Linux; Android 14) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Mobile Safari/537.36",
                    )
                    if (task.pageUrl.isNotBlank() && !isYouTubePageUrl(task.url)) {
                        setRequestProperty("Referer", task.pageUrl)
                    }
                    if (existingBytes > 0L) {
                        setRequestProperty("Range", "bytes=$existingBytes-")
                    }
                }

                val code = conn.responseCode
                if (code !in 200..299 && code != 416) {
                    throw IllegalStateException("Server returned HTTP $code")
                }

                val contentType = conn.contentType?.substringBefore(';')?.trim().orEmpty()
                val disposition = conn.getHeaderField("Content-Disposition").orEmpty()
                val finalName = if (disposition.isNotBlank()) {
                    guessFilename(task.url, task.title, disposition, contentType)
                } else {
                    task.filename
                }
                val finalMime = guessMimeType(finalName, contentType.ifBlank { task.mimeType })

                if (code != 416) {
                    val isResume = code == HttpURLConnection.HTTP_PARTIAL && existingBytes > 0L
                    var downloaded = if (isResume) existingBytes else 0L
                    val contentLen = conn.contentLengthLong
                    val total = when {
                        isResume -> {
                            val cr = conn.getHeaderField("Content-Range").orEmpty()
                            val rangeTotal = cr.substringAfterLast('/', "").toLongOrNull()
                            rangeTotal ?: if (contentLen > 0) existingBytes + contentLen else -1L
                        }
                        contentLen > 0 -> contentLen
                        else -> -1L
                    }

                    updateTask(id) {
                        it.copy(
                            filename = finalName,
                            mimeType = finalMime,
                            downloadedBytes = downloaded,
                            totalBytes = total,
                            stage = if (finalMime.startsWith("audio/")) "Downloading Audio" else "Downloading Video",
                        )
                    }

                    val buffer = ByteArray(64 * 1024)
                    var prevTime = System.currentTimeMillis()
                    var prevBytes = downloaded
                    var lastEmit = 0L
                    var speedEma = 0.0

                    RandomAccessFile(partFile, "rw").use { raf ->
                        if (isResume) raf.seek(existingBytes) else raf.setLength(0L)
                        conn.inputStream.use { input ->
                            while (true) {
                                if (cancelFlag.get()) {
                                    partFile.delete()
                                    return@launch
                                }
                                if (pauseFlag.get()) {
                                    updateTask(id) {
                                        it.copy(
                                            status = DownloadStatus.PAUSED,
                                            stage = "Paused",
                                            downloadedBytes = downloaded,
                                            speedBytesPerSec = 0L,
                                            etaSeconds = -1L,
                                        )
                                    }
                                    return@launch
                                }
                                val read = input.read(buffer)
                                if (read == -1) break
                                raf.write(buffer, 0, read)
                                downloaded += read
                                val now = System.currentTimeMillis()
                                val dt = (now - prevTime) / 1000.0
                                if (dt >= 0.25 || lastEmit == 0L) {
                                    val inst = (downloaded - prevBytes) / dt.coerceAtLeast(0.001)
                                    speedEma = if (speedEma <= 0.0) inst else 0.35 * inst + 0.65 * speedEma
                                    prevBytes = downloaded
                                    prevTime = now
                                    val pct = if (total > 0) ((downloaded * 100.0) / total).toFloat().coerceIn(0f, 99.5f) else 0f
                                    val eta = if (total > downloaded && speedEma > 0) ((total - downloaded) / speedEma).toLong() else -1L
                                    if (now - lastEmit >= 250L || lastEmit == 0L) {
                                        lastEmit = now
                                        updateTask(id, persist = false) {
                                            it.copy(
                                                progress = pct,
                                                downloadedBytes = downloaded,
                                                totalBytes = total,
                                                speedBytesPerSec = speedEma.toLong(),
                                                etaSeconds = eta,
                                            )
                                        }
                                    }
                                }
                            }
                        }
                    }
                }

                updateTask(id, persist = false) { it.copy(stage = "Saving to Downloads...") }
                val savedUri = publishToDownloads(partFile, finalName, finalMime)
                val finalSize = partFile.length()
                partFile.delete()

                updateTask(id) {
                    it.copy(
                        filename = finalName,
                        mimeType = finalMime,
                        status = DownloadStatus.COMPLETED,
                        stage = "Completed",
                        progress = 100f,
                        downloadedBytes = finalSize,
                        totalBytes = finalSize,
                        speedBytesPerSec = 0L,
                        etaSeconds = 0L,
                        contentUri = savedUri.toString(),
                        error = "",
                    )
                }
            } catch (exc: Exception) {
                if (!cancelFlag.get() && !pauseFlag.get()) {
                    updateTask(id) {
                        it.copy(
                            status = DownloadStatus.FAILED,
                            stage = "Failed",
                            speedBytesPerSec = 0L,
                            etaSeconds = -1L,
                            error = (exc.message ?: "Download failed").take(200),
                        )
                    }
                }
            } finally {
                conn?.disconnect()
                flags.remove(id)
            }
        }
    }

    private fun publishToDownloads(sourceFile: File, filename: String, mimeType: String): Uri {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
            val values = ContentValues().apply {
                put(MediaStore.Downloads.DISPLAY_NAME, filename)
                put(MediaStore.Downloads.MIME_TYPE, mimeType)
                put(MediaStore.Downloads.RELATIVE_PATH, "${Environment.DIRECTORY_DOWNLOADS}/MS Downloader")
                put(MediaStore.Downloads.IS_PENDING, 1)
            }
            val resolver = context.contentResolver
            val uri = resolver.insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, values)
                ?: throw IllegalStateException("Could not create MediaStore entry.")
            resolver.openOutputStream(uri)?.use { out ->
                sourceFile.inputStream().use { input -> input.copyTo(out) }
            } ?: throw IllegalStateException("Could not open MediaStore stream.")
            values.clear()
            values.put(MediaStore.Downloads.IS_PENDING, 0)
            resolver.update(uri, values, null, null)
            return uri
        } else {
            val dir = File(
                Environment.getExternalStoragePublicDirectory(Environment.DIRECTORY_DOWNLOADS),
                "MS Downloader",
            ).apply { mkdirs() }
            var target = File(dir, filename)
            if (target.exists()) {
                val stem = filename.substringBeforeLast('.')
                val ext = filename.substringAfterLast('.', "")
                var idx = 1
                while (target.exists() && idx < 1000) {
                    val candidate = if (ext.isNotEmpty() && stem != filename) "$stem ($idx).$ext" else "$filename ($idx)"
                    target = File(dir, candidate)
                    idx++
                }
            }
            FileOutputStream(target).use { out ->
                sourceFile.inputStream().use { input -> input.copyTo(out) }
            }
            return Uri.fromFile(target)
        }
    }

    private fun guessFilename(
        url: String,
        title: String,
        disposition: String = "",
        contentType: String = "",
    ): String {
        if (disposition.isNotBlank()) {
            Regex("filename\\*\\s*=\\s*UTF-8''([^;\\r\\n]+)", RegexOption.IGNORE_CASE)
                .find(disposition)?.groupValues?.getOrNull(1)?.let {
                    return sanitizeFilename(Uri.decode(it))
                }
            Regex("filename\\s*=\\s*\"?([^\";\\r\\n]+)\"?", RegexOption.IGNORE_CASE)
                .find(disposition)?.groupValues?.getOrNull(1)?.let {
                    return sanitizeFilename(it)
                }
        }
        val urlBase = Uri.decode(url.substringBefore('?').substringBefore('#').substringAfterLast('/'))
        if (urlBase.contains('.') && urlBase.length <= 120) {
            return sanitizeFilename(urlBase)
        }
        val ext = when {
            contentType.contains("webm") -> "webm"
            contentType.contains("flac") -> "flac"
            contentType.contains("wav") -> "wav"
            contentType.contains("ogg") -> "ogg"
            contentType.contains("aac") -> "aac"
            contentType.contains("mpeg") || contentType.contains("mp3") -> "mp3"
            contentType.contains("audio/mp4") -> "m4a"
            else -> "mp4"
        }
        val stem = sanitizeFilename(title.ifBlank { "media" }, "media").substringBeforeLast('.')
        return "$stem.$ext"
    }

    private fun updateTask(id: String, persist: Boolean = true, transform: (DownloadTask) -> DownloadTask) {
        _tasks.update { list -> list.map { if (it.id == id) transform(it) else it } }
        if (persist) saveTasks()
    }

    private fun loadTasks(): List<DownloadTask> {
        val raw = prefs.getString("tasks_json", null) ?: return emptyList()
        return runCatching {
            val arr = JSONArray(raw)
            buildList {
                for (i in 0 until arr.length()) {
                    val o = arr.getJSONObject(i)
                    val savedStatus = runCatching { DownloadStatus.valueOf(o.optString("status", "PAUSED")) }
                        .getOrDefault(DownloadStatus.PAUSED)
                    val normalized = if (savedStatus == DownloadStatus.DOWNLOADING || savedStatus == DownloadStatus.QUEUED) {
                        DownloadStatus.PAUSED
                    } else savedStatus
                    add(
                        DownloadTask(
                            id = o.getString("id"),
                            url = o.getString("url"),
                            title = o.optString("title", "Media"),
                            filename = o.optString("filename", "media.mp4"),
                            pageUrl = o.optString("pageUrl", ""),
                            qualityLabel = o.optString("qualityLabel", ""),
                            isYtDlp = o.optBoolean("isYtDlp", false),
                            formatSelector = o.optString("formatSelector", ""),
                            isAudio = o.optBoolean("isAudio", false),
                            audioFormat = o.optString("audioFormat", ""),
                            status = normalized,
                            stage = if (normalized == DownloadStatus.PAUSED) "Paused" else o.optString("stage", ""),
                            progress = o.optDouble("progress", 0.0).toFloat(),
                            downloadedBytes = o.optLong("downloadedBytes", 0L),
                            totalBytes = o.optLong("totalBytes", -1L),
                            contentUri = o.optString("contentUri", ""),
                            mimeType = o.optString("mimeType", "application/octet-stream"),
                            error = o.optString("error", ""),
                            createdAt = o.optLong("createdAt", System.currentTimeMillis()),
                        ),
                    )
                }
            }
        }.getOrDefault(emptyList())
    }

    private fun saveTasks() {
        val arr = JSONArray()
        for (t in _tasks.value.take(100)) {
            arr.put(
                JSONObject().apply {
                    put("id", t.id)
                    put("url", t.url)
                    put("title", t.title)
                    put("filename", t.filename)
                    put("pageUrl", t.pageUrl)
                    put("qualityLabel", t.qualityLabel)
                    put("isYtDlp", t.isYtDlp)
                    put("formatSelector", t.formatSelector)
                    put("isAudio", t.isAudio)
                    put("audioFormat", t.audioFormat)
                    put("status", t.status.name)
                    put("stage", t.stage)
                    put("progress", t.progress.toDouble())
                    put("downloadedBytes", t.downloadedBytes)
                    put("totalBytes", t.totalBytes)
                    put("contentUri", t.contentUri)
                    put("mimeType", t.mimeType)
                    put("error", t.error)
                    put("createdAt", t.createdAt)
                },
            )
        }
        prefs.edit().putString("tasks_json", arr.toString()).apply()
    }

    private fun readFormatSize(fmt: Any): Long {
        val candidates = listOf("getFileSize", "getFilesize", "getFileSizeApproximate", "getFilesizeApproximate")
        for (methodName in candidates) {
            runCatching {
                val m = fmt.javaClass.methods.firstOrNull { it.name == methodName && it.parameterCount == 0 }
                val value = m?.invoke(fmt)
                if (value is Number && value.toLong() > 0L) return value.toLong()
            }
        }
        return -1L
    }

    private fun isFormatDrm(fmt: Any): Boolean {
        runCatching {
            val m = fmt.javaClass.methods.firstOrNull {
                (it.name == "getHasDrm" || it.name == "isHasDrm" || it.name == "getDrm") && it.parameterCount == 0
            }
            val v = m?.invoke(fmt)
            if (v is Boolean) return v
            if (v is String && v.isNotBlank() && !v.equals("false", ignoreCase = true) && !v.equals("none", ignoreCase = true)) {
                return true
            }
        }
        return false
    }

    private fun parseBytesFromYtLine(match: MatchResult?): Long? {
        if (match == null) return null
        val num = match.groupValues.getOrNull(1)?.toDoubleOrNull() ?: return null
        val unit = match.groupValues.getOrNull(2)?.lowercase().orEmpty()
        val mult = when (unit) {
            "b" -> 1.0
            "kb", "kib" -> 1024.0
            "mb", "mib" -> 1024.0 * 1024.0
            "gb", "gib" -> 1024.0 * 1024.0 * 1024.0
            else -> return null
        }
        return (num * mult).toLong()
    }

    companion object {
        private val TOTAL_SIZE_REGEX = Regex("\\bof\\s+~?\\s*([\\d.]+)\\s*(B|KiB|MiB|GiB|KB|MB|GB)", RegexOption.IGNORE_CASE)
        private val SPEED_REGEX = Regex("\\bat\\s+([\\d.]+)\\s*(B|KiB|MiB|GiB|KB|MB|GB)/s", RegexOption.IGNORE_CASE)
    }
}
