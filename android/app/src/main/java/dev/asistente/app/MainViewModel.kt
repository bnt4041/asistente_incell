package dev.asistente.app

import android.Manifest
import android.app.Application
import android.content.Context
import android.content.pm.PackageManager
import android.net.ConnectivityManager
import android.net.Network
import android.net.NetworkCapabilities
import android.net.Uri
import android.os.SystemClock
import android.speech.tts.TextToSpeech
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Job
import kotlinx.coroutines.launch
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import java.util.Locale

class MainViewModel(app: Application) : AndroidViewModel(app) {

    private val prefs = app.getSharedPreferences("asistente", Context.MODE_PRIVATE)
    private var tts: TextToSpeech? = null
    private var ttsReady = false
    private val chimePlayer = ChimePlayer()

    private val pc = PcHttp(app)

    private val discovery = LanDiscovery(app)

    val client = AssistantClient(
        appVersion = pc.installed().second,
        onSpeak = ::speak,
        onChime = chimePlayer::play,
        resolver = discovery::find,
        onHostFound = ::rememberHost,
    )

    private val _settings = MutableStateFlow(
        ServerSettings(
            host = prefs.getString("host", "").orEmpty(),
            port = prefs.getInt("port", 8765),
            token = prefs.getString("token", "").orEmpty(),
            name = prefs.getString("name", "").orEmpty(),
            id = prefs.getString("server_id", "").orEmpty(),
            bridgeUrl = prefs.getString("bridge_url", "").orEmpty(),
            bridgeKey = prefs.getString("bridge_key", "").orEmpty(),
        )
    )
    val settings: StateFlow<ServerSettings> = _settings.asStateFlow()

    // --- Micrófono del móvil: el PC lo pide (p. ej. el Traductor) y la app envía el audio por el WebSocket ---
    private val mic = MicStreamer(sendFrame = client::sendAudio, onStopped = {
        micWanted = false
        client.sendMicState(false, "unavailable")
    })

    /** `true` mientras se está grabando: la app lo muestra siempre en la barra de estado. */
    val micActive: StateFlow<Boolean> = mic.active

    // La app debe pedir el permiso de micrófono a la persona (lo hace la pantalla).
    private val _micPermissionNeeded = MutableStateFlow(false)
    val micPermissionNeeded: StateFlow<Boolean> = _micPermissionNeeded.asStateFlow()

    @Volatile private var micWanted = false
    @Volatile private var micRate = MicCommand.DEFAULT_RATE

    private fun hasMicPermission() =
        getApplication<Application>().checkSelfPermission(Manifest.permission.RECORD_AUDIO) ==
            PackageManager.PERMISSION_GRANTED

    private fun onMicCommand(cmd: MicCommand) {
        if (!cmd.on) {
            micWanted = false
            _micPermissionNeeded.value = false
            mic.stop()
            return
        }
        micWanted = true
        micRate = cmd.rate
        if (hasMicPermission()) startMic() else _micPermissionNeeded.value = true
    }

    private fun startMic() {
        val ok = mic.start(micRate)
        if (!ok) micWanted = false
        client.sendMicState(ok, if (ok) null else "unavailable")
    }

    /** Resultado del diálogo de permiso de micrófono. */
    fun onMicPermissionResult(granted: Boolean) {
        _micPermissionNeeded.value = false
        when {
            !micWanted -> Unit
            granted -> startMic()
            else -> {
                micWanted = false
                client.sendMicState(false, "denied")
            }
        }
    }

    /** La app deja de estar a la vista: el micrófono no se queda abierto en segundo plano. */
    fun onAppStopped() {
        if (micWanted || mic.active.value) {
            micWanted = false
            _micPermissionNeeded.value = false
            mic.stop()
            client.sendMicState(false, "unavailable")
        }
    }

    /** Iconos originales de los atajos (apps del móvil y logos que extrae el PC). */
    val icons = IconLoader(app, settings) { client.activeHost }

    private val _themeMode = MutableStateFlow(ThemeMode.fromKey(prefs.getString("theme", null)))
    val themeMode: StateFlow<ThemeMode> = _themeMode.asStateFlow()

