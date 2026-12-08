package dev.asistente.app

import androidx.compose.foundation.Canvas
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.size
import androidx.compose.material3.LocalContentColor
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.StrokeJoin
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.drawscope.withTransform
import androidx.compose.ui.graphics.vector.PathParser
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.TextUnit
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp

private val LUCIDE_NAME = Regex("^[a-z][a-z0-9-]*$")

/**
 * ¿Es `name` el nombre de un icono Lucide incluido? Si no lo es (un emoji, un símbolo, texto), los
 * textos del protocolo se muestran tal cual: un servidor más nuevo no rompe una app antigua.
 */
fun isLucide(name: String?): Boolean = name != null && LUCIDE_NAME.matches(name) && name in LUCIDE_PATHS

private val parsed = HashMap<String, List<Path>>()

/** Trazados ya convertidos (se parsean una sola vez por icono). */
private fun lucidePaths(name: String): List<Path> = synchronized(parsed) {
    parsed.getOrPut(name) { LUCIDE_PATHS.getValue(name).map { PathParser().parsePathString(it).toPath() } }
}

/** Icono Lucide (cuadrícula de 24×24, trazo redondeado de 2) del color `tint`. */
@Composable
fun LucideIcon(
    name: String,
    modifier: Modifier = Modifier,
    tint: Color = LocalContentColor.current,
    size: Dp = 18.dp,
) {
    if (!isLucide(name)) return
    val paths = lucidePaths(name)
    Canvas(modifier.size(size)) {
        val scale = this.size.minDimension / 24f
        withTransform({ scale(scale, scale, Offset.Zero) }) {
            paths.forEach { drawPath(it, tint, style = Stroke(width = 2f, cap = StrokeCap.Round, join = StrokeJoin.Round)) }
        }
    }
}

/**
 * Icono si `value` es un nombre Lucide conocido; si no, el texto (emoji o símbolo). El tamaño va en `sp`
 * para que crezca con el texto (p. ej. en la vista de pantalla completa).
 */
@Composable
fun Glyph(value: String, modifier: Modifier = Modifier, tint: Color = LocalContentColor.current, size: TextUnit = 16.sp) {
    if (isLucide(value)) {
        val dp = with(LocalDensity.current) { size.toDp() }
        LucideIcon(value, modifier, tint, dp * 1.1f)
    } else {
        Text(value, modifier, fontSize = size)
    }
}

/** Icono + texto en una fila, para botones y etiquetas. */
@Composable
fun IconLabel(icon: String, text: String, modifier: Modifier = Modifier, size: TextUnit = 15.sp) {
    Row(modifier, verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(6.dp)) {
        LucideIcon(icon, size = with(LocalDensity.current) { size.toDp() })
        Text(text)
    }
}
