package dev.asistente.app

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class EndpointTest {
    private val key = "k".repeat(43)
    private val s = ServerSettings(
        "192.168.0.79", 8765, "tok", name = "MI-PC", id = "ab12cd34ef56ab12",
        bridgeUrl = "https://dash.pirueta.online", bridgeKey = key,
    )

    @Test
    fun validaLaDireccionYLaClaveDelPuente() {
        assertTrue(Endpoint.validBridge("https://dash.pirueta.online", key))
        assertTrue(Endpoint.validBridge("https://dash.pirueta.online:8443", key))
        assertTrue(Endpoint.validBridge(" https://dash.pirueta.online ", " $key "))
        assertFalse(Endpoint.validBridge("http://dash.pirueta.online", key)) // solo https
        assertFalse(Endpoint.validBridge("https://dash.pirueta.online/ruta", key))
        assertFalse(Endpoint.validBridge("https://dash.pirueta.online:99999", key))
        assertFalse(Endpoint.validBridge("https://x.com@evil.com", key))
        assertFalse(Endpoint.validBridge("https://dash.pirueta.online", "corta"))
        assertFalse(Endpoint.validBridge("", ""))
    }

    @Test
    fun elPuenteVaElUltimoEnLosCandidatos() {
        assertEquals(listOf("192.168.0.79", "MI-PC", "MI-PC.local", Endpoint.BRIDGE), HostPlan.candidates(s))
        assertEquals(listOf("192.168.0.79", "MI-PC", "MI-PC.local"), HostPlan.candidates(s.copy(bridgeKey = "")))
    }

    @Test
    fun unPuenteInvalidoSeIgnora() {
        assertFalse(s.copy(bridgeKey = "corta").hasBridge)
        assertEquals(3, HostPlan.candidates(s.copy(bridgeUrl = "http://x")).size)
    }

    @Test
    fun urlsPorRedLocalYPorPuente() {
        assertEquals("ws://192.168.0.79:8765/ws", Endpoint.wsUrl(s, "192.168.0.79"))
        assertEquals("wss://dash.pirueta.online/ws", Endpoint.wsUrl(s, Endpoint.BRIDGE))
        assertEquals("http://MI-PC:8765/api/app/version", Endpoint.httpUrl(s, "MI-PC", "/api/app/version"))
        assertEquals("https://dash.pirueta.online/download/asistente.apk", Endpoint.httpUrl(s, Endpoint.BRIDGE, "/download/asistente.apk"))
    }

    @Test
    fun soloElPuenteLlevaLaClaveEnLaCabecera() {
        assertEquals(key, Endpoint.get(s, Endpoint.BRIDGE, "/api/app/version").build().header(Endpoint.KEY_HEADER))
        assertNull(Endpoint.get(s, "192.168.0.79", "/api/app/version").build().header(Endpoint.KEY_HEADER))
    }

    @Test
    fun sinRedLocalSePuedeConectarSoloPorPuente() {
        val onlyBridge = ServerSettings("", 8765, "tok", bridgeUrl = s.bridgeUrl, bridgeKey = key)
        assertTrue(onlyBridge.isComplete)
        assertFalse(ServerSettings("", 8765, "tok").isComplete)
        assertEquals(Endpoint.BRIDGE, Endpoint.viaFor(onlyBridge, null))
        assertEquals("MI-PC", Endpoint.viaFor(s, "MI-PC"))
        assertEquals("192.168.0.79", Endpoint.viaFor(s, null))
    }

    @Test
    fun elEnlaceDeVinculacionTrae_o_ignora_elPuente() {
        val ok = PairingLink.parse("10.0.0.2", "8765", "tok", "PC", "ab12cd34", "https://dash.pirueta.online", key)!!
        assertEquals("https://dash.pirueta.online", ok.bridgeUrl)
        val bad = PairingLink.parse("10.0.0.2", "8765", "tok", "PC", "ab12cd34", "http://evil", key)!!
        assertEquals("", bad.bridgeUrl)
        assertEquals("", bad.bridgeKey)
        val qr = PairingQr.parse("asistente://pair?host=10.0.0.2&port=8765&token=tok&bridge=https%3A%2F%2Fdash.pirueta.online&bk=$key")
        assertEquals("https://dash.pirueta.online", (qr as QrTarget.Direct).settings.bridgeUrl)
        val ex = PairingQr.fromExchange("10.0.0.2", """{"port":8765,"token":"tok","bridge":"https://dash.pirueta.online","bk":"$key"}""")!!
        assertEquals(key, ex.bridgeKey)
    }
}

class BridgeQrTest {
    private val key = "k".repeat(43)

    @org.junit.Test
    fun elQrDeLaZonaPersonalDaDireccionYClave() {
        val t = PairingQr.parse("asistente://bridge?bridge=https%3A%2F%2Fdash.pirueta.online&bk=$key")
        org.junit.Assert.assertEquals(QrTarget.Bridge("https://dash.pirueta.online", key), t)
    }

    @org.junit.Test
    fun rechazaPuenteInseguroOClaveCorta() {
        org.junit.Assert.assertNull(PairingQr.parse("asistente://bridge?bridge=http%3A%2F%2Fx.com&bk=$key"))
        org.junit.Assert.assertNull(PairingQr.parse("asistente://bridge?bridge=https%3A%2F%2Fx.com&bk=corta"))
    }
}

class BridgeFullQrTest {
    @org.junit.Test
    fun elQrCompletoTraeElToken() {
        val key = "k".repeat(43)
        val t = PairingQr.parse("asistente://bridge?bridge=https%3A%2F%2Fdash.pirueta.online&bk=$key&token=abcDEF123_-xyz&port=8765&name=MI-PC&id=ab12cd34ef56ab12")
        org.junit.Assert.assertEquals(
            QrTarget.Bridge("https://dash.pirueta.online", key, "abcDEF123_-xyz", 8765, "MI-PC", "ab12cd34ef56ab12"), t,
        )
    }
}
