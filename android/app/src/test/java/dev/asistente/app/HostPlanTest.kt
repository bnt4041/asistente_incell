package dev.asistente.app

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class HostPlanTest {
    private val full = ServerSettings("192.168.0.79", 8765, "tok", name = "MI-PC", id = "ab12cd34ef56ab12")

    @Test
    fun pruebaLaIpElNombreYSuVarianteLocal() {
        assertEquals(listOf("192.168.0.79", "MI-PC", "MI-PC.local"), HostPlan.candidates(full))
    }

    @Test
    fun sinNombreSoloLaDireccionGuardada() {
        assertEquals(listOf("10.0.0.2"), HostPlan.candidates(ServerSettings("10.0.0.2", 8765, "tok")))
    }

    @Test
    fun unNombreConPuntoNoSeDuplicaConLocal() {
        val s = ServerSettings("10.0.0.2", 8765, "tok", name = "pc.empresa.lan")
        assertEquals(listOf("10.0.0.2", "pc.empresa.lan"), HostPlan.candidates(s))
        assertEquals(listOf("pc"), HostPlan.candidates(ServerSettings("pc", 8765, "tok", name = "pc")).take(1))
    }

    @Test
    fun alternaLosIntentosYDaLaVueltaCompleta() {
        val picks = (0..5).map { HostPlan.pick(full, it) }
        assertEquals(listOf("192.168.0.79", "MI-PC", "MI-PC.local", "192.168.0.79", "MI-PC", "MI-PC.local"), picks)
    }

    @Test
    fun laDireccionPreferidaVaPrimeraAunqueSeaNueva() {
        assertEquals("192.168.0.123", HostPlan.pick(full, 0, "192.168.0.123"))
        assertEquals("192.168.0.79", HostPlan.pick(full, 1, "192.168.0.123"))
        // si la preferida ya estaba en la lista no se repite
        assertEquals(listOf("MI-PC", "192.168.0.79", "MI-PC.local"), (0..2).map { HostPlan.pick(full, it, "MI-PC") })
    }

    @Test
    fun nuncaDevuelveVacioSiHayAlgoGuardado() {
        assertTrue(HostPlan.pick(ServerSettings("x", 1, "t"), -3).isNotEmpty())
        assertEquals("", HostPlan.pick(ServerSettings(), 0))
    }

    @Test
    fun elNombreDelServicioMdnsLlevaElComienzoDelId() {
        assertTrue(LanDiscovery.matchesName("Asistente-ab12cd34", "ab12cd34ef56ab12"))
        assertTrue(LanDiscovery.matchesName("Asistente-ab12cd34 (2)", "ab12cd34ef56ab12"))
        assertTrue(!LanDiscovery.matchesName("Asistente-ffffffff", "ab12cd34ef56ab12"))
        assertTrue(!LanDiscovery.matchesName(null, "ab12cd34ef56ab12"))
    }
}
