"""Uso de Claude para el widget «Equipo»: tokens de las sesiones locales y límites del plan.

Dos fuentes, ambas locales y de solo lectura:

- **Sesiones de Claude Code** (`~/.claude/projects/**/*.jsonl`): cada respuesta anota sus tokens. Con ellas se
  cuenta lo gastado en la ventana de 5 horas y en los últimos 7 días (se lee de forma incremental).
- **Límites del plan** (`<datos>/claude-limits.json`): Claude Code solo los entrega a su «línea de estado»
  (`rate_limits.five_hour` / `seven_day`, con el % usado y cuándo se reinician). `claude_statusline.py` los
  guarda ahí cuando la persona activa esa línea de estado desde el panel.
"""

from __future__ import annotations

import contextlib
import json
import threading
import time
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any

FIVE_HOURS = 5 * 3600
SEVEN_DAYS = 7 * 86400
WINDOWS = ("five_hour", "seven_day")
LIMITS_FILE = "claude-limits.json"


def projects_dir() -> Path:
    return Path.home() / ".claude" / "projects"


def _timestamp(value: Any) -> float | None:
    if not isinstance(value, str):
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def _int(value: Any) -> int:
    return value if isinstance(value, int) and not isinstance(value, bool) and value > 0 else 0


class TranscriptUsage:
    """Tokens gastados, leídos de las sesiones de Claude Code (incluidos los subagentes)."""

    def __init__(self, root: Path | None = None, clock: Callable[[], float] = time.time) -> None:
        self._root = root if root is not None else projects_dir()
        self._clock = clock
        self._lock = threading.Lock()
        self._offsets: dict[Path, int] = {}
        # (id del mensaje, id de la petición) -> (instante, tokens, entrada+salida+caché escrita)
        self._messages: dict[tuple[str, str], tuple[float, int]] = {}

    # --- lectura incremental ---------------------------------------------------------------------

    def refresh(self) -> None:
        """Lee lo que se añadió a las sesiones desde la última vez (bloqueante: usar `asyncio.to_thread`)."""
        now = self._clock()
        oldest = now - SEVEN_DAYS - 3600
        with self._lock:
            if not self._root.is_dir():
                self._messages.clear()
                self._offsets.clear()
                return
            seen: set[Path] = set()
            for path in self._root.rglob("*.jsonl"):
                try:
                    stat = path.stat()
                except OSError:
                    continue
                if stat.st_mtime < oldest:
                    continue
                seen.add(path)
                offset = self._offsets.get(path, 0)
                if stat.st_size < offset:  # se reescribió: se vuelve a leer entero
                    offset = 0
                if stat.st_size > offset:
                    self._offsets[path] = self._read(path, offset)
            for gone in set(self._offsets) - seen:
                del self._offsets[gone]
            self._messages = {k: v for k, v in self._messages.items() if v[0] >= oldest}

    def _read(self, path: Path, offset: int) -> int:
        """Procesa las líneas completas desde `offset`; devuelve el nuevo desplazamiento."""
        try:
            with path.open("rb") as f:
                f.seek(offset)
                data = f.read()
        except OSError:
            return offset
        end = data.rfind(b"\n") + 1  # una línea a medio escribir se deja para la próxima
        for line in data[:end].splitlines():
            if b'"output_tokens"' in line and b'"assistant"' in line:
                self._add(line)
        return offset + end

    def _add(self, line: bytes) -> None:
        try:
            entry = json.loads(line)
        except ValueError:
            return
        message = entry.get("message") if isinstance(entry, dict) else None
        if not isinstance(message, dict) or entry.get("type") != "assistant" or message.get("model") == "<synthetic>":
            return
        usage = message.get("usage")
        moment = _timestamp(entry.get("timestamp"))
        if not isinstance(usage, dict) or moment is None:
            return
        tokens = _int(usage.get("input_tokens")) + _int(usage.get("output_tokens")) + _int(usage.get("cache_creation_input_tokens"))
        key = (str(message.get("id", "")), str(entry.get("requestId", "")))
        if not key[0] and not key[1]:
            key = (f"anon-{moment}", str(tokens))
        previous = self._messages.get(key)
        # Una respuesta se anota varias veces mientras se escribe: vale la última (la más completa).
        if previous is None or tokens >= previous[1]:
            self._messages[key] = (moment, tokens)

    # --- resumen --------------------------------------------------------------------------------

    def snapshot(self) -> dict[str, Any]:
        """`{"five_hour": {...}|None, "seven_day": {...}, "any": bool}` con tokens y mensajes."""
        now = self._clock()
        with self._lock:
            items = sorted(self._messages.values())
        week = [i for i in items if i[0] >= now - SEVEN_DAYS]
        block_start = None
        block: list[tuple[float, int]] = []
        for moment, tokens in week:
            if block_start is None or moment >= block_start + FIVE_HOURS:
                # Como en ccusage: un bloque empieza en la hora en punto del primer mensaje.
                block_start = moment - moment % 3600
                block = []
            block.append((moment, tokens))
        active = None
        if block_start is not None and block_start + FIVE_HOURS > now:
            active = {
                "tokens": sum(t for _, t in block), "messages": len(block),
                "start": block_start, "resets_at": block_start + FIVE_HOURS,
            }
        return {
            "five_hour": active,
            "seven_day": {"tokens": sum(t for _, t in week), "messages": len(week)},
            "any": bool(week),
        }


