package dev.asistente.app

/**
 * A qué dirección llamar para llegar al PC. La IP guardada se queda obsoleta si el router le da otra al PC,
 * así que además se prueba el nombre del equipo (y su variante `.local`) y, si nada responde, se busca el
 * PC en la red por su identificador (ver [LanDiscovery]).
 */
object HostPlan {
    /** Destinos a probar, en orden: la última IP conocida, el nombre del equipo, `nombre.local` y, si hay, el puente. */
    fun candidates(s: ServerSettings): List<String> {
        val name = s.name.trim()
        return (listOf(s.host.trim(), name, if (name.isNotEmpty() && '.' !in name) "$name.local" else "") +
            if (s.hasBridge) listOf(Endpoint.BRIDGE) else emptyList()) // el puente, siempre el último recurso
            .filter { it.isNotEmpty() }
            .distinct()
    }

    /**
     * Dirección del intento número [rotation] (0, 1, 2…): [preferred] —la que funcionó la última vez o la que
     * encontró la búsqueda— va primera y el resto se va alternando.
     */
    fun pick(s: ServerSettings, rotation: Int, preferred: String? = null): String {
        val list = (listOfNotNull(preferred?.takeIf { it.isNotBlank() }) + candidates(s)).distinct()
        if (list.isEmpty()) return s.host
        return list[Math.floorMod(rotation, list.size)]
    }
}
