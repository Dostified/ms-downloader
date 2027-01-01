package org.msdownloader.app

import android.annotation.SuppressLint
import android.app.Activity
import android.content.Context
import android.content.Intent
import android.content.pm.ActivityInfo
import android.net.Uri
import android.view.View
import android.view.ViewGroup
import android.webkit.WebChromeClient
import android.webkit.WebResourceRequest
import android.webkit.WebResourceResponse
import android.webkit.WebSettings
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.Toast
import androidx.activity.compose.BackHandler
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.IntrinsicSize
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.ime
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.rounded.ArrowBack
import androidx.compose.material.icons.automirrored.rounded.ArrowForward
import androidx.compose.material.icons.rounded.CheckCircle
import androidx.compose.material.icons.rounded.Close
import androidx.compose.material.icons.rounded.Delete
import androidx.compose.material.icons.rounded.Download
import androidx.compose.material.icons.rounded.FolderOpen
import androidx.compose.material.icons.rounded.Home
import androidx.compose.material.icons.rounded.Info
import androidx.compose.material.icons.rounded.MusicNote
import androidx.compose.material.icons.rounded.Pause
import androidx.compose.material.icons.rounded.PlayArrow
import androidx.compose.material.icons.rounded.Refresh
import androidx.compose.material.icons.rounded.Share
import androidx.compose.material.icons.rounded.SystemUpdate
import androidx.compose.material.icons.rounded.Videocam
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.OutlinedTextFieldDefaults
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.platform.LocalFocusManager
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.viewinterop.AndroidView
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.zIndex
import androidx.core.view.WindowCompat
import androidx.core.view.WindowInsetsCompat
import androidx.core.view.WindowInsetsControllerCompat
import kotlinx.coroutines.launch

private const val HOME_URL = "https://m.youtube.com"
private const val MS_LOCAL_PLAY_PACKAGE = "com.mukeshsaw.mslocalplay"
private val TRACKED_CREDIT_CHARS = "APP BY MUKESH".map { if (it == ' ') "\u00A0" else it.toString() }