class ClaudeLimits:
    """Límites del plan guardados por la línea de estado (`claude-limits.json`)."""

    def __init__(self, path: Path | None, clock: Callable[[], float] = time.time) -> None:
        self.path = path
        self._clock = clock

    def read(self) -> dict[str, Any]:
        """`{"five_hour": {"used": %, "resets_at"}, "seven_day": {...}, "updated": epoch}`; sin lo vencido."""
        if self.path is None:
            return {}
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        if not isinstance(data, dict):
            return {}
        now = self._clock()
        out: dict[str, Any] = {}
        for name in WINDOWS:
            window = data.get(name)
            if not isinstance(window, dict):
                continue
            used, resets = window.get("used"), window.get("resets_at")
            if isinstance(used, (int, float)) and isinstance(resets, (int, float)) and resets > now:
                out[name] = {"used": max(0.0, min(100.0, float(used))), "resets_at": float(resets)}
        if out and isinstance(data.get("updated"), (int, float)):
            out["updated"] = float(data["updated"])
        return out


class ClaudeUsage:
    """Une las dos fuentes. `refresh()` relee las sesiones (bloqueante: en un hilo, cada ~30 s);
    `cached()` es instantáneo y siempre trae los límites al día."""

    def __init__(self, data_dir: Path | None, transcripts: TranscriptUsage | None = None) -> None:
        self.limits = ClaudeLimits(data_dir / LIMITS_FILE if data_dir else None)
        self.limits_path = self.limits.path
        self.transcripts = transcripts if transcripts is not None else TranscriptUsage()
        self._usage: dict[str, Any] = {}

    def refresh(self) -> None:
        with contextlib.suppress(Exception):  # un fichero raro no debe tirar el servidor
            self.transcripts.refresh()
            self._usage = self.transcripts.snapshot()

    def cached(self) -> dict[str, Any]:
        return {"usage": self._usage, "limits": self.limits.read()}


def fmt_tokens(n: float) -> str:
    """12 345 -> «12 k»; 3 400 000 -> «3,4 M»."""
    if n >= 1_000_000:
        return f"{n / 1_000_000:.1f}".replace(".", ",") + " M"
    if n >= 1000:
        return f"{round(n / 1000)} k"
    return str(int(n))


def fmt_remaining(seconds: float) -> str:
    """Tiempo hasta un reinicio: «45 min», «2 h 10 min», «3 d 4 h»."""
    seconds = max(0, int(seconds))
    days, rest = divmod(seconds, 86400)
    hours, rest = divmod(rest, 3600)
    minutes = rest // 60
    if days:
        return f"{days} d {hours} h"
    if hours:
        return f"{hours} h {minutes:02d} min"
    return f"{max(minutes, 1)} min"

