package dev.asistente.app

import org.json.JSONObject
import java.net.URI
import java.net.URLDecoder

/** Lo que se puede sacar del texto de un QR de vinculación. */
sealed interface QrTarget {
    /** El QR ya trae los datos (`asistente://pair?host=…&port=…&token=…`). */
    data class Direct(val settings: ServerSettings) : QrTarget

    /** QR del puente (zona personal de Dash): solo dirección y clave; el resto lo pone el PC ya vinculado. */
    data class Bridge(
        val url: String, val key: String,
        val token: String = "", val port: Int = 8765, val name: String = "", val id: String = "",
    ) : QrTarget

    /** El QR es la dirección de la página de vinculación del PC: hay que canjear el código. */
    data class Exchange(val host: String, val port: Int, val code: String) : QrTarget {
        val url get() = "http://$host:$port/api/pair/$code"
    }
}

/**
 * Interpreta el QR que muestra el panel del PC (`http://<ip>:<puerto>/pair/<código>`).
 *
 * El texto de un QR es una entrada no fiable: solo se aceptan formas razonables y, aun así,
 * la app pide confirmación mostrando el destino antes de guardar nada.
 */
object PairingQr {
    private val PAIR_PATH = Regex("^/pair/([A-Za-z0-9_-]{8,128})$")
    private const val MAX_TEXT = 2048

    fun parse(text: String?): QrTarget? {
        val raw = text?.trim().orEmpty()
        if (raw.isEmpty() || raw.length > MAX_TEXT) return null
        val uri = try { URI(raw) } catch (_: Exception) { return null }
        return when (uri.scheme?.lowercase()) {
            "asistente" -> direct(uri)
            "http" -> exchange(uri)
            else -> null
        }
    }

    private fun direct(uri: URI): QrTarget? {
        val q = query(uri.rawQuery)
        if (uri.host == "bridge" || uri.authority == "bridge") {
            val b = q["bridge"].orEmpty().trim(); val k = q["bk"].orEmpty().trim()
            if (!Endpoint.validBridge(b, k)) return null
            // Con token (QR completo de la zona personal) la app queda configurada del todo.
            val full = PairingLink.parse("x", q["port"] ?: "8765", q["token"], q["name"], q["id"])
            return if (q["token"].isNullOrBlank() || full == null) QrTarget.Bridge(b, k)
            else QrTarget.Bridge(b, k, full.token, full.port, full.name, full.id)
        }
        if (uri.host != "pair" && uri.authority != "pair") return null
        return PairingLink.parse(q["host"], q["port"], q["token"], q["name"], q["id"], q["bridge"], q["bk"])?.let { QrTarget.Direct(it) }
    }

    private fun exchange(uri: URI): QrTarget? {
        if (uri.userInfo != null || uri.rawQuery != null || uri.rawFragment != null) return null
        val host = uri.host ?: return null
        val port = if (uri.port == -1) 80 else uri.port
        val code = PAIR_PATH.matchEntire(uri.rawPath.orEmpty())?.groupValues?.get(1) ?: return null
        // Reutiliza la validación del host y del puerto del enlace directo.
        PairingLink.parse(host, port.toString(), "x") ?: return null
        return QrTarget.Exchange(host, port, code)
    }

    /** Respuesta de `/api/pair/<código>`: el host se toma del QR escaneado (el que el móvil alcanzó). */
    fun fromExchange(host: String, body: String): ServerSettings? = try {
        val json = JSONObject(body)
        PairingLink.parse(
            host, json.long("port")?.toString(), json.str("token"), json.str("name"), json.str("id"),
            json.str("bridge"), json.str("bk"),
        )
    } catch (_: Exception) {
        null
    }

    private fun query(raw: String?): Map<String, String> {
        if (raw.isNullOrEmpty()) return emptyMap()
        return try {
            raw.split('&').mapNotNull { part ->
                val i = part.indexOf('=')
                if (i <= 0) null else URLDecoder.decode(part.substring(0, i), "UTF-8") to
                    URLDecoder.decode(part.substring(i + 1), "UTF-8")
            }.toMap()
        } catch (_: IllegalArgumentException) {
            emptyMap() // porcentaje mal formado
        }
    }
}
