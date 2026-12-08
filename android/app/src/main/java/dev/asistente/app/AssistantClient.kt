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

data class ServerSettings(val host: String = "", val port: Int = 8765, val token: String = "") {
    val isComplete get() = host.isNotBlank() && token.isNotBlank()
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
) {

    private val http = OkHttpClient.Builder()
        .pingInterval(20, TimeUnit.SECONDS)
        .build()
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Default)

    private var socket: WebSocket? = null
    private var reconnectJob: Job? = null
    private var settings: ServerSettings? = null

    private val _state = MutableStateFlow(Conn.Disconnected)
    private val _error = MutableStateFlow<String?>(null)
    private val _widgets = MutableStateFlow<List<WidgetInfo>>(emptyList())
    private val _uis = MutableStateFlow<Map<String, JSONObject>>(emptyMap())
    private val _notices = MutableStateFlow<List<Notice>>(emptyList())
    private val _layout = MutableStateFlow<LauncherLayout?>(null)
    private val _screen = MutableStateFlow(ScreenConfig())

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
        val request = Request.Builder().url("ws://${s.host}:${s.port}/ws").build()
        socket = http.newWebSocket(request, Listener(s))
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
            delay(3_000)
            if (settings == s) open(s)
        }
    }

    private inner class Listener(private val s: ServerSettings) : WebSocketListener() {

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
                    if (msg.optString("t") == "welcome") _state.value = Conn.Connected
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
            when (code) {
                4401 -> {
                    _state.value = Conn.AuthFailed
                    _error.value = "Token incorrecto"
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
            _state.value = Conn.Disconnected
            _error.value = t.message
            scheduleReconnect(s)
        }
    }
}