@Composable
fun MSDownloaderRoot(
    engine: DownloadEngine,
    incomingSharedUrl: String?,
    incomingSharedFiles: List<Uri>,
    onSharedUrlHandled: () -> Unit,
    onSharedFilesHandled: () -> Unit,
) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    val focusManager = LocalFocusManager.current
    val tasks by engine.tasks.collectAsState()
    val prefs = remember { context.getSharedPreferences("msdownloader_prefs", Context.MODE_PRIVATE) }

    // Exactly two views: 0 = Home, 1 = Download
    var selectedTab by remember { mutableIntStateOf(0) }
    var currentUrl by remember { mutableStateOf(HOME_URL) }
    var urlInput by remember { mutableStateOf(HOME_URL) }
    var pageTitle by remember { mutableStateOf("YouTube") }
    var pageProgress by remember { mutableIntStateOf(0) }
    var canGoBack by remember { mutableStateOf(false) }
    var canGoForward by remember { mutableStateOf(false) }
    var detectedMediaUrl by remember { mutableStateOf("") }
    var showCaptureCard by remember { mutableStateOf(false) }
    var captureUrl by remember { mutableStateOf("") }
    var captureTitle by remember { mutableStateOf("") }
    var showUpdateDialog by remember { mutableStateOf(false) }
    var webViewRef by remember { mutableStateOf<WebView?>(null) }
    var fullscreenView by remember { mutableStateOf<View?>(null) }
    var fullscreenCallback by remember { mutableStateOf<WebChromeClient.CustomViewCallback?>(null) }
    val activity = context as? Activity

    fun exitFullscreen() {
        val cb = fullscreenCallback
        fullscreenView = null
        fullscreenCallback = null
        activity?.let { act ->
            act.requestedOrientation = ActivityInfo.SCREEN_ORIENTATION_UNSPECIFIED
            WindowCompat.getInsetsController(act.window, act.window.decorView)
                .show(WindowInsetsCompat.Type.systemBars())
        }
        runCatching { cb?.onCustomViewHidden() }
    }

    val activeCount = tasks.count {
        it.status == DownloadStatus.DOWNLOADING || it.status == DownloadStatus.QUEUED
    }
    var pendingUpdateInfo by remember { mutableStateOf<AndroidUpdateInfo?>(null) }

    // Automatically check GitHub Releases for a newer .apk once on launch
    LaunchedEffect(Unit) {
        val repo = prefs.getString("github_repo", BuildConfig.GITHUB_REPO)
            .orEmpty()
            .ifBlank { BuildConfig.GITHUB_REPO }
        if (repo.isNotBlank()) {
            val info = UpdateChecker.checkLatestApk(repo, BuildConfig.VERSION_NAME)
            if (info.available) {
                pendingUpdateInfo = info
                showUpdateDialog = true
            }
        }
    }

    fun navigateTo(raw: String) {
        val target = raw.trim()
        val normalized = when {
            target.isBlank() -> HOME_URL
            isValidHttpUrl(target) -> target
            target.contains('.') && !target.contains(' ') -> "https://$target"
            else -> "https://m.youtube.com/results?search_query=${Uri.encode(target)}"
        }
        urlInput = normalized
        currentUrl = normalized
        detectedMediaUrl = ""
        focusManager.clearFocus()
        webViewRef?.loadUrl(normalized)
        selectedTab = 0
    }

    LaunchedEffect(incomingSharedUrl) {
        if (!incomingSharedUrl.isNullOrBlank() && isValidHttpUrl(incomingSharedUrl)) {
            captureUrl = cleanVideoUrl(incomingSharedUrl)
            captureTitle = ""
            showCaptureCard = true
            selectedTab = 0
            onSharedUrlHandled()
        }
    }

    LaunchedEffect(incomingSharedFiles) {
        if (incomingSharedFiles.isNotEmpty()) {
            val batch = incomingSharedFiles.toList()
            onSharedFilesHandled()
            scope.launch {
                val saved = engine.saveSharedUris(batch)
                if (saved.isNotEmpty()) {
                    val msg = if (saved.size == 1) {
                        "Saved: ${saved.first().filename}"
                    } else {
                        "Saved ${saved.size} files locally"
                    }
                    Toast.makeText(context, msg, Toast.LENGTH_SHORT).show()
                    selectedTab = 1
                } else {
                    Toast.makeText(context, "Could not save shared file.", Toast.LENGTH_SHORT).show()
                }
            }
        }
    }

    BackHandler(enabled = fullscreenView != null) {
        exitFullscreen()
    }

    BackHandler(enabled = fullscreenView == null && showCaptureCard) {
        showCaptureCard = false
    }

    BackHandler(enabled = fullscreenView == null && !showCaptureCard && selectedTab == 0 && canGoBack) {
        webViewRef?.goBack()
    }

    val keyboardOpen = WindowInsets.ime.getBottom(LocalDensity.current) > 0

    Box(modifier = Modifier.fillMaxSize()) {
        Scaffold(
            modifier = Modifier
                .fillMaxSize()
                .background(MsLight.Background),
            containerColor = MsLight.Background,
            topBar = {
                Column(
                    modifier = Modifier
                        .fillMaxWidth()
                        .background(MsLight.HeaderBackground)
                        .statusBarsPadding()
                        .zIndex(1f),
                ) {
                    Row(
                        verticalAlignment = Alignment.CenterVertically,
                        modifier = Modifier
                            .fillMaxWidth()
                            .padding(horizontal = 12.dp, vertical = 5.dp),
                    ) {
                        PosterBrandWordmark(modifier = Modifier.weight(1f))

                        Surface(
                            onClick = { showUpdateDialog = true },
                            shape = CircleShape,
                            color = MsLight.Background,
                            border = BorderStroke(1.dp, MsLight.CardBorder),
                            modifier = Modifier.size(34.dp),
                        ) {
                            Box(contentAlignment = Alignment.Center) {
                                Icon(
                                    imageVector = Icons.Rounded.SystemUpdate,
                                    contentDescription = "Check GitHub updates",
                                    tint = MsLight.Accent,
                                    modifier = Modifier.size(18.dp),
                                )
                            }
                        }
                    }

                    if (selectedTab == 0) {
                        CompactUrlBar(
                            value = urlInput,
                            onValueChange = { urlInput = it },
                            canGoBack = canGoBack,
                            canGoForward = canGoForward,
                            loading = pageProgress in 1..99,
                            onBack = { webViewRef?.goBack() },
                            onForward = { webViewRef?.goForward() },
                            onReload = { webViewRef?.reload() },
                            onGo = { navigateTo(urlInput) },
                        )
                        if (pageProgress in 1..99) {
                            LinearProgressIndicator(
                                progress = { (pageProgress / 100f).coerceIn(0f, 1f) },
                                modifier = Modifier
                                    .fillMaxWidth()
                                    .height(2.dp),
                                color = MsLight.Accent,
                                trackColor = MsLight.CardPressed,
                            )
                        }
                    }
                    HorizontalDivider(thickness = 1.dp, color = MsLight.CardBorder)
                }
            },
            bottomBar = {
                if (!keyboardOpen) {
                    CompactBottomBar(
                        selectedTab = selectedTab,
                        activeCount = activeCount,
                        onSelect = { selectedTab = it },
                    )
                }
            },
        ) { innerPadding ->
            Box(
                modifier = Modifier
                    .fillMaxSize()
                    .padding(innerPadding)
                    .background(MsLight.Background),
            ) {
                PersistentYouTubeWebView(
                    initialUrl = HOME_URL,
                    onProgress = { pageProgress = it },
                    onPageStateChanged = { url, title, back, forward ->
                        if (url.isNotBlank() && url != currentUrl) {
                            currentUrl = url
                            urlInput = url
                            detectedMediaUrl = ""
                        } else if (url.isNotBlank()) {
                            currentUrl = url
                        }
                        if (title.isNotBlank()) pageTitle = title.removeSuffix(" - YouTube").trim()
                        canGoBack = back
                        canGoForward = forward
                    },
                    onMediaDetected = { mediaUrl ->
                        if (isDirectMediaUrl(mediaUrl) && !mediaUrl.lowercase().contains("googlevideo.com")) {
                            detectedMediaUrl = mediaUrl
                        }
                    },
                    onEnterFullscreen = { view, callback ->
                        fullscreenView = view
                        fullscreenCallback = callback
                        activity?.let { act ->
                            act.requestedOrientation = ActivityInfo.SCREEN_ORIENTATION_SENSOR_LANDSCAPE
                            val controller = WindowCompat.getInsetsController(act.window, act.window.decorView)
                            controller.systemBarsBehavior =
                                WindowInsetsControllerCompat.BEHAVIOR_SHOW_TRANSIENT_BARS_BY_SWIPE
                            controller.hide(WindowInsetsCompat.Type.systemBars())
                        }
                    },
                    onExitFullscreen = { exitFullscreen() },
                    onWebViewReady = { webViewRef = it },
                )

                if (selectedTab == 0) {
                    val isYtWatch = isYouTubePageUrl(currentUrl)
                    val hasDirect = detectedMediaUrl.isNotBlank() && !isYtWatch
                    Surface(
                        onClick = {
                            val target = if (isYtWatch) currentUrl else detectedMediaUrl.ifBlank { currentUrl }
                            captureUrl = target
                            captureTitle = if (pageTitle.equals("YouTube", ignoreCase = true)) "" else pageTitle
                            showCaptureCard = true
                        },
                        shape = CircleShape,
                        color = if (hasDirect) MsLight.Green else MsLight.Accent,
                        shadowElevation = 6.dp,
                        modifier = Modifier
                            .align(Alignment.BottomEnd)
                            .padding(end = 12.dp, bottom = 58.dp),
                    ) {
                        Row(
                            modifier = Modifier.padding(horizontal = 13.dp, vertical = 8.dp),
                            verticalAlignment = Alignment.CenterVertically,
                        ) {
                            Icon(
                                Icons.Rounded.Download,
                                contentDescription = "Download",
                                tint = Color.White,
                                modifier = Modifier.size(16.dp),
                            )
                            Spacer(modifier = Modifier.width(5.dp))
                            Text(
                                text = if (hasDirect) "Save" else "Download",
                                color = Color.White,
                                fontWeight = FontWeight.Bold,
                                fontSize = 12.sp,
                            )
                        }
                    }
                }

                // Opaque Download view overlaid (keeps WebView playing music underneath!)
                if (selectedTab == 1) {
                    Surface(
                        modifier = Modifier
                            .fillMaxSize()
                            .zIndex(2f),
                        color = MsLight.Background,
                    ) {
                        DownloadedFilesView(
                            tasks = tasks,
                            onPause = { engine.pause(it) },
                            onResume = { engine.resume(it) },
                            onCancel = { engine.cancel(it) },
                            onDelete = { engine.delete(it) },
                            onOpenFile = { task -> openSavedFile(context, task) },
                            onShareFile = { task -> shareSavedFile(context, task) },
                        )
                    }
                }
            }
        }

        if (showCaptureCard) {
            Box(
                modifier = Modifier
                    .fillMaxSize()
                    .background(Color.Black.copy(alpha = 0.42f))
                    .clickable(onClick = { showCaptureCard = false })
                    .padding(horizontal = 16.dp)
                    .zIndex(10f),
                contentAlignment = Alignment.Center,
            ) {
                Box(modifier = Modifier.clickable(enabled = false) {}) {
                    CaptureDownloadDialog(
                        engine = engine,
                        initialUrl = captureUrl,
                        initialTitle = captureTitle,
                        onDismiss = { showCaptureCard = false },
                        onStartDownload = { chosenUrl, chosenTitle, chosenOption ->
                            engine.enqueueMedia(
                                url = chosenUrl,
                                title = chosenTitle,
                                pageUrl = currentUrl,
                                option = chosenOption,
                            )
                            showCaptureCard = false
                            selectedTab = 1
                            webViewRef?.onResume()
                            webViewRef?.resumeTimers()
                        },
                    )
                }
            }
        }

        if (showUpdateDialog) {
            GitHubUpdateDialog(
                initialRepo = prefs.getString("github_repo", BuildConfig.GITHUB_REPO)
                    .orEmpty()
                    .ifBlank { BuildConfig.GITHUB_REPO },
                preloadedUpdate = pendingUpdateInfo,
                onSaveRepo = { prefs.edit().putString("github_repo", it).apply() },
                onDismiss = { showUpdateDialog = false },
            )
        }

        val fsView = fullscreenView
        if (fsView != null) {
            Box(
                modifier = Modifier
                    .fillMaxSize()
                    .background(Color.Black)
                    .zIndex(50f),
            ) {
                AndroidView(
                    modifier = Modifier.fillMaxSize(),
                    factory = {
                        (fsView.parent as? ViewGroup)?.removeView(fsView)
                        fsView
                    },
                )
            }
        }
    }
}

