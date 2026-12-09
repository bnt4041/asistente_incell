package dev.asistente.app

import android.content.Context
import android.net.nsd.NsdManager
import android.net.nsd.NsdServiceInfo
import kotlinx.coroutines.suspendCancellableCoroutine
import kotlinx.coroutines.withTimeoutOrNull
import kotlin.coroutines.resume

/**
 * Busca el PC en la red local (mDNS / DNS-SD, servicio `_asistente._tcp`) por su identificador y devuelve su
 * IP actual. El anuncio no lleva el token: solo sirve para saber *dónde* está; para conectar sigue haciendo
 * falta el token guardado.
 */
class LanDiscovery(context: Context) {
    private val nsd = context.applicationContext.getSystemService(Context.NSD_SERVICE) as? NsdManager

    /** IP del servidor con ese `id`, o `null` si no aparece antes de [timeoutMs]. */
    @Suppress("DEPRECATION")
    suspend fun find(id: String, timeoutMs: Long = 6_000): String? {
        val manager = nsd ?: return null
        if (id.isBlank()) return null
        return withTimeoutOrNull(timeoutMs) {
            suspendCancellableCoroutine { cont ->
                var done = false
                var resolving = false
                lateinit var discovery: NsdManager.DiscoveryListener

                fun finish(ip: String?) {
                    if (done) return
                    done = true
                    runCatching { manager.stopServiceDiscovery(discovery) }
                    if (cont.isActive) cont.resume(ip)
                }

                discovery = object : NsdManager.DiscoveryListener {
                    override fun onDiscoveryStarted(serviceType: String) = Unit
                    override fun onDiscoveryStopped(serviceType: String) = Unit
                    override fun onStartDiscoveryFailed(serviceType: String, errorCode: Int) = finish(null)
                    override fun onStopDiscoveryFailed(serviceType: String, errorCode: Int) = Unit
                    override fun onServiceLost(service: NsdServiceInfo) = Unit

                    override fun onServiceFound(service: NsdServiceInfo) {
                        // El nombre del servicio lleva el comienzo del id: se evita resolver los de otros PCs.
                        if (done || resolving || !matchesName(service.serviceName, id)) return
                        resolving = true
                        manager.resolveService(service, object : NsdManager.ResolveListener {
                            override fun onResolveFailed(info: NsdServiceInfo, errorCode: Int) {
                                resolving = false
                            }

                            override fun onServiceResolved(info: NsdServiceInfo) {
                                val sameId = info.attributes["id"]?.toString(Charsets.UTF_8) == id
                                val ip = info.host?.hostAddress
                                if (sameId && !ip.isNullOrBlank()) finish(ip) else resolving = false
                            }
                        })
                    }
                }
                runCatching { manager.discoverServices(SERVICE_TYPE, NsdManager.PROTOCOL_DNS_SD, discovery) }
                    .onFailure { finish(null) }
                cont.invokeOnCancellation { runCatching { manager.stopServiceDiscovery(discovery) } }
            }
        }
    }

    companion object {
        const val SERVICE_TYPE = "_asistente._tcp."

        /** El servidor se anuncia como `Asistente-<8 primeros caracteres del id>`. */
        fun matchesName(serviceName: String?, id: String): Boolean =
            serviceName != null && serviceName.startsWith("Asistente-${id.take(8)}")
    }
}
