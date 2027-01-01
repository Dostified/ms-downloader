package org.msdownloader.app

import android.app.Activity
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.lightColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.SideEffect
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalView
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.core.view.WindowCompat

/** MS Print Light Theme palette (exact match to MS Print's LightColors / MS Local Play Light). */
object MsLight {
    val Accent = Color(0xFF0F52BA)          // LpBluePrimary
    val AccentSoft = Color(0x1F0F52BA)      // LpBluePrimary @ 12%
    val Background = Color(0xFFF4F6FB)      // LpBackgroundLight
    val Card = Color(0xFFFFFFFF)            // LpSurfaceLight
    val CardPressed = Color(0xFFEEF2F8)     // LpSurfaceLightVariant
    val CardBorder = Color(0xFFE0E6F0)      // LpBorderLight
    val CardElevation: Dp = 6.dp            // LightColors.cardElevation
    val TextPrimary = Color(0xFF0F172A)     // LpTextDark
    val TextSecondary = Color(0xFF334155)   // StrongDarkText
    val TextMuted = Color(0xFF64748B)       // LpTextMuted
    val InputSurface = Color(0xFFEEF2F8)    // LpSurfaceLightVariant
    val HeaderBackground = Color(0xFFFFFFFF)
    val MenuBackground = Color(0xFFFFFFFF)
    val NavIndicator = Color(0xFFEEF2F8)    // LpSurfaceLightVariant
    val Green = Color(0xFF16A34A)           // LightColors.green
    val Warning = Color(0xFFD97706)
    val Danger = Color(0xFFDC2626)
}

private val MsLightScheme = lightColorScheme(
    primary = MsLight.Accent,
    onPrimary = Color.White,
    secondary = Color(0xFF7B1FA2),
    tertiary = Color(0xFFFF6D00),
    background = MsLight.Background,
    onBackground = MsLight.TextPrimary,
    surface = MsLight.Card,
    onSurface = MsLight.TextPrimary,
    surfaceVariant = MsLight.CardPressed,
    onSurfaceVariant = MsLight.TextSecondary,
    outline = MsLight.CardBorder,
    error = MsLight.Danger,
)

@Composable
fun MsDownloaderTheme(content: @Composable () -> Unit) {
    val view = LocalView.current
    if (!view.isInEditMode) {
        SideEffect {
            val window = (view.context as? Activity)?.window ?: return@SideEffect
            val controller = WindowCompat.getInsetsController(window, view)
            controller.isAppearanceLightStatusBars = true
            controller.isAppearanceLightNavigationBars = true
        }
    }
    MaterialTheme(
        colorScheme = MsLightScheme,
        content = content,
    )
}

/** Floating card copied from MS Print's ThemedCard (16dp corners, white surface, 6dp shadow, 1dp border). */
@Composable
fun ThemedCard(
    modifier: Modifier = Modifier,
    borderColor: Color = MsLight.CardBorder,
    containerColor: Color = MsLight.Card,
    elevation: Dp = MsLight.CardElevation,
    contentPadding: Dp = 14.dp,
    content: @Composable ColumnScope.() -> Unit,
) {
    Card(
        modifier = modifier.fillMaxWidth(),
        shape = RoundedCornerShape(16.dp),
        colors = CardDefaults.cardColors(containerColor = containerColor, contentColor = MsLight.TextPrimary),
        elevation = CardDefaults.cardElevation(defaultElevation = elevation),
        border = BorderStroke(1.dp, borderColor),
    ) {
        Column(modifier = Modifier.padding(contentPadding), content = content)
    }
}

/** Bold blue card heading matching MS Print's CardHeading. */
@Composable
fun CardHeading(text: String, modifier: Modifier = Modifier) {
    Column(modifier = modifier.fillMaxWidth()) {
        Text(
            text = text,
            color = MsLight.Accent,
            fontSize = 16.sp,
            fontWeight = FontWeight.Bold,
        )
        Spacer(modifier = Modifier.height(8.dp))
    }
}

/** Soft 6dp edge shadow under header (or upward above bottom bar), matching MS Print's ThemedEdgeShadow. */
@Composable
fun ThemedEdgeShadow(upward: Boolean = false) {
    val shade = Color.Black.copy(alpha = if (upward) 0.15f else 0.12f)
    Box(
        modifier = Modifier
            .fillMaxWidth()
            .height(6.dp)
            .background(
                Brush.verticalGradient(
                    if (upward) listOf(Color.Transparent, shade) else listOf(shade, Color.Transparent),
                ),
            ),
    )
}
