package dev.asistente.app

import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.material3.ColorScheme
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.darkColorScheme
import androidx.compose.material3.lightColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.luminance
import androidx.compose.ui.text.ExperimentalTextApi
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.Font
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontVariation
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.material3.Typography

/** Cómo elige la app su aspecto: siguiendo al sistema o fijo. Se guarda como texto en las preferencias. */
enum class ThemeMode(val key: String, val label: String, val icon: String) {
    System("system", "Automático", "sun-moon"),
    Light("light", "Claro", "sun"),
    Dark("dark", "Oscuro", "moon");

    companion object {
        fun fromKey(key: String?): ThemeMode = entries.firstOrNull { it.key == key } ?: System
    }
}

// Mismos colores que el panel del PC. En oscuro, fondo negro puro: en AMOLED los píxeles apagados
// no consumen ni se queman.
private val DarkScheme = darkColorScheme(
    primary = Color(0xFF8B6DFF),
    secondary = Color(0xFF3B8BFF),
    background = Color.Black,
    surface = Color(0xFF14161C),
    surfaceVariant = Color(0xFF1A1D25),
    onBackground = Color(0xFFEEF0F6),
    onSurface = Color(0xFFEEF0F6),
    onSurfaceVariant = Color(0xFF8E96AB),
    outline = Color(0xFF252936),
)

private val LightScheme = lightColorScheme(
    primary = Color(0xFF6A4CF5),
    secondary = Color(0xFF2F7DF6),
    background = Color(0xFFF3F4FA),
    surface = Color.White,
    surfaceVariant = Color(0xFFF1F3F9),
    onBackground = Color(0xFF171A26),
    onSurface = Color(0xFF171A26),
    onSurfaceVariant = Color(0xFF667089),
    outline = Color(0xFFE2E5EF),
)

@Composable
fun isDark(mode: ThemeMode): Boolean = when (mode) {
    ThemeMode.System -> isSystemInDarkTheme()
    ThemeMode.Light -> false
    ThemeMode.Dark -> true
}

fun colorSchemeFor(dark: Boolean): ColorScheme = if (dark) DarkScheme else LightScheme

/** Fondo de tarjetas y casillas, y color de los textos secundarios, según el tema activo. */
val CardColor: Color @Composable get() = MaterialTheme.colorScheme.surface
val MutedColor: Color @Composable get() = MaterialTheme.colorScheme.onSurfaceVariant

/** Color de un aviso según su nivel; en tema claro se oscurece para que se lea sobre fondo blanco. */
@Composable
fun levelColor(level: String): Color {
    val light = MaterialTheme.colorScheme.background.luminance() > 0.5f
    return when (level) {
        "success" -> if (light) Color(0xFF16A34A) else Color(0xFF4ADE80)
        "warning" -> if (light) Color(0xFFD97706) else Color(0xFFFBBF24)
        "error" -> if (light) Color(0xFFDC2626) else Color(0xFFF87171)
        "attention" -> if (light) Color(0xFFEA580C) else Color(0xFFFB923C)
        else -> MaterialTheme.colorScheme.secondary
    }
}

/** Manrope (fuente variable con eje de peso): un `Font` por peso para que `FontWeight.X` funcione en todo el texto. */
@OptIn(ExperimentalTextApi::class)
val Manrope = FontFamily(
    listOf(200, 300, 400, 500, 600, 700, 800).map { w ->
        Font(R.font.manrope, FontWeight(w), variationSettings = FontVariation.Settings(FontVariation.weight(w)))
    }
)

/** Tipografía de Material con Manrope en todos los estilos. */
val AppTypography: Typography = Typography().let { t ->
    fun TextStyle.m() = copy(fontFamily = Manrope)
    Typography(
        displayLarge = t.displayLarge.m(), displayMedium = t.displayMedium.m(), displaySmall = t.displaySmall.m(),
        headlineLarge = t.headlineLarge.m(), headlineMedium = t.headlineMedium.m(), headlineSmall = t.headlineSmall.m(),
        titleLarge = t.titleLarge.m(), titleMedium = t.titleMedium.m(), titleSmall = t.titleSmall.m(),
        bodyLarge = t.bodyLarge.m(), bodyMedium = t.bodyMedium.m(), bodySmall = t.bodySmall.m(),
        labelLarge = t.labelLarge.m(), labelMedium = t.labelMedium.m(), labelSmall = t.labelSmall.m(),
    )
}
