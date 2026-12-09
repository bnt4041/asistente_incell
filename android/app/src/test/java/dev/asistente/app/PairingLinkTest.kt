package dev.asistente.app

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class PairingLinkTest {

    @Test
    fun aceptaUnEnlaceValido() {
        assertEquals(
            ServerSettings("192.168.0.79", 8765, "abc-DEF_123"),
            PairingLink.parse("192.168.0.79", "8765", "abc-DEF_123"),
        )
    }

    @Test
    fun aceptaNombreDeHostYQuitaEspacios() {
        assertEquals(
            ServerSettings("mi-pc.local", 80, "tok"),
            PairingLink.parse(" mi-pc.local ", " 80 ", " tok "),
        )
    }

    @Test
    fun rechazaCamposAusentes() {
        assertNull(PairingLink.parse(null, "8765", "tok"))
        assertNull(PairingLink.parse("10.0.0.2", null, "tok"))
        assertNull(PairingLink.parse("10.0.0.2", "8765", null))
        assertNull(PairingLink.parse("", "8765", "tok"))
        assertNull(PairingLink.parse("10.0.0.2", "8765", "  "))
    }

    @Test
    fun rechazaPuertosInvalidos() {
        assertNull(PairingLink.parse("10.0.0.2", "0", "tok"))
        assertNull(PairingLink.parse("10.0.0.2", "65536", "tok"))
        assertNull(PairingLink.parse("10.0.0.2", "abc", "tok"))
        assertNull(PairingLink.parse("10.0.0.2", "-1", "tok"))
    }

    @Test
    fun rechazaHostsConCaracteresExtranos() {
        assertNull(PairingLink.parse("evil.com/ruta", "8765", "tok"))
        assertNull(PairingLink.parse("a b", "8765", "tok"))
        assertNull(PairingLink.parse("host:8765", "8765", "tok"))
        assertNull(PairingLink.parse("<script>", "8765", "tok"))
    }

    @Test
    fun guardaElNombreYElIdDelPcSiVienenBien() {
        val s = PairingLink.parse("192.168.0.79", "8765", "tok", "MI-PC", "ab12cd34ef56ab12")
        assertEquals(ServerSettings("192.168.0.79", 8765, "tok", name = "MI-PC", id = "ab12cd34ef56ab12"), s)
    }

    @Test
    fun ignoraNombreEIdMalformadosSinRechazarElEnlace() {
        val s = PairingLink.parse("192.168.0.79", "8765", "tok", "<x>", "no valido!")
        assertEquals(ServerSettings("192.168.0.79", 8765, "tok"), s)
    }

    @Test
    fun rechazaTokensDemasiadoLargos() {
        assertNull(PairingLink.parse("10.0.0.2", "8765", "x".repeat(257)))
    }
}
