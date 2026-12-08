package dev.asistente.app

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class FitScaleTest {

    // Contenido cuyo alto crece cuando el ancho se estrecha (el texto se reparte en más líneas).
    private fun reflowing(areaPx: Int): (Int) -> Int = { width -> areaPx / width }

    @Test
    fun siCabeJustoNoCambiaMuchoYSiSobraSitioCreceConTope() {
        // 100 de alto en 100×100 de casilla: cabe con holgura del 3 %
        val exact = FitScale.compute(100, 100) { 100 }
        assertTrue(exact in 0.95f..1.0f)
        // muy poco contenido en una casilla enorme: crece hasta el tope
        assertEquals(FitScale.MAX, FitScale.compute(400, 800) { 50 }, 0.001f)
    }

    @Test
    fun siNoCabeSeReduceHastaQueCabeSinBajarDelMinimo() {
        val scale = FitScale.compute(300, 150) { 300 }
        assertEquals(0.485f, 150 * 0.97f / 300f, 0.001f) // lo que pediría sin límite…
        assertEquals(FitScale.MIN, scale, 0.001f) // …pero no baja del mínimo legible
        val moderate = FitScale.compute(300, 240) { 300 }
        assertTrue(moderate in 0.7f..0.8f)
    }

    @Test
    fun alReducirElTextoSeReparteEnMenosLineasYSeConvergeSinPasarse() {
        val natural = reflowing(300 * 400) // 400 px de alto con 300 de ancho
        val scale = FitScale.compute(300, 300, naturalHeight = natural)
        // el contenido escalado no excede la casilla
        val width = (300 / scale).toInt()
        assertTrue(natural(width) * scale <= 300f * 1.02f)
        assertTrue(scale < 1f && scale >= FitScale.MIN)
    }

    @Test
    fun medidasInvalidasNoRompen() {
        assertEquals(1f, FitScale.compute(0, 100) { 10 }, 0f)
        assertEquals(1f, FitScale.compute(100, 0) { 10 }, 0f)
        // contenido vacío: cualquier escala vale (se usa el tope)
        assertEquals(FitScale.MAX, FitScale.compute(100, 100) { 0 }, 0f)
    }
}
