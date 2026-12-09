package dev.asistente.app

import android.app.Activity
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.runtime.DisposableEffect
import androidx.compose.ui.platform.LocalView
import androidx.core.view.WindowCompat
import androidx.core.view.WindowInsetsCompat
import androidx.core.view.WindowInsetsControllerCompat
import androidx.compose.animation.core.FastOutSlowInEasing
import androidx.compose.animation.core.RepeatMode
import androidx.compose.animation.core.animateDpAsState
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.tween
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.scaleIn
import androidx.compose.animation.scaleOut
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.offset
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Button
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.produceState
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.compositeOver
import androidx.compose.ui.input.pointer.PointerEventPass
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import kotlinx.coroutines.delay
import java.time.LocalDateTime

/**
 * Cuenta de pantallas que impiden el reloj de reposo (la vista grande de una APP es otra ventana y no deja
 * pasar los toques a la pantalla principal).
 */
object ScreenBusy {
    private var count by mutableIntStateOf(0)
    val busy: Boolean get() = count > 0
    fun enter() { count++ }
    fun leave() { count = (count - 1).coerceAtLeast(0) }
}

/** Avisa de cada toque (sin consumirlo): sirve para saber desde cuándo está el móvil parado. */
fun Modifier.onAnyTouch(onTouch: () -> Unit): Modifier = pointerInput(Unit) {
    awaitPointerEventScope {
        while (true) {
            val event = awaitPointerEvent(PointerEventPass.Initial)
            if (event.changes.any { it.pressed }) onTouch()
        }
    }
}

// --- Reloj de reposo -------------------------------------------------------------------------------

private val IdleMuted = Color(0xFF8E96AB)

/** Los colores de los niveles sobre fondo negro (el reposo siempre es oscuro, sea cual sea el tema). */
private fun idleLevelColor(level: String): Color = when (level) {
    "success" -> Color(0xFF4ADE80)
    "warning" -> Color(0xFFFBBF24)
    "error" -> Color(0xFFF87171)
    "attention" -> Color(0xFFFB923C)
    else -> Color(0xFF7DB2FF)
}

/**
 * Vista de reposo: hora muy grande con la fecha pequeña debajo y, más abajo, los iconos y avisos cortos
 * que ponen las APPs. Fondo negro puro (AMOLED) y el conjunto se desplaza un poco cada minuto. Un toque la cierra.
 */
@OptIn(ExperimentalLayoutApi::class)
@Composable
fun IdleClock(config: ScreenConfig, onWake: () -> Unit) {
    val now by produceState(LocalDateTime.now(), config.clock.seconds) {
        while (true) {
            value = LocalDateTime.now()
            val intoSecond = value.nano / 1_000_000
            val wait = if (config.clock.seconds) 1000L - intoSecond else (60L - value.second) * 1000L - intoSecond
            delay(wait.coerceAtLeast(50L))
        }
    }
    // Pantalla limpia: sin barras del sistema mientras se ve el reloj (se recuperan al salir).
    val view = LocalView.current
    DisposableEffect(view) {
        val controller = (view.context as? Activity)?.window?.let { WindowCompat.getInsetsController(it, view) }
        controller?.systemBarsBehavior = WindowInsetsControllerCompat.BEHAVIOR_SHOW_TRANSIENT_BARS_BY_SWIPE
        controller?.hide(WindowInsetsCompat.Type.systemBars())
        // Al salir solo vuelve la barra de estado: los botones de Android se quedan ocultos.
        onDispose { controller?.show(WindowInsetsCompat.Type.statusBars()) }
    }
    val text = clockText(now.hour, now.minute, now.second, config.clock)
    val (dx, dy) = burnInShift(now.hour * 60 + now.minute)
    val x by animateDpAsState(dx.dp, tween(3000), label = "idle-x")
    val y by animateDpAsState(dy.dp, tween(3000), label = "idle-y")

    BoxWithConstraints(
        Modifier
            .fillMaxSize()
            .background(Color.Black)
            // Cualquier toque despierta; el clic no deja pasar el toque a lo que hay debajo.
            .clickable(interactionSource = remember { MutableInteractionSource() }, indication = null, onClick = onWake),
        contentAlignment = Alignment.Center,
    ) {
        val size = clockFontSize(maxWidth.value, maxHeight.value, text.time)
        Column(
            Modifier.offset(x, y).padding(horizontal = 16.dp),
            horizontalAlignment = Alignment.CenterHorizontally,
            verticalArrangement = Arrangement.spacedBy(8.dp),
        ) {
            Row(verticalAlignment = Alignment.Bottom) {
                Text(
                    text.time,
                    style = TextStyle(
                        fontFamily = Manrope,
                        fontWeight = FontWeight.ExtraLight,
                        fontSize = size.sp,
                        lineHeight = (size * 1.05f).sp,
                        fontFeatureSettings = "tnum", // dígitos de ancho fijo: la hora no «baila»
                        color = Color(0xFFF2F4FA),
                    ),
                    maxLines = 1,
                    softWrap = false,
                )
                if (text.suffix.isNotEmpty()) {
                    Text(
                        text.suffix,
                        Modifier.padding(start = 6.dp, bottom = (size * 0.16f).dp),
                        fontSize = (size * 0.18f).coerceAtLeast(14f).sp,
                        fontWeight = FontWeight.Light,
                        color = IdleMuted,
                    )
                }
            }
            Text(dateText(now.toLocalDate()), fontSize = 20.sp, fontWeight = FontWeight.Medium, color = IdleMuted)
            if (config.idle.isNotEmpty()) {
                FlowRow(
                    Modifier.padding(top = 22.dp).widthIn(max = 520.dp),
                    horizontalArrangement = Arrangement.spacedBy(10.dp, Alignment.CenterHorizontally),
                    verticalArrangement = Arrangement.spacedBy(10.dp),
                ) {
                    config.idle.forEach { IdleChip(it) }
                }
            }
        }
    }
}

