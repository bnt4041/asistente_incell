package dev.asistente.app

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class PairingQrTest {

    private val code = "Abc123_-xyzXYZ0987654321"

    @Test
    fun entiendeElQrDelPanel() {
        val target = PairingQr.parse("http://192.168.0.79:8765/pair/$code")
        assertEquals(QrTarget.Exchange("192.168.0.79", 8765, code), target)
        assertEquals("http://192.168.0.79:8765/api/pair/$code", (target as QrTarget.Exchange).url)
    }

    @Test
    fun puertoPorDefectoYEspaciosAlrededor() {
        assertEquals(
            QrTarget.Exchange("mi-pc.local", 80, code),
            PairingQr.parse("  http://mi-pc.local/pair/$code \n"),
        )
    }

    @Test
    fun entiendeElEnlaceDirecto() {
        val target = PairingQr.parse("asistente://pair?host=10.0.0.2&port=8765&token=a+b%26c")
        assertEquals(QrTarget.Direct(ServerSettings("10.0.0.2", 8765, "a b&c")), target)
    }

    @Test
    fun rechazaLoQueNoEsDeAsistente() {
        assertNull(PairingQr.parse(null))
        assertNull(PairingQr.parse(""))
        assertNull(PairingQr.parse("hola"))
        assertNull(PairingQr.parse("https://192.168.0.79:8765/pair/$code")) // el PC no sirve TLS
        assertNull(PairingQr.parse("http://192.168.0.79:8765/otra/$code"))
        assertNull(PairingQr.parse("http://192.168.0.79:8765/pair/corto"))
        assertNull(PairingQr.parse("http://192.168.0.79:8765/pair/$code?x=1"))
        assertNull(PairingQr.parse("http://usuario:clave@192.168.0.79:8765/pair/$code"))
        assertNull(PairingQr.parse("http://192.168.0.79:99999/pair/$code"))
        assertNull(PairingQr.parse("http://192.168.0.79:8765/pair/$code/../x"))
        assertNull(PairingQr.parse("asistente://otra?host=10.0.0.2&port=8765&token=t"))
        assertNull(PairingQr.parse("asistente://pair?host=10.0.0.2&port=8765")) // sin token
        assertNull(PairingQr.parse("asistente://pair?host=10.0.0.2&port=8765&token=%zz")) // porcentaje roto
        assertNull(PairingQr.parse("x".repeat(5000)))
    }

    @Test
    fun usaElHostEscaneadoYElPuertoDeLaRespuesta() {
        val settings = PairingQr.fromExchange("192.168.0.79", """{"host":"otro","port":8765,"token":"tok-1"}""")
        assertEquals(ServerSettings("192.168.0.79", 8765, "tok-1"), settings)
    }

    @Test
    fun elCanjeTraeNombreEIdDelPc() {
        val settings = PairingQr.fromExchange(
            "192.168.0.79", """{"host":"x","port":8765,"token":"tok-1","name":"MI-PC","id":"ab12cd34ef56ab12"}""",
        )
        assertEquals(ServerSettings("192.168.0.79", 8765, "tok-1", "MI-PC", "ab12cd34ef56ab12"), settings)
    }

    @Test
    fun elEnlaceDirectoTraeNombreEId() {
        val t = PairingQr.parse("asistente://pair?host=10.0.0.2&port=8765&token=tok&name=MI-PC&id=ab12cd34ef56ab12")
        assertEquals(ServerSettings("10.0.0.2", 8765, "tok", "MI-PC", "ab12cd34ef56ab12"), (t as QrTarget.Direct).settings)
    }

    @Test
    fun respuestaMalformadaSeIgnora() {
        assertNull(PairingQr.fromExchange("192.168.0.79", "no es json"))
        assertNull(PairingQr.fromExchange("192.168.0.79", """{"port":8765}"""))
        assertNull(PairingQr.fromExchange("192.168.0.79", """{"port":8765,"token":null}"""))
        assertNull(PairingQr.fromExchange("192.168.0.79", """{"port":0,"token":"t"}"""))
        assertTrue(PairingQr.fromExchange("192.168.0.79", """{"port":1,"token":"t"}""") != null)
    }
}
