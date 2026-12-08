package dev.asistente.app

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotEquals
import org.junit.Test

class ShortcutLauncherTest {

    private fun phone(kind: String, value: String) =
        ShortcutSpec("id", "X", "", "", "phone", kind, value)

    @Test
    fun abreAppsPorPaquete() {
        assertEquals(PhoneAction.OpenApp("com.android.chrome"), phoneActionFor(phone("app", "com.android.chrome")))
        assertEquals(PhoneAction.Unsupported, phoneActionFor(phone("app", "")))
    }

    @Test
    fun soloAbreDireccionesSeguras() {
        assertEquals(PhoneAction.OpenUri("https://claude.ai", false), phoneActionFor(phone("url", "https://claude.ai")))
        assertEquals(PhoneAction.OpenUri("tel:112", true), phoneActionFor(phone("url", "tel:112")))
        assertEquals(PhoneAction.OpenUri("MAILTO:a@b.c", false), phoneActionFor(phone("url", "MAILTO:a@b.c")))
        for (bad in listOf("javascript:alert(1)", "file:///sdcard/x", "intent://x#Intent;end", "content://x", "sin-esquema")) {
            assertEquals(bad, PhoneAction.Unsupported, phoneActionFor(phone("url", bad)))
        }
    }

    @Test
    fun losAtajosDelPcNoSeEjecutanEnElMovil() {
        val pc = ShortcutSpec("id", "X", "", "", "pc", "app", "com.android.chrome")
        assertEquals(PhoneAction.Unsupported, phoneActionFor(pc))
    }

    @Test
    fun colorInvalidoCaeEnElAzulDelTema() {
        assertEquals(parseTint(""), parseTint("rojo"))
        assertEquals(parseTint(""), parseTint("#12345"))
        assertEquals(parseTint(""), parseTint("#zzzzzz"))
        assertNotEquals(parseTint(""), parseTint("#ff0000"))
    }
}