@Composable
private fun PosterBrandWordmark(modifier: Modifier = Modifier) {
    Row(
        modifier = modifier,
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Text(
            text = "MS",
            style = TextStyle(
                brush = Brush.linearGradient(
                    colors = listOf(Color(0xFF0F172A), MsLight.Accent),
                ),
                fontSize = 33.sp,
                lineHeight = 36.sp,
                fontWeight = FontWeight.Black,
                letterSpacing = (-1).sp,
            ),
            maxLines = 1,
            softWrap = false,
            modifier = Modifier.padding(end = 6.dp, top = 1.dp, bottom = 1.dp),
        )
        Column(
            modifier = Modifier.width(IntrinsicSize.Max),
            verticalArrangement = Arrangement.Center,
        ) {
            Text(
                text = "Downloader",
                color = MsLight.TextPrimary,
                fontSize = 21.sp,
                lineHeight = 22.sp,
                fontWeight = FontWeight.Black,
                letterSpacing = (-0.4).sp,
                maxLines = 1,
                softWrap = false,
            )
            Spacer(modifier = Modifier.height(1.dp))
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically,
            ) {
                for (ch in TRACKED_CREDIT_CHARS) {
                    Text(
                        text = ch,
                        color = MsLight.Accent,
                        fontSize = 7.5.sp,
                        lineHeight = 9.sp,
                        fontWeight = FontWeight.Bold,
                        maxLines = 1,
                    )
                }
            }
        }
    }
}

@Composable
private fun CompactBottomBar(
    selectedTab: Int,
    activeCount: Int,
    onSelect: (Int) -> Unit,
) {
    Column(modifier = Modifier.fillMaxWidth()) {
        HorizontalDivider(thickness = 1.dp, color = MsLight.CardBorder)
        Surface(
            color = MsLight.MenuBackground,
            modifier = Modifier.fillMaxWidth(),
        ) {
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .navigationBarsPadding()
                    .padding(horizontal = 16.dp, vertical = 4.dp),
                horizontalArrangement = Arrangement.SpaceEvenly,
                verticalAlignment = Alignment.CenterVertically,
            ) {
                CompactNavItem(
                    label = "Home",
                    icon = Icons.Rounded.Home,
                    selected = selectedTab == 0,
                    badge = 0,
                    onClick = { onSelect(0) },
                )
                CompactNavItem(
                    label = "Download",
                    icon = Icons.Rounded.Download,
                    selected = selectedTab == 1,
                    badge = activeCount,
                    onClick = { onSelect(1) },
                )
            }
        }
    }
}

