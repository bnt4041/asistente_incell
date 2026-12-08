package dev.asistente.app

import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.TransformOrigin
import androidx.compose.ui.layout.layout
import androidx.compose.ui.unit.Constraints
import kotlin.math.roundToInt

/** Cálculo (puro, comprobable) de cuánto hay que escalar un contenido para que quepa en su casilla. */
object FitScale {
    const val MIN = 0.55f
    const val MAX = 1.35f

    /**
     * Factor de escala para un contenido en una casilla de `availW`×`availH` px: el mayor entre
     * [min] y [max] con el que cabe. `naturalHeight(width)` es lo que mide el contenido de alto al
     * colocarlo con ese ancho. Al escalar, el contenido se coloca con `availW / escala` de ancho
     * (el texto se reparte de nuevo), por eso se busca por bisección en vez de una fórmula directa.
     * Si no cabe ni con [min], devuelve [min] (el resto se recorta).
     */
    fun compute(
        availW: Int,
        availH: Int,
        min: Float = MIN,
        max: Float = MAX,
        naturalHeight: (Int) -> Int,
    ): Float {
        if (availW <= 0 || availH <= 0) return 1f
        val room = availH * 0.97f
        fun fits(scale: Float) = naturalHeight((availW / scale).roundToInt().coerceAtLeast(1)) * scale <= room
        if (fits(max)) return max
        if (!fits(min)) return min
        var low = min
        var high = max
        repeat(8) {
            val mid = (low + high) / 2
            if (fits(mid)) low = mid else high = mid
        }
        return low
    }
}

/**
 * Ajusta el contenido al tamaño disponible: lo reduce (con un mínimo legible) hasta que cabe y lo
 * agranda un poco si sobra sitio. Pensado para el contenido de un widget dentro de su casilla.
 */
fun Modifier.fitToBounds(): Modifier = layout { measurable, constraints ->
    val availW = constraints.maxWidth
    val availH = constraints.maxHeight
    // Si algún componente no admite medidas intrínsecas, se muestra a tamaño normal en vez de fallar.
    val scale = try {
        FitScale.compute(availW, availH) { width -> measurable.minIntrinsicHeight(width) }
    } catch (_: IllegalStateException) {
        1f
    }
    val width = (availW / scale).roundToInt()
    val placeable = measurable.measure(Constraints(minWidth = width, maxWidth = width, maxHeight = Constraints.Infinity))
    layout(availW, availH) {
        placeable.placeWithLayer(0, 0) {
            scaleX = scale
            scaleY = scale
            transformOrigin = TransformOrigin(0f, 0f)
        }
    }
}
