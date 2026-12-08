package dev.asistente.app

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import org.json.JSONObject

/**
 * Dibuja un nodo de UI del protocolo v1. Un tipo desconocido se muestra como texto tenue
 * (con sus hijos, si los hay) para que un servidor más nuevo no rompa una app antigua.
 */
@Composable
fun UiNode(node: JSONObject) {
    when (val type = node.optString("type")) {
        "card" -> Card(
            modifier = Modifier.fillMaxWidth(),
            colors = CardDefaults.cardColors(containerColor = CardColor),
            shape = RoundedCornerShape(18.dp),
        ) {
            Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
                node.str("title")?.let {
                    Text(it, fontSize = 15.sp, fontWeight = FontWeight.Medium, color = MutedColor)
                }
                node.nodes().forEach { UiNode(it) }
            }
        }

        "text" -> {
            val muted = node.optString("style") == "muted"
            Text(
                node.str("value").orEmpty(),
                color = if (muted) MutedColor else MaterialTheme.colorScheme.onBackground,
            )
        }

        "stat" -> Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
            Text(node.str("label").orEmpty(), color = MutedColor)
            Text(
                listOf(node.str("value"), node.str("unit")).filter { !it.isNullOrBlank() }.joinToString(" "),
                fontWeight = FontWeight.Medium,
            )
        }

        "gauge", "progress" -> {
            val value = node.optDouble("value", 0.0)
            val max = node.optDouble("max", 100.0).takeIf { it > 0 } ?: 100.0
            val fraction = (value / max).coerceIn(0.0, 1.0)
            val unit = node.str("unit").orEmpty()
            Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
                Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
                    Text(node.str("label").orEmpty(), color = MutedColor)
                    Text(
                        if (type == "gauge") "${value.toInt()}$unit" else "${value.toInt()}%",
                        fontWeight = FontWeight.Medium,
                    )
                }
                LinearProgressIndicator(
                    progress = { fraction.toFloat() },
                    modifier = Modifier.fillMaxWidth(),
                    color = when {
                        fraction > 0.85 -> levelColor("error")
                        fraction > 0.65 -> levelColor("warning")
                        else -> MaterialTheme.colorScheme.primary
                    },
                    trackColor = MaterialTheme.colorScheme.outline,
                    strokeCap = StrokeCap.Round,
                )
            }
        }

        "list" -> Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
            node.nodes("items").forEach { item ->
                Column {
                    Text(item.str("title").orEmpty(), fontWeight = FontWeight.Medium)
                    item.str("subtitle")?.let { Text(it, fontSize = 13.sp, color = MutedColor) }
                }
            }
        }

        else -> {
            Text("[$type]", color = MutedColor, fontSize = 12.sp)
            node.nodes().forEach { UiNode(it) }
        }
    }
}
