package dev.asistente.app

import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.time.LocalDate

class ScreenConfigTest {

    private fun parse(json: String) = ScreenConfig.parse(JSONObject(json))

    // --- parseo del mensaje `screen` ---------------------------------------------------------

    @Test
    fun emptyMessageUsesServerDefaults() {
        val s = parse("""{"t":"screen"}""")
        assertEquals(ClockConfig(enabled = true, idleSeconds = 60, hour24 = true, seconds = false), s.clock)
        assertEquals(NoticeConfig(glow = true, blur = true, speak = true), s.notices)
        assertTrue(s.idle.isEmpty())
        assertEquals(ScreenConfig(), s)
    }

    @Test
    fun parsesAValidMessage() {
        val s = parse(
            """{"t":"screen",
              "clock":{"enabled":false,"idle_seconds":120,"hour24":false,"seconds":true},
              "notices":{"glow":false,"blur":false,"speak":false},
              "idle":[{"id":"mail:0","app":"mail","icon":"mail","text":"3 correos","level":"warning"},
                      {"id":"x:1","app":"x","icon":"🌧","text":"","level":"raro"}]}"""
        )
        assertEquals(ClockConfig(false, 120, false, true), s.clock)
        assertEquals(NoticeConfig(false, false, false), s.notices)
        assertEquals(IdleItem("mail:0", "mail", "mail", "3 correos", "warning"), s.idle[0])
        assertEquals("info", s.idle[1].level) // un nivel desconocido es «info»
        assertEquals("🌧", s.idle[1].icon)
    }

    @Test
    fun idleSecondsAreClampedBetween10And3600() {
        assertEquals(10, parse("""{"clock":{"idle_seconds":1}}""").clock.idleSeconds)
        assertEquals(3600, parse("""{"clock":{"idle_seconds":999999}}""").clock.idleSeconds)
        assertEquals(10, parse("""{"clock":{"idle_seconds":10}}""").clock.idleSeconds)
        assertEquals(3600, parse("""{"clock":{"idle_seconds":3600}}""").clock.idleSeconds)
    }

    @Test
    fun garbageNeverThrowsAndKeepsDefaults() {
        val garbage = listOf(
            """{"clock":"x","notices":5,"idle":"nada"}""",
            """{"clock":{"enabled":"quizá","idle_seconds":"mucho","hour24":null},"notices":{"glow":[],"blur":{}}}""",
            """{"idle":[1,"a",null,{},{"icon":"","text":""},{"text":null}]}""",
            """{"clock":null,"notices":null,"idle":null}""",
        )
        garbage.forEach { json ->
            val s = parse(json)
            assertEquals(60, s.clock.idleSeconds)
            assertTrue(s.clock.hour24 && s.clock.enabled)
            assertTrue(s.idle.isEmpty())
        }
    }

    @Test
    fun idleItemsAreLimitedAndTrimmed() {
        val many = (1..30).joinToString(",") { """{"id":"$it","icon":"bell","text":"${"t".repeat(80)}"}""" }
        val s = parse("""{"idle":[$many]}""")
        assertEquals(ScreenConfig.MAX_IDLE_ITEMS, s.idle.size)
        assertEquals(40, s.idle[0].text.length)
    }

    // --- hora y fecha -----------------------------------------------------------------------------

    @Test
    fun clock24Hours() {
        val c = ClockConfig(hour24 = true, seconds = false)
        assertEquals(ClockText("21:05", ""), clockText(21, 5, 9, c))
        assertEquals(ClockText("00:00", ""), clockText(0, 0, 0, c))
        assertEquals(ClockText("09:07:03", ""), clockText(9, 7, 3, c.copy(seconds = true)))
    }

    @Test
    fun clock12Hours() {
        val c = ClockConfig(hour24 = false, seconds = false)
        assertEquals(ClockText("9:05", "PM"), clockText(21, 5, 0, c))
        assertEquals(ClockText("12:00", "AM"), clockText(0, 0, 0, c))
        assertEquals(ClockText("12:30", "PM"), clockText(12, 30, 0, c))
        assertEquals(ClockText("1:02:09", "AM"), clockText(1, 2, 9, c.copy(seconds = true)))
    }

