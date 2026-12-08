package dev.asistente.app

import android.content.Context
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.graphics.Canvas
import android.graphics.drawable.Drawable
import android.util.LruCache
import androidx.compose.foundation.Image
import androidx.compose.foundation.layout.size
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.produceState
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.ImageBitmap
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.unit.TextUnit
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.withContext
import okhttp3.OkHttpClient
import okhttp3.Request
import java.io.File
import java.io.IOException
import java.util.concurrent.TimeUnit

/**
 * Iconos originales de los atajos:
 *  - Apps del móvil: el icono real del paquete instalado (`PackageManager`).
 *  - Apps y webs del PC: el PNG que el PC extrae (icono de la app o favicon), pedido con el token a
 *    `/api/shortcut-icon/<id>` y guardado en la caché de la app, con la huella `logo` en el nombre
 *    para que se vuelva a pedir si cambia.
 * Si algo falla se muestra el emoji del atajo.
 */
class IconLoader(private val context: Context, val settings: StateFlow<ServerSettings>) {

    private val memory = LruCache<String, ImageBitmap>(96)
    private val missing = HashSet<String>() // el PC dijo que no hay icono (404): no se insiste
    private val http = OkHttpClient.Builder()
        .connectTimeout(5, TimeUnit.SECONDS)
        .readTimeout(10, TimeUnit.SECONDS)
        .build()

    fun cached(sc: ShortcutSpec): ImageBitmap? = keyOf(sc)?.let { memory.get(it) }

    suspend fun load(sc: ShortcutSpec): ImageBitmap? {
        val key = keyOf(sc) ?: return null
        memory.get(key)?.let { return it }
        if (synchronized(missing) { key in missing }) return null
        val bitmap = withContext(Dispatchers.IO) {
            try {
                if (key.startsWith("pkg:")) fromPackage(sc.value) else fromPc(sc, key)
            } catch (e: IOException) {
                null // sin red ahora: se reintentará la próxima vez que se dibuje
            } catch (e: RuntimeException) {
                synchronized(missing) { missing += key }
                null
            }
        }
        return bitmap?.asImageBitmap()?.also { memory.put(key, it) }
    }

    private fun fromPackage(pkg: String): Bitmap? {
        val drawable = try {
            context.packageManager.getApplicationIcon(pkg)
        } catch (e: android.content.pm.PackageManager.NameNotFoundException) {
            return null // la app no está instalada en este móvil
        }
        return drawable.toBitmap(RENDER_PX)
    }

    private fun fromPc(sc: ShortcutSpec, key: String): Bitmap? {
        val name = fileName(sc.id, sc.logo)
        if (name == null) {
            synchronized(missing) { missing += key }
            return null
        }
        val dir = File(context.cacheDir, "icons").apply { mkdirs() }
        val file = File(dir, name)
        if (file.isFile) BitmapFactory.decodeFile(file.path)?.let { return it }

        val s = settings.value
        if (s.host.isBlank() || s.token.isBlank()) return null
        val request = Request.Builder()
            .url("http://${s.host}:${s.port}/api/shortcut-icon/${sc.id}")
            .header("Authorization", "Bearer ${s.token}")
            .build()
        val bytes = http.newCall(request).execute().use { response ->
            when {
                response.code == 404 -> {
                    synchronized(missing) { missing += key }
                    return null
                }
                !response.isSuccessful -> return null
            }
            val body = response.body ?: return null
            if (body.contentLength() > MAX_BYTES) return null
            body.bytes().takeIf { it.size <= MAX_BYTES }
        } ?: return null
        val bitmap = BitmapFactory.decodeByteArray(bytes, 0, bytes.size)
        if (bitmap == null) {
            synchronized(missing) { missing += key }
            return null
        }
        // Se quitan los iconos antiguos de este atajo (otra huella) y se guarda el nuevo.
        dir.listFiles { f -> f.name.startsWith("${sc.id}-") }?.forEach { it.delete() }
        runCatching { file.writeBytes(bytes) }
        return bitmap
    }

    companion object {
        private const val RENDER_PX = 128
        private const val MAX_BYTES = 1_000_000L
        private val SAFE = Regex("[A-Za-z0-9]{1,32}")

        /** Clave de memoria del icono de este atajo, o `null` si no puede tener icono original. */
        internal fun keyOf(sc: ShortcutSpec): String? = when {
            sc.target == "phone" && sc.kind == "app" && sc.value.isNotBlank() -> "pkg:${sc.value}"
            sc.logo.isNotBlank() -> "pc:${sc.id}:${sc.logo}"
            else -> null
        }

        /** Nombre del fichero de caché; `null` si id o huella traen algo raro (vienen del PC). */
        internal fun fileName(id: String, logo: String): String? =
            if (SAFE.matches(id) && SAFE.matches(logo)) "$id-$logo.png" else null
    }
}

private fun Drawable.toBitmap(px: Int): Bitmap {
    val bitmap = Bitmap.createBitmap(px, px, Bitmap.Config.ARGB_8888)
    val canvas = Canvas(bitmap)
    setBounds(0, 0, px, px)
    draw(canvas)
    return bitmap
}

/** El icono original del atajo y, mientras carga o si no lo tiene, su emoji. */
@Composable
fun ShortcutGlyph(sc: ShortcutSpec, loader: IconLoader, size: TextUnit) {
    val connection by loader.settings.collectAsState()
    val bitmap by produceState(loader.cached(sc), sc.id, sc.logo, sc.target, sc.kind, sc.value, connection) {
        loader.load(sc)?.let { value = it }
    }
    val image = bitmap
    if (image != null) {
        // El logo se ve algo más grande que un emoji del mismo cuerpo de letra.
        Image(image, contentDescription = null, modifier = Modifier.size((size.value * 1.25f).dp))
    } else {
        // Icono por nombre (Lucide), emoji o, si no hay nada, un icono genérico.
        Glyph(sc.icon.ifBlank { "app-window" }, size = size)
    }
}
