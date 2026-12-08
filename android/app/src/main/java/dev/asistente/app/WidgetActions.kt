package dev.asistente.app

import org.json.JSONArray
import org.json.JSONObject

/** Nodo `button` del protocolo: lo que se pinta y lo que se envía al pulsarlo. */
data class UiButton(
    val label: String,
    val action: String,
    val payload: JSONObject?,
    val style: String,
    val selected: Boolean,
    val icon: String,
) {
    /** Etiqueta con el emoji delante, si lo hay. */
    val text: String get() = if (icon.isBlank()) label else "$icon $label"

    companion object {
        /** `null` si al botón le falta el texto o la acción (no se pinta). */
        fun from(node: JSONObject): UiButton? {
            val label = node.str("label")?.takeIf { it.isNotBlank() } ?: return null
            val action = node.str("action")?.takeIf { it.isNotBlank() } ?: return null
            val style = node.str("style")?.takeIf { it == "primary" || it == "danger" } ?: "ghost"
            return UiButton(
                label = label,
                action = action,
                payload = node.optJSONObject("payload"),
                style = style,
                selected = node.optBoolean("selected", false),
                icon = node.str("icon").orEmpty(),
            )
        }
    }
}

/**
 * Cabecera de un nodo `card`: título, icono (nombre Lucide o emoji) y si ofrece pantalla completa
 * (`expandable`). Todo opcional: una tarjeta antigua del servidor se pinta como siempre.
 */
data class UiCard(val title: String?, val icon: String, val expandable: Boolean) {
    val hasHeader: Boolean get() = !title.isNullOrBlank() || icon.isNotBlank() || expandable

    companion object {
        fun from(node: JSONObject) = UiCard(
            title = node.str("title")?.takeIf { it.isNotBlank() },
            icon = node.str("icon").orEmpty(),
            expandable = node.optBoolean("expandable", false),
        )
    }
}

/** Mensajes de texto que la app envía al servidor (formato en un único sitio, con tests). */
object ClientMessages {

    /** Pulsación de un botón de un widget: el servidor la enruta a `plugin.on_action`. */
    fun action(widget: String, action: String, payload: JSONObject?): String =
        JSONObject()
            .put("t", "action")
            .put("widget", widget)
            .put("action", action)
            .put("payload", payload ?: JSONObject())
            .toString()

    /** Resultado de pedirle el micrófono al móvil. `reason`: `denied` o `unavailable`. */
    fun micState(ok: Boolean, reason: String? = null): String =
        JSONObject().put("t", "mic.state").put("ok", ok).apply { if (!ok) put("reason", reason ?: "unavailable") }.toString()

    /** Capacidades opcionales que anuncia este cliente. */
    fun features(): JSONArray = JSONArray().put("layout").put("mic").put("screen")
}

/** Orden del servidor para empezar o parar el micrófono del móvil. */
data class MicCommand(val on: Boolean, val rate: Int) {
    companion object {
        const val DEFAULT_RATE = 16_000

        /** Solo se admiten tasas razonables; si el servidor pide otra, 16 kHz. */
        fun parse(msg: JSONObject): MicCommand {
            val on = msg.optBoolean("on", false)
            val rate = msg.optInt("rate", DEFAULT_RATE).takeIf { it in 8_000..48_000 } ?: DEFAULT_RATE
            return MicCommand(on, rate)
        }
    }
}
