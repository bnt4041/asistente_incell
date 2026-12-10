package dev.asistente.app

import android.os.Build
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.Response
import okhttp3.WebSocket
import okhttp3.WebSocketListener
import okio.ByteString
import org.json.JSONObject
import java.util.concurrent.TimeUnit

const val PROTOCOL_VERSION = 1

/** Si ya hay tanto audio sin enviar (bytes), se descartan tramas nuevas. ~1 MB ≈ 30 s a 16 kHz. */
private const val MAX_AUDIO_QUEUE = 1_000_000L

/**
 * Datos de conexión con el PC. `host` es la última dirección que funcionó (normalmente una IP); `name` es el
 * nombre del equipo y `id` el identificador estable del servidor: con ellos la app sigue encontrando al PC
 * aunque su IP cambie.
 */
data class ServerSettings(
    val host: String = "",
    val port: Int = 8765,
    val token: String = "",
    val name: String = "",
    val id: String = "",
    /** Puente de internet (opcional): `https://dominio` y su clave. Se prueba cuando la red local no responde. */
    val bridgeUrl: String = "",
    val bridgeKey: String = "",
) {
    val hasBridge get() = Endpoint.validBridge(bridgeUrl, bridgeKey)
    val isComplete get() = (host.isNotBlank() || hasBridge) && token.isNotBlank()
}

enum class Conn { Disconnected, Connecting, Connected, AuthFailed }

data class WidgetInfo(val id: String, val title: String, val size: String)
data class NoticeAction(val id: String, val label: String)
data class Notice(
    val id: String,
    val level: String,
    val title: String,
    val body: String,
    val actions: List<NoticeAction>,
)

/**
 * Cliente del protocolo v1 (JSON sobre WebSocket). Reconecta solo, salvo si el token es incorrecto.
 * Los callbacks de OkHttp llegan en hilos de fondo: todo el estado se expone con StateFlow.
 */