@Composable
private fun CompactNavItem(
    label: String,
    icon: ImageVector,
    selected: Boolean,
    badge: Int,
    onClick: () -> Unit,
) {
    Surface(
        onClick = onClick,
        shape = CircleShape,
        color = if (selected) MsLight.NavIndicator else Color.Transparent,
    ) {
        Row(
            modifier = Modifier.padding(horizontal = 18.dp, vertical = 7.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Icon(
                imageVector = icon,
                contentDescription = label,
                tint = if (selected) MsLight.Accent else MsLight.TextSecondary,
                modifier = Modifier.size(18.dp),
            )
            Spacer(modifier = Modifier.width(6.dp))
            Text(
                text = label,
                color = if (selected) MsLight.Accent else MsLight.TextSecondary,
                fontWeight = FontWeight.Bold,
                fontSize = 12.5.sp,
            )
            if (badge > 0) {
                Spacer(modifier = Modifier.width(5.dp))
                Box(
                    modifier = Modifier
                        .size(16.dp)
                        .clip(CircleShape)
                        .background(MsLight.Accent),
                    contentAlignment = Alignment.Center,
                ) {
                    Text(
                        text = badge.coerceAtMost(9).toString(),
                        color = Color.White,
                        fontSize = 9.5.sp,
                        fontWeight = FontWeight.Bold,
                    )
                }
            }
        }
    }
}

@Composable
private fun CompactUrlBar(
    value: String,
    onValueChange: (String) -> Unit,
    canGoBack: Boolean,
    canGoForward: Boolean,
    loading: Boolean,
    onBack: () -> Unit,
    onForward: () -> Unit,
    onReload: () -> Unit,
    onGo: () -> Unit,
) {
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .background(MsLight.HeaderBackground)
            .padding(start = 6.dp, end = 10.dp, bottom = 6.dp, top = 0.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        IconButton(onClick = onBack, enabled = canGoBack, modifier = Modifier.size(30.dp)) {
            Icon(
                Icons.AutoMirrored.Rounded.ArrowBack,
                contentDescription = "Back",
                tint = if (canGoBack) MsLight.TextSecondary else MsLight.CardBorder,
                modifier = Modifier.size(17.dp),
            )
        }
        IconButton(onClick = onForward, enabled = canGoForward, modifier = Modifier.size(30.dp)) {
            Icon(
                Icons.AutoMirrored.Rounded.ArrowForward,
                contentDescription = "Forward",
                tint = if (canGoForward) MsLight.TextSecondary else MsLight.CardBorder,
                modifier = Modifier.size(17.dp),
            )
        }
        Surface(
            modifier = Modifier
                .weight(1f)
                .height(34.dp),
            shape = RoundedCornerShape(10.dp),
            color = MsLight.InputSurface,
            border = BorderStroke(1.dp, MsLight.CardBorder),
        ) {
            Row(
                verticalAlignment = Alignment.CenterVertically,
                modifier = Modifier
                    .fillMaxSize()
                    .padding(horizontal = 9.dp),
            ) {
                Box(modifier = Modifier.weight(1f), contentAlignment = Alignment.CenterStart) {
                    if (value.isEmpty()) {
                        Text(
                            text = "Search YouTube or paste URL",
                            color = MsLight.TextMuted,
                            fontSize = 12.sp,
                            maxLines = 1,
                        )
                    }
                    BasicTextField(
                        value = value,
                        onValueChange = onValueChange,
                        singleLine = true,
                        textStyle = TextStyle(color = MsLight.TextPrimary, fontSize = 12.sp),
                        cursorBrush = SolidColor(MsLight.Accent),
                        keyboardOptions = KeyboardOptions(imeAction = ImeAction.Go),
                        keyboardActions = KeyboardActions(onGo = { onGo() }),
                        modifier = Modifier.fillMaxWidth(),
                    )
                }
                Icon(
                    imageVector = if (loading) Icons.Rounded.Close else Icons.Rounded.Refresh,
                    contentDescription = "Reload",
                    tint = MsLight.TextMuted,
                    modifier = Modifier
                        .size(16.dp)
                        .clickable { onReload() },
                )
            }
        }
        Spacer(modifier = Modifier.width(6.dp))
        Surface(
            color = MsLight.Accent,
            shape = RoundedCornerShape(9.dp),
            modifier = Modifier
                .height(34.dp)
                .clickable { onGo() },
        ) {
            Box(
                contentAlignment = Alignment.Center,
                modifier = Modifier.padding(horizontal = 11.dp),
            ) {
                Text("Go", color = Color.White, fontWeight = FontWeight.Bold, fontSize = 12.sp)
            }
        }
    }
}

@SuppressLint("SetJavaScriptEnabled")
@Composable
private fun PersistentYouTubeWebView(
    initialUrl: String,
    onProgress: (Int) -> Unit,
    onPageStateChanged: (url: String, title: String, canGoBack: Boolean, canGoForward: Boolean) -> Unit,
    onMediaDetected: (String) -> Unit,
    onEnterFullscreen: (View, WebChromeClient.CustomViewCallback) -> Unit,
    onExitFullscreen: () -> Unit,
    onWebViewReady: (WebView) -> Unit,
) {
    AndroidView(
        modifier = Modifier.fillMaxSize(),
        factory = { ctx ->
            WebView(ctx).apply {
                setLayerType(View.LAYER_TYPE_HARDWARE, null)
                settings.apply {
                    javaScriptEnabled = true
                    domStorageEnabled = true
                    loadWithOverviewMode = true
                    useWideViewPort = true
                    textZoom = 100
                    builtInZoomControls = false
                    displayZoomControls = false
                    mediaPlaybackRequiresUserGesture = false
                    javaScriptCanOpenWindowsAutomatically = false
                    setSupportMultipleWindows(false)
                    mixedContentMode = WebSettings.MIXED_CONTENT_COMPATIBILITY_MODE
                    cacheMode = WebSettings.LOAD_DEFAULT
                    userAgentString = userAgentString
                        .replace("; wv", "")
                        .replace(Regex("Version/\\d+\\.\\d+\\s+"), "")
                }
                webChromeClient = object : WebChromeClient() {
                    override fun onProgressChanged(view: WebView?, newProgress: Int) {
                        onProgress(newProgress)
                    }

                    override fun onReceivedTitle(view: WebView?, title: String?) {
                        val v = view ?: return
                        onPageStateChanged(v.url.orEmpty(), title.orEmpty(), v.canGoBack(), v.canGoForward())
                    }

                    override fun onShowCustomView(view: View?, callback: CustomViewCallback?) {
                        if (view != null && callback != null) {
                            onEnterFullscreen(view, callback)
                        }
                    }

                    override fun onHideCustomView() {
                        onExitFullscreen()
                    }
                }
                webViewClient = object : WebViewClient() {
                    override fun shouldOverrideUrlLoading(view: WebView?, request: WebResourceRequest?): Boolean {
                        val uri = request?.url ?: return false
                        val scheme = uri.scheme?.lowercase().orEmpty()
                        return !(scheme == "http" || scheme == "https")
                    }

                    override fun onPageFinished(view: WebView?, url: String?) {
                        val v = view ?: return
                        onPageStateChanged(url.orEmpty(), v.title.orEmpty(), v.canGoBack(), v.canGoForward())
                        ensureFullWidthWatchPlayer(v, url.orEmpty())
                        v.evaluateJavascript("window.dispatchEvent(new Event('resize'));", null)
                        v.evaluateJavascript(
                            """
                            (function(){
                              var els = document.querySelectorAll('video, audio');
                              for (var i=0;i<els.length;i++){
                                var e = els[i];
                                if (e.mediaKeys) continue;
                                var s = e.currentSrc || e.src || '';
                                if (s && (s.startsWith('http://') || s.startsWith('https://'))) return s;
                              }
                              return '';
                            })();
                            """.trimIndent(),
                        ) { raw ->
                            val clean = raw?.trim('"').orEmpty()
                            if (clean.startsWith("http")) onMediaDetected(clean)
                        }
                    }

                    override fun doUpdateVisitedHistory(view: WebView?, url: String?, isReload: Boolean) {
                        super.doUpdateVisitedHistory(view, url, isReload)
                        val v = view ?: return
                        onPageStateChanged(url.orEmpty(), v.title.orEmpty(), v.canGoBack(), v.canGoForward())
                        ensureFullWidthWatchPlayer(v, url.orEmpty())
                        v.evaluateJavascript("setTimeout(function(){ window.dispatchEvent(new Event('resize')); }, 250);", null)
                    }

                    override fun shouldInterceptRequest(
                        view: WebView?,
                        request: WebResourceRequest?,
                    ): WebResourceResponse? {
                        val u = request?.url?.toString().orEmpty()
                        if (isDirectMediaUrl(u)) {
                            view?.post { onMediaDetected(u) }
                        }
                        return super.shouldInterceptRequest(view, request)
                    }
                }
                loadUrl(initialUrl)
                onWebViewReady(this)
            }
        },
    )
}

@Composable
private fun DownloadedFilesView(
    tasks: List<DownloadTask>,
    onPause: (String) -> Unit,
    onResume: (String) -> Unit,
    onCancel: (String) -> Unit,
    onDelete: (String) -> Unit,
    onOpenFile: (DownloadTask) -> Unit,
    onShareFile: (DownloadTask) -> Unit,
) {
    var sortDownloadedFirst by remember { mutableStateOf(false) }
    val doneCount = tasks.count { it.status == DownloadStatus.COMPLETED }
    val ordered = remember(tasks, sortDownloadedFirst) {
        if (sortDownloadedFirst) {
            tasks.sortedWith(
                compareByDescending<DownloadTask> { it.status == DownloadStatus.COMPLETED }
                    .thenByDescending { it.createdAt },
            )
        } else {
            tasks
        }
    }

    Column(
        modifier = Modifier
            .fillMaxSize()
            .padding(horizontal = 10.dp, vertical = 8.dp),
    ) {
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .padding(bottom = 8.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(6.dp),
        ) {
            SortChip(
                label = "All (${tasks.size})",
                selected = !sortDownloadedFirst,
                onClick = { sortDownloadedFirst = false },
            )
            SortChip(
                label = "Downloaded ($doneCount)",
                selected = sortDownloadedFirst,
                onClick = { sortDownloadedFirst = true },
            )
            Spacer(modifier = Modifier.weight(1f))
            Text(
                text = if (sortDownloadedFirst) "Done first" else "Newest",
                color = MsLight.TextMuted,
                fontSize = 11.sp,
                fontWeight = FontWeight.Medium,
            )
        }

        if (ordered.isEmpty()) {
            Surface(
                modifier = Modifier.fillMaxWidth(),
                shape = RoundedCornerShape(12.dp),
                color = MsLight.Card,
                border = BorderStroke(1.dp, MsLight.CardBorder),
            ) {
                Row(
                    modifier = Modifier.padding(14.dp),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Icon(
                        Icons.Rounded.Download,
                        contentDescription = null,
                        tint = MsLight.Accent,
                        modifier = Modifier.size(20.dp),
                    )
                    Spacer(modifier = Modifier.width(10.dp))
                    Text(
                        text = "No downloads yet. Open a video on Home and tap Download.",
                        color = MsLight.TextSecondary,
                        fontSize = 12.sp,
                    )
                }
            }
        } else {
            LazyColumn(
                modifier = Modifier.fillMaxSize(),
                verticalArrangement = Arrangement.spacedBy(6.dp),
                contentPadding = PaddingValues(bottom = 12.dp),
            ) {
                items(ordered, key = { it.id }) { task ->
                    CompactDownloadRow(
                        task = task,
                        onPause = { onPause(task.id) },
                        onResume = { onResume(task.id) },
                        onCancel = { onCancel(task.id) },
                        onDelete = { onDelete(task.id) },
                        onOpen = { onOpenFile(task) },
                        onShare = { onShareFile(task) },
                    )
                }
            }
        }
    }
}

@Composable
private fun SortChip(label: String, selected: Boolean, onClick: () -> Unit) {
    Surface(
        onClick = onClick,
        shape = CircleShape,
        color = if (selected) MsLight.Accent else MsLight.Card,
        border = BorderStroke(1.dp, if (selected) MsLight.Accent else MsLight.CardBorder),
    ) {
        Text(
            text = label,
            color = if (selected) Color.White else MsLight.TextSecondary,
            fontSize = 11.5.sp,
            fontWeight = FontWeight.Bold,
            modifier = Modifier.padding(horizontal = 12.dp, vertical = 5.dp),
        )
    }
}

@Composable
private fun CompactDownloadRow(
    task: DownloadTask,
    onPause: () -> Unit,
    onResume: () -> Unit,
    onCancel: () -> Unit,
    onDelete: () -> Unit,
    onOpen: () -> Unit,
    onShare: () -> Unit,
) {
    val border = when (task.status) {
        DownloadStatus.COMPLETED -> MsLight.Green.copy(alpha = 0.55f)
        DownloadStatus.FAILED -> MsLight.Danger.copy(alpha = 0.5f)
        DownloadStatus.DOWNLOADING -> MsLight.Accent.copy(alpha = 0.6f)
        else -> MsLight.CardBorder
    }
    Surface(
        modifier = Modifier
            .fillMaxWidth()
            .then(
                if (task.status == DownloadStatus.COMPLETED) Modifier.clickable(onClick = onOpen)
                else Modifier,
            ),
        shape = RoundedCornerShape(12.dp),
        color = MsLight.Card,
        shadowElevation = 2.dp,
        border = BorderStroke(1.dp, border),
    ) {
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .padding(horizontal = 9.dp, vertical = 7.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Box(
                modifier = Modifier
                    .size(32.dp)
                    .clip(RoundedCornerShape(8.dp))
                    .background(if (task.isAudio) Color(0xFF7B1FA2).copy(alpha = 0.1f) else MsLight.AccentSoft),
                contentAlignment = Alignment.Center,
            ) {
                Icon(
                    imageVector = if (task.isAudio) Icons.Rounded.MusicNote else Icons.Rounded.Videocam,
                    contentDescription = null,
                    tint = if (task.isAudio) Color(0xFF7B1FA2) else MsLight.Accent,
                    modifier = Modifier.size(17.dp),
                )
            }
            Spacer(modifier = Modifier.width(8.dp))

            Column(modifier = Modifier.weight(1f)) {
                Text(
                    text = task.title,
                    color = MsLight.TextPrimary,
                    fontWeight = FontWeight.Bold,
                    fontSize = 12.5.sp,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                )
                Spacer(modifier = Modifier.height(2.dp))
                Row(
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(5.dp),
                ) {
                    if (task.qualityLabel.isNotBlank()) {
                        Box(
                            modifier = Modifier
                                .clip(RoundedCornerShape(4.dp))
                                .background(MsLight.InputSurface)
                                .padding(horizontal = 5.dp, vertical = 1.dp),
                        ) {
                            Text(
                                text = task.qualityLabel,
                                color = MsLight.Accent,
                                fontSize = 9.5.sp,
                                fontWeight = FontWeight.Bold,
                                maxLines = 1,
                            )
                        }
                    }
                    val statusLine = when (task.status) {
                        DownloadStatus.COMPLETED -> "Done Â· ${formatBytes(task.totalBytes)}"
                        DownloadStatus.FAILED -> task.error.ifBlank { "Failed" }
                        DownloadStatus.PAUSED -> "Paused Â· ${formatBytes(task.downloadedBytes)}"
                        else -> buildString {
                            append(String.format("%.0f%%", task.progress))
                            if (task.speedBytesPerSec > 0L) append(" Â· ${formatSpeed(task.speedBytesPerSec)}")
                            if (task.etaSeconds >= 0L) append(" Â· ${formatEta(task.etaSeconds)}")
                        }
                    }
                    Text(
                        text = statusLine,
                        color = when (task.status) {
                            DownloadStatus.FAILED -> MsLight.Danger
                            DownloadStatus.COMPLETED -> MsLight.Green
                            else -> MsLight.TextSecondary
                        },
                        fontSize = 10.sp,
                        fontWeight = FontWeight.Medium,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis,
                    )
                }
                if (task.status == DownloadStatus.DOWNLOADING || task.status == DownloadStatus.PAUSED) {
                    Spacer(modifier = Modifier.height(4.dp))
                    LinearProgressIndicator(
                        progress = { (task.progress / 100f).coerceIn(0f, 1f) },
                        modifier = Modifier
                            .fillMaxWidth()
                            .height(4.dp)
                            .clip(RoundedCornerShape(2.dp)),
                        color = if (task.status == DownloadStatus.PAUSED) MsLight.Warning else MsLight.Accent,
                        trackColor = MsLight.CardPressed,
                    )
                }
            }

            Spacer(modifier = Modifier.width(4.dp))
            Row(verticalAlignment = Alignment.CenterVertically) {
                when (task.status) {
                    DownloadStatus.COMPLETED -> {
                        IconButton(onClick = onOpen, modifier = Modifier.size(30.dp)) {
                            Icon(Icons.Rounded.FolderOpen, contentDescription = "Open", tint = MsLight.Accent, modifier = Modifier.size(17.dp))
                        }
                        IconButton(onClick = onShare, modifier = Modifier.size(30.dp)) {
                            Icon(Icons.Rounded.Share, contentDescription = "Share", tint = MsLight.TextSecondary, modifier = Modifier.size(16.dp))
                        }
                    }
                    DownloadStatus.DOWNLOADING, DownloadStatus.QUEUED -> {
                        IconButton(onClick = onPause, modifier = Modifier.size(30.dp)) {
                            Icon(Icons.Rounded.Pause, contentDescription = "Pause", tint = MsLight.Accent, modifier = Modifier.size(17.dp))
                        }
                        IconButton(onClick = onCancel, modifier = Modifier.size(30.dp)) {
                            Icon(Icons.Rounded.Close, contentDescription = "Cancel", tint = MsLight.TextSecondary, modifier = Modifier.size(16.dp))
                        }
                    }
                    DownloadStatus.PAUSED, DownloadStatus.FAILED -> {
                        IconButton(onClick = onResume, modifier = Modifier.size(30.dp)) {
                            Icon(Icons.Rounded.PlayArrow, contentDescription = "Retry", tint = MsLight.Accent, modifier = Modifier.size(18.dp))
                        }
                    }
                }
                IconButton(onClick = onDelete, modifier = Modifier.size(30.dp)) {
                    Icon(Icons.Rounded.Delete, contentDescription = "Delete", tint = MsLight.Danger, modifier = Modifier.size(16.dp))
                }
            }
        }
    }
}

@Composable
private fun CaptureDownloadDialog(
    engine: DownloadEngine,
    initialUrl: String,
    initialTitle: String,
    onDismiss: () -> Unit,
    onStartDownload: (url: String, title: String, option: FormatOption) -> Unit,
) {
    val scope = rememberCoroutineScope()
    var url by remember { mutableStateOf(cleanVideoUrl(initialUrl)) }
    var title by remember { mutableStateOf(initialTitle) }
    var probing by remember { mutableStateOf(false) }
    var probeError by remember { mutableStateOf("") }
    var durationText by remember { mutableStateOf("") }
    var siteBadge by remember { mutableStateOf(siteLabelForUrl(initialUrl)) }
    var options by remember { mutableStateOf(defaultFormatPresets()) }
    var selectedOption by remember { mutableStateOf(defaultFormatPresets().first()) }
    var probeCounter by remember { mutableIntStateOf(0) }

    LaunchedEffect(probeCounter) {
        val target = cleanVideoUrl(url)
        if (!isValidHttpUrl(target)) {
            probeError = "Enter a valid http:// or https:// URL."
            return@LaunchedEffect
        }
        url = target
        probing = true
        probeError = ""
        siteBadge = siteLabelForUrl(target)
        val result = engine.probeMedia(target, fallbackTitle = title)
        probing = false
        siteBadge = result.site.ifBlank { siteLabelForUrl(target) }
        if (result.title.isNotBlank()) title = result.title
        durationText = formatDuration(result.durationSeconds)
        if (result.options.isNotEmpty()) {
            options = result.options
            selectedOption = result.options.first()
        } else {
            options = emptyList()
        }
        probeError = result.error
    }

    Surface(
        modifier = Modifier.fillMaxWidth(),
        shape = RoundedCornerShape(16.dp),
        color = MsLight.Card,
        shadowElevation = 12.dp,
        border = BorderStroke(1.dp, MsLight.CardBorder),
    ) {
        Column(modifier = Modifier.padding(12.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text(
                    text = "Download",
                    color = MsLight.Accent,
                    fontWeight = FontWeight.Bold,
                    fontSize = 15.sp,
                )
                Spacer(modifier = Modifier.width(6.dp))
                Box(
                    modifier = Modifier
                        .clip(RoundedCornerShape(6.dp))
                        .background(MsLight.InputSurface)
                        .padding(horizontal = 6.dp, vertical = 2.dp),
                ) {
                    Text(siteBadge, color = MsLight.Accent, fontSize = 10.sp, fontWeight = FontWeight.Bold)
                }
                if (durationText.isNotBlank()) {
                    Spacer(modifier = Modifier.width(6.dp))
                    Text(durationText, color = MsLight.TextMuted, fontSize = 10.sp, fontWeight = FontWeight.Medium)
                }
                Spacer(modifier = Modifier.weight(1f))
                IconButton(onClick = onDismiss, modifier = Modifier.size(28.dp)) {
                    Icon(Icons.Rounded.Close, contentDescription = "Close", tint = MsLight.TextMuted, modifier = Modifier.size(17.dp))
                }
            }

            Spacer(modifier = Modifier.height(6.dp))
            Surface(
                modifier = Modifier.fillMaxWidth(),
                shape = RoundedCornerShape(9.dp),
                color = MsLight.InputSurface,
                border = BorderStroke(1.dp, MsLight.CardBorder),
            ) {
                BasicTextField(
                    value = title,
                    onValueChange = { title = it },
                    singleLine = true,
                    textStyle = TextStyle(color = MsLight.TextPrimary, fontSize = 12.sp, fontWeight = FontWeight.SemiBold),
                    cursorBrush = SolidColor(MsLight.Accent),
                    modifier = Modifier
                        .fillMaxWidth()
                        .padding(horizontal = 10.dp, vertical = 8.dp),
                    decorationBox = { inner ->
                        Box {
                            if (title.isEmpty()) Text("Video title", color = MsLight.TextMuted, fontSize = 12.sp)
                            inner()
                        }
                    },
                )
            }

            Spacer(modifier = Modifier.height(5.dp))
            Surface(
                modifier = Modifier.fillMaxWidth(),
                shape = RoundedCornerShape(9.dp),
                color = MsLight.Background,
                border = BorderStroke(1.dp, MsLight.CardBorder),
            ) {
                Row(
                    verticalAlignment = Alignment.CenterVertically,
                    modifier = Modifier.padding(start = 10.dp, end = 2.dp),
                ) {
                    BasicTextField(
                        value = url,
                        onValueChange = { url = it },
                        singleLine = true,
                        textStyle = TextStyle(color = MsLight.TextSecondary, fontSize = 11.sp),
                        cursorBrush = SolidColor(MsLight.Accent),
                        modifier = Modifier
                            .weight(1f)
                            .padding(vertical = 7.dp),
                    )
                    IconButton(
                        onClick = { scope.launch { probeCounter++ } },
                        modifier = Modifier.size(28.dp),
                    ) {
                        Icon(Icons.Rounded.Refresh, contentDescription = "Refresh", tint = MsLight.Accent, modifier = Modifier.size(16.dp))
                    }
                }
            }

            if (probing) {
                Spacer(modifier = Modifier.height(8.dp))
                Row(verticalAlignment = Alignment.CenterVertically) {
                    CircularProgressIndicator(color = MsLight.Accent, strokeWidth = 2.dp, modifier = Modifier.size(14.dp))
                    Spacer(modifier = Modifier.width(8.dp))
                    Text("Fetching qualities...", color = MsLight.TextSecondary, fontSize = 11.sp)
                }
            }

            AnimatedVisibility(visible = probeError.isNotBlank()) {
                Surface(
                    modifier = Modifier
                        .fillMaxWidth()
                        .padding(top = 6.dp),
                    shape = RoundedCornerShape(8.dp),
                    color = MsLight.Warning.copy(alpha = 0.1f),
                    border = BorderStroke(1.dp, MsLight.Warning.copy(alpha = 0.4f)),
                ) {
                    Row(modifier = Modifier.padding(7.dp), verticalAlignment = Alignment.Top) {
                        Icon(Icons.Rounded.Info, contentDescription = null, tint = MsLight.Warning, modifier = Modifier.size(14.dp))
                        Spacer(modifier = Modifier.width(5.dp))
                        Text(probeError, color = MsLight.TextPrimary, fontSize = 10.5.sp)
                    }
                }
            }

            if (options.isNotEmpty()) {
                Spacer(modifier = Modifier.height(8.dp))
                Text(
                    text = "SELECT QUALITY",
                    color = MsLight.Accent,
                    fontSize = 10.sp,
                    fontWeight = FontWeight.Black,
                    letterSpacing = 0.8.sp,
                )
                Spacer(modifier = Modifier.height(5.dp))
                val rows = options.chunked(2)
                LazyColumn(
                    modifier = Modifier
                        .fillMaxWidth()
                        .heightIn(max = 220.dp),
                    verticalArrangement = Arrangement.spacedBy(5.dp),
                ) {
                    items(rows) { pair ->
                        Row(
                            modifier = Modifier.fillMaxWidth(),
                            horizontalArrangement = Arrangement.spacedBy(6.dp),
                        ) {
                            for (opt in pair) {
                                FormatGridChip(
                                    modifier = Modifier.weight(1f),
                                    opt = opt,
                                    selected = selectedOption.id == opt.id,
                                    onClick = { selectedOption = opt },
                                )
                            }
                            if (pair.size == 1) {
                                Spacer(modifier = Modifier.weight(1f))
                            }
                        }
                    }
                }
            }

            Spacer(modifier = Modifier.height(10.dp))
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.End,
                verticalAlignment = Alignment.CenterVertically,
            ) {
                TextButton(
                    onClick = onDismiss,
                    contentPadding = PaddingValues(horizontal = 10.dp, vertical = 6.dp),
                ) {
                    Text("Cancel", color = MsLight.TextSecondary, fontSize = 12.sp)
                }
                Spacer(modifier = Modifier.width(6.dp))
                Button(
                    onClick = { onStartDownload(cleanVideoUrl(url), title.trim(), selectedOption) },
                    enabled = isValidHttpUrl(url) && options.isNotEmpty(),
                    colors = ButtonDefaults.buttonColors(containerColor = MsLight.Accent),
                    shape = RoundedCornerShape(10.dp),
                    contentPadding = PaddingValues(horizontal = 14.dp, vertical = 8.dp),
                ) {
                    Icon(Icons.Rounded.Download, contentDescription = null, modifier = Modifier.size(15.dp))
                    Spacer(modifier = Modifier.width(5.dp))
                    Text("Download Now", fontWeight = FontWeight.Bold, fontSize = 12.sp)
                }
            }
        }
    }
}

