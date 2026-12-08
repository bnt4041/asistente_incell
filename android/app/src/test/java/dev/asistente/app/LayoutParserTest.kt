package dev.asistente.app

import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class LayoutParserTest {

    private fun msg(json: String) = JSONObject(json)

    private val valid = """
        {"t":"layout",
         "layout":{"columns":4,"rows":6,"pages":[
            {"id":"p1","title":"Inicio","tiles":[
               {"id":"a","type":"widget","ref":"system_stats","x":0,"y":0,"w":4,"h":2},
               {"id":"b","type":"shortcut","ref":"s1","x":0,"y":2,"w":1,"h":1}]},
            {"id":"p2","title":"","tiles":[]}]},
         "shortcuts":[
            {"id":"s1","label":"Chrome","icon":"X","color":"#8ab4f8","target":"pc","kind":"app"},
            {"id":"s2","label":"Maps","icon":"","color":"","target":"phone","kind":"app","value":"com.google.android.apps.maps"}]}
    """

    @Test
    fun leeUnDisenoCompleto() {
        val layout = LayoutParser.parse(msg(valid))!!
        assertEquals(4, layout.columns)
        assertEquals(6, layout.rows)
        assertEquals(2, layout.pages.size)
        assertEquals(listOf("widget", "shortcut"), layout.pages[0].tiles.map { it.type })
        assertEquals("Pantalla 2", layout.pages[1].title)
        assertTrue(layout.shortcuts.getValue("s1").isPc)
        assertEquals("com.google.android.apps.maps", layout.shortcuts.getValue("s2").value)
        // Del PC no llega nada más que el nombre y el tipo.
        assertEquals("", layout.shortcuts.getValue("s1").value)
    }

    @Test
    fun sinDisenoOSinPaginasDevuelveNulo() {
        assertNull(LayoutParser.parse(msg("""{"t":"layout"}""")))
        assertNull(LayoutParser.parse(msg("""{"t":"layout","layout":{"columns":4,"rows":6,"pages":[]}}""")))
    }

    @Test
    fun descartaCasillasInvalidasSinRomperLasDemas() {
        val layout = LayoutParser.parse(
            msg(
                """{"layout":{"columns":4,"rows":6,"pages":[{"tiles":[
                    {"type":"widget","ref":"ok","x":0,"y":0,"w":1,"h":1},
                    {"type":"widget","ref":"fuera","x":4,"y":0,"w":1,"h":1},
                    {"type":"widget","ref":"ancho","x":3,"y":0,"w":2,"h":1},
                    {"type":"widget","ref":"vacia","x":0,"y":0,"w":0,"h":1},
                    {"type":"otro","ref":"x","x":0,"y":0,"w":1,"h":1},
                    {"type":"shortcut","x":0,"y":0,"w":1,"h":1},
                    {"type":"shortcut","ref":"","x":0,"y":0,"w":1,"h":1}]}]}}"""
            )
        )!!
        assertEquals(listOf("ok"), layout.pages[0].tiles.map { it.ref })
    }

    @Test
    fun descartaAtajosInvalidosYLimitaLaRejilla() {
        val layout = LayoutParser.parse(
            msg(
                """{"layout":{"columns":99,"rows":0,"pages":[{"tiles":[]}]},
                    "shortcuts":[{"id":"a","label":"A","target":"tv"},{"id":"","label":"B","target":"pc"},
                                 {"id":"c","label":"C","target":"pc","kind":"keys"}]}"""
            )
        )!!
        assertEquals(12, layout.columns)
        assertEquals(1, layout.rows)
        assertEquals(setOf("c"), layout.shortcuts.keys)
    }

    @Test
    fun nullDeJsonNoSeConvierteEnTexto() {
        val layout = LayoutParser.parse(
            msg(
                """{"layout":{"columns":2,"rows":3,"pages":[{"title":null,"tiles":[]}]},
                    "shortcuts":[{"id":"a","label":"A","target":"pc","icon":null,"color":null}]}"""
            )
        )!!
        assertEquals("Pantalla 1", layout.pages[0].title)
        assertEquals("", layout.shortcuts.getValue("a").icon)
    }
}

class LandscapeLayoutTest {

    private val withLandscape = """
        {"layout":{"columns":4,"rows":6,"pages":[{"title":"V","tiles":[{"type":"widget","ref":"a","x":0,"y":0,"w":4,"h":6}]}],
                   "landscape":{"columns":8,"rows":4,"pages":[{"title":"H","tiles":[{"type":"widget","ref":"a","x":4,"y":0,"w":4,"h":4}]}]}}}
    """

    @Test
    fun usaLaRejillaSegunLaOrientacion() {
        val layout = LayoutParser.parse(JSONObject(withLandscape))!!
        val portrait = layout.gridFor(false)
        val landscape = layout.gridFor(true)
        assertEquals(4, portrait.columns)
        assertEquals("V", portrait.pages[0].title)
        assertEquals(8, landscape.columns)
        assertEquals(4, landscape.rows)
        assertEquals("H", landscape.pages[0].title)
    }

    @Test
    fun sinDisenoHorizontalSeMantieneElVertical() {
        val layout = LayoutParser.parse(
            JSONObject("""{"layout":{"columns":4,"rows":6,"pages":[{"tiles":[]}]}}""")
        )!!
        assertNull(layout.landscape)
        assertEquals(4, layout.gridFor(true).columns)
    }

    @Test
    fun unHorizontalInvalidoSeIgnoraSinTirarElVertical() {
        val layout = LayoutParser.parse(
            JSONObject("""{"layout":{"columns":4,"rows":6,"pages":[{"tiles":[]}],"landscape":{"columns":8,"rows":4,"pages":[]}}}""")
        )!!
        assertNull(layout.landscape)
        assertEquals(4, layout.gridFor(true).columns)
    }

    @Test
    fun laCasillaSeValidaContraSuPropiaRejilla() {
        // x=6 cabe en 8 columnas (horizontal) pero no en 4 (vertical)
        val layout = LayoutParser.parse(
            JSONObject(
                """{"layout":{"columns":4,"rows":6,"pages":[{"tiles":[{"type":"widget","ref":"a","x":6,"y":0,"w":1,"h":1}]}],
                   "landscape":{"columns":8,"rows":4,"pages":[{"tiles":[{"type":"widget","ref":"a","x":6,"y":0,"w":1,"h":1}]}]}}}"""
            )
        )!!
        assertEquals(0, layout.gridFor(false).pages[0].tiles.size)
        assertEquals(1, layout.gridFor(true).pages[0].tiles.size)
    }
}

class ThemeModeTest {
    @Test
    fun leeElModoGuardadoYCaeEnAutomatico() {
        assertEquals(ThemeMode.Dark, ThemeMode.fromKey("dark"))
        assertEquals(ThemeMode.Light, ThemeMode.fromKey("light"))
        assertEquals(ThemeMode.System, ThemeMode.fromKey("system"))
        assertEquals(ThemeMode.System, ThemeMode.fromKey(null))
        assertEquals(ThemeMode.System, ThemeMode.fromKey("raro"))
    }
}
