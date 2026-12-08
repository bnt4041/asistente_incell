package dev.asistente.app

import org.json.JSONObject

/** Casilla de una página: un widget (`ref` = id de plugin) o un atajo (`ref` = id de atajo). */
data class TileSpec(val id: String, val type: String, val ref: String, val x: Int, val y: Int, val w: Int, val h: Int)

data class PageSpec(val id: String, val title: String, val tiles: List<TileSpec>)

/** Vista pública de un atajo: de los del PC solo se conoce el nombre; de los del móvil, también el destino. */
data class ShortcutSpec(
    val id: String,
    val label: String,
    val icon: String,
    val color: String,
    val target: String,
    val kind: String,
    val value: String,
    /** Huella del icono original que guarda el PC (vacía si no hay); la app lo pide a `/api/shortcut-icon/<id>`. */
    val logo: String = "",
) {
    val isPc get() = target == "pc"
}

/** Una rejilla con sus páginas (hay una para vertical y, opcionalmente, otra para horizontal). */
data class GridSpec(val columns: Int, val rows: Int, val pages: List<PageSpec>)

data class LauncherLayout(
    val columns: Int,
    val rows: Int,
    val pages: List<PageSpec>,
    val shortcuts: Map<String, ShortcutSpec>,
    val landscape: GridSpec? = null,
) {
    /** Rejilla a usar según la orientación; sin diseño horizontal se mantiene la vertical. */
    fun gridFor(isLandscape: Boolean): GridSpec =
        if (isLandscape && landscape != null) landscape else GridSpec(columns, rows, pages)
}

/** Lee el mensaje `layout` del servidor. Lo que no es válido se descarta en vez de romper la pantalla. */
object LayoutParser {

    fun parse(msg: JSONObject): LauncherLayout? {
        val layout = msg.optJSONObject("layout") ?: return null
        val portrait = parseGrid(layout) ?: return null
        val landscape = layout.optJSONObject("landscape")?.let(::parseGrid)
        val shortcuts = msg.nodes("shortcuts").mapNotNull(::parseShortcut).associateBy { it.id }
        return LauncherLayout(portrait.columns, portrait.rows, portrait.pages, shortcuts, landscape)
    }

    private fun parseGrid(grid: JSONObject): GridSpec? {
        val columns = grid.optInt("columns", 4).coerceIn(1, 12)
        val rows = grid.optInt("rows", 6).coerceIn(1, 16)
        val pages = grid.nodes("pages").mapIndexed { index, page ->
            PageSpec(
                id = page.str("id") ?: "p$index",
                title = page.str("title")?.takeIf { it.isNotBlank() } ?: "Pantalla ${index + 1}",
                tiles = page.nodes("tiles").mapNotNull { parseTile(it, columns, rows) },
            )
        }
        return if (pages.isEmpty()) null else GridSpec(columns, rows, pages)
    }

    private fun parseTile(t: JSONObject, columns: Int, rows: Int): TileSpec? {
        val type = t.str("type")
        val ref = t.str("ref")
        if ((type != "widget" && type != "shortcut") || ref.isNullOrBlank()) return null
        val x = t.optInt("x", -1)
        val y = t.optInt("y", -1)
        val w = t.optInt("w", 0)
        val h = t.optInt("h", 0)
        if (x < 0 || y < 0 || w < 1 || h < 1 || x + w > columns || y + h > rows) return null
        return TileSpec(t.str("id") ?: "$type:$ref:$x:$y", type, ref, x, y, w, h)
    }

    private fun parseShortcut(s: JSONObject): ShortcutSpec? {
        val id = s.str("id")
        val label = s.str("label")
        val target = s.str("target")
        if (id.isNullOrBlank() || label.isNullOrBlank() || (target != "pc" && target != "phone")) return null
        return ShortcutSpec(
            id = id,
            label = label,
            icon = s.str("icon").orEmpty(),
            color = s.str("color").orEmpty(),
            target = target,
            kind = s.str("kind").orEmpty(),
            value = s.str("value").orEmpty(),
            logo = s.str("logo").orEmpty(),
        )
    }
}