    fun setThemeMode(mode: ThemeMode) {
        prefs.edit().putString("theme", mode.key).apply()
        _themeMode.value = mode
    }

    // Vinculación recibida por enlace, a la espera de que la persona la confirme.
    private val _pendingPairing = MutableStateFlow<ServerSettings?>(null)
    val pendingPairing: StateFlow<ServerSettings?> = _pendingPairing.asStateFlow()

    fun offerPairing(uri: Uri?) {
        if (uri == null || uri.scheme != "asistente" || uri.host != "pair") return
        _pendingPairing.value = PairingLink.parse(
            uri.getQueryParameter("host"),
            uri.getQueryParameter("port"),
            uri.getQueryParameter("token"),
            uri.getQueryParameter("name"),
            uri.getQueryParameter("id"),
            uri.getQueryParameter("bridge"),
            uri.getQueryParameter("bk"),
        )
    }

    fun confirmPairing() {
        _pendingPairing.value?.let { save(it) }
        _pendingPairing.value = null
    }

    fun dismissPairing() {
        _pendingPairing.value = null
    }

    // --- Mensajes breves para la persona (errores del lector de QR, etc.) ---------------------
    private val _message = MutableStateFlow<String?>(null)
    val message: StateFlow<String?> = _message.asStateFlow()
    fun clearMessage() { _message.value = null }

    /** Texto leído de un QR: o trae los datos, o es la página de vinculación del PC (se canjea el código). */
    fun handleScan(text: String?) {
        when (val target = PairingQr.parse(text)) {
            null -> _message.value = "Ese QR no es de Asistente. Usa el que muestra el panel del PC."
            is QrTarget.Direct -> _pendingPairing.value = target.settings
            is QrTarget.Bridge -> _pendingPairing.value = _settings.value.copy(
                bridgeUrl = target.url, bridgeKey = target.key,
            ).let {
                // La clave de la cuenta es también el token del PC: el QR de la zona personal no lleva otro.
                if (target.token.isEmpty()) it.copy(token = target.key)
                else it.copy(token = target.token, port = target.port, name = target.name, id = target.id)
            }
            is QrTarget.Exchange -> viewModelScope.launch {
                try {
                    _pendingPairing.value = pc.exchange(target)
                } catch (e: PcError) {
                    _message.value = e.message
                }
            }
        }
    }

    // --- Actualización de la propia app desde el PC -------------------------------------------
    private val _update = MutableStateFlow<UpdateState>(UpdateState.Idle)
    val update: StateFlow<UpdateState> = _update.asStateFlow()
    private var updateJob: Job? = null
    private var lastCheck = 0L

    val installedVersion: Pair<Long, String> get() = pc.installed()

    /** Cómo se llega al PC ahora mismo (red local o puente), para las peticiones HTTP sueltas. */
    private fun via(s: ServerSettings) = Endpoint.viaFor(s, client.activeHost)

    /**
     * Pregunta al PC si ofrece una versión más nueva. `silent`: comprobación automática (no
     * molesta si falla ni repite antes de 30 minutos).
     */
    fun checkForUpdate(silent: Boolean) {
        val s = _settings.value
        if (!s.isComplete || _update.value is UpdateState.Checking || _update.value is UpdateState.Downloading) return
        val now = SystemClock.elapsedRealtime()
        if (silent && lastCheck != 0L && now - lastCheck < 30 * 60_000L) return
        lastCheck = now
        if (!silent) _update.value = UpdateState.Checking
        updateJob = viewModelScope.launch {
            try {
                val offered = pc.latest(s, via(s))
                _update.value = when {
                    offered != null && AppUpdate.isNewer(installedVersion.first, offered) -> UpdateState.Available(offered)
                    else -> if (silent) UpdateState.Idle else UpdateState.UpToDate
                }
            } catch (e: PcError) {
                _update.value = if (silent) UpdateState.Idle else UpdateState.Failed(e.message.orEmpty())
            }
        }
    }

