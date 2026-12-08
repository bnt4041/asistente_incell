package dev.asistente.app

/**
 * Validación de los datos de un enlace `asistente://pair?host=…&port=…&token=…`.
 *
 * Cualquier web o app puede lanzar ese enlace, así que solo se aceptan valores con forma
 * razonable y la app siempre pide confirmación antes de guardarlos.
 */
object PairingLink {
    private val HOST = Regex("^[A-Za-z0-9.\\-]{1,253}$")
    private const val MAX_TOKEN = 256

    fun parse(host: String?, port: String?, token: String?): ServerSettings? {
        val h = host?.trim().orEmpty()
        val t = token?.trim().orEmpty()
        val p = port?.trim()?.toIntOrNull() ?: return null
        if (!HOST.matches(h) || p !in 1..65535 || t.isEmpty() || t.length > MAX_TOKEN) return null
        return ServerSettings(host = h, port = p, token = t)
    }
}
