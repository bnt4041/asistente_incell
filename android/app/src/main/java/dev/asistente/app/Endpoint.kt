package dev.asistente.app

import okhttp3.Request

/**
 * A dónde se manda cada petición: al PC por la red local (`http://<host>:<puerto>`) o, como último recurso, por el
 * puente de internet ([BRIDGE]): `https://<dominio>` con la clave en la cabecera `X-Puente-Key`.
 * El relé solo reenvía el WebSocket, la versión de la app, el APK y los iconos de atajos.
 */
object Endpoint {
    /** Destino especial que se añade al final de [HostPlan.candidates] cuando hay puente configurado. */
    const val BRIDGE = "@puente"

    private val BRIDGE_URL = Regex("^https://[A-Za-z0-9.\\-]{1,253}(:([0-9]{1,5}))?$")
    private val KEY = Regex("^[A-Za-z0-9_\\-]{32,128}$")
    const val KEY_HEADER = "X-Puente-Key"

    /** `https://dominio[:puerto]` sin ruta y una clave de 32+ caracteres. */
    fun validBridge(url: String, key: String): Boolean {
        val m = BRIDGE_URL.matchEntire(url.trim()) ?: return false
        val port = m.groupValues[2].toIntOrNull()
        return (m.groupValues[2].isEmpty() || port in 1..65535) && KEY.matches(key.trim())
    }

    fun isBridge(host: String) = host == BRIDGE

    fun wsUrl(s: ServerSettings, host: String): String =
        if (isBridge(host)) "wss://" + s.bridgeUrl.trim().removePrefix("https://") + "/ws" else "ws://$host:${s.port}/ws"

    fun httpUrl(s: ServerSettings, host: String, path: String): String =
        if (isBridge(host)) s.bridgeUrl.trim() + path else "http://$host:${s.port}$path"

    /** Petición GET a [path] por la vía [host] (una dirección o [BRIDGE]); con puente añade la clave. */
    fun get(s: ServerSettings, host: String, path: String): Request.Builder {
        val builder = Request.Builder().url(httpUrl(s, host, path))
        if (isBridge(host)) builder.header(KEY_HEADER, s.bridgeKey.trim())
        return builder
    }

    /** Vía a usar para peticiones sueltas: la de la conexión activa, o la primera candidata. */
    fun viaFor(s: ServerSettings, active: String?): String =
        active?.takeIf { it.isNotBlank() } ?: HostPlan.candidates(s).firstOrNull() ?: s.host
}