    fun downloadAndInstall() {
        val offered = (_update.value as? UpdateState.Available)?.info ?: return
        val s = _settings.value
        updateJob = viewModelScope.launch {
            _update.value = UpdateState.Downloading(offered, 0)
            try {
                val file = pc.download(s, offered, via(s)) { done, _ ->
                    _update.value = UpdateState.Downloading(offered, done)
                }
                _update.value = when (pc.install(file)) {
                    InstallResult.Started -> UpdateState.Available(offered) // si cancela el instalador, puede reintentar
                    InstallResult.NeedsPermission -> UpdateState.NeedsPermission(offered)
                }
            } catch (e: PcError) {
                _update.value = UpdateState.Failed(e.message.orEmpty())
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                _update.value = UpdateState.Failed("No se pudo instalar: ${e.message ?: e.javaClass.simpleName}")
            }
        }
    }

    /** Tras conceder el permiso de instalar, vuelve a ofrecer la actualización. */
    fun retryUpdate() {
        val offered = when (val u = _update.value) {
            is UpdateState.NeedsPermission -> u.info
            else -> return
        }
        _update.value = UpdateState.Available(offered)
        downloadAndInstall()
    }

    fun cancelDownload() {
        updateJob?.cancel()
        (_update.value as? UpdateState.Downloading)?.let { _update.value = UpdateState.Available(it.info) }
    }

    fun dismissUpdate() {
        if (_update.value !is UpdateState.Downloading) _update.value = UpdateState.Idle
    }

    // Cambios de red: sin Wi-Fi se pasa al puente al instante y, al volver, a la red local.
    private val netCallback = object : ConnectivityManager.NetworkCallback() {
        override fun onCapabilitiesChanged(network: Network, caps: NetworkCapabilities) {
            client.networkChanged(
                caps.hasTransport(NetworkCapabilities.TRANSPORT_WIFI) ||
                    caps.hasTransport(NetworkCapabilities.TRANSPORT_ETHERNET)
            )
        }

        override fun onLost(network: Network) = client.networkChanged(false)
    }

    init {
        runCatching {
            app.getSystemService(ConnectivityManager::class.java).registerDefaultNetworkCallback(netCallback)
        }
        client.onMicCommand = ::onMicCommand
        tts = TextToSpeech(app) { status ->
            if (status == TextToSpeech.SUCCESS) {
                tts?.language = Locale("es", "ES")
                ttsReady = true
            }
        }
        if (_settings.value.isComplete) {
            client.connect(_settings.value)
            checkForUpdate(silent = true)
        }
    }

    /** Se llegó al PC por otra dirección (cambió su IP): se guarda para empezar por ella la próxima vez. */
    private fun rememberHost(host: String) {
        if (host.isBlank() || host == _settings.value.host) return
        prefs.edit().putString("host", host).apply()
        _settings.value = _settings.value.copy(host = host)
    }

    // MVP: el token se guarda en SharedPreferences. El emparejamiento por QR lo moverá al Keystore.
    fun save(s: ServerSettings) {
        prefs.edit()
            .putString("host", s.host.trim())
            .putInt("port", s.port)
            .putString("token", s.token.trim())
            .putString("name", s.name)
            .putString("server_id", s.id)
            .putString("bridge_url", s.bridgeUrl.trim())
            .putString("bridge_key", s.bridgeKey.trim())
            .apply()
        _settings.value = s.copy(host = s.host.trim(), token = s.token.trim(), bridgeUrl = s.bridgeUrl.trim(), bridgeKey = s.bridgeKey.trim())
        client.connect(_settings.value)
        lastCheck = 0L
        checkForUpdate(silent = true)
    }

    private fun speak(text: String) {
        if (ttsReady && text.isNotBlank()) {
            tts?.speak(text, TextToSpeech.QUEUE_ADD, null, "notice")
        }
    }

    override fun onCleared() {
        runCatching { getApplication<Application>().getSystemService(ConnectivityManager::class.java).unregisterNetworkCallback(netCallback) }
        mic.stop()
        client.close()
        tts?.shutdown()
        chimePlayer.shutdown()
    }
}
