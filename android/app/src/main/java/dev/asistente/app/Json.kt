package dev.asistente.app

import org.json.JSONObject

/** `optString` de org.json devuelve el texto "null" para un null JSON: estos helpers lo evitan. */
fun JSONObject.str(key: String): String? =
    if (has(key) && !isNull(key)) optString(key) else null

fun JSONObject.long(key: String): Long? =
    if (has(key) && !isNull(key)) optLong(key) else null

fun JSONObject.nodes(key: String = "children"): List<JSONObject> {
    val array = optJSONArray(key) ?: return emptyList()
    return (0 until array.length()).mapNotNull { array.optJSONObject(it) }
}