class AssistantClient(
    private val appVersion: String,
    private val onSpeak: (String) -> Unit,
    private val onChime: (String) -> Unit = {},
    /** Busca el PC en la red por su `id` y devuelve su IP actual (cuando la dirección guardada ya no responde). */
    private val resolver: (suspend (String) -> String?)? = null,
    /** Avisa de que se llegó al PC por una dirección distinta de la guardada, para guardarla. */
    private val onHostFound: (String) -> Unit = {},
) {

    private val http = OkHttpClient.Builder()
        .pingInterval(20, TimeUnit.SECONDS)
        .connectTimeout(5, TimeUnit.SECONDS) // una IP obsoleta no debe retener 10 s cada intento
        .build()
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Default)

    private var socket: WebSocket? = null
    private var reconnectJob: Job? = null
    private var settings: ServerSettings? = null

    // Qué dirección probar: la que funcionó (o encontró la búsqueda) va primera; el resto se alterna.
    @Volatile private var preferred: String? = null
    @Volatile private var rotation = 0
    @Volatile private var failures = 0
    @Volatile private var forceBridge = false // sin Wi-Fi/Ethernet: el PC solo se alcanza por el puente

    private val _state = MutableStateFlow(Conn.Disconnected)
    private val _error = MutableStateFlow<String?>(null)
    private val _widgets = MutableStateFlow<List<WidgetInfo>>(emptyList())
    private val _uis = MutableStateFlow<Map<String, JSONObject>>(emptyMap())
    private val _notices = MutableStateFlow<List<Notice>>(emptyList())
    private val _layout = MutableStateFlow<LauncherLayout?>(null)
    private val _screen = MutableStateFlow(ScreenConfig())
    private val _viaBridge = MutableStateFlow(false)

    /** `true` mientras la conexión va por el puente de internet y no por la red local. */
    val viaBridge: StateFlow<Boolean> = _viaBridge.asStateFlow()

    /** Vía de la conexión actual (IP, nombre o [Endpoint.BRIDGE]); `null` si no hay conexión hecha. */
    @Volatile var activeHost: String? = null
        private set

    /** Aspecto del móvil (reloj en reposo, avisos) y elementos del reposo; valores por omisión hasta que el servidor los envíe. */
    val screen: StateFlow<ScreenConfig> = _screen.asStateFlow()

    val state: StateFlow<Conn> = _state.asStateFlow()
    val lastError: StateFlow<String?> = _error.asStateFlow()
    val widgets: StateFlow<List<WidgetInfo>> = _widgets.asStateFlow()
    val uis: StateFlow<Map<String, JSONObject>> = _uis.asStateFlow()
    val notices: StateFlow<List<Notice>> = _notices.asStateFlow()

    /** Diseño del launcher (páginas + rejilla). `null` mientras el servidor no lo envíe: se usa la lista. */
    val layout: StateFlow<LauncherLayout?> = _layout.asStateFlow()

    /** Orden del PC de empezar/parar el micrófono (llega en un hilo de fondo). Al cortarse el socket se envía "parar". */
    @Volatile var onMicCommand: ((MicCommand) -> Unit)? = null

    /** Pulsación de un botón de un widget. `false` si no hay conexión. */
    fun widgetAction(widget: String, action: String, payload: JSONObject?): Boolean =
        socket?.send(ClientMessages.action(widget, action, payload)) ?: false

    /** Trama de audio del micrófono. Se descarta si la cola de envío ya va muy cargada (mejor perder audio que acumular retraso). */
    fun sendAudio(frame: ByteArray): Boolean {
        val s = socket ?: return false
        if (s.queueSize() > MAX_AUDIO_QUEUE) return false
        return s.send(ByteString.of(*frame))
    }

    fun sendMicState(ok: Boolean, reason: String? = null) {
        socket?.send(ClientMessages.micState(ok, reason))
    }

    private fun stopMic() = onMicCommand?.invoke(MicCommand(on = false, rate = MicCommand.DEFAULT_RATE))

    fun connect(s: ServerSettings) {
        settings = s
        preferred = null
        activeHost = null
        _viaBridge.value = false
        rotation = 0
        failures = 0
        reconnectJob?.cancel()
        stopMic()
        socket?.close(1000, null)
        socket = null
        if (!s.isComplete) {
            _state.value = Conn.Disconnected
            return
        }
        open(s)
    }

    private fun open(s: ServerSettings) {
        _state.value = Conn.Connecting
        _error.value = null
        val host = nextHost(s)
        val request = Request.Builder().url(Endpoint.wsUrl(s, host))
            .apply { if (Endpoint.isBridge(host)) header(Endpoint.KEY_HEADER, s.bridgeKey.trim()) }
            .build()
        socket = http.newWebSocket(request, Listener(s, host))
    }

    /**
     * Destino del próximo intento. Con puente configurado, tras un fallo local se salta al puente enseguida
     * (en vez de agotar IP, nombre y `.local`); cada tres fallos se vuelve a probar la red local.
     */
    private fun nextHost(s: ServerSettings): String {
        if (forceBridge && s.hasBridge) return Endpoint.BRIDGE
        if (s.hasBridge && failures >= 1 && failures % 3 != 0) return Endpoint.BRIDGE
        val lan = HostPlan.pick(s, rotation, preferred)
        // La rotación no debe caer en el puente por su cuenta: eso lo decide la regla de arriba.
        return if (Endpoint.isBridge(lan) && HostPlan.candidates(s).size > 1) HostPlan.pick(s, 0, preferred) else lan
    }

    /**
     * La red del móvil ha cambiado (`lan` = Wi-Fi o Ethernet). Sin red local se va directo al puente sin esperar a
     * que caduque el socket viejo; al volver a una red local se reconecta por ella.
     */
    fun networkChanged(lan: Boolean) {
        val s = settings ?: return
        if (!s.isComplete) return
        val bridgeNow = _viaBridge.value
        val connected = _state.value == Conn.Connected
        forceBridge = !lan
        if (connected && lan != bridgeNow) return // ya va por la vía adecuada
        reconnectJob?.cancel()
        socket?.cancel()
        socket = null
        stopMic()
        failures = 0
        rotation = 0
        open(s)
    }

    fun answer(notice: Notice, action: NoticeAction) {
        socket?.send(
            JSONObject().put("t", "action").put("id", notice.id).put("action", action.id).toString()
        )
        removeNotice(notice.id)
    }

    fun dismiss(notice: Notice) = removeNotice(notice.id)

    /** Pide al PC que ejecute uno de sus atajos. Solo se envía el id: el PC decide qué ejecutar. */
    fun runShortcut(id: String): Boolean =
        socket?.send(
            JSONObject()
                .put("t", "action")
                .put("widget", "shortcuts")
                .put("action", "run")
                .put("payload", JSONObject().put("id", id))
                .toString()
        ) ?: false

    fun close() {
        reconnectJob?.cancel()
        socket?.close(1000, null)
        scope.coroutineContext[Job]?.cancel()
    }

    private fun removeNotice(id: String) = _notices.update { list -> list.filterNot { it.id == id } }

    private fun scheduleReconnect(s: ServerSettings) {
        reconnectJob?.cancel()
        reconnectJob = scope.launch {
            delay(if (s.hasBridge && failures >= 0) 1_000 else 3_000)
            if (settings != s) return@launch
            failures++
            rotation++
            // Tras varios fallos seguidos (y luego cada tres) se busca el PC por la red por si ha cambiado de IP.
            val lookup = resolver
            if (lookup != null && s.id.isNotBlank() && failures >= 2 && failures % 3 == 2) {
                val ip = runCatching { lookup(s.id) }.getOrNull()
                if (!ip.isNullOrBlank()) {
                    preferred = ip
                    rotation = 0
                }
            }
            if (settings == s) open(s)
        }
    }

    private inner class Listener(private val s: ServerSettings, private val host: String) : WebSocketListener() {

        override fun onOpen(webSocket: WebSocket, response: Response) {
            val hello = JSONObject()
                .put("t", "hello")
                .put("protocol", PROTOCOL_VERSION)
                .put("token", s.token)
                // Capacidades opcionales: este cliente sabe pintar el launcher con páginas y rejilla.
                .put("features", ClientMessages.features())
                .put(
                    "device",
                    JSONObject()
                        .put("name", Build.MODEL)
                        .put("model", Build.MODEL)
                        .put("app_version", appVersion)
                )
            webSocket.send(hello.toString())
        }

        override fun onMessage(webSocket: WebSocket, text: String) {
            val msg = runCatching { JSONObject(text) }.getOrNull() ?: return
            when (msg.optString("t")) {
                // `widgets` llega cuando un plugin se activa o desactiva desde el panel.
                "welcome", "widgets" -> {
                    val list = msg.optJSONArray("widgets")
                    _widgets.value = (0 until (list?.length() ?: 0)).mapNotNull { i ->
                        list?.optJSONObject(i)?.let {
                            WidgetInfo(it.optString("id"), it.optString("title"), it.optString("size", "m"))
                        }
                    }
                    if (msg.optString("t") == "welcome") {
                        failures = 0
                        preferred = host // la próxima vez se empieza por la que ha funcionado
                        rotation = 0
                        activeHost = host
                        _viaBridge.value = Endpoint.isBridge(host)
                        if (!Endpoint.isBridge(host) && host != s.host) onHostFound(host)
                        _state.value = Conn.Connected
                    }
                }

                "layout" -> LayoutParser.parse(msg)?.let { _layout.value = it }
                "screen" -> _screen.value = ScreenConfig.parse(msg)

                "widget.state" -> {
                    val ui = msg.optJSONObject("ui") ?: return
                    _uis.update { it + (msg.optString("widget") to ui) }
                }

                "mic" -> onMicCommand?.invoke(MicCommand.parse(msg))
                "notify" -> handleNotify(msg)
                "notify.clear" -> removeNotice(msg.optString("id"))
                "error" -> _error.value = msg.str("message")
            }
        }

        private fun handleNotify(msg: JSONObject) {
            val actions = msg.nodes("actions").map { NoticeAction(it.optString("id"), it.optString("label")) }
            val notice = Notice(
                id = msg.optString("id"),
                level = msg.optString("level", "info"),
                title = msg.optString("title"),
                body = msg.str("body").orEmpty(),
                actions = actions,
            )
            // El timbre suena una vez por aviso: una actualización del mismo id no vuelve a sonar.
            val isNew = _notices.value.none { it.id == notice.id }
            _notices.update { list -> listOf(notice) + list.filterNot { it.id == notice.id } }
            val chime = if (isNew) _screen.value.notices.chime else "off"
            if (chime != "off") onChime(chime)
            if (msg.optBoolean("speak")) {
                val text = listOf(notice.title, notice.body).filter { it.isNotBlank() }.joinToString(". ")
                val lead = chimeLeadMillis(chime)
                // La voz empieza cuando acaba el timbre (sin bloquear ningún hilo).
                if (lead > 0) scope.launch { delay(lead); onSpeak(text) } else onSpeak(text)
            }
            // Los avisos sin botones se retiran solos; los que esperan respuesta, cuando vence el servidor.
            if (actions.isEmpty()) {
                scope.launch {
                    delay(15_000)
                    removeNotice(notice.id)
                }
            }
        }

        override fun onClosing(webSocket: WebSocket, code: Int, reason: String) {
            webSocket.close(1000, null)
        }

        override fun onClosed(webSocket: WebSocket, code: Int, reason: String) {
            stopMic()
            _viaBridge.value = false
            when (code) {
                4401 -> {
                    _state.value = Conn.AuthFailed
                    _error.value = if (Endpoint.isBridge(host)) "El puente no acepta la clave" else "Token incorrecto"
                }

                4503, 4504, 4429 -> {
                    _state.value = Conn.Disconnected
                    _error.value = when (code) {
                        4503 -> "El PC no está conectado al puente"
                        4504 -> "El PC no respondió por el puente"
                        else -> "Puente bloqueado o límite de uso diario superado"
                    }
                    scheduleReconnect(s)
                }

                4426 -> {
                    _state.value = Conn.Disconnected
                    _error.value = "Versión de protocolo incompatible"
                }

                else -> {
                    _state.value = Conn.Disconnected
                    scheduleReconnect(s)
                }
            }
        }

        override fun onFailure(webSocket: WebSocket, t: Throwable, response: Response?) {
            stopMic()
            _viaBridge.value = false
            _state.value = Conn.Disconnected
            _error.value = t.message
            scheduleReconnect(s)
        }
    }
}
