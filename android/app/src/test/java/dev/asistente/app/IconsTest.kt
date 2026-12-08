package dev.asistente.app

import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class IconsTest {

    @Test
    fun knownNamesAreIcons() {
        assertTrue(isLucide("maximize"))
        assertTrue(isLucide("volume-2"))
        assertTrue(isLucide("languages"))
    }

    @Test
    fun unknownNamesEmojisAndGarbageAreLiteralText() {
        assertFalse(isLucide(null))
        assertFalse(isLucide(""))
        assertFalse(isLucide("🎙"))
        assertFalse(isLucide("no-existe"))
        assertFalse(isLucide("Maximize")) // los nombres van en minúsculas
        assertFalse(isLucide("../maximize"))
        assertFalse(isLucide("maximize "))
    }

    @Test
    fun everyIconHasWellFormedPaths() {
        // Solo comandos de trazado SVG y números; empieza por «mover a». (PathParser necesita Android: aquí solo el formato.)
        val allowed = Regex("^[MmLlHhVvCcSsQqTtAaZz0-9.,\\-+eE\\s]+$")
        assertTrue(LUCIDE_PATHS.size >= 80)
        for ((name, paths) in LUCIDE_PATHS) {
            assertTrue("$name sin trazados", paths.isNotEmpty())
            assertTrue("nombre de icono raro: $name", Regex("^[a-z][a-z0-9-]*$").matches(name))
            for (d in paths) {
                assertTrue("$name: trazado vacío", d.isNotBlank())
                assertTrue("$name: no empieza por M/m: $d", d.trimStart()[0] in "Mm")
                assertTrue("$name: caracteres no válidos en $d", allowed.matches(d))
            }
        }
    }

    @Test
    fun namesUsedByTheAppExist() {
        val used = listOf(
            "mic", "settings", "qr-code", "download", "refresh-cw", "rotate-ccw", "x", "maximize", "minimize",
            "sun", "moon", "sun-moon", "app-window", "triangle-alert", "play", "square", "volume-2", "smartphone", "languages",
        )
        for (name in used) assertTrue("falta el icono $name", isLucide(name))
    }

    @Test
    fun themeModesHaveIcons() {
        for (mode in ThemeMode.entries) assertTrue(isLucide(mode.icon))
    }

    @Test
    fun cardHeaderReadsIconTitleAndExpandable() {
        val card = UiCard.from(JSONObject("""{"type":"card","title":"Traductor","icon":"languages","expandable":true,"children":[]}"""))
        assertEquals("Traductor", card.title)
        assertEquals("languages", card.icon)
        assertTrue(card.expandable)
        assertTrue(card.hasHeader)
    }

    @Test
    fun oldCardsStillWork() {
        val plain = UiCard.from(JSONObject("""{"type":"card","title":"Equipo","children":[]}"""))
        assertEquals("", plain.icon)
        assertFalse(plain.expandable)
        assertTrue(plain.hasHeader)
        val bare = UiCard.from(JSONObject("""{"type":"card","title":null,"children":[]}"""))
        assertEquals(null, bare.title)
        assertFalse(bare.hasHeader)
    }

    @Test
    fun buttonKeepsEmojiLabelAndExposesLucideIcon() {
        val emoji = UiButton.from(JSONObject("""{"type":"button","label":"Hola","action":"a","icon":"👋"}"""))!!
        assertEquals("👋 Hola", emoji.text)
        assertFalse(isLucide(emoji.icon))
        val named = UiButton.from(JSONObject("""{"type":"button","label":"Parar","action":"a","icon":"square"}"""))!!
        assertTrue(isLucide(named.icon))
        assertEquals("Parar", named.label)
    }
}
