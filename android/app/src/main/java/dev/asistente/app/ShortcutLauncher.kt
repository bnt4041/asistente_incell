package dev.asistente.app

import android.content.ActivityNotFoundException
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.widget.Toast

/** Direcciones que un atajo del móvil puede abrir. El servidor ya lo valida; aquí se comprueba otra vez. */
private val SAFE_SCHEMES = setOf("http", "https", "mailto", "tel", "geo")

/** Qué hacer con un atajo del móvil, sin tocar Android (se prueba con tests de JVM). */
sealed interface PhoneAction {
    data class OpenApp(val packageName: String) : PhoneAction
    data class OpenUri(val uri: String, val dial: Boolean) : PhoneAction
    data object Unsupported : PhoneAction
}

fun phoneActionFor(sc: ShortcutSpec): PhoneAction {
    if (sc.isPc) return PhoneAction.Unsupported
    return when (sc.kind) {
        "app" -> if (sc.value.isNotBlank()) PhoneAction.OpenApp(sc.value) else PhoneAction.Unsupported
        "url" -> {
            val scheme = sc.value.substringBefore(':', "").lowercase()
            if (scheme in SAFE_SCHEMES) PhoneAction.OpenUri(sc.value, dial = scheme == "tel") else PhoneAction.Unsupported
        }
        else -> PhoneAction.Unsupported
    }
}

/** Ejecuta un atajo del móvil y avisa si no se puede (app no instalada, sin navegador…). */
fun runPhoneShortcut(context: Context, sc: ShortcutSpec) {
    val intent = when (val action = phoneActionFor(sc)) {
        is PhoneAction.OpenApp -> context.packageManager.getLaunchIntentForPackage(action.packageName)
        // `tel:` solo abre el marcador: nunca llama sin que la persona pulse.
        is PhoneAction.OpenUri -> Intent(if (action.dial) Intent.ACTION_DIAL else Intent.ACTION_VIEW, Uri.parse(action.uri))
        PhoneAction.Unsupported -> null
    }
    if (intent == null) {
        Toast.makeText(context, "No se puede abrir «${sc.label}» en este móvil", Toast.LENGTH_SHORT).show()
        return
    }
    try {
        context.startActivity(intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
    } catch (_: ActivityNotFoundException) {
        Toast.makeText(context, "No se puede abrir «${sc.label}» en este móvil", Toast.LENGTH_SHORT).show()
    }
}