@Composable
private fun FormatGridChip(
    modifier: Modifier,
    opt: FormatOption,
    selected: Boolean,
    onClick: () -> Unit,
) {
    Surface(
        modifier = modifier,
        onClick = onClick,
        shape = RoundedCornerShape(9.dp),
        color = if (selected) MsLight.AccentSoft else MsLight.InputSurface,
        border = BorderStroke(
            width = if (selected) 1.5.dp else 1.dp,
            color = if (selected) MsLight.Accent else MsLight.CardBorder,
        ),
    ) {
        Row(
            modifier = Modifier.padding(horizontal = 8.dp, vertical = 6.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Column(modifier = Modifier.weight(1f)) {
                Text(
                    text = opt.label.replace(" Audio Only", "").replace("Audio Only ", ""),
                    color = MsLight.TextPrimary,
                    fontWeight = FontWeight.Bold,
                    fontSize = 11.sp,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                )
                Text(
                    text = if (opt.sizeHint > 0L) "~${formatBytes(opt.sizeHint)}" else opt.badge,
                    color = MsLight.TextMuted,
                    fontSize = 9.5.sp,
                    maxLines = 1,
                )
            }
            if (selected) {
                Icon(
                    Icons.Rounded.CheckCircle,
                    contentDescription = null,
                    tint = MsLight.Accent,
                    modifier = Modifier.size(14.dp),
                )
            } else {
                Text(
                    text = opt.badge,
                    color = if (opt.isAudio) Color(0xFF7B1FA2) else MsLight.Accent,
                    fontSize = 9.sp,
                    fontWeight = FontWeight.Bold,
                )
            }
        }
    }
}

@Composable
private fun GitHubUpdateDialog(
    initialRepo: String,
    preloadedUpdate: AndroidUpdateInfo? = null,
    onSaveRepo: (String) -> Unit,
    onDismiss: () -> Unit,
) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    var repo by remember { mutableStateOf(initialRepo) }
    var statusText by remember {
        mutableStateOf(
            if (preloadedUpdate?.available == true) {
                "Update available: ${preloadedUpdate.latestVersion} (${preloadedUpdate.assetName})"
            } else {
                "Android v${BuildConfig.VERSION_NAME}"
            },
        )
    }
    var checking by remember { mutableStateOf(false) }
    var downloading by remember { mutableStateOf(false) }
    var dlProgress by remember { mutableStateOf(0f) }
    var updateInfo by remember { mutableStateOf<AndroidUpdateInfo?>(preloadedUpdate) }

    Dialog(onDismissRequest = onDismiss) {
        ThemedCard(
            modifier = Modifier.fillMaxWidth(),
            borderColor = MsLight.Accent.copy(alpha = 0.45f),
            elevation = 10.dp,
            contentPadding = 14.dp,
        ) {
            CardHeading("GitHub Updates (Android)")
            Text("Fetches .apk releases only (ignores Windows .exe).", color = MsLight.TextMuted, fontSize = 11.sp)
            Spacer(modifier = Modifier.height(8.dp))
            OutlinedTextField(
                value = repo,
                onValueChange = { repo = it },
                label = { Text("GitHub Repo (owner/repo)") },
                singleLine = true,
                modifier = Modifier.fillMaxWidth(),
                shape = RoundedCornerShape(10.dp),
                colors = OutlinedTextFieldDefaults.colors(
                    focusedBorderColor = MsLight.Accent,
                    unfocusedBorderColor = MsLight.CardBorder,
                    focusedContainerColor = MsLight.InputSurface,
                    unfocusedContainerColor = MsLight.InputSurface,
                    focusedTextColor = MsLight.TextPrimary,
                    unfocusedTextColor = MsLight.TextPrimary,
                ),
            )
            Spacer(modifier = Modifier.height(6.dp))
            Text(statusText, color = MsLight.TextSecondary, fontSize = 11.5.sp)
            if (downloading) {
                Spacer(modifier = Modifier.height(6.dp))
                LinearProgressIndicator(
                    progress = { dlProgress },
                    modifier = Modifier.fillMaxWidth(),
                    color = MsLight.Green,
                    trackColor = MsLight.CardPressed,
                )
            }
            Spacer(modifier = Modifier.height(10.dp))
            Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.End) {
                TextButton(onClick = onDismiss) { Text("Close", color = MsLight.TextSecondary) }
                if (updateInfo?.available == true) {
                    Spacer(modifier = Modifier.width(6.dp))
                    Button(
                        enabled = !downloading,
                        onClick = {
                            val info = updateInfo ?: return@Button
                            downloading = true
                            statusText = "Downloading ${info.assetName}..."
                            scope.launch {
                                val res = UpdateChecker.downloadAndLaunchInstaller(context, info) { p ->
                                    dlProgress = p
                                }
                                downloading = false
                                res.onSuccess {
                                    statusText = "Installer opened!"
                                }.onFailure { err ->
                                    statusText = "Update failed: ${err.message}"
                                }
                            }
                        },
                        colors = ButtonDefaults.buttonColors(containerColor = MsLight.Green),
                        shape = RoundedCornerShape(10.dp),
                    ) { Text("Install APK", fontWeight = FontWeight.Bold) }
                } else {
                    Spacer(modifier = Modifier.width(6.dp))
                    Button(
                        enabled = !checking,
                        onClick = {
                            onSaveRepo(repo.trim())
                            checking = true
                            statusText = "Checking GitHub Releases..."
                            scope.launch {
                                val info = UpdateChecker.checkLatestApk(repo, BuildConfig.VERSION_NAME)
                                checking = false
                                updateInfo = info
                                statusText = when {
                                    info.error.isNotBlank() -> info.error
                                    info.available -> "Update available: ${info.latestVersion} (${info.assetName})"
                                    else -> "Up to date (v${BuildConfig.VERSION_NAME})"
                                }
                            }
                        },
                        colors = ButtonDefaults.buttonColors(containerColor = MsLight.Accent),
                        shape = RoundedCornerShape(10.dp),
                    ) {
                        Icon(Icons.Rounded.Refresh, contentDescription = null, modifier = Modifier.size(15.dp))
                        Spacer(modifier = Modifier.width(4.dp))
                        Text("Check", fontWeight = FontWeight.Bold)
                    }
                }
            }
        }
    }
}

