"""Audio para las APPs: captura del sonido del PC, del micrófono del PC y del micrófono del móvil.

Todo sale como PCM 16 kHz mono, que es lo que espera el reconocimiento de voz. El corte en frases
(`Segmenter`) usa un detector de voz por energía: simple, sin modelos y suficiente para dividir
una conversación en trozos que Whisper pueda transcribir de uno en uno.

`numpy` y `soundcard` se importan solo cuando se usan: el servidor arranca sin ellos.
"""

from __future__ import annotations

import asyncio
import contextlib
import threading
import time
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass
from typing import Any

RATE = 16000
BLOCK_SECONDS = 0.1

SOURCES = ("pc", "mic", "phone")


class AudioUnavailable(Exception):
    """No se puede capturar audio (falta la librería, el dispositivo o el móvil)."""


@dataclass(frozen=True)
class Utterance:
    """Un trozo de voz entre dos silencios."""

    pcm: bytes  # PCM 16-bit little endian, 16 kHz, mono
    seconds: float
    source: str
    ended_at: float  # time.time()


def _np() -> Any:
    try:
        import numpy as np
    except ImportError as exc:  # pragma: no cover - depende de la instalación
        raise AudioUnavailable("Falta la librería numpy (instala el extra «voice»).") from exc
    return np


