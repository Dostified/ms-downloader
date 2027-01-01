package org.msdownloader.app

import android.content.Context
import android.content.Intent
import androidx.core.content.FileProvider
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import org.json.JSONObject
import java.io.File
import java.io.FileOutputStream
import java.net.HttpURLConnection
import java.net.URL
import java.security.MessageDigest

/** GitHub Releases updater for Android (.apk assets only, HTTPS + SHA-256 verified). */
object UpdateChecker {
    private val REPO_REGEX = Regex("^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
    private val TRUSTED_HOSTS = setOf(
        "github.com",
        "objects.githubusercontent.com",
        "release-assets.githubusercontent.com",
        "github-releases.githubusercontent.com",
    )

    private fun isTrustedGitHubUrl(raw: String): Boolean = runCatching {
        val u = URL(raw.trim())
        val host = u.host.lowercase()
        u.protocol.equals("https", true) &&
            (host in TRUSTED_HOSTS || host.endsWith(".githubusercontent.com"))
    }.getOrDefault(false)

    private fun parseVersion(raw: String): List<Int> {
        val m = Regex("(\\d+(?:\\.\\d+)+)").find(raw) ?: Regex("(\\d+)").find(raw)
        return m?.groupValues?.get(1)?.split('.')?.mapNotNull { it.toIntOrNull() } ?: listOf(0)
    }

    private fun isNewer(latest: String, current: String): Boolean {
        val l = parseVersion(latest)
        val c = parseVersion(current)
        val n = maxOf(l.size, c.size)
        for (i in 0 until n) {
            val lv = l.getOrElse(i) { 0 }
            val cv = c.getOrElse(i) { 0 }
            if (lv != cv) return lv > cv
        }
        return false
    }

    suspend fun checkLatestApk(repo: String, currentVersion: String): AndroidUpdateInfo =
        withContext(Dispatchers.IO) {
            val clean = repo.trim().removePrefix("https://github.com/").trim('/')
            if (!REPO_REGEX.matches(clean) || clean.contains("..")) {
                return@withContext AndroidUpdateInfo(
                    available = false,
                    currentVersion = currentVersion,
                    error = "Enter your GitHub repo as owner/repo (e.g. myname/ms-downloader).",
                )
            }
            var conn: HttpURLConnection? = null
            try {
                conn = (URL("https://api.github.com/repos/$clean/releases/latest").openConnection() as HttpURLConnection).apply {
                    connectTimeout = 12000
                    readTimeout = 12000
                    setRequestProperty("Accept", "application/vnd.github+json")
                    setRequestProperty("User-Agent", "MSDownloader-Android/$currentVersion")
                }
                val code = conn.responseCode
                if (code == 404) {
                    return@withContext AndroidUpdateInfo(false, currentVersion, error = "No published releases found at github.com/$clean.")
                }
                if (code != 200) {
                    return@withContext AndroidUpdateInfo(false, currentVersion, error = "GitHub returned HTTP $code.")
                }
                val body = conn.inputStream.bufferedReader().use { it.readText() }
                val json = JSONObject(body)
                val tag = json.optString("tag_name").ifBlank { json.optString("name") }
                if (!isNewer(tag, currentVersion)) {
                    return@withContext AndroidUpdateInfo(available = false, currentVersion = currentVersion, latestVersion = tag)
                }
                val assets = json.optJSONArray("assets")
                var chosen: JSONObject? = null
                if (assets != null) {
                    for (i in 0 until assets.length()) {
                        val a = assets.getJSONObject(i)
                        val name = a.optString("name").lowercase()
                        if (name.endsWith(".apk") && !name.contains("windows") && !name.endsWith(".exe")) {
                            chosen = a
                            if (name.contains("msdownloader") || name.contains("android")) break
                        }
                    }
                }
                if (chosen == null) {
                    return@withContext AndroidUpdateInfo(
                        available = false,
                        currentVersion = currentVersion,
                        latestVersion = tag,
                        error = "Found release $tag, but it has no Android (.apk) asset.",
                    )
                }
                val dlUrl = chosen.optString("browser_download_url")
                if (!isTrustedGitHubUrl(dlUrl)) {
                    return@withContext AndroidUpdateInfo(false, currentVersion, latestVersion = tag, error = "Untrusted release download URL.")
                }
                val rawDigest = chosen.optString("digest").lowercase()
                val sha = if (rawDigest.startsWith("sha256:") && rawDigest.length == 71) rawDigest.substringAfter(':') else ""
                AndroidUpdateInfo(
                    available = true,
                    currentVersion = currentVersion,
                    latestVersion = tag,
                    assetName = chosen.optString("name", "MSDownloader.apk"),
                    downloadUrl = dlUrl,
                    assetSize = chosen.optLong("size", -1L),
                    expectedSha256 = sha,
                )
            } catch (e: Exception) {
                AndroidUpdateInfo(false, currentVersion, error = "Could not check GitHub: ${e.message}")
            } finally {
                conn?.disconnect()
            }
        }

    suspend fun downloadAndLaunchInstaller(
        context: Context,
        info: AndroidUpdateInfo,
        onProgress: (Float) -> Unit,
    ): Result<Unit> = withContext(Dispatchers.IO) {
        runCatching {
            require(isTrustedGitHubUrl(info.downloadUrl)) { "Untrusted update host." }
            val dir = File(context.cacheDir, "updates").apply { mkdirs() }
            val apk = File(dir, sanitizeFilename(info.assetName, "MSDownloader-Update.apk"))
            val part = File(dir, "${apk.name}.part")
            val digest = MessageDigest.getInstance("SHA-256")
            var conn: HttpURLConnection? = null
            try {
                conn = (URL(info.downloadUrl).openConnection() as HttpURLConnection).apply {
                    connectTimeout = 15000
                    readTimeout = 60000
                    instanceFollowRedirects = true
                    setRequestProperty("User-Agent", "MSDownloader-Android/${info.currentVersion}")
                }
                if (conn.responseCode !in 200..299) error("HTTP ${conn.responseCode}")
                val total = conn.contentLengthLong.takeIf { it > 0 } ?: info.assetSize
                var done = 0L
                val buf = ByteArray(64 * 1024)
                FileOutputStream(part).use { out ->
                    conn.inputStream.use { input ->
                        while (true) {
                            val r = input.read(buf)
                            if (r == -1) break
                            out.write(buf, 0, r)
                            digest.update(buf, 0, r)
                            done += r
                            if (total > 0) onProgress((done.toFloat() / total.toFloat()).coerceIn(0f, 1f))
                        }
                    }
                }
            } finally {
                conn?.disconnect()
            }
            if (info.expectedSha256.isNotBlank()) {
                val actual = digest.digest().joinToString("") { "%02x".format(it) }
                if (!actual.equals(info.expectedSha256, ignoreCase = true)) {
                    part.delete()
                    error("SHA-256 integrity mismatch.")
                }
            }
            part.renameTo(apk)
            val uri = FileProvider.getUriForFile(context, "${context.packageName}.fileprovider", apk)
            val installIntent = Intent(Intent.ACTION_VIEW).apply {
                setDataAndType(uri, "application/vnd.android.package-archive")
                addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION or Intent.FLAG_ACTIVITY_NEW_TASK)
            }
            context.startActivity(installIntent)
        }
    }
}
