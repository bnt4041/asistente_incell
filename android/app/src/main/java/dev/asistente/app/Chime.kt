package dev.asistente.app

import android.media.AudioAttributes
import android.media.AudioFormat
import android.media.AudioTrack
import android.os.Handler
import android.os.Looper
import kotlin.math.PI
import kotlin.math.abs
import kotlin.math.exp
import kotlin.math.roundToInt
import kotlin.math.sin

/** Sonidos de aviso que ofrece el servidor (`notices.chime`). */
val CHIME_KINDS = listOf("off", "bell", "soft", "alert")
const val DEFAULT_CHIME = "bell"
const val CHIME_RATE = 44100

/** Valor de `notices.chime` -> uno válido (lo que falte o venga mal es el timbre por omisión). */
fun parseChime(value: Any?): String = (value as? String)?.takeIf { it in CHIME_KINDS } ?: DEFAULT_CHIME

/** Milisegundos que hay que esperar tras el timbre para que la voz no se pise con él. */
fun chimeLeadMillis(kind: String): Long = when (kind) {
    "bell", "soft" -> 900L
    "alert" -> 600L
    else -> 0L
}

/**
 * Sonido sintetizado (PCM 16 bit mono) de cada timbre; vacío para «off» o un nombre desconocido.
 * - bell: dos notas (880 Hz y 1318,5 Hz a los 0,18 s) con un parcial inarmónico ×2,76.
 * - soft: una nota de 660 Hz que se apaga despacio.
 * - alert: tres pitidos de 1000 Hz.
 */
fun chimeSamples(kind: String, rate: Int = CHIME_RATE): ShortArray = when (kind) {
    "bell" -> {
        val out = DoubleArray((0.18 * rate).roundToInt() + (0.6 * rate).roundToInt())
        addNote(out, rate, start = 0.0, freq = 880.0, seconds = 0.6, decay = 5.0, partial = 0.3)
        addNote(out, rate, start = 0.18, freq = 1318.5, seconds = 0.6, decay = 5.0, partial = 0.3)
        toPcm(out, peak = 0.6)
    }

    "soft" -> {
        val out = DoubleArray((0.8 * rate).roundToInt())
        addNote(out, rate, start = 0.0, freq = 660.0, seconds = 0.8, decay = 4.0, partial = 0.0)
        toPcm(out, peak = 0.5)
    }

    "alert" -> {
        val beep = (0.12 * rate).roundToInt()
        val gap = (0.1 * rate).roundToInt()
        val out = DoubleArray(beep * 3 + gap * 2)
        val ramp = (0.008 * rate).roundToInt()
        for (n in 0 until 3) {
            val from = n * (beep + gap)
            for (i in 0 until beep) {
                val edge = minOf(i, beep - 1 - i).toDouble() / ramp
                out[from + i] = sin(2 * PI * 1000.0 * i / rate) * minOf(1.0, edge)
            }
        }
        toPcm(out, peak = 0.6)
    }

    else -> ShortArray(0)
}

/** Suma una nota con ataque de 5 ms y caída exponencial `exp(-decay·t/seconds)`. */
private fun addNote(out: DoubleArray, rate: Int, start: Double, freq: Double, seconds: Double, decay: Double, partial: Double) {
    val from = (start * rate).roundToInt()
    val count = (seconds * rate).roundToInt()
    val attack = 0.005 * rate
    for (i in 0 until count) {
        val index = from + i
        if (index >= out.size) break
        val t = i.toDouble() / rate
        val envelope = minOf(1.0, i / attack) * exp(-decay * t / seconds)
        val tone = sin(2 * PI * freq * t) + partial * sin(2 * PI * freq * 2.76 * t)
        out[index] += tone * envelope
    }
}

/** Normaliza para que el pico sea `peak` del fondo de escala (sin saturar). */
private fun toPcm(samples: DoubleArray, peak: Double): ShortArray {
    val max = samples.maxOfOrNull { abs(it) } ?: 0.0
    if (max == 0.0) return ShortArray(samples.size)
    val gain = peak * Short.MAX_VALUE / max
    return ShortArray(samples.size) { (samples[it] * gain).roundToInt().toShort() }
}

/** Reproduce los timbres con `AudioTrack` (uso «notificación»). Nunca lanza: sin audio, no suena y ya. */
class ChimePlayer {
    private val handler = Handler(Looper.getMainLooper())
    private val live = mutableSetOf<AudioTrack>()

    fun play(kind: String) {
        val samples = chimeSamples(kind)
        if (samples.isEmpty()) return
        try {
            val bytes = samples.size * 2
            val track = AudioTrack.Builder()
                .setAudioAttributes(
                    AudioAttributes.Builder()
                        .setUsage(AudioAttributes.USAGE_NOTIFICATION)
                        .setContentType(AudioAttributes.CONTENT_TYPE_SONIFICATION)
                        .build(),
                )
                .setAudioFormat(
                    AudioFormat.Builder()
                        .setEncoding(AudioFormat.ENCODING_PCM_16BIT)
                        .setSampleRate(CHIME_RATE)
                        .setChannelMask(AudioFormat.CHANNEL_OUT_MONO)
                        .build(),
                )
                .setTransferMode(AudioTrack.MODE_STATIC)
                .setBufferSizeInBytes(bytes)
                .build()
            track.write(samples, 0, samples.size)
            live.add(track)
            track.play()
            // Se libera cuando acaba de sonar (más un margen).
            handler.postDelayed({ release(track) }, samples.size * 1000L / CHIME_RATE + 400)
        } catch (_: Exception) {
            // Sin AudioTrack (dispositivo ocupado, política de audio…): el aviso se ve igual.
        }
    }

    private fun release(track: AudioTrack) {
        if (live.remove(track)) {
            try {
                track.release()
            } catch (_: Exception) {
            }
        }
    }

    fun shutdown() {
        handler.removeCallbacksAndMessages(null)
        live.toList().forEach { release(it) }
    }
}
