package dev.asistente.app

import android.annotation.SuppressLint
import android.media.AudioFormat
import android.media.AudioRecord
import android.media.MediaRecorder
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow

/**
 * Trocea un flujo de PCM en tramas de tamaño fijo (3200 bytes = 100 ms a 16 kHz, mono, 16 bits).
 * Lo que no completa una trama se guarda para la siguiente llamada. Sin dependencias de Android.
 */
class PcmFramer(private val frameBytes: Int = FRAME_BYTES) {
    private var pending = ByteArray(0)

    fun push(data: ByteArray, length: Int = data.size, emit: (ByteArray) -> Unit) {
        if (length <= 0) return
        var buf = if (pending.isEmpty()) data.copyOf(length) else pending + data.copyOf(length)
        var offset = 0
        while (buf.size - offset >= frameBytes) {
            emit(buf.copyOfRange(offset, offset + frameBytes))
            offset += frameBytes
        }
        pending = buf.copyOfRange(offset, buf.size)
    }

    /** Bytes que esperan a completar la siguiente trama. */
    val buffered: Int get() = pending.size

    fun reset() {
        pending = ByteArray(0)
    }

    companion object {
        const val FRAME_BYTES = 3200
    }
}

/**
 * Captura el micrófono del móvil y entrega tramas PCM16 mono al callback (que las manda al PC).
 * El permiso `RECORD_AUDIO` lo gestiona quien llama: aquí solo se captura.
 */
class MicStreamer(
    private val sendFrame: (ByteArray) -> Boolean,
    private val onStopped: () -> Unit = {},
) {
    private val _active = MutableStateFlow(false)
    val active: StateFlow<Boolean> = _active.asStateFlow()

    @Volatile private var record: AudioRecord? = null
    @Volatile private var thread: Thread? = null

    /** Empieza a capturar. `false` si el micrófono no se puede abrir. Sin efecto si ya estaba activo. */
    @SuppressLint("MissingPermission") // lo comprueba el llamador antes de empezar
    @Synchronized
    fun start(rate: Int): Boolean {
        if (_active.value) return true
        val minBuffer = AudioRecord.getMinBufferSize(rate, AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT)
        if (minBuffer <= 0) return false
        val rec = try {
            AudioRecord(
                MediaRecorder.AudioSource.MIC, rate, AudioFormat.CHANNEL_IN_MONO,
                AudioFormat.ENCODING_PCM_16BIT, maxOf(minBuffer, PcmFramer.FRAME_BYTES * 4),
            )
        } catch (e: Exception) {
            return false
        }
        if (rec.state != AudioRecord.STATE_INITIALIZED) {
            rec.release()
            return false
        }
        try {
            rec.startRecording()
        } catch (e: Exception) {
            rec.release()
            return false
        }
        record = rec
        _active.value = true
        thread = Thread({ pump(rec) }, "mic-streamer").apply { isDaemon = true; start() }
        return true
    }

    private fun pump(rec: AudioRecord) {
        val framer = PcmFramer()
        val buffer = ByteArray(PcmFramer.FRAME_BYTES)
        try {
            while (record === rec) {
                val n = try {
                    rec.read(buffer, 0, buffer.size)
                } catch (e: IllegalStateException) {
                    -1 // lo liberó `stop()` mientras se leía
                }
                if (n < 0) break // error del dispositivo o parada
                framer.push(buffer, n) { sendFrame(it) }
            }
        } finally {
            val wasCurrent = record === rec
            if (wasCurrent) {
                // Terminó solo (error): se libera y se avisa; si lo paró `stop()`, ya se encargó él.
                stopInternal(rec)
                onStopped()
            }
        }
    }

    @Synchronized
    private fun stopInternal(rec: AudioRecord) {
        if (record === rec) record = null
        runCatching { rec.stop() }
        runCatching { rec.release() }
        _active.value = false
    }

    /** Para la captura y libera el micrófono. Seguro llamarlo varias veces. */
    @Synchronized
    fun stop() {
        val rec = record ?: return
        record = null
        runCatching { rec.stop() }
        runCatching { rec.release() }
        _active.value = false
        thread = null
    }
}
