package dev.asistente.app

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class ExpandedScaleTest {
    @Test
    fun `un movil estrecho crece menos y una pantalla ancha llega al maximo`() {
        assertEquals(1.2f, expandedTextScale(360), 0.001f)
        assertTrue(expandedTextScale(320) < expandedTextScale(411))
        assertEquals(1.5f, expandedTextScale(900), 0.001f)
    }

    @Test
    fun `nunca baja del minimo ni pasa del maximo`() {
        assertEquals(1.15f, expandedTextScale(200), 0.001f)
        assertEquals(1.5f, expandedTextScale(5000), 0.001f)
    }
}