private fun openSavedFile(context: Context, task: DownloadTask) {
    val uri = Uri.parse(task.contentUri)
    val isMedia = task.mimeType.startsWith("video/") || task.mimeType.startsWith("audio/") ||
        task.filename.substringAfterLast('.', "").lowercase() in setOf(
            "mp4", "m4v", "webm", "mkv", "mov", "avi", "flv", "ogv",
            "mp3", "m4a", "aac", "ogg", "opus", "wav", "flac",
        )
    if (isMedia) {
        val installed = runCatching {
            context.packageManager.getPackageInfo(MS_LOCAL_PLAY_PACKAGE, 0)
        }.isSuccess
        if (!installed) {
            Toast.makeText(context, "MS Local Play is not installed. Opening Play Store...", Toast.LENGTH_SHORT).show()
            val marketIntent = Intent(
                Intent.ACTION_VIEW,
                Uri.parse("market://details?id=$MS_LOCAL_PLAY_PACKAGE"),
            ).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            val webIntent = Intent(
                Intent.ACTION_VIEW,
                Uri.parse("https://play.google.com/store/apps/details?id=$MS_LOCAL_PLAY_PACKAGE"),
            ).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            runCatching { context.startActivity(marketIntent) }
                .onFailure { runCatching { context.startActivity(webIntent) } }
            return
        }

        val viewIntent = Intent(Intent.ACTION_VIEW).apply {
            setDataAndType(uri, task.mimeType)
            setPackage(MS_LOCAL_PLAY_PACKAGE)
            addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
            addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
        }
        val opened = runCatching { context.startActivity(viewIntent) }.isSuccess
        if (!opened) {
            val launch = context.packageManager.getLaunchIntentForPackage(MS_LOCAL_PLAY_PACKAGE)
            if (launch != null) {
                launch.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
                context.startActivity(launch)
            } else {
                Toast.makeText(context, "Could not launch MS Local Play.", Toast.LENGTH_SHORT).show()
            }
        }
        return
    }

    val intent = Intent(Intent.ACTION_VIEW).apply {
        setDataAndType(uri, task.mimeType)
        addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
    }
    runCatching { context.startActivity(intent) }
        .onFailure { Toast.makeText(context, "No app found to open this file.", Toast.LENGTH_SHORT).show() }
}

