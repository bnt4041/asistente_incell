package dev.asistente.app

import org.json.JSONObject
import java.time.LocalDate

/** Niveles de aviso que entiende el protocolo. */
val NOTICE_LEVELS = listOf("info", "success", "warning", "error", "attention")

/** Reloj de la vista de reposo (valores por omisión = los del servidor). */
data class ClockConfig(
    val enabled: Boolean = true,
    val idleSeconds: Int = 60,
    val hour24: Boolean = true,
    val seconds: Boolean = false,
)

/** Cómo se muestran los avisos. `speak` solo informa: el servidor ya filtra `notify.speak` con él. */
data class NoticeConfig(
    val glow: Boolean = true,
    val blur: Boolean = true,
    val speak: Boolean = true,
    /** Timbre al llegar un aviso: off | bell | soft | alert. */
    val chime: String = DEFAULT_CHIME,
)

/** Icono + texto corto que una APP pone bajo el reloj. `icon`: nombre Lucide o emoji. */
data class IdleItem(val id: String, val app: String, val icon: String, val text: String, val level: String)

/** Mensaje `screen` del servidor: aspecto del móvil (reloj en reposo, avisos) y elementos del reposo. */
data class ScreenConfig(
    val clock: ClockConfig = ClockConfig(),
    val notices: NoticeConfig = NoticeConfig(),
    val idle: List<IdleItem> = emptyList(),
) {
    companion object {
        const val MIN_IDLE_SECONDS = 10
        const val MAX_IDLE_SECONDS = 3600
        const val MAX_IDLE_ITEMS = 12
        private const val MAX_TEXT = 40

        /** Lee un mensaje `screen`. Nunca lanza: lo que falte o venga mal se queda con el valor por omisión. */
        fun parse(msg: JSONObject): ScreenConfig {
            val d = ClockConfig()
            val clock = msg.optJSONObject("clock")?.let {
                ClockConfig(
                    enabled = it.optBoolean("enabled", d.enabled),
                    idleSeconds = it.optInt("idle_seconds", d.idleSeconds).coerceIn(MIN_IDLE_SECONDS, MAX_IDLE_SECONDS),
                    hour24 = it.optBoolean("hour24", d.hour24),
                    seconds = it.optBoolean("seconds", d.seconds),
                )
            } ?: d
            val n = NoticeConfig()
            val notices = msg.optJSONObject("notices")?.let {
                NoticeConfig(
                    glow = it.optBoolean("glow", n.glow),
                    blur = it.optBoolean("blur", n.blur),
                    speak = it.optBoolean("speak", n.speak),
                    chime = parseChime(it.opt("chime")),
                )
            } ?: n
            val idle = msg.nodes("idle").mapNotNull { item ->
                val icon = item.str("icon").orEmpty().take(30)
                val text = item.str("text").orEmpty().take(MAX_TEXT)
                if (icon.isBlank() && text.isBlank()) return@mapNotNull null
                IdleItem(
                    id = item.str("id").orEmpty(),
                    app = item.str("app").orEmpty(),
                    icon = icon,
                    text = text,
                    level = item.str("level")?.takeIf { it in NOTICE_LEVELS } ?: "info",
                )
            }.take(MAX_IDLE_ITEMS)
            return ScreenConfig(clock, notices, idle)
        }
    }
}

// --- Reloj ---------------------------------------------------------------------------------------

/** Hora lista para pintar: `time` ("21:05", "9:05:07") y `suffix` ("AM"/"PM" en 12 h; vacío en 24 h). */
data class ClockText(val time: String, val suffix: String)

private fun two(n: Int) = n.toString().padStart(2, '0')

fun clockText(hour: Int, minute: Int, second: Int, clock: ClockConfig): ClockText {
    val h = if (clock.hour24) two(hour) else (if (hour % 12 == 0) 12 else hour % 12).toString()
    val base = "$h:${two(minute)}" + if (clock.seconds) ":${two(second)}" else ""
    return ClockText(base, if (clock.hour24) "" else if (hour < 12) "AM" else "PM")
}

private val DAYS = listOf("lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo")
private val MONTHS = listOf(
    "enero", "febrero", "marzo", "abril", "mayo", "junio",
    "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre",
)

/** «martes, 8 de diciembre» (en español, sin depender del idioma del móvil). */
fun dateText(date: LocalDate): String =
    "${DAYS[date.dayOfWeek.value - 1]}, ${date.dayOfMonth} de ${MONTHS[date.monthValue - 1]}"

/**
 * Tamaño de letra (sp) de la hora para que ocupe ~70 % del ancho sin pasar del 40 % del alto
 * (en horizontal manda el alto). Los dígitos miden ~0,6 em y los dos puntos ~0,3 em.
 */
fun clockFontSize(widthDp: Float, heightDp: Float, time: String): Float {
    val em = time.sumOf { (if (it == ':') 0.3 else 0.6) }.toFloat().coerceAtLeast(1f)
    return minOf(widthDp * 0.7f / em, heightDp * 0.4f).coerceAtLeast(24f)
}

/**
 * Desplazamiento (dp) del reloj para no quemar siempre los mismos píxeles: una de 9 posiciones que
 * cambia cada minuto.
 */
fun burnInShift(minuteOfDay: Int, amplitudeDp: Int = 14): Pair<Int, Int> {
    val slot = Math.floorMod(minuteOfDay, 9)
    return Pair((slot % 3 - 1) * amplitudeDp, (slot / 3 - 1) * amplitudeDp)
}

// --- Reposo --------------------------------------------------------------------------------------

/**
 * Milisegundos que faltan para mostrar el reloj, o `null` si no toca mostrarlo (desactivado, hay un aviso
 * o una pantalla completa/diálogo abierto). `0` = ya toca.
 */
fun idleDelayMs(clock: ClockConfig, nowMs: Long, lastTouchMs: Long, blocked: Boolean, hasNotices: Boolean): Long? {
    if (!clock.enabled || blocked || hasNotices) return null
    return (clock.idleSeconds * 1000L - (nowMs - lastTouchMs)).coerceAtLeast(0L)
}

fun shouldShowIdle(clock: ClockConfig, nowMs: Long, lastTouchMs: Long, blocked: Boolean, hasNotices: Boolean): Boolean =
    idleDelayMs(clock, nowMs, lastTouchMs, blocked, hasNotices) == 0L

// --- Avisos --------------------------------------------------------------------------------------

/** El aviso que se muestra (el más reciente: la lista llega con el último delante) y cuántos más esperan. */
data class NoticeStack(val current: Notice?, val more: Int)

fun noticeStack(notices: List<Notice>): NoticeStack = NoticeStack(notices.firstOrNull(), (notices.size - 1).coerceAtLeast(0))

/** Icono Lucide del nivel de un aviso. */
fun noticeIcon(level: String): String = when (level) {
    "success" -> "circle-check"
    "warning" -> "triangle-alert"
    "error" -> "circle-x"
    "attention" -> "bell"
    else -> "info"
}

/** Opacidad del velo oscuro tras el aviso: si el fondo no se puede difuminar, más oscuro para que se lea. */
fun veilAlpha(blurApplied: Boolean): Float = if (blurApplied) 0.5f else 0.8f

/** El difuminado necesita Android 12 (API 31) o superior. */
fun canBlur(sdkInt: Int): Boolean = sdkInt >= 31
