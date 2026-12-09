package dev.asistente.app

import android.os.Build
import android.view.WindowManager
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.safeDrawing
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.windowInsetsPadding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.compositionLocalOf
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.compositeOver
import androidx.compose.ui.platform.LocalConfiguration
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.platform.LocalView
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Density
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
import androidx.compose.ui.window.DialogWindowProvider
import androidx.compose.ui.unit.TextUnit
import androidx.core.view.WindowCompat
import androidx.core.view.WindowInsetsCompat
import androidx.core.view.WindowInsetsControllerCompat
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import org.json.JSONObject

/** Id del widget que se está pintando: los botones lo incluyen en la acción que envían. */
val LocalWidgetId = compositionLocalOf { "" }

/** Qué hacer al pulsar un botón de un widget: `(widget, acción, payload)`. Por defecto, nada. */
val LocalWidgetAction = compositionLocalOf<(String, String, JSONObject?) -> Unit> { { _, _, _ -> } }

/** `true` dentro de la vista de pantalla completa de un widget (no se ofrece expandir otra vez). */
val LocalExpanded = compositionLocalOf { false }

/**
 * Cuánto crece el texto en la vista de pantalla completa: hasta ×1,5 en pantallas anchas, pero en un móvil
 * estrecho (vertical) menos, para que filas de botones como Micro/Cámara/Mano/Colgar no se corten.
 */
fun expandedTextScale(screenWidthDp: Int): Float = (screenWidthDp / 360f * 1.2f).coerceIn(1.15f, 1.5f)

/** Pinta un widget indicando de qué plugin es (para que sus botones le lleguen a él). */
@Composable
fun WidgetContent(widgetId: String, node: JSONObject) {
    CompositionLocalProvider(LocalWidgetId provides widgetId) { UiNode(node) }
}

/**
 * Dibuja un nodo de UI del protocolo v1. Un tipo desconocido se muestra como texto tenue
 * (con sus hijos, si los hay) para que un servidor más nuevo no rompa una app antigua.
 */
@Composable
fun UiNode(node: JSONObject) {
    when (val type = node.optString("type")) {
        "card" -> WidgetCard(node)

        "text" -> {
            val style = node.optString("style")
            Text(
                node.str("value").orEmpty(),
                color = if (style == "muted") MutedColor else MaterialTheme.colorScheme.onBackground,
                fontSize = if (style == "big") 20.sp else TextUnit.Unspecified,
                fontWeight = if (style == "strong" || style == "big") FontWeight.ExtraBold else FontWeight.Bold,
            )
        }

        "stat" -> Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
            Text(node.str("label").orEmpty(), color = MutedColor, fontWeight = FontWeight.Bold)
            Text(
                listOf(node.str("value"), node.str("unit")).filter { !it.isNullOrBlank() }.joinToString(" "),
                fontWeight = FontWeight.ExtraBold,
            )
        }

        "gauge", "progress" -> {
            val value = node.optDouble("value", 0.0)
            val max = node.optDouble("max", 100.0).takeIf { it > 0 } ?: 100.0
            val fraction = (value / max).coerceIn(0.0, 1.0)
            val unit = node.str("unit").orEmpty()
            Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
                Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
                    Text(node.str("label").orEmpty(), color = MutedColor, fontWeight = FontWeight.Bold)
                    Text(
                        if (type == "gauge") "${value.toInt()}$unit" else "${value.toInt()}%",
                        fontWeight = FontWeight.ExtraBold,
                    )
                }
                LinearProgressIndicator(
                    progress = { fraction.toFloat() },
                    modifier = Modifier.fillMaxWidth(),
                    color = when {
                        fraction > 0.85 -> levelColor("error")
                        fraction > 0.65 -> levelColor("warning")
                        else -> MaterialTheme.colorScheme.primary
                    },
                    trackColor = MaterialTheme.colorScheme.outline,
                    strokeCap = StrokeCap.Round,
                )
            }
        }

        "list" -> Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
            node.nodes("items").forEach { item ->
                val tag = item.str("tag").orEmpty()
                Column {
                    Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        if (tag.isNotBlank()) Glyph(tag, tint = MutedColor, size = 15.sp)
                        Text(item.str("title").orEmpty(), fontWeight = FontWeight.Bold)
                    }
                    item.str("subtitle")?.let { Text(it, fontSize = 14.sp, fontWeight = FontWeight.SemiBold, color = MutedColor) }
                }
            }
        }

        // Hijos en horizontal con el mismo peso.
        "row" -> Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(6.dp)) {
            node.nodes().forEach { child -> Box(Modifier.weight(1f)) { UiNode(child) } }
        }

        "button" -> UiButton.from(node)?.let { WidgetButton(it) }

        else -> {
            Text("[$type]", color = MutedColor, fontSize = 13.sp)
            node.nodes().forEach { UiNode(it) }
        }
    }
}

