package dev.asistente.app

import android.Manifest
import android.os.Build
import android.os.SystemClock
import android.widget.Toast
import androidx.compose.runtime.mutableLongStateOf
import androidx.compose.ui.draw.blur
import kotlinx.coroutines.delay
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.displayCutout
import androidx.compose.foundation.layout.systemBars
import androidx.compose.foundation.layout.union
import androidx.compose.foundation.layout.windowInsetsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.FilterChip
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import com.journeyapps.barcodescanner.ScanContract
import com.journeyapps.barcodescanner.ScanOptions
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.compositeOver
import androidx.compose.foundation.shape.RoundedCornerShape
import android.content.res.Configuration
import androidx.compose.ui.platform.LocalConfiguration
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.lifecycle.compose.collectAsStateWithLifecycle

/** `touchAt` mientras el reposo está impedido (ajustes, diálogo, pantalla completa, aviso): «aún sin contar». */
private const val PENDING_TOUCH = Long.MIN_VALUE

@Composable
fun App(vm: MainViewModel) {
    val conn by vm.client.state.collectAsStateWithLifecycle()
    val error by vm.client.lastError.collectAsStateWithLifecycle()
    val viaBridge by vm.client.viaBridge.collectAsStateWithLifecycle()
    val widgets by vm.client.widgets.collectAsStateWithLifecycle()
    val uis by vm.client.uis.collectAsStateWithLifecycle()
    val notices by vm.client.notices.collectAsStateWithLifecycle()
    val layout by vm.client.layout.collectAsStateWithLifecycle()
    val context = LocalContext.current
    val landscape = LocalConfiguration.current.orientation == Configuration.ORIENTATION_LANDSCAPE
    val themeMode by vm.themeMode.collectAsStateWithLifecycle()
    val dark = isDark(themeMode)
    val settings by vm.settings.collectAsStateWithLifecycle()
    val pending by vm.pendingPairing.collectAsStateWithLifecycle()
    val message by vm.message.collectAsStateWithLifecycle()
    val update by vm.update.collectAsStateWithLifecycle()
    var showSettings by remember { mutableStateOf(false) }
    var showUpdate by remember { mutableStateOf(false) }
    val screen by vm.client.screen.collectAsStateWithLifecycle()

    // Reposo: sin tocar el móvil durante `idle_seconds` se muestra el reloj. `touchAt` = último toque (o PENDING
    // mientras algo lo impide: ajustes, diálogos, pantalla completa de una APP o un aviso en pantalla).
    var touchAt by remember { mutableLongStateOf(SystemClock.elapsedRealtime()) }
    var idle by remember { mutableStateOf(false) }
    val blocked = showSettings || showUpdate || pending != null || !settings.isComplete || ScreenBusy.busy
    val hasNotices = notices.isNotEmpty()
    LaunchedEffect(touchAt, screen.clock, blocked, hasNotices) {
        if (blocked || hasNotices) {
            idle = false
            if (touchAt != PENDING_TOUCH) touchAt = PENDING_TOUCH
            return@LaunchedEffect
        }
        if (touchAt == PENDING_TOUCH) { // se acaba de liberar: el tiempo de reposo cuenta desde ahora
            touchAt = SystemClock.elapsedRealtime()
            return@LaunchedEffect
        }
        val wait = idleDelayMs(screen.clock, SystemClock.elapsedRealtime(), touchAt, blocked, hasNotices)
        if (wait == null) {
            idle = false
            return@LaunchedEffect
        }
        delay(wait)
        idle = shouldShowIdle(screen.clock, SystemClock.elapsedRealtime(), touchAt, blocked, hasNotices)
    }
    val blurRadius = noticeBlurRadius(hasNotices, screen.notices, Build.VERSION.SDK_INT)

    // Lector de QR: el panel del PC muestra el código; la app lo canjea por los datos de conexión.
    val scanner = rememberLauncherForActivityResult(ScanContract()) { result -> vm.handleScan(result.contents) }
    val startScan: () -> Unit = {
        showSettings = false
        scanner.launch(
            ScanOptions()
                .setDesiredBarcodeFormats(ScanOptions.QR_CODE)
                .setPrompt("Apunta al QR del panel del PC")
                .setBeepEnabled(false)
                .setOrientationLocked(false)
        )
    }

    // Micrófono: lo pide el PC (p. ej. el Traductor); aquí se pide el permiso a la persona cuando hace falta.
    val micActive by vm.micActive.collectAsStateWithLifecycle()
    val micNeedsPermission by vm.micPermissionNeeded.collectAsStateWithLifecycle()
    val micPermission = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) { granted ->
        vm.onMicPermissionResult(granted)
    }
    LaunchedEffect(micNeedsPermission) {
        if (micNeedsPermission) micPermission.launch(Manifest.permission.RECORD_AUDIO)
    }

    LaunchedEffect(message) {
        message?.let {
            Toast.makeText(context, it, Toast.LENGTH_LONG).show()
            vm.clearMessage()
        }
    }

    // Cada vez que se conecta con el PC se comprueba (con freno de 30 min) si hay versión nueva.
    LaunchedEffect(conn) {
        if (conn == Conn.Connected) vm.checkForUpdate(silent = true)
    }

    if (showUpdate) {
        UpdateDialog(
            state = update,
            installedName = vm.installedVersion.second,
            onInstall = vm::downloadAndInstall,
            onContinue = vm::retryUpdate,
            onCheckAgain = { vm.checkForUpdate(silent = false) },
            onCancelDownload = vm::cancelDownload,
            onClose = {
                showUpdate = false
                if (update is UpdateState.Failed || update is UpdateState.NeedsPermission) vm.dismissUpdate()
            },
        )
    }

    // Se muestra siempre el destino: así se detecta un enlace que apunte a un equipo ajeno.
    pending?.let { p ->
        AlertDialog(
            onDismissRequest = vm::dismissPairing,
            title = { Text("Vincular con este PC") },
            text = {
                val who = if (p.name.isNotBlank()) "${p.name} (${p.host}:${p.port})" else "${p.host}:${p.port}"
                val bridge = if (p.hasBridge) " Si la red local falla, usará el puente de ${p.bridgeUrl.removePrefix("https://")}." else ""
                if (p.host.isBlank() && p.token.isNotBlank()) {
                    Text("La app se conectará a ${p.name.ifBlank { "tu PC" }} por el puente ${p.bridgeUrl.removePrefix("https://")} (y por la red local si la encuentra). Confirma solo si es tu ordenador.")
                } else if (p.host.isBlank()) {
                    Text("Se guardará el puente ${p.bridgeUrl.removePrefix("https://")}. Falta el token del PC: escríbelo después en los ajustes.")
                } else {
                    Text("La app se conectará a $who.$bridge Confirma solo si es tu ordenador.")
                }
            },
            confirmButton = { TextButton(onClick = vm::confirmPairing) { Text("Vincular") } },
            dismissButton = { TextButton(onClick = vm::dismissPairing) { Text("Cancelar") } },
        )
    }

    if (showSettings || !settings.isComplete) {
        SettingsDialog(
            initial = settings,
            themeMode = themeMode,
            onTheme = vm::setThemeMode,
            canDismiss = settings.isComplete,
            onScan = startScan,
            installedName = vm.installedVersion.second,
            update = update,
            onCheckUpdate = { vm.checkForUpdate(silent = false) },
            onShowUpdate = {
                showSettings = false
                showUpdate = true
            },
            onDismiss = { showSettings = false },
            onSave = {
                vm.save(it)
                showSettings = false
            },
        )
    }

    CompositionLocalProvider(
        LocalWidgetAction provides { widget, action, payload -> vm.client.widgetAction(widget, action, payload) },
    ) {
    Box(
        Modifier.fillMaxSize().onAnyTouch {
            touchAt = SystemClock.elapsedRealtime()
            idle = false
        }
    ) {
    Column(
        Modifier
            .fillMaxSize()
            // El aviso se ve sobre el contenido difuminado (Android 12+; antes, solo un velo más oscuro).
            .then(if (blurRadius > 0.dp) Modifier.blur(blurRadius) else Modifier)
            .background(MaterialTheme.colorScheme.background)
            // Barra de estado, botones (si se muestran un momento) y muesca de la cámara.
            .windowInsetsPadding(WindowInsets.systemBars.union(WindowInsets.displayCutout))
            .padding(horizontal = 16.dp, vertical = if (landscape) 6.dp else 12.dp),
        verticalArrangement = Arrangement.spacedBy(if (landscape) 6.dp else 12.dp),
    ) {
        StatusBar(
            conn,
            error,
            target = settings.name.ifBlank { settings.host },
            viaBridge = viaBridge,
            dark = dark,
            onToggleTheme = { vm.setThemeMode(if (dark) ThemeMode.Light else ThemeMode.Dark) },
            micActive = micActive,
            updateAvailable = update is UpdateState.Available || update is UpdateState.Downloading ||
                update is UpdateState.NeedsPermission,
            onUpdate = { showUpdate = true },
            onSettings = { showSettings = true },
        )

        val current = layout
        if (current != null) {
            // Launcher: las páginas de la rejilla (los avisos salen encima, a pantalla completa).
            LauncherPager(
                layout = current,
                grid = current.gridFor(landscape),
                widgets = widgets,
                uis = uis,
                icons = vm.icons,
                modifier = Modifier.weight(1f),
                onShortcut = { sc ->
                    if (sc.isPc) {
                        val sent = vm.client.runShortcut(sc.id)
                        Toast.makeText(
                            context,
                            if (sent) "Enviado al PC: ${sc.label}" else "Sin conexión con el PC",
                            Toast.LENGTH_SHORT,
                        ).show()
                    } else {
                        runPhoneShortcut(context, sc)
                    }
                },
            )
        } else {
            // Servidor sin launcher: lista vertical de widgets.
            LazyColumn(verticalArrangement = Arrangement.spacedBy(12.dp)) {
                items(widgets, key = { it.id }) { widget ->
                    uis[widget.id]?.let { WidgetContent(widget.id, it) }
                }
            }
        }
    }

    // Capas sobre el launcher, de abajo arriba: reloj de reposo, aviso grande y resplandor del borde.
    if (idle && !hasNotices) {
        IdleClock(screen, onWake = {
            touchAt = SystemClock.elapsedRealtime()
            idle = false
        })
    }
    NoticeOverlay(
        notices = notices,
        config = screen.notices,
        blurApplied = blurRadius > 0.dp,
        onAnswer = vm.client::answer,
        onDismiss = vm.client::dismiss,
    )
    notices.firstOrNull()?.let { newest ->
        if (screen.notices.glow) PulsingGlow(levelColor(newest.level))
    }
    }
    }
}

@Composable
private fun StatusBar(
    conn: Conn,
    error: String?,
    target: String,
    viaBridge: Boolean,
    dark: Boolean,
    onToggleTheme: () -> Unit,
    micActive: Boolean,
    updateAvailable: Boolean,
    onUpdate: () -> Unit,
    onSettings: () -> Unit,
) {
    val (color, label) = when (conn) {
        Conn.Connected -> levelColor("success") to "Conectado"
        Conn.Connecting -> levelColor("warning") to "Conectando…"
        Conn.AuthFailed -> levelColor("error") to "Token incorrecto"
        Conn.Disconnected -> levelColor("error") to "Sin conexión"
    }
    Row(
        Modifier
            .fillMaxWidth()
            .clip(RoundedCornerShape(16.dp))
            .background(MaterialTheme.colorScheme.surface)
            .padding(start = 12.dp, end = 2.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        // Una sola línea compacta: punto de estado, estado y nombre del PC (el error, si lo hay, va recortado).
        Box(Modifier.size(10.dp).background(color, CircleShape))
        Column(Modifier.weight(1f).padding(start = 8.dp)) {
            Text(
                (if (conn == Conn.Connected && target.isNotBlank()) "$label · $target" else label) +
                    if (conn == Conn.Connected && viaBridge) " · por el puente" else "",
                fontSize = 15.sp, fontWeight = FontWeight.SemiBold, maxLines = 1, overflow = TextOverflow.Ellipsis,
            )
            if (conn != Conn.Connected && !error.isNullOrBlank()) {
                Text(error, fontSize = 12.sp, color = MutedColor, maxLines = 1, overflow = TextOverflow.Ellipsis)
            }
        }
        // Indicador siempre visible mientras el micrófono del móvil está en uso.
        if (micActive) {
            Row(
                Modifier.padding(end = 4.dp).clip(RoundedCornerShape(10.dp))
                    .background(levelColor("error").copy(alpha = 0.18f)).padding(horizontal = 8.dp, vertical = 3.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                LucideIcon("mic", tint = levelColor("error"), size = 14.dp)
                Text("Micrófono activo", fontSize = 12.sp, fontWeight = FontWeight.SemiBold, modifier = Modifier.padding(start = 5.dp))
            }
        }
        if (updateAvailable) {
            TextButton(onClick = onUpdate) {
                LucideIcon("download", tint = MaterialTheme.colorScheme.primary, size = 16.dp)
                Text("Actualizar", color = MaterialTheme.colorScheme.primary, fontWeight = FontWeight.Bold, modifier = Modifier.padding(start = 5.dp))
            }
        }
        IconTap(if (dark) "sun" else "moon", if (dark) "Cambiar a tema claro" else "Cambiar a tema oscuro", onToggleTheme)
        IconTap("settings", "Ajustes", onSettings)
    }
}

@Composable
private fun SettingsDialog(
    initial: ServerSettings,
    themeMode: ThemeMode,
    onTheme: (ThemeMode) -> Unit,
    canDismiss: Boolean,
    onScan: () -> Unit,
    installedName: String,
    update: UpdateState,
    onCheckUpdate: () -> Unit,
    onShowUpdate: () -> Unit,
    onDismiss: () -> Unit,
    onSave: (ServerSettings) -> Unit,
) {
    var host by remember { mutableStateOf(initial.host) }
    var port by remember { mutableStateOf(initial.port.toString()) }
    var token by remember { mutableStateOf(initial.token) }
    var bridgeUrl by remember { mutableStateOf(initial.bridgeUrl) }
    var bridgeKey by remember { mutableStateOf(initial.bridgeKey) }
    val bridgeBlank = bridgeUrl.isBlank() && bridgeKey.isBlank()
    val bridgeOk = Endpoint.validBridge(bridgeUrl, bridgeKey)
    // Con la conexión ya hecha los datos manuales van plegados: el diálogo es solo un resumen y el QR.
    var manual by remember { mutableStateOf(!initial.isComplete) }

    AlertDialog(
        onDismissRequest = { if (canDismiss) onDismiss() },
        title = { Text("Conexión con el PC") },
        text = {
            Column(
                Modifier.verticalScroll(rememberScrollState()),
                verticalArrangement = Arrangement.spacedBy(6.dp),
            ) {
                if (initial.isComplete) {
                    val who = initial.name.ifBlank { initial.host }
                    Text(
                        if (initial.name.isNotBlank()) "$who · ${initial.host}:${initial.port}" else "$who:${initial.port}",
                        fontWeight = FontWeight.SemiBold,
                    )
                    if (initial.hasBridge) {
                        Text("Puente de internet: ${initial.bridgeUrl.removePrefix("https://")}", fontSize = 13.sp, color = MutedColor)
                    }
                    Text(
                        if (initial.id.isNotBlank()) "Si cambia la IP del PC, la app lo encuentra sola por su nombre."
                        else "Vuelve a escanear el QR para que la app siga al PC si cambia su IP.",
                        fontSize = 13.sp, color = MutedColor,
                    )
                }
                Button(onClick = onScan, modifier = Modifier.fillMaxWidth()) { IconLabel("qr-code", "Escanear QR del PC") }
                TextButton(onClick = { manual = !manual }) {
                    IconLabel("chevrons-up-down", if (manual) "Ocultar los datos a mano" else "Escribir los datos a mano", size = 14.sp)
                }
                if (manual) {
                    OutlinedTextField(host, { host = it.trim() }, label = { Text("Nombre o IP del PC") }, singleLine = true)
                    OutlinedTextField(port, { port = it.filter(Char::isDigit) }, label = { Text("Puerto") }, singleLine = true)
                    OutlinedTextField(token, { token = it }, label = { Text("Token") }, singleLine = true)
                    Text("Puente de internet (opcional)", fontWeight = FontWeight.Medium, modifier = Modifier.padding(top = 4.dp))
                    OutlinedTextField(
                        bridgeUrl, { bridgeUrl = it.trim() },
                        label = { Text("Dirección (https://…)") }, singleLine = true,
                        isError = !bridgeBlank && !bridgeOk,
                    )
                    OutlinedTextField(
                        bridgeKey, { bridgeKey = it.trim() },
                        label = { Text("Clave del puente") }, singleLine = true,
                        isError = !bridgeBlank && !bridgeOk,
                    )
                }
                Text("Tema", fontWeight = FontWeight.Medium, modifier = Modifier.padding(top = 4.dp))
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    ThemeMode.entries.forEach { mode ->
                        FilterChip(
                            selected = mode == themeMode,
                            onClick = { onTheme(mode) },
                            label = { Text(mode.label) },
                            leadingIcon = { LucideIcon(mode.icon, size = 16.dp) },
                        )
                    }
                }
                Text("Versión", fontWeight = FontWeight.Medium, modifier = Modifier.padding(top = 4.dp))
                val status = when (update) {
                    UpdateState.Checking -> "Buscando en el PC…"
                    UpdateState.UpToDate -> "Estás al día."
                    is UpdateState.Failed -> update.message
                    is UpdateState.Available -> "Hay una versión nueva: ${update.info.versionName}."
                    is UpdateState.Downloading, is UpdateState.NeedsPermission -> "Actualización en curso."
                    UpdateState.Idle -> ""
                }
                Text("Instalada: $installedName" + if (status.isNotEmpty()) " · $status" else "", fontSize = 13.sp)
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    TextButton(onClick = onCheckUpdate, enabled = update != UpdateState.Checking) {
                        IconLabel("refresh-cw", "Buscar actualizaciones", size = 14.sp)
                    }
                    if (update is UpdateState.Available) TextButton(onClick = onShowUpdate) { IconLabel("download", "Instalar…", size = 14.sp) }
                }
            }
        },
        confirmButton = {
            TextButton(
                enabled = (host.isNotBlank() || bridgeOk) && token.isNotBlank() && port.isNotBlank() && (bridgeBlank || bridgeOk),
                onClick = {
                    // Si se cambia el equipo a mano, el nombre y el id del anterior ya no valen.
                    val same = host.trim() == initial.host
                    onSave(
                        ServerSettings(
                            host, port.toIntOrNull() ?: 8765, token,
                            name = if (same) initial.name else "", id = if (same) initial.id else "",
                            bridgeUrl = if (bridgeOk) bridgeUrl.trim() else "", bridgeKey = if (bridgeOk) bridgeKey.trim() else "",
                        )
                    )
                },
            ) { Text("Conectar") }
        },
        dismissButton = {
            if (canDismiss) TextButton(onClick = onDismiss) { Text("Cancelar") }
        },
    )
}
