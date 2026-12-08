package dev.asistente.app

import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class ShortcutIconsTest {

    private fun sc(target: String = "pc", kind: String = "app", value: String = "", logo: String = "") =
        ShortcutSpec("ab12cd34", "X", "", "", target, kind, value, logo)

    @Test
    fun phoneAppsUseTheInstalledPackage() {
        assertEquals("pkg:com.whatsapp", IconLoader.keyOf(sc("phone", "app", "com.whatsapp")))
    }

    @Test
    fun pcShortcutsNeedALogoFingerprint() {
        assertEquals("pc:ab12cd34:0123456789", IconLoader.keyOf(sc(logo = "0123456789")))
        assertNull(IconLoader.keyOf(sc()))
        assertNull(IconLoader.keyOf(sc("phone", "app", "")))
    }

    @Test
    fun phoneUrlsMayCarryAFavicon() {
        assertEquals("pc:ab12cd34:abc", IconLoader.keyOf(sc("phone", "url", "https://x.test", "abc")))
    }

    @Test
    fun cacheFileNameRefusesAnythingOddFromThePc() {
        assertEquals("ab12cd34-0123456789.png", IconLoader.fileName("ab12cd34", "0123456789"))
        assertNull(IconLoader.fileName("../x", "0123456789"))
        assertNull(IconLoader.fileName("ab12cd34", "a/b"))
        assertNull(IconLoader.fileName("", "abc"))
    }

    @Test
    fun layoutParserReadsLogo() {
        val msg = JSONObject(
            """{"t":"layout","layout":{"columns":4,"rows":6,"pages":[{"id":"p1","title":"A","tiles":[]}]},
                "shortcuts":[{"id":"a","label":"A","target":"pc","kind":"app","logo":"abc123"},
                             {"id":"b","label":"B","target":"pc","kind":"keys"}]}"""
        )
        val layout = LayoutParser.parse(msg)!!
        assertEquals("abc123", layout.shortcuts.getValue("a").logo)
        assertEquals("", layout.shortcuts.getValue("b").logo)
    }
}
