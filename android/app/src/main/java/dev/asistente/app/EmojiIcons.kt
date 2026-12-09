package dev.asistente.app

/**
 * Los atajos guardados antes de que existieran los iconos vectoriales traen un emoji. Los emojis del catálogo se
 * dibujan con un icono Lucide equivalente (trazo nítido y del mismo estilo en toda la app); el resto se queda como
 * está.
 */
object EmojiIcons {
    private val MAP: Map<String, String> = mapOf(
        "🌐" to "globe", "🧭" to "compass", "🦊" to "globe", "✳" to "sparkles", "📧" to "mail", "📨" to "mail",
        "✉" to "mail", "💬" to "message-square", "📝" to "file-pen", "📊" to "chart-column", "📽" to "presentation",
        "🗒" to "notebook-pen", "📅" to "calendar", "🧮" to "calculator", "📄" to "file-text", "⌨" to "terminal",
        "🧑‍💻" to "code-xml", "📁" to "folder", "🗂" to "folder-open", "🎵" to "music", "🟢" to "message-circle",
        "🐙" to "git-branch", "▶" to "play", "🗺" to "map", "⚙" to "settings", "🖥" to "monitor", "🔒" to "lock",
        "✂" to "scissors", "🔀" to "shuffle", "🗔" to "panels-top-left", "❌" to "circle-x", "🎙" to "mic",
        "➕" to "plus", "➖" to "minus", "↩" to "undo-2", "⛶" to "maximize", "📋" to "clipboard",
        "📌" to "clipboard-paste", "⏯" to "circle-play", "⏭" to "skip-forward", "⏮" to "skip-back",
        "🔇" to "volume-x", "🔊" to "volume-2", "🔉" to "volume-1", "📷" to "camera", "⏰" to "alarm-clock",
    )

    /** Nombre Lucide equivalente al emoji, o `null` si no hay (o si no es un emoji conocido). */
    fun lucideFor(value: String): String? = MAP[value.replace("\uFE0F", "").trim()]

    /** El icono a dibujar: el propio nombre Lucide, el equivalente de un emoji conocido o el texto tal cual. */
    fun resolve(value: String): String = if (isLucide(value)) value else lucideFor(value) ?: value
}
