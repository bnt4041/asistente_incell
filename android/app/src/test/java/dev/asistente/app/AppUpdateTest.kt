package dev.asistente.app

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class AppUpdateTest {

    private val sha = "a".repeat(64)

    private fun body(
        available: Boolean = true,
        code: String = "3",
        name: String = "\"0.3.0\"",
        hash: String = "\"$sha\"",
        size: String = "9726775",
    ) = """{"available":$available,"version_code":$code,"version_name":$name,"sha256":$hash,"size":$size}"""

    @Test
    fun leeLaVersionQueOfreceElPc() {
        val info = AppUpdate.parse(body())!!
        assertEquals(UpdateInfo(3, "0.3.0", sha, 9726775), info)
    }

    @Test
    fun normalizaLaHuellaAMinusculas() {
        assertEquals("a".repeat(64), AppUpdate.parse(body(hash = "\"${"A".repeat(64)}\""))!!.sha256)
    }

    @Test
    fun sinNombreUsaElCodigo() {
        assertEquals("3", AppUpdate.parse(body(name = "null"))!!.versionName)
    }

    @Test
    fun ignoraRespuestasInutilizables() {
        assertNull(AppUpdate.parse("""{"available":false}"""))
        assertNull(AppUpdate.parse(body(available = false)))
        assertNull(AppUpdate.parse(body(code = "null"))) // el PC no sabe qué versión es
        assertNull(AppUpdate.parse(body(code = "0")))
        assertNull(AppUpdate.parse(body(hash = "\"corta\"")))
        assertNull(AppUpdate.parse(body(hash = "null")))
        assertNull(AppUpdate.parse(body(size = "0")))
        assertNull(AppUpdate.parse(body(size = "${AppUpdate.MAX_BYTES + 1}")))
        assertNull(AppUpdate.parse("esto no es json"))
        assertNull(AppUpdate.parse(""))
    }

    @Test
    fun soloOfreceSubirDeVersion() {
        val offered = UpdateInfo(3, "0.3.0", sha, 1)
        assertTrue(AppUpdate.isNewer(2, offered))
        assertFalse(AppUpdate.isNewer(3, offered)) // misma versión
        assertFalse(AppUpdate.isNewer(4, offered)) // Android no admite bajar de versión
    }

    @Test
    fun formateaElTamano() {
        assertEquals("9.7 MB", AppUpdate.formatSize(9_726_775))
    }
}