    @Test
    fun dateIsInSpanish() {
        assertEquals("martes, 8 de diciembre", dateText(LocalDate.of(2026, 12, 8)))
        assertEquals("domingo, 1 de marzo", dateText(LocalDate.of(2026, 3, 1)))
        assertEquals("miércoles, 31 de diciembre", dateText(LocalDate.of(2025, 12, 31)))
    }

    @Test
    fun clockFontSizeFitsWidthAndHeight() {
        val portrait = clockFontSize(400f, 800f, "21:05")
        assertTrue(portrait in 100f..140f) // ≈70 % del ancho
        // En horizontal manda el alto.
        assertEquals(0.4f * 360f, clockFontSize(800f, 360f, "21:05"), 0.01f)
        // Con segundos hay más caracteres: letra más pequeña.
        assertTrue(clockFontSize(400f, 800f, "21:05:09") < portrait)
        assertTrue(clockFontSize(1f, 1f, "21:05") >= 24f)
    }

    @Test
    fun burnInShiftCyclesThroughNinePositionsInsideTheAmplitude() {
        val positions = (0 until 9).map { burnInShift(it) }.toSet()
        assertEquals(9, positions.size)
        assertTrue(positions.all { (x, y) -> x in -14..14 && y in -14..14 })
        assertEquals(burnInShift(3), burnInShift(12)) // cada 9 minutos se repite
        assertEquals(Pair(-14, -14), burnInShift(0))
    }

    // --- ¿toca el reloj de reposo? -----------------------------------------------------------------

    private val clock = ClockConfig(enabled = true, idleSeconds = 60)

    @Test
    fun idleAppearsAfterTheConfiguredTimeWithoutTouches() {
        assertEquals(60_000L, idleDelayMs(clock, nowMs = 1_000, lastTouchMs = 1_000, blocked = false, hasNotices = false))
        assertEquals(20_000L, idleDelayMs(clock, nowMs = 41_000, lastTouchMs = 1_000, blocked = false, hasNotices = false))
        assertFalse(shouldShowIdle(clock, 60_999, 1_000, blocked = false, hasNotices = false))
        assertTrue(shouldShowIdle(clock, 61_000, 1_000, blocked = false, hasNotices = false))
        assertEquals(0L, idleDelayMs(clock, 500_000, 1_000, blocked = false, hasNotices = false))
    }

    @Test
    fun idleNeverAppearsWhenDisabledBlockedOrWithANotice() {
        assertNull(idleDelayMs(clock.copy(enabled = false), 999_999, 0, blocked = false, hasNotices = false))
        assertNull(idleDelayMs(clock, 999_999, 0, blocked = true, hasNotices = false))
        assertNull(idleDelayMs(clock, 999_999, 0, blocked = false, hasNotices = true))
        assertFalse(shouldShowIdle(clock, 999_999, 0, blocked = true, hasNotices = false))
        assertFalse(shouldShowIdle(clock, 999_999, 0, blocked = false, hasNotices = true))
    }

    // --- avisos ------------------------------------------------------------------------------------

    private fun notice(id: String, level: String = "info", actions: Int = 0) =
        Notice(id, level, "título $id", "", List(actions) { NoticeAction("a$it", "Acción $it") })

    @Test
    fun noticeStackShowsTheNewestAndCountsTheRest() {
        assertEquals(NoticeStack(null, 0), noticeStack(emptyList()))
        assertEquals(NoticeStack(notice("1"), 0), noticeStack(listOf(notice("1"))))
        val stack = noticeStack(listOf(notice("3"), notice("2"), notice("1")))
        assertEquals("3", stack.current?.id)
        assertEquals(2, stack.more)
    }

    @Test
    fun everyLevelHasAnIconThatExists() {
        NOTICE_LEVELS.forEach { assertTrue("icono de $it", isLucide(noticeIcon(it))) }
        assertTrue(isLucide(noticeIcon("desconocido")))
        assertEquals("info", noticeIcon("info"))
    }

    @Test
    fun veilIsDarkerWhenThereIsNoBlur() {
        assertTrue(veilAlpha(false) > veilAlpha(true))
        assertFalse(canBlur(30))
        assertTrue(canBlur(31))
        assertTrue(canBlur(35))
    }
}