private fun shareSavedFile(context: Context, task: DownloadTask) {
    val uri = Uri.parse(task.contentUri)
    val intent = Intent(Intent.ACTION_SEND).apply {
        type = task.mimeType
        putExtra(Intent.EXTRA_STREAM, uri)
        addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
    }
    runCatching { context.startActivity(Intent.createChooser(intent, "Share ${task.filename}")) }
}

private fun ensureFullWidthWatchPlayer(webView: WebView, url: String) {
    if (!url.lowercase().contains("youtube.com")) return
    val js = """
        (function(){
          if (!document.getElementById('msd-player-height-fix')) {
            var s = document.createElement('style');
            s.id = 'msd-player-height-fix';
            s.textContent = `
              html.msd-watch-sizing #player-container-id {
                height: 56.25vw !important;
                min-height: 56.25vw !important;
                max-height: 56.25vw !important;
                padding: 0 !important;
                width: 100vw !important;
                max-width: 100vw !important;
                background: #000000 !important;
                overflow: hidden !important;
              }
              html.msd-watch-sizing #player,
              html.msd-watch-sizing .player-container,
              html.msd-watch-sizing .html5-video-player,
              html.msd-watch-sizing #movie_player,
              html.msd-watch-sizing .html5-video-container {
                width: 100% !important;
                height: 100% !important;
                padding: 0 !important;
              }
              html.msd-watch-sizing video.html5-main-video,
              html.msd-watch-sizing video {
                width: 100% !important;
                height: 100% !important;
                left: 0 !important;
                top: 0 !important;
                object-fit: cover !important;
              }
              html.msd-watch-sizing .player-placeholder,
              html.msd-watch-sizing .player-size-unknown .player-api {
                padding-bottom: 0 !important;
                height: 0 !important;
                min-height: 0 !important;
              }
            `;
            document.head.appendChild(s);
          }
          function sync(){
            var onWatch = location.pathname === '/watch';
            document.documentElement.classList.toggle('msd-watch-sizing', onWatch);
          }
          sync();
          if (!window.__msdSizeTimer) {
            window.__msdSizeTimer = setInterval(sync, 400);
          }
        })();
    """.trimIndent()
    webView.evaluateJavascript(js, null)
}
