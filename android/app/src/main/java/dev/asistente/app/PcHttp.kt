package dev.asistente.app

import android.content.Context
import android.content.Intent
import android.net.Uri
import android.provider.Settings
import androidx.core.content.FileProvider
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.ensureActive
import kotlinx.coroutines.withContext
import okhttp3.OkHttpClient
import okhttp3.Request
import java.io.File
import java.io.IOException
import java.security.MessageDigest
import java.util.concurrent.TimeUnit
import kotlin.coroutines.coroutineContext

class PcError(message: String) : IOException(message)

enum class InstallResult { Started, NeedsPermission }

/**
 * Peticiones HTTP al PC que no usan el WebSocket: canjear el código de un QR y actualizar la app.
 * Las comprobaciones son de corta duración; la descarga del APK informa de su progreso.
 */
class PcHttp(private val context: Context) {

    private val http = OkHttpClient.Builder()
        .connectTimeout(6, TimeUnit.SECONDS)
        .readTimeout(30, TimeUnit.SECONDS)
        .build()

    /** Canjea el código del QR por los datos de conexión. */
    suspend fun exchange(target: QrTarget.Exchange): ServerSettings = withContext(Dispatchers.IO) {
        val request = Request.Builder().url(target.url).build()
        try {
            http.newCall(request).execute().use { response ->
                when {
                    response.code == 404 -> throw PcError("El código del QR ha caducado. Genera uno nuevo en el PC.")
                    response.code == 429 -> throw PcError("Demasiados intentos. Espera un minuto.")
                    !response.isSuccessful -> throw PcError("El PC respondió con el error ${response.code}.")
                }
                PairingQr.fromExchange(target.host, response.body?.string().orEmpty())
                    ?: throw PcError("El PC respondió algo inesperado.")
            }
        } catch (e: PcError) {
            throw e
        } catch (e: IOException) {
            throw PcError("No se pudo conectar con ${target.host}:${target.port}. ¿Misma red Wi-Fi?")
        }
    }

    /** Versión que ofrece el PC, o `null` si no ofrece ninguna utilizable. */
    suspend fun latest(s: ServerSettings, via: String = Endpoint.viaFor(s, null)): UpdateInfo? = withContext(Dispatchers.IO) {
        val request = Endpoint.get(s, via, "/api/app/version").build()
        try {
            http.newCall(request).execute().use { response ->
                if (!response.isSuccessful) throw PcError("El PC respondió con el error ${response.code}.")
                AppUpdate.parse(response.body?.string().orEmpty())
            }
        } catch (e: PcError) {
            throw e
        } catch (e: IOException) {
            throw PcError("No se pudo conectar con el PC.")
        }
    }

    /** Descarga el APK a la caché, comprobando tamaño e integridad (SHA-256) antes de darlo por bueno. */
    suspend fun download(
        s: ServerSettings,
        info: UpdateInfo,
        via: String = Endpoint.viaFor(s, null),
        onProgress: (done: Long, total: Long) -> Unit,
    ): File = withContext(Dispatchers.IO) {
        val dir = File(context.cacheDir, "updates").apply { mkdirs() }
        dir.listFiles()?.forEach { it.delete() } // restos de descargas anteriores
        val part = File(dir, "asistente-update.part")
        val target = File(dir, "asistente-update.apk")
        val request = Endpoint.get(s, via, "/download/asistente.apk").build()
        try {
            http.newCall(request).execute().use { response ->
                if (!response.isSuccessful) throw PcError("El PC respondió con el error ${response.code}.")
                val body = response.body ?: throw PcError("Descarga vacía.")
                val digest = MessageDigest.getInstance("SHA-256")
                var done = 0L
                part.outputStream().use { out ->
                    body.byteStream().use { input ->
                        val buffer = ByteArray(64 * 1024)
                        while (true) {
                            coroutineContext.ensureActive()
                            val n = input.read(buffer)
                            if (n < 0) break
                            done += n
                            if (done > info.size) throw PcError("El APK es más grande de lo anunciado.")
                            digest.update(buffer, 0, n)
                            out.write(buffer, 0, n)
                            onProgress(done, info.size)
                        }
                    }
                }
                if (done != info.size) throw PcError("Descarga incompleta.")
                val hex = digest.digest().joinToString("") { "%02x".format(it) }
                if (hex != info.sha256) throw PcError("La descarga está corrupta (no coincide la huella).")
            }
            if (!part.renameTo(target)) throw PcError("No se pudo guardar la descarga.")
            target
        } catch (e: PcError) {
            part.delete()
            throw e
        } catch (e: IOException) {
            part.delete()
            throw PcError("Se cortó la conexión con el PC.")
        } catch (e: Exception) {
            part.delete()
            throw e
        }
    }

    /**
     * Entrega el APK al instalador del sistema. Android comprobará que está firmado con la misma
     * clave que la app instalada: un APK de otro origen no puede sustituirla.
     */
    fun install(file: File): InstallResult {
        if (!context.packageManager.canRequestPackageInstalls()) {
            context.startActivity(
                Intent(Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES, Uri.parse("package:${context.packageName}"))
                    .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            )
            return InstallResult.NeedsPermission
        }
        val uri = FileProvider.getUriForFile(context, "${context.packageName}.updates", file)
        context.startActivity(
            Intent(Intent.ACTION_VIEW)
                .setDataAndType(uri, "application/vnd.android.package-archive")
                .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION or Intent.FLAG_ACTIVITY_NEW_TASK)
        )
        return InstallResult.Started
    }

    /** Versión instalada: (código, nombre). */
    fun installed(): Pair<Long, String> {
        val info = context.packageManager.getPackageInfo(context.packageName, 0)
        return info.longVersionCode to (info.versionName ?: "?")
    }
}
