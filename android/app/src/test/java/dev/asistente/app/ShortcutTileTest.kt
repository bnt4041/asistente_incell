package dev.asistente.app

import androidx.compose.ui.unit.dp
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class ShortcutTileTest {
    @Test
    fun conPocoAltoElNombreVaEnUnaLinea() {
        assertEquals(1, tileLabelLines(46.dp))
        assertEquals(1, tileLabelLines(71.dp))
        assertEquals(2, tileLabelLines(72.dp))
        assertEquals(2, tileLabelLines(120.dp))
    }

    @Test
    fun laInsigniaNuncaSeComeElHuecoDelNombre() {
        // Casilla baja de un móvil en horizontal (94×46 dp): nombre 16 + márgenes 8 → insignia de 22 dp.
        assertEquals(22.dp, tileBadgeSize(94.dp, 46.dp, 1))
        // Casilla alta: la insignia crece, pero sin pasar de 68 dp ni del 62 % del ancho.
        assertEquals(60.dp, tileBadgeSize(120.dp, 106.dp, 2))
        assertEquals(68.dp, tileBadgeSize(300.dp, 300.dp, 2))
        assertEquals(62.dp, tileBadgeSize(100.dp, 300.dp, 2))
        // En una casilla diminuta se respeta el mínimo.
        assertEquals(20.dp, tileBadgeSize(30.dp, 20.dp, 1))
    }

    @Test
    fun losEmojisDelCatalogoTienenIconoVectorial() {
        assertEquals("monitor", EmojiIcons.lucideFor("🖥️"))
        assertEquals("scissors", EmojiIcons.lucideFor("✂️"))
        assertEquals("circle-x", EmojiIcons.lucideFor("❌"))
        assertEquals("code-xml", EmojiIcons.lucideFor("🧑‍💻"))
        assertNull(EmojiIcons.lucideFor("🦄"))
        assertEquals("🦄", EmojiIcons.resolve("🦄")) // un emoji desconocido se queda tal cual
        assertEquals("globe", EmojiIcons.resolve("globe")) // un nombre Lucide pasa sin cambios
    }

    @Test
    fun todosLosIconosMapeadosExistenEnLucide() {
        val emojis = listOf("🌐", "🧭", "✳️", "📧", "💬", "📝", "📊", "📽️", "🗒️", "📅", "🧮", "📄", "⌨️", "📁", "🎵", "🟢", "🐙", "▶️",
            "🗺️", "⚙️", "🖥️", "🔒", "✂️", "🔀", "🗔", "❌", "🎙️", "➕", "➖", "↩️", "⛶", "📋", "📌", "⏯️", "⏭️", "⏮️", "🔇", "🔊", "🔉", "📷", "⏰")
        emojis.forEach { e ->
            val name = EmojiIcons.lucideFor(e)
            assertTrue("sin equivalente: $e", name != null)
            assertTrue("no existe el icono $name", isLucide(name))
        }
    }
}