@Composable
private fun IdleChip(item: IdleItem) {
    val color = idleLevelColor(item.level)
    Row(
        Modifier.clip(RoundedCornerShape(50)).background(color.copy(alpha = 0.14f)).padding(horizontal = 14.dp, vertical = 8.dp),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(8.dp),
    ) {
        if (item.icon.isNotBlank()) Glyph(item.icon, tint = color, size = 18.sp)
        if (item.text.isNotBlank()) Text(item.text, fontSize = 16.sp, fontWeight = FontWeight.SemiBold, color = color)
    }
}

// --- Avisos: borde que pulsa + aviso sobre el fondo difuminado ----------------------------------

/** Radio de difuminado del contenido mientras hay un aviso (0 = sin difuminar). */
@Composable
fun noticeBlurRadius(active: Boolean, config: NoticeConfig, sdkInt: Int): Dp =
    animateDpAsState(if (active && config.blur && canBlur(sdkInt)) 24.dp else 0.dp, tween(300), label = "blur").value

/**
 * Resplandor en el borde de la pantalla que late (≈1,2 s por pulso) con el color del nivel del aviso.
 * Son cuatro degradados desde los bordes hacia dentro: en las esquinas se suman y brillan más.
 */
@Composable
fun PulsingGlow(color: Color, modifier: Modifier = Modifier) {
    val pulse by rememberInfiniteTransition(label = "glow").animateFloat(
        initialValue = 0.25f,
        targetValue = 1f,
        animationSpec = infiniteRepeatable(tween(600, easing = FastOutSlowInEasing), RepeatMode.Reverse),
        label = "glow-alpha",
    )
    Canvas(modifier.fillMaxSize()) {
        val t = 56.dp.toPx() // grosor del resplandor
        val edge = 3.dp.toPx() // línea fina y nítida justo en el borde
        val a = pulse
        val strong = color.copy(alpha = 0.9f * a)
        val none = color.copy(alpha = 0f)
        val w = size.width
        val h = size.height
        drawRect(Brush.verticalGradient(listOf(strong, none), startY = 0f, endY = t), Offset.Zero, Size(w, t))
        drawRect(Brush.verticalGradient(listOf(none, strong), startY = h - t, endY = h), Offset(0f, h - t), Size(w, t))
        drawRect(Brush.horizontalGradient(listOf(strong, none), startX = 0f, endX = t), Offset.Zero, Size(t, h))
        drawRect(Brush.horizontalGradient(listOf(none, strong), startX = w - t, endX = w), Offset(w - t, 0f), Size(t, h))
        val line = color.copy(alpha = a)
        drawRect(line, Offset.Zero, Size(w, edge))
        drawRect(line, Offset(0f, h - edge), Size(w, edge))
        drawRect(line, Offset.Zero, Size(edge, h))
        drawRect(line, Offset(w - edge, 0f), Size(edge, h))
    }
}