def to_mono_16k(samples: Any, rate: int) -> Any:
    """Convierte muestras float32 (n,) o (n, canales) a mono 16 kHz."""
    np = _np()
    data = np.asarray(samples, dtype=np.float32)
    if data.ndim == 2:
        data = data.mean(axis=1)
    if rate == RATE or data.size == 0:
        return data
    if rate % RATE == 0:  # 48000 → 16000: media de cada grupo (filtro de caja)
        factor = rate // RATE
        usable = (data.size // factor) * factor
        return data[:usable].reshape(-1, factor).mean(axis=1)
    # Frecuencias raras (44100…): suavizado ligero e interpolación lineal.
    width = max(1, round(rate / RATE))
    if width > 1:
        data = np.convolve(data, np.ones(width, dtype=np.float32) / width, mode="same")
    n_out = int(data.size * RATE / rate)
    return np.interp(np.linspace(0, data.size - 1, n_out), np.arange(data.size), data).astype(np.float32)


def float_to_pcm16(samples: Any) -> bytes:
    np = _np()
    return (np.clip(samples, -1.0, 1.0) * 32767.0).astype("<i2").tobytes()


def pcm16_to_float(pcm: bytes) -> Any:
    np = _np()
    return np.frombuffer(pcm, dtype="<i2").astype(np.float32) / 32768.0


class Segmenter:
    """Corta una señal continua en frases: empieza cuando hay voz y termina tras un silencio."""

    def __init__(
        self,
        source: str = "pc",
        *,
        frame_seconds: float = 0.03,
        min_speech: float = 0.35,
        end_silence: float = 0.7,
        max_utterance: float = 15.0,
        pre_roll: float = 0.25,
        min_threshold: float = 0.008,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.source = source
        self.frame = int(RATE * frame_seconds)
        self.min_speech = min_speech
        self.end_silence = end_silence
        self.max_utterance = max_utterance
        self.pre_roll_frames = max(1, round(pre_roll / frame_seconds))
        self.min_threshold = min_threshold
        self._clock = clock
        self._tail: Any = None  # muestras sobrantes que no completan un cuadro
        self._pre: list[Any] = []
        self._speech: list[Any] = []
        self._voiced_frames = 0
        self._silent_frames = 0
        self._noise = min_threshold / 2
        self._frame_seconds = frame_seconds

    @property
    def active(self) -> bool:
        return bool(self._speech)

    def _threshold(self) -> float:
        return max(self.min_threshold, self._noise * 3.0)

    def feed(self, samples: Any) -> list[Utterance]:
        """Añade muestras float32 mono 16 kHz; devuelve las frases que se hayan completado."""
        np = _np()
        out: list[Utterance] = []
        data = np.asarray(samples, dtype=np.float32)
        if self._tail is not None and self._tail.size:
            data = np.concatenate([self._tail, data])
        usable = (data.size // self.frame) * self.frame
        self._tail = data[usable:]
        for start in range(0, usable, self.frame):
            frame = data[start : start + self.frame]
            rms = float(np.sqrt(np.mean(frame * frame))) if frame.size else 0.0
            voiced = rms >= self._threshold()
            if not self._speech:
                if voiced:
                    self._speech = [*self._pre, frame]
                    self._pre = []
                    self._voiced_frames, self._silent_frames = 1, 0
                else:
                    # Solo se aprende el ruido de fondo cuando no hay voz.
                    self._noise = 0.95 * self._noise + 0.05 * rms
                    self._pre.append(frame)
                    if len(self._pre) > self.pre_roll_frames:
                        self._pre.pop(0)
                continue
            self._speech.append(frame)
            if voiced:
                self._voiced_frames += 1
                self._silent_frames = 0
            else:
                self._silent_frames += 1
            length = len(self._speech) * self._frame_seconds
            if self._silent_frames * self._frame_seconds >= self.end_silence or length >= self.max_utterance:
                utterance = self._finish()
                if utterance is not None:
                    out.append(utterance)
        return out

    def _finish(self) -> Utterance | None:
        np = _np()
        frames, voiced, silent = self._speech, self._voiced_frames, self._silent_frames
        self._speech, self._voiced_frames, self._silent_frames = [], 0, 0
        keep_silence = round(0.3 / self._frame_seconds)  # del silencio final basta con un poco
        if silent > keep_silence:
            frames = frames[: len(frames) - (silent - keep_silence)]
        if voiced * self._frame_seconds < self.min_speech:
            return None  # un chasquido o un ruido: no es una frase
        audio = np.concatenate(frames)
        return Utterance(float_to_pcm16(audio), audio.size / RATE, self.source, self._clock())

    def flush(self) -> list[Utterance]:
        """Cierra la frase en curso (al parar)."""
        if not self._speech:
            return []
        utterance = self._finish()
        return [utterance] if utterance else []


# --- captura del PC ----------------------------------------------------------------------------


def list_devices() -> dict[str, list[str]]:
    """Nombres de los micrófonos y de las salidas de sonido (para capturar lo que suena) del PC."""
    try:
        import soundcard as sc
    except Exception as exc:  # noqa: BLE001
        raise AudioUnavailable("Falta la librería soundcard (instala el extra «voice»).") from exc
    import warnings

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        mics = [m.name for m in sc.all_microphones(include_loopback=False)]
        outs = [s.name for s in sc.all_speakers()]
    return {"mic": mics, "pc": outs}


def _describe(exc: BaseException) -> str:
    return str(exc) or type(exc).__name__


def _candidates(source: str, device: str) -> list[tuple[str, Any]]:
    """`[(nombre, dispositivo)]` de soundcard desde los que se puede capturar.

    Sonido del PC sin dispositivo elegido: **todas** las salidas, y se mezclan. Windows solo permite
    capturar «lo que suena» salida a salida, y la app que se quiere traducir no siempre suena por la
    salida predeterminada (auriculares, monitor, un cable virtual…).
    """
    import warnings

    try:
        import soundcard as sc
    except Exception as exc:  # noqa: BLE001
        raise AudioUnavailable("Falta la librería soundcard (instala el extra «voice»).") from exc
    warnings.simplefilter("ignore")
    try:
        if source == "pc":
            speakers = list(sc.all_speakers())
            if device:
                speakers = [s for s in speakers if s.name == device]
                if not speakers:
                    raise AudioUnavailable(f"No existe la salida de sonido «{device}».")
            elif not speakers:
                raise AudioUnavailable("El PC no tiene ninguna salida de sonido.")
            return [(s.name, sc.get_microphone(s.id, include_loopback=True)) for s in speakers]
        mics = list(sc.all_microphones(include_loopback=False))
        if device:
            mics = [m for m in mics if m.name == device]
            if not mics:
                raise AudioUnavailable(f"No existe el micrófono «{device}».")
        else:
            default = sc.default_microphone()
            # El predeterminado primero; si no se puede abrir (¿lo usa otra app?) se prueba con los demás.
            mics = [default, *(m for m in mics if m.name != default.name)] if default is not None else mics
        if not mics:
            raise AudioUnavailable("No hay micrófono en el PC.")
        return [(m.name, m) for m in mics]
    except AudioUnavailable:
        raise
    except Exception as exc:  # noqa: BLE001
        raise AudioUnavailable(f"No se pudo abrir el audio del PC: {_describe(exc)}") from exc


class _Mixer:
    """Suma los bloques de varias grabaciones alineándolos de uno en uno (sin ello, cada salida
    silenciosa intercalaría bloques vacíos entre los de la que sí suena)."""

    MAX_BACKLOG = 30

    def __init__(self) -> None:
        self.pending: dict[str, list[Any]] = {}
        self.cond = threading.Condition()
        self.dead: dict[str, BaseException] = {}

    def add(self, name: str) -> None:
        with self.cond:
            self.pending[name] = []

    def put(self, name: str, block: Any) -> None:
        with self.cond:
            backlog = self.pending[name]
            backlog.append(block)
            if len(backlog) > self.MAX_BACKLOG:
                backlog.pop(0)
            self.cond.notify_all()

    def fail(self, name: str, exc: BaseException) -> None:
        with self.cond:
            self.dead[name] = exc
            self.cond.notify_all()

    def wake(self) -> None:
        with self.cond:
            self.cond.notify_all()

    def take(self, stop: threading.Event) -> Any | None:
        """Siguiente bloque mezclado; `None` si ya no queda ninguna grabación viva (o al parar)."""
        np = _np()
        with self.cond:
            while not stop.is_set():
                alive = [n for n in self.pending if n not in self.dead]
                if not alive:
                    return None
                if all(self.pending[n] for n in alive):
                    blocks = [self.pending[n].pop(0) for n in alive]
                    size = min(b.size for b in blocks)
                    mixed = blocks[0][:size].copy()
                    for other in blocks[1:]:
                        mixed += other[:size]
                    return np.clip(mixed, -1.0, 1.0)
                self.cond.wait(0.5)
        return None


async def pc_blocks(source: str, device: str = "") -> AsyncIterator[Any]:
    """Bloques de ~100 ms (float32 mono 16 kHz) del sonido del PC (`pc`) o de un micrófono (`mic`)."""
    rate = 48000
    candidates = await asyncio.to_thread(_candidates, source, device)
    loop = asyncio.get_running_loop()
    queue: asyncio.Queue[Any] = asyncio.Queue(maxsize=200)
    stop = threading.Event()
    mixer = _Mixer()
    threads: list[threading.Thread] = []
    open_errors: list[str] = []

    def read(name: str, mic: Any, ready: threading.Event) -> None:
        # Cada grabador se abre y se lee en su propio hilo (COM es por hilo).
        try:
            channels = max(1, min(2, int(getattr(mic, "channels", 2) or 2)))
            with mic.recorder(samplerate=rate, channels=channels, blocksize=int(rate * BLOCK_SECONDS)) as recorder:
                mixer.add(name)
                ready.set()
                while not stop.is_set():
                    block = recorder.record(numframes=int(rate * BLOCK_SECONDS))
                    mixer.put(name, to_mono_16k(block, rate))
        except Exception as exc:  # noqa: BLE001 - el dispositivo puede estar ocupado o desaparecer
            if name in mixer.pending:
                mixer.fail(name, exc)
            else:
                open_errors.append(f"{name}: {_describe(exc)}")
        finally:
            ready.set()

    def start(name: str, mic: Any) -> threading.Event:
        ready = threading.Event()
        thread = threading.Thread(target=read, args=(name, mic, ready), name=f"audio-{source}", daemon=True)
        thread.start()
        threads.append(thread)
        return ready

    def open_all() -> None:
        if source == "pc":
            for ready in [start(name, mic) for name, mic in candidates]:
                ready.wait(10)
        else:  # un micrófono basta: el primero que abra
            for name, mic in candidates:
                start(name, mic).wait(10)
                if mixer.pending:
                    break

    def pump() -> None:
        try:
            while not stop.is_set():
                block = mixer.take(stop)
                if block is None:
                    break
                loop.call_soon_threadsafe(_put_latest, queue, block)
        finally:
            loop.call_soon_threadsafe(_put_latest, queue, None)

    mix_thread: threading.Thread | None = None
    try:
        await asyncio.to_thread(open_all)
        if not mixer.pending:
            detail = "; ".join(open_errors) or "sin respuesta del dispositivo"
            raise AudioUnavailable(f"No se pudo abrir el audio del PC ({detail}).")
        mix_thread = threading.Thread(target=pump, name=f"audio-{source}-mix", daemon=True)
        mix_thread.start()
        while True:
            block = await queue.get()
            if block is None:
                if mixer.dead:
                    reason = "; ".join(f"{n}: {_describe(e)}" for n, e in mixer.dead.items())
                    raise AudioUnavailable(f"Se interrumpió la captura de audio: {reason}")
                return
            yield block
    finally:
        stop.set()
        mixer.wake()
        for thread in (*threads, *([mix_thread] if mix_thread else [])):
            with contextlib.suppress(Exception):
                await asyncio.wait_for(asyncio.to_thread(thread.join, 2.0), 3.0)


def _put_latest(queue: asyncio.Queue[Any], item: Any) -> None:
    """Si la cola se llena (el consumidor va lento) se descarta lo más antiguo."""
    if queue.full():
        with contextlib.suppress(asyncio.QueueEmpty):
            queue.get_nowait()
    queue.put_nowait(item)


# --- micrófono del móvil -------------------------------------------------------------------------


class PhoneMic:
    """Reparte el audio que envía el móvil (frames binarios PCM16 16 kHz mono) a quien lo escucha."""

    def __init__(self, hub: Any) -> None:
        self._hub = hub
        self._sinks: set[asyncio.Queue[Any]] = set()

    @property
    def active(self) -> bool:
        return bool(self._sinks)

    def supported(self) -> bool:
        return any("mic" in info.get("features", []) for info in self._hub.clients_info())

    async def subscribe(self) -> asyncio.Queue[Any]:
        if not self.supported():
            raise AudioUnavailable("No hay ningún móvil conectado con la app que admite micrófono.")
        queue: asyncio.Queue[Any] = asyncio.Queue(maxsize=200)
        first = not self._sinks
        self._sinks.add(queue)
        if first:
            await self._send({"t": "mic", "on": True, "rate": RATE})
        return queue

    async def unsubscribe(self, queue: asyncio.Queue[Any]) -> None:
        self._sinks.discard(queue)
        if not self._sinks:
            await self._send({"t": "mic", "on": False})

    async def _send(self, msg: dict[str, Any]) -> None:
        for client, info in list(self._hub.clients().items()):
            if "mic" in info.get("features", []):
                try:
                    await client.send_json(msg)
                except Exception:  # noqa: BLE001
                    self._hub.disconnect(client)

    def feed(self, data: bytes) -> None:
        for queue in self._sinks:
            _put_latest(queue, data)

    def state(self, ok: bool, reason: str = "") -> None:
        """El móvil informa de que no pudo abrir el micrófono (permiso denegado…)."""
        if not ok:
            for queue in self._sinks:
                _put_latest(queue, AudioUnavailable(_REASONS.get(reason, "El móvil no pudo abrir el micrófono.")))

    async def on_connect(self, client: Any, info: dict[str, Any]) -> None:
        """Un móvil se conecta con el micrófono ya pedido: se le indica que empiece."""
        if self._sinks and "mic" in info.get("features", []):
            await client.send_json({"t": "mic", "on": True, "rate": RATE})


_REASONS = {
    "denied": "El móvil no tiene permiso para usar el micrófono. Concédelo en los ajustes de la app.",
    "unavailable": "El micrófono del móvil no está disponible (¿lo usa otra app?).",
}


async def phone_blocks(phone: PhoneMic) -> AsyncIterator[Any]:
    """Bloques float32 mono 16 kHz del micrófono del móvil."""
    queue = await phone.subscribe()
    try:
        while True:
            item = await queue.get()
            if isinstance(item, Exception):
                raise item
            yield pcm16_to_float(item[: len(item) - (len(item) % 2)])
    finally:
        await phone.unsubscribe(queue)


async def utterances(
    blocks: AsyncIterator[Any], source: str, *, segmenter: Segmenter | None = None
) -> AsyncIterator[Utterance]:
    """Frases (voz entre silencios) de un flujo de bloques de audio."""
    seg = segmenter or Segmenter(source)
    async for block in blocks:
        for utterance in seg.feed(block):
            yield utterance
    # Solo si el flujo termina solo: al cancelar (parar) lo que quedaba se descarta.
    for utterance in seg.flush():
        yield utterance