@Composable
private fun WidgetButton(button: UiButton) {
    val widget = LocalWidgetId.current
    val onAction = LocalWidgetAction.current
    val scheme = MaterialTheme.colorScheme
    // primary = relleno de color; danger = de error; ghost = contorno (y, si está seleccionado, tinte primario).
    val container: Color
    val content: Color
    when {
        button.style == "primary" -> { container = scheme.primary; content = scheme.onPrimary }
        button.style == "danger" -> { container = scheme.error; content = scheme.onError }
        button.selected -> { container = scheme.primary.copy(alpha = 0.22f).compositeOver(scheme.surface); content = scheme.primary }
        else -> { container = Color.Transparent; content = scheme.onBackground }
    }
    val border = when {
        button.style != "ghost" -> null
        button.selected -> BorderStroke(1.5.dp, scheme.primary)
        else -> BorderStroke(1.dp, scheme.outline)
    }
    val expanded = LocalExpanded.current
    Button(
        onClick = { onAction(widget, button.action, button.payload) },
        modifier = Modifier.fillMaxWidth(),
        shape = RoundedCornerShape(14.dp),
        colors = ButtonDefaults.buttonColors(containerColor = container, contentColor = content),
        elevation = ButtonDefaults.buttonElevation(0.dp, 0.dp, 0.dp, 0.dp, 0.dp),
        border = border,
        contentPadding = PaddingValues(horizontal = 10.dp, vertical = if (expanded) 14.dp else 9.dp),
    ) {
        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(6.dp)) {
            if (isLucide(button.icon)) {
                LucideIcon(button.icon, size = with(LocalDensity.current) { 15.sp.toDp() }, tint = content)
                Text(button.label, fontSize = 15.sp, fontWeight = FontWeight.SemiBold, maxLines = 1, overflow = TextOverflow.Ellipsis)
            } else {
                Text(button.text, fontSize = 15.sp, fontWeight = FontWeight.SemiBold, maxLines = 1, overflow = TextOverflow.Ellipsis)
            }
        }
    }
}

/** Tarjeta con icono y título; si es `expandable`, con botón de pantalla completa. */
@Composable
private fun WidgetCard(node: JSONObject) {
    val card = UiCard.from(node)
    val inFullscreen = LocalExpanded.current
    var open by remember { mutableStateOf(false) }
    Card(
        modifier = Modifier.fillMaxWidth(),
        colors = CardDefaults.cardColors(containerColor = CardColor),
        shape = RoundedCornerShape(18.dp),
    ) {
        Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
            if (card.hasHeader) {
                Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    if (card.icon.isNotBlank()) Glyph(card.icon, tint = MaterialTheme.colorScheme.primary, size = 16.sp)
                    Text(
                        card.title.orEmpty(), fontSize = 16.sp, fontWeight = FontWeight.Bold, color = MutedColor,
                        maxLines = 1, overflow = TextOverflow.Ellipsis, modifier = Modifier.weight(1f),
                    )
                    if (card.expandable && !inFullscreen) IconTap("maximize", "Pantalla completa") { open = true }
                }
            }
            node.nodes().forEach { UiNode(it) }
        }
    }
    // La vista grande recibe siempre el `node` actual: se actualiza en vivo con el widget.
    if (open) FullscreenWidget(card, node, onClose = { open = false })
}