/**
 * El aviso en grande y centrado sobre un velo oscuro (el contenido de detrás lo difumina quien llama).
 * Con botones, se contesta con ellos; sin botones, toque fuera o «Cerrar».
 */
@Composable
fun NoticeOverlay(
    notices: List<Notice>,
    config: NoticeConfig,
    blurApplied: Boolean,
    onAnswer: (Notice, NoticeAction) -> Unit,
    onDismiss: (Notice) -> Unit,
) {
    val stack = noticeStack(notices)
    // Se recuerda el último aviso para que la salida se anime sin quedarse en blanco.
    var shown by remember { mutableStateOf<Notice?>(null) }
    if (stack.current != null) shown = stack.current
    val visible = stack.current != null
    val current = stack.current ?: shown

    AnimatedVisibility(visible = visible, enter = fadeIn(tween(250)), exit = fadeOut(tween(250))) {
        Box(
            Modifier
                .fillMaxSize()
                .background(Color.Black.copy(alpha = veilAlpha(blurApplied)))
                .clickable(interactionSource = remember { MutableInteractionSource() }, indication = null) {
                    // Fuera de la tarjeta: se descarta solo si no espera una respuesta.
                    if (current != null && current.actions.isEmpty()) onDismiss(current)
                },
            contentAlignment = Alignment.Center,
        ) {
            if (current != null) {
                AnimatedVisibility(visible = visible, enter = scaleIn(tween(250), initialScale = 0.92f), exit = scaleOut(tween(200), targetScale = 0.96f)) {
                    NoticeBigCard(current, stack.more, onAnswer, onDismiss)
                }
            }
        }
    }
}

@Composable
private fun NoticeBigCard(notice: Notice, more: Int, onAnswer: (Notice, NoticeAction) -> Unit, onDismiss: (Notice) -> Unit) {
    val color = levelColor(notice.level)
    Column(
        Modifier
            .padding(24.dp)
            .widthIn(max = 480.dp)
            .fillMaxWidth()
            .clip(RoundedCornerShape(28.dp))
            .background(color.copy(alpha = 0.14f).compositeOver(MaterialTheme.colorScheme.surface))
            // La tarjeta absorbe el toque: tocarla no cierra el aviso.
            .clickable(interactionSource = remember { MutableInteractionSource() }, indication = null) {}
            .padding(horizontal = 24.dp, vertical = 28.dp),
        horizontalAlignment = Alignment.CenterHorizontally,
        verticalArrangement = Arrangement.spacedBy(14.dp),
    ) {
        Box(Modifier.size(64.dp).background(color.copy(alpha = 0.2f), CircleShape), contentAlignment = Alignment.Center) {
            LucideIcon(noticeIcon(notice.level), tint = color, size = 34.dp)
        }
        Text(
            notice.title,
            fontSize = 28.sp,
            lineHeight = 34.sp,
            fontWeight = FontWeight.ExtraBold,
            color = color,
            textAlign = TextAlign.Center,
        )
        if (notice.body.isNotBlank()) {
            Text(notice.body, fontSize = 18.sp, lineHeight = 26.sp, textAlign = TextAlign.Center)
        }
        if (notice.actions.isNotEmpty()) {
            Column(Modifier.fillMaxWidth().padding(top = 6.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                notice.actions.forEach { action ->
                    Button(onClick = { onAnswer(notice, action) }, Modifier.fillMaxWidth()) { Text(action.label, fontSize = 17.sp) }
                }
            }
        } else {
            TextButton(onClick = { onDismiss(notice) }) { IconLabel("x", "Cerrar", size = 15.sp) }
        }
        if (more > 0) Text("+$more más", fontSize = 14.sp, fontWeight = FontWeight.SemiBold, color = MutedColor)
    }
}
