package dev.openvibes.idlebeat.ui

import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Typography
import androidx.compose.material3.darkColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.sp

/** The dashboard's palette: near-black ground, neutral greys, one lime accent, a colour per agent. */
object C {
    val bg = Color(0xFF0B0C0F)
    val panel = Color(0xFF121419)
    val panel2 = Color(0xFF171A20)
    val line = Color(0xFF23272F)
    val line2 = Color(0xFF2E333D)
    val text = Color(0xFFF2F3F5)
    val muted = Color(0xFF9097A3)
    val faint = Color(0xFF636A76)
    val accent = Color(0xFFC6F36B)
    val accentInk = Color(0xFF11160A)
    val danger = Color(0xFFFF6B5E)
    val waiting = Color(0xFFFFC45C)
    val claude = Color(0xFFF08A5D)
    val codex = Color(0xFF5FD4C4)
    val gemini = Color(0xFF7AA8FF)
    val agy = Color(0xFFB99CFF)

    fun agent(provider: String) = when (provider) {
        "claude" -> claude
        "codex" -> codex
        "gemini" -> gemini
        "agy" -> agy
        else -> muted
    }
}

val Mono = FontFamily.Monospace

@Composable
fun IdlebeatTheme(content: @Composable () -> Unit) {
    val scheme = darkColorScheme(
        primary = C.accent, onPrimary = C.accentInk,
        secondary = C.accent, onSecondary = C.accentInk,
        background = C.bg, onBackground = C.text,
        surface = C.bg, onSurface = C.text,
        surfaceVariant = C.panel, onSurfaceVariant = C.muted,
        surfaceContainer = C.panel, surfaceContainerHigh = C.panel2, surfaceContainerHighest = C.panel2,
        surfaceContainerLow = C.panel, surfaceContainerLowest = C.bg,
        outline = C.line2, outlineVariant = C.line,
        error = C.danger, onError = C.bg,
        secondaryContainer = C.panel2, onSecondaryContainer = C.text,
        primaryContainer = C.panel2, onPrimaryContainer = C.text,
    )
    val base = Typography()
    val type = base.copy(
        displaySmall = base.displaySmall.copy(fontWeight = FontWeight.Bold, letterSpacing = (-1).sp),
        headlineMedium = base.headlineMedium.copy(fontWeight = FontWeight.Bold, letterSpacing = (-0.6).sp),
        titleLarge = base.titleLarge.copy(fontWeight = FontWeight.SemiBold),
        titleMedium = base.titleMedium.copy(fontWeight = FontWeight.SemiBold),
        labelSmall = TextStyle(fontFamily = Mono, fontSize = 11.sp, letterSpacing = 1.2.sp, color = C.faint),
    )
    MaterialTheme(colorScheme = scheme, typography = type, content = content)
}
