package dev.asistente.app

import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test
import kotlin.math.abs

class ChimeTest {

    private fun chime(json: String) = ScreenConfig.parse(JSONObject(json)).notices.chime

    // --- `notices.chime` en el mensaje `screen` -------------------------------------------------

    @Test
    fun chimeDefaultsToBell() {
        assertEquals("bell", chime("""{"t":"screen"}"""))
        assertEquals("bell", chime("""{"t":"screen","notices":{"glow":false}}"""))
        assertEquals("bell", ScreenConfig().notices.chime)
    }

    @Test
    fun parsesEveryValidChime() {
        for (kind in listOf("off", "bell", "soft", "alert")) {
            assertEquals(kind, chime("""{"notices":{"chime":"$kind"}}"""))
        }
    }

    @Test
    fun garbageChimeFallsBackToBell() {
        assertEquals("bell", chime("""{"notices":{"chime":"disco"}}"""))
        assertEquals("bell", chime("""{"notices":{"chime":3}}"""))
        assertEquals("bell", chime("""{"notices":{"chime":true}}"""))
        assertEquals("bell", chime("""{"notices":{"chime":null}}"""))
        assertEquals("bell", chime("""{"notices":{"chime":["soft"]}}"""))
        assertEquals("bell", chime("""{"notices":{"chime":"BELL"}}"""))
    }

    // --- espera antes de la voz -----------------------------------------------------------------

    @Test
    fun voiceWaitsForTheChimeToFinish() {
        assertEquals(900L, chimeLeadMillis("bell"))
        assertEquals(900L, chimeLeadMillis("soft"))
        assertEquals(600L, chimeLeadMillis("alert"))
        assertEquals(0L, chimeLeadMillis("off"))
    }

    // --- sonidos sintetizados ---------------------------------------------------------------------

    private fun seconds(samples: ShortArray) = samples.size.toDouble() / CHIME_RATE

    @Test
    fun soundsHaveTheExpectedLength() {
        assertEquals(0.78, seconds(chimeSamples("bell")), 0.01)
        assertEquals(0.8, seconds(chimeSamples("soft")), 0.01)
        assertEquals(0.12 * 3 + 0.1 * 2, seconds(chimeSamples("alert")), 0.01)
    }

    @Test
    fun soundsAreAudibleAndDoNotClip() {
        for (kind in listOf("bell", "soft", "alert")) {
            val s = chimeSamples(kind)
            val peak = s.maxOf { abs(it.toInt()) }
            assertTrue("$kind vacío o mudo", peak > 5000)
            assertTrue("$kind satura", peak < Short.MAX_VALUE)
        }
        val max = { k: String -> chimeSamples(k).maxOf { abs(it.toInt()) } / 32767.0 }
        assertEquals(0.6, max("bell"), 0.01)
        assertEquals(0.5, max("soft"), 0.01)
        assertEquals(0.6, max("alert"), 0.01)
    }

    @Test
    fun offAndUnknownAreSilent() {
        assertEquals(0, chimeSamples("off").size)
        assertEquals(0, chimeSamples("disco").size)
        assertEquals(0, chimeSamples("").size)
    }

    @Test
    fun soundsDifferFromEachOther() {
        val bell = chimeSamples("bell").toList()
        val soft = chimeSamples("soft").toList()
        val alert = chimeSamples("alert").toList()
        assertFalse(bell == soft)
        assertFalse(bell == alert)
        assertFalse(soft == alert)
    }

    @Test
    fun alertHasSilentGapsBetweenBeeps() {
        val s = chimeSamples("alert")
        val from = (0.12 * CHIME_RATE).toInt() + 10
        val to = (0.22 * CHIME_RATE).toInt() - 10
        assertTrue((from until to).all { s[it].toInt() == 0 })
    }

    @Test
    fun beepsStartAndEndWithoutClicks() {
        val s = chimeSamples("alert")
        assertTrue(abs(s.first().toInt()) < 200)
        assertTrue(abs(s.last().toInt()) < 2000)
        val bell = chimeSamples("bell")
        assertTrue(abs(bell.first().toInt()) < 200) // ataque de 5 ms
    }

    @Test
    fun otherSampleRatesKeepTheDuration() {
        assertEquals(seconds(chimeSamples("soft")), chimeSamples("soft", 22050).size / 22050.0, 0.01)
    }
}
