package dev.asistente.app

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp

/** Diálogo del proceso de actualización: ofrecer, descargar, pedir permiso o contar el fallo. */
@Composable
fun UpdateDialog(
    state: UpdateState,
    installedName: String,
    onInstall: () -> Unit,
    onContinue: () -> Unit,
    onCheckAgain: () -> Unit,
    onCancelDownload: () -> Unit,
    onClose: () -> Unit,
) {
    when (state) {
        is UpdateState.Available -> AlertDialog(
            onDismissRequest = onClose,
            title = { Text("Actualización disponible") },
            text = {
                Text(
                    "Versión ${state.info.versionName} (${AppUpdate.formatSize(state.info.size)}) en tu PC; " +
                        "tienes la $installedName. Se descarga del PC por Wi-Fi y Android te pedirá confirmar. " +
                        "La app se cerrará al instalarse: vuelve a abrirla después."
                )
            },
            confirmButton = { TextButton(onClick = onInstall) { IconLabel("download", "Instalar", size = 14.sp) } },
            dismissButton = { TextButton(onClick = onClose) { Text("Ahora no") } },
        )

        is UpdateState.Downloading -> AlertDialog(
            onDismissRequest = {},
            title = { Text("Descargando ${state.info.versionName}") },
            text = {
                Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    LinearProgressIndicator(
                        progress = { (state.done.toFloat() / state.info.size).coerceIn(0f, 1f) },
                        modifier = Modifier.fillMaxWidth(),
                    )
                    Text("${AppUpdate.formatSize(state.done)} de ${AppUpdate.formatSize(state.info.size)}")
                }
            },
            confirmButton = {},
            dismissButton = { TextButton(onClick = onCancelDownload) { Text("Cancelar") } },
        )

        is UpdateState.NeedsPermission -> AlertDialog(
            onDismissRequest = onClose,
            title = { Text("Falta un permiso") },
            text = {
                Text(
                    "Android necesita que permitas a Asistente instalar apps. Se ha abierto el ajuste: " +
                        "actívalo, vuelve aquí y pulsa Continuar."
                )
            },
            confirmButton = { TextButton(onClick = onContinue) { Text("Continuar") } },
            dismissButton = { TextButton(onClick = onClose) { Text("Cancelar") } },
        )

        is UpdateState.Failed -> AlertDialog(
            onDismissRequest = onClose,
            title = { Text("No se pudo actualizar") },
            text = { Text(state.message) },
            confirmButton = { TextButton(onClick = onCheckAgain) { IconLabel("rotate-ccw", "Reintentar", size = 14.sp) } },
            dismissButton = { TextButton(onClick = onClose) { Text("Cerrar") } },
        )

        else -> Unit
    }
}
