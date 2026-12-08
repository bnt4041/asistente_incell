"""Voz a texto en el PC con Whisper (faster-whisper), sin enviar audio a ningún sitio.

El modelo se descarga la primera vez que se pide (tiny ≈ 75 MB, base ≈ 145 MB, small ≈ 480 MB) a la
carpeta de datos del asistente. `faster-whisper` se importa solo cuando se usa; el cargador del modelo
es inyectable para probar sin descargar nada.
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .audio import RATE, pcm16_to_float

MODELS: dict[str, dict[str, Any]] = {
    "tiny": {"label": "Rápido (tiny, ~75 MB)", "mb": 75},
    "base": {"label": "Equilibrado (base, ~145 MB)", "mb": 145},
    "small": {"label": "Preciso (small, ~480 MB)", "mb": 480},
}
DEFAULT_MODEL = "base"

NO_SPEECH_MAX = 0.6  # por encima, Whisper cree que no hay voz
LOGPROB_MIN = -1.2  # por debajo, la transcripción es poco fiable (alucinación típica en silencio)


class SttError(Exception):
    """Fallo al transcribir o preparar el modelo."""


@dataclass(frozen=True)
class SttResult:
    text: str
    language: str
    probability: float = 0.0


class SttService:
    def __init__(self, models_dir: Path | None, loader: Callable[[str, Path | None], Any] | None = None) -> None:
        self.models_dir = models_dir
        self._loader = loader or self._load_whisper
        self._models: dict[str, Any] = {}
        self._lock = threading.Lock()  # una transcripción cada vez: la CPU es la que manda
        self._loading: str | None = None
        self.last_error = ""

    # --- estado ------------------------------------------------------------------------------

    @staticmethod
    def available() -> bool:
        try:
            import faster_whisper  # noqa: F401
        except Exception:  # noqa: BLE001
            return False
        return True

    def downloaded(self, name: str) -> bool:
        return self.models_dir is not None and (self.models_dir / name / "model.bin").is_file()

    def status(self) -> dict[str, Any]:
        return {
            "available": self.available() or self._loader is not self._load_whisper,
            "loading": self._loading,
            "error": self.last_error,
            "models": [{"id": k, **v, "downloaded": self.downloaded(k) or k in self._models} for k, v in MODELS.items()],
        }

    # --- modelo ------------------------------------------------------------------------------

    def _load_whisper(self, name: str, models_dir: Path | None) -> Any:  # pragma: no cover - descarga real
        try:
            from faster_whisper import WhisperModel
            from faster_whisper.utils import download_model
        except Exception as exc:  # noqa: BLE001
            raise SttError("Falta faster-whisper (instala el extra «voice»).") from exc
        target = (models_dir or Path.home() / ".asistente-models") / name
        try:
            path = download_model(name, output_dir=str(target)) if not (target / "model.bin").is_file() else str(target)
            return WhisperModel(path, device="cpu", compute_type="int8")
        except Exception as exc:  # noqa: BLE001
            raise SttError(f"No se pudo preparar el modelo «{name}»: {exc}") from exc

    def load(self, name: str) -> Any:
        """Carga (y descarga si falta) un modelo. Bloqueante: llamar desde un hilo."""
        if name not in MODELS:
            raise SttError(f"Modelo desconocido: {name}")
        with self._lock:
            if name in self._models:
                return self._models[name]
            self._loading = name
            try:
                model = self._loader(name, self.models_dir)
            except SttError as exc:
                self.last_error = str(exc)
                raise
            finally:
                self._loading = None
            self.last_error = ""
            self._models[name] = model
            return model

    # --- transcripción -----------------------------------------------------------------------

    def transcribe(self, pcm16: bytes, *, model: str = DEFAULT_MODEL, language: str | None = None) -> SttResult:
        """Texto de un trozo de voz (PCM16 16 kHz mono). Bloqueante: llamar desde un hilo."""
        whisper = self.load(model)
        audio = pcm16_to_float(pcm16[: len(pcm16) - (len(pcm16) % 2)])
        if audio.size < RATE * 0.2:
            return SttResult("", language or "")
        with self._lock:
            try:
                segments, info = whisper.transcribe(
                    audio,
                    language=language or None,
                    beam_size=1,
                    temperature=0.0,
                    vad_filter=True,
                    condition_on_previous_text=False,
                    no_speech_threshold=NO_SPEECH_MAX,
                )
                kept = [
                    s.text.strip()
                    for s in segments
                    if getattr(s, "no_speech_prob", 0.0) <= NO_SPEECH_MAX and getattr(s, "avg_logprob", 0.0) >= LOGPROB_MIN
                ]
            except Exception as exc:  # noqa: BLE001
                raise SttError(f"Falló la transcripción: {exc}") from exc
        text = " ".join(t for t in kept if t).strip()
        return SttResult(text, str(getattr(info, "language", "") or language or ""), float(getattr(info, "language_probability", 0.0) or 0.0))
