package org.msdownloader.app

import android.app.Application
import android.content.Context
import android.util.Log
import com.yausername.ffmpeg.FFmpeg
import com.yausername.youtubedl_android.YoutubeDL
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.launch
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext

/**
 * Holds the app-wide DownloadEngine so downloads continue uninterrupted across tabs and other apps,
 * and initializes/updates the bundled yt-dlp + FFmpeg runtime off the main thread.
 */
class MSDownloaderApplication : Application() {
    private val appScope = CoroutineScope(SupervisorJob() + Dispatchers.IO)

    /** Single shared engine instance observed by both UI and DownloadService. */
    val engine: DownloadEngine by lazy { DownloadEngine(applicationContext) }

    override fun onCreate() {
        super.onCreate()
        appScope.launch {
            ensureEngineReady(applicationContext)
            ensureYtDlpUpdated(applicationContext, force = false)
        }
    }

    companion object {
        private const val TAG = "MSDownloader"
        private const val PREF_LAST_YTDLP_UPDATE = "last_ytdlp_update_ms"
        private const val UPDATE_INTERVAL_MS = 6L * 60L * 60L * 1000L // 6 hours
        private val initMutex = Mutex()
        private val updateMutex = Mutex()

        @Volatile
        private var initialized = false

        @Volatile
        private var initError: String = ""

        suspend fun ensureEngineReady(context: Context): Result<Unit> {
            if (initialized) return Result.success(Unit)
            return withContext(Dispatchers.IO) {
                initMutex.withLock {
                    if (initialized) return@withLock Result.success(Unit)
                    runCatching {
                        YoutubeDL.getInstance().init(context.applicationContext)
                        FFmpeg.getInstance().init(context.applicationContext)
                        initialized = true
                        initError = ""
                    }.onFailure { err ->
                        initError = err.message ?: "Failed to initialize download engine"
                        Log.e(TAG, "Download engine init failed", err)
                    }
                }
            }
        }

        /** Updates yt-dlp via official channel so outdated bundled binaries stop hitting HTTP 403. */
        suspend fun ensureYtDlpUpdated(context: Context, force: Boolean = false): Boolean {
            return withContext(Dispatchers.IO) {
                updateMutex.withLock {
                    val ready = ensureEngineReady(context)
                    if (ready.isFailure) return@withLock false
                    val prefs = context.applicationContext.getSharedPreferences("msdownloader_prefs", Context.MODE_PRIVATE)
                    val last = prefs.getLong(PREF_LAST_YTDLP_UPDATE, 0L)
                    val now = System.currentTimeMillis()
                    if (!force && now - last < UPDATE_INTERVAL_MS) {
                        return@withLock false
                    }
                    runCatching {
                        val status = YoutubeDL.getInstance().updateYoutubeDL(
                            context.applicationContext,
                            YoutubeDL.UpdateChannel.STABLE,
                        )
                        prefs.edit().putLong(PREF_LAST_YTDLP_UPDATE, now).apply()
                        Log.i(TAG, "yt-dlp update check: $status")
                        true
                    }.onFailure { err ->
                        Log.w(TAG, "yt-dlp update check failed: ${err.message}")
                    }.getOrDefault(false)
                }
            }
        }

        fun lastInitError(): String = initError
    }
}
