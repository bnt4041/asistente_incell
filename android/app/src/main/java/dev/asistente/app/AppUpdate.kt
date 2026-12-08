package dev.asistente.app

import org.json.JSONObject

/** Versión del APK que ofrece el PC (`/api/app/version`). */
data class UpdateInfo(val versionCode: Long, val versionName: String, val sha256: String, val size: Long)

/** Lógica pura de las actualizaciones: qué ofrece el PC y si compensa instalarlo. */
object AppUpdate {
    /** Tope de seguridad: un APK razonable de esta app pesa unos 10 MB. */
    const val MAX_BYTES = 200L * 1024 * 1024
    private val SHA256 = Regex("^[0-9a-fA-F]{64}$")

    /**
     * Interpreta la respuesta del PC. `null` si no hay APK, si el PC no sabe qué versión es
     * (APK sustituido a mano) o si los datos no tienen forma razonable.
     */
    fun parse(body: String): UpdateInfo? = try {
        val json = JSONObject(body)
        val code = json.long("version_code")
        val sha = json.str("sha256").orEmpty()
        val size = json.long("size") ?: 0L
        if (!json.optBoolean("available", false) || code == null || code < 1 ||
            !SHA256.matches(sha) || size !in 1..MAX_BYTES
        ) {
            null
        } else {
            UpdateInfo(code, (json.str("version_name") ?: code.toString()).take(40), sha.lowercase(), size)
        }
    } catch (_: Exception) {
        null
    }

    /** Solo se ofrece subir de versión: Android rechaza bajarla y no tiene sentido intentarlo. */
    fun isNewer(installedCode: Long, offered: UpdateInfo) = offered.versionCode > installedCode

    fun formatSize(bytes: Long): String = String.format(java.util.Locale.US, "%.1f MB", bytes / 1e6)
}

/** Estado de la actualización de la app, tal como lo ve la interfaz. */
sealed interface UpdateState {
    data object Idle : UpdateState
    data object Checking : UpdateState
    data object UpToDate : UpdateState
    data class Available(val info: UpdateInfo) : UpdateState
    data class Downloading(val info: UpdateInfo, val done: Long) : UpdateState
    data class NeedsPermission(val info: UpdateInfo) : UpdateState
    data class Failed(val message: String) : UpdateState
}