/** Botón redondo con un icono (área táctil de 36 dp). */
@Composable
fun IconTap(icon: String, description: String, onClick: () -> Unit) {
    Box(
        Modifier.size(36.dp).clip(CircleShape).clickable(onClickLabel = description, onClick = onClick),
        contentAlignment = Alignment.Center,
    ) { LucideIcon(icon, tint = MaterialTheme.colorScheme.onSurface, size = 20.dp) }
}

/**
 * El mismo contenido del widget a pantalla completa: texto más grande, pantalla siempre encendida y los
 * botones siguen funcionando. Se sale con el icono o con el gesto/botón de atrás.
 */
@Composable
private fun FullscreenWidget(card: UiCard, node: JSONObject, onClose: () -> Unit) {
    Dialog(
        onDismissRequest = onClose,
        properties = DialogProperties(usePlatformDefaultWidth = false, decorFitsSystemWindows = false),
    ) {
        val view = LocalView.current
        DisposableEffect(view) {
            view.keepScreenOn = true
            onDispose { view.keepScreenOn = false }
        }
        // Pantalla de verdad completa: la ventana del diálogo ocupa todo (también bajo la cámara frontal) y
        // oculta las barras del sistema; se recuperan con un gesto desde el borde y se vuelven a ocultar solas.
        DisposableEffect(view) {
            val window = (view.parent as? DialogWindowProvider)?.window
            if (window != null) {
                window.setLayout(WindowManager.LayoutParams.MATCH_PARENT, WindowManager.LayoutParams.MATCH_PARENT)
                WindowCompat.setDecorFitsSystemWindows(window, false)
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.P) {
                    window.attributes = window.attributes.also {
                        it.layoutInDisplayCutoutMode = WindowManager.LayoutParams.LAYOUT_IN_DISPLAY_CUTOUT_MODE_SHORT_EDGES
                    }
                }
                WindowCompat.getInsetsController(window, view).apply {
                    systemBarsBehavior = WindowInsetsControllerCompat.BEHAVIOR_SHOW_TRANSIENT_BARS_BY_SWIPE
                    hide(WindowInsetsCompat.Type.systemBars())
                }
            }
            onDispose {
                window?.let { WindowCompat.getInsetsController(it, view).show(WindowInsetsCompat.Type.systemBars()) }
            }
        }
        // Mientras la vista grande está abierta (p. ej. el Traductor) no se pasa al reloj de reposo.
        DisposableEffect(Unit) {
            ScreenBusy.enter()
            onDispose { ScreenBusy.leave() }
        }
        val density = LocalDensity.current
        CompositionLocalProvider(
            LocalExpanded provides true,
            LocalDensity provides Density(density.density, density.fontScale * expandedTextScale(LocalConfiguration.current.screenWidthDp)),
        ) {
            Surface(Modifier.fillMaxSize(), color = MaterialTheme.colorScheme.background) {
                Column(
                    // `safeDrawing`: con las barras ocultas solo deja libre la cámara frontal; si se asoman, también ellas.
                    Modifier.fillMaxSize().windowInsetsPadding(WindowInsets.safeDrawing).padding(horizontal = 20.dp, vertical = 12.dp),
                    verticalArrangement = Arrangement.spacedBy(14.dp),
                ) {
                    Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                        if (card.icon.isNotBlank()) Glyph(card.icon, tint = MaterialTheme.colorScheme.primary, size = 18.sp)
                        Text(
                            card.title.orEmpty(), fontSize = 18.sp, fontWeight = FontWeight.Bold,
                            maxLines = 1, overflow = TextOverflow.Ellipsis, modifier = Modifier.weight(1f),
                        )
                        IconTap("minimize", "Salir de pantalla completa", onClose)
                    }
                    Column(
                        Modifier.weight(1f).fillMaxWidth().verticalScroll(rememberScrollState()),
                        verticalArrangement = Arrangement.spacedBy(12.dp),
                    ) {
                        node.nodes().forEach { UiNode(it) }
                    }
                }
            }
        }
    }
}
