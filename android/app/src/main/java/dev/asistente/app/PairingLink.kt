package dev.asistente.app

/**
 * Validación de los datos de un enlace `asistente://pair?host=…&port=…&token=…`.
 *
 * Cualquier web o app puede lanzar ese enlace, así que solo se aceptan valores con forma
 * razonable y la app siempre pide confirmación antes de guardarlos.
 */
object PairingLink {
    private val HOST = Regex("^[A-Za-z0-9.\\-]{1,253}$")
    private val ID = Regex("^[A-Za-z0-9]{4,64}$")
    private const val MAX_TOKEN = 256

    /** `name`, `id` y el puente (`bridge`, `bk`) son opcionales (enlaces de versiones anteriores no los traen); si vienen mal formados se ignoran. */
    fun parse(
        host: String?, port: String?, token: String?, name: String? = null, id: String? = null,
        bridge: String? = null, bridgeKey: String? = null,
    ): ServerSettings? {
        val h = host?.trim().orEmpty()
        val t = token?.trim().orEmpty()
        val p = port?.trim()?.toIntOrNull() ?: return null
        if (!HOST.matches(h) || p !in 1..65535 || t.isEmpty() || t.length > MAX_TOKEN) return null
        val n = name?.trim().orEmpty().takeIf { HOST.matches(it) }.orEmpty()
        val i = id?.trim().orEmpty().takeIf { ID.matches(it) }.orEmpty()
        // El puente solo vale si dirección y clave tienen forma válida; si no, se ignora y queda la red local.
        val b = bridge?.trim().orEmpty()
        val k = bridgeKey?.trim().orEmpty()
        val useBridge = Endpoint.validBridge(b, k)
        return ServerSettings(
            host = h, port = p, token = t, name = n, id = i,
            bridgeUrl = if (useBridge) b else "", bridgeKey = if (useBridge) k else "",
        )
    }
}
