package dev.asistente.app

import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.offset
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.pager.HorizontalPager
import androidx.compose.foundation.pager.rememberPagerState
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.getValue
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.lerp
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.sp
import kotlinx.coroutines.launch
import org.json.JSONObject

private val TileGap = 6.dp
private val DefaultTint = Color(0xFF8AB4F8)

/** Color `#RRGGBB` del atajo; si falta o no es válido, el azul del tema. */
internal fun parseTint(hex: String): Color {
    if (hex.length != 7 || hex[0] != '#') return DefaultTint
    val rgb = hex.substring(1).toLongOrNull(16) ?: return DefaultTint
    return Color(0xFF000000 or rgb)
}

/** Páginas con rejilla, que se cambian deslizando; puntos y nombre de la página debajo. */
@Composable
fun LauncherPager(
    layout: LauncherLayout,
    grid: GridSpec,
    widgets: List<WidgetInfo>,
    uis: Map<String, JSONObject>,
    icons: IconLoader,
    onShortcut: (ShortcutSpec) -> Unit,
    modifier: Modifier = Modifier,
) {
    val pagerState = rememberPagerState(pageCount = { grid.pages.size })
    val scope = rememberCoroutineScope()

    Column(modifier, verticalArrangement = Arrangement.spacedBy(6.dp)) {
        HorizontalPager(state = pagerState, modifier = Modifier.weight(1f).fillMaxWidth()) { index ->
            PageGrid(layout, grid, grid.pages[index], widgets, uis, icons, onShortcut)
        }
        Row(
            Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.Center,
            verticalAlignment = Alignment.CenterVertically,
        ) {
            if (grid.pages.size > 1) {
                grid.pages.forEachIndexed { index, page ->
                    Box(
                        Modifier
                            .padding(horizontal = 4.dp, vertical = 6.dp)
                            .size(8.dp)
                            .background(if (index == pagerState.currentPage) MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.outline, CircleShape)
                            .clickable(onClickLabel = page.title) { scope.launch { pagerState.animateScrollToPage(index) } },
                    )
                }
            }
            grid.pages.getOrNull(pagerState.currentPage)?.let {
                Text(it.title, fontSize = 14.sp, fontWeight = FontWeight.Medium, color = MutedColor, modifier = Modifier.padding(start = 8.dp))
            }
        }
    }
}

@Composable
private fun PageGrid(
    layout: LauncherLayout,
    grid: GridSpec,
    page: PageSpec,
    widgets: List<WidgetInfo>,
    uis: Map<String, JSONObject>,
    icons: IconLoader,
    onShortcut: (ShortcutSpec) -> Unit,
) {
    BoxWithConstraints(Modifier.fillMaxSize()) {
        val cellW = maxWidth / grid.columns
        val cellH = maxHeight / grid.rows
        page.tiles.forEach { tile ->
            val tileModifier = Modifier
                .offset(cellW * tile.x, cellH * tile.y)
                .size(cellW * tile.w - TileGap, cellH * tile.h - TileGap)
            when (tile.type) {
                "widget" -> WidgetTile(tile, widgets, uis, tileModifier)
                else -> layout.shortcuts[tile.ref]?.let { ShortcutTile(it, tile, icons, onShortcut, tileModifier) }
            }
        }
    }
}

@Composable
private fun WidgetTile(tile: TileSpec, widgets: List<WidgetInfo>, uis: Map<String, JSONObject>, modifier: Modifier) {
    val ui = uis[tile.ref]
    val active = widgets.any { it.id == tile.ref }
    // El contenido se ajusta al tamaño de la casilla: se reduce hasta caber (con un mínimo legible)
    // y crece un poco si sobra sitio.
    Box(modifier.clip(RoundedCornerShape(14.dp)).background(CardColor)) {
        Box(Modifier.fillMaxSize().fitToBounds()) {
            when {
                ui != null && active -> WidgetContent(tile.ref, ui)
                else -> Text(
                    if (active) "Sin datos todavía" else "Widget desactivado",
                    color = MutedColor,
                    fontSize = 14.sp,
                    modifier = Modifier.padding(8.dp),
                )
            }
        }
    }
}

@Composable
private fun ShortcutTile(
    sc: ShortcutSpec,
    tile: TileSpec,
    icons: IconLoader,
    onClick: (ShortcutSpec) -> Unit,
    modifier: Modifier,
) {
    val tint = if (sc.color.isBlank()) MaterialTheme.colorScheme.primary else parseTint(sc.color)
    val shape = RoundedCornerShape(18.dp)
    // Fondo con un degradado suave del color del atajo y un borde fino del mismo color.
    val top = lerp(CardColor, tint, 0.30f)
    val bottom = lerp(CardColor, tint, 0.10f)
    BoxWithConstraints(
        modifier
            .clip(shape)
            .background(Brush.verticalGradient(listOf(top, bottom)))
            .border(1.dp, tint.copy(alpha = 0.35f), shape)
            .clickable { onClick(sc) },
    ) {
        // Primero se reserva el hueco del nombre (2 líneas si la casilla es alta, 1 si es baja) y el icono se
        // adapta a lo que sobra: así el nombre siempre se ve.
        val lines = tileLabelLines(maxHeight)
        val pad = if (lines == 1) 3.dp else 6.dp
        val badge = tileBadgeSize(maxWidth, maxHeight, lines)
        Column(
            Modifier.fillMaxSize().padding(horizontal = 4.dp, vertical = pad),
            horizontalAlignment = Alignment.CenterHorizontally,
            verticalArrangement = Arrangement.Center,
        ) {
            ShortcutBadge(sc, icons, tint, badge)
            FitLabel(sc.label, lines, Modifier.padding(top = 2.dp).fillMaxWidth())
        }
    }
}

/** Nombre del atajo: negrita, hasta 2 líneas y, si aun así no cabe, se reduce la letra en vez de cortarla. */
@Composable
private fun FitLabel(text: String, lines: Int, modifier: Modifier = Modifier) {
    val max = if (lines == 1) LABEL_MAX_ONE_LINE_SP else LABEL_MAX_SP
    var size by remember(text, lines) { mutableFloatStateOf(max) }
    Text(
        text,
        modifier = modifier,
        fontSize = size.sp,
        lineHeight = (size * 1.1f).sp,
        fontWeight = FontWeight.Bold,
        maxLines = lines,
        overflow = TextOverflow.Ellipsis,
        textAlign = TextAlign.Center,
        onTextLayout = { if (it.hasVisualOverflow && size > LABEL_MIN_SP) size = (size - 1f).coerceAtLeast(LABEL_MIN_SP) },
    )
}

private const val LABEL_MAX_SP = 14f
private const val LABEL_MAX_ONE_LINE_SP = 12f
private const val LABEL_MIN_SP = 9f

/** Líneas del nombre según la altura de la casilla: con poco alto, una sola. */
internal fun tileLabelLines(height: Dp): Int = if (height < 72.dp) 1 else 2

/** Lado de la insignia: lo que queda tras el nombre, sin pasar del ancho (62 %) ni de 68 dp, y nunca menos de 20 dp. */
internal fun tileBadgeSize(width: Dp, height: Dp, lines: Int): Dp {
    val label = if (lines == 1) 16.dp else 32.dp
    val pad = if (lines == 1) 8.dp else 14.dp
    val byHeight = height - label - pad
    return minOf(byHeight, width * 0.62f, 68.dp).coerceAtLeast(20.dp)
}
