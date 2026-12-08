package dev.asistente.app

import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class WidgetActionsTest {

    @Test
    fun buttonReadsAllFields() {
        val b = UiButton.from(
            JSONObject("""{"type":"button","label":"Escuchar","action":"start","payload":{"src":"pc"},"style":"primary","selected":true,"icon":"🎧"}""")
        )!!
        assertEquals("Escuchar", b.label)
        assertEquals("start", b.action)
        assertEquals("pc", b.payload!!.getString("src"))
        assertEquals("primary", b.style)
        assertTrue(b.selected)
        assertEquals("🎧 Escuchar", b.text)
    }

    @Test
    fun buttonDefaults() {
        val b = UiButton.from(JSONObject("""{"type":"button","label":"X","action":"a"}"""))!!
        assertEquals("ghost", b.style)
        assertFalse(b.selected)
        assertNull(b.payload)
        assertEquals("X", b.text)
    }

    @Test
    fun unknownStyleFallsBackToGhostAndNullIconIsEmpty() {
        val b = UiButton.from(JSONObject("""{"label":"X","action":"a","style":"neon","icon":null}"""))!!
        assertEquals("ghost", b.style)
        assertEquals("", b.icon)
        assertEquals("X", b.text)
    }

    @Test
    fun buttonWithoutLabelOrActionIsDropped() {
        assertNull(UiButton.from(JSONObject("""{"type":"button","action":"a"}""")))
        assertNull(UiButton.from(JSONObject("""{"type":"button","label":"X"}""")))
        assertNull(UiButton.from(JSONObject("""{"type":"button","label":" ","action":"a"}""")))
    }

    @Test
    fun actionMessageMatchesProtocol() {
        val msg = JSONObject(ClientMessages.action("translator", "set_target", JSONObject().put("lang", "es")))
        assertEquals("action", msg.getString("t"))
        assertEquals("translator", msg.getString("widget"))
        assertEquals("set_target", msg.getString("action"))
        assertEquals("es", msg.getJSONObject("payload").getString("lang"))
    }

    @Test
    fun actionMessageWithoutPayloadSendsEmptyObject() {
        val msg = JSONObject(ClientMessages.action("w", "go", null))
        assertEquals(0, msg.getJSONObject("payload").length())
    }

    @Test
    fun micStateMessages() {
        val ok = JSONObject(ClientMessages.micState(true))
        assertEquals("mic.state", ok.getString("t"))
        assertTrue(ok.getBoolean("ok"))
        assertFalse(ok.has("reason"))

        val denied = JSONObject(ClientMessages.micState(false, "denied"))
        assertFalse(denied.getBoolean("ok"))
        assertEquals("denied", denied.getString("reason"))

        assertEquals("unavailable", JSONObject(ClientMessages.micState(false)).getString("reason"))
    }

    @Test
    fun helloAnnouncesLayoutMicAndScreen() {
        val features = ClientMessages.features()
        val list = (0 until features.length()).map { features.getString(it) }
        assertEquals(listOf("layout", "mic", "screen"), list)
    }

    @Test
    fun micCommandParsing() {
        assertEquals(MicCommand(true, 16000), MicCommand.parse(JSONObject("""{"t":"mic","on":true,"rate":16000}""")))
        assertEquals(MicCommand(false, 16000), MicCommand.parse(JSONObject("""{"t":"mic","on":false}""")))
        // Una tasa absurda se sustituye por 16 kHz; sin `on` es "parar".
        assertEquals(MicCommand(true, 16000), MicCommand.parse(JSONObject("""{"on":true,"rate":5}""")))
        assertEquals(MicCommand(true, 44100), MicCommand.parse(JSONObject("""{"on":true,"rate":44100}""")))
        assertFalse(MicCommand.parse(JSONObject("""{"t":"mic"}""")).on)
    }
}
