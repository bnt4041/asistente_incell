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
import org.json.JSONArray
import org.json.JSONObject
import java.util.concurrent.TimeUnit

const val PROTOCOL_VERSION = 1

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
class AssistantClient(private val appVersion: String, private val onSpeak: (String) -> Unit) {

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

    val state: StateFlow<Conn> = _state.asStateFlow()
    val lastError: StateFlow<String?> = _error.asStateFlow()
    val widgets: StateFlow<List<WidgetInfo>> = _widgets.asStateFlow()
    val uis: StateFlow<Map<String, JSONObject>> = _uis.asStateFlow()
    val notices: StateFlow<List<Notice>> = _notices.asStateFlow()

    /** Diseño del launcher (páginas + rejilla). `null` mientras el servidor no lo envíe: se usa la lista. */
    val layout: StateFlow<LauncherLayout?> = _layout.asStateFlow()

    fun connect(s: ServerSettings) {
        settings = s
        reconnectJob?.cancel()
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
                .put("features", JSONArray().put("layout"))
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

                "widget.state" -> {
                    val ui = msg.optJSONObject("ui") ?: return
                    _uis.update { it + (msg.optString("widget") to ui) }
                }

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
            _notices.update { list -> listOf(notice) + list.filterNot { it.id == notice.id } }
            if (msg.optBoolean("speak")) {
                onSpeak(listOf(notice.title, notice.body).filter { it.isNotBlank() }.joinToString(". "))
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
            _state.value = Conn.Disconnected
            _error.value = t.message
            scheduleReconnect(s)
        }
    }
}
