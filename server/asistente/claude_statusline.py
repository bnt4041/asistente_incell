"""Línea de estado de Claude Code -> límites del plan para el widget «Equipo».

Claude Code ejecuta este programa tras cada respuesta y le pasa por stdin un JSON con, entre otras cosas,
`rate_limits.five_hour` y `rate_limits.seven_day` (`used_percentage` y `resets_at`, en segundos Unix). Solo
existen para suscriptores Pro/Max y después de la primera respuesta de la sesión. Se guardan en un fichero
local (`claude-limits.json`, sin enviar nada a ninguna parte) y se imprime una línea corta de estado.

Solo usa la biblioteca estándar y nunca falla: ante cualquier problema sale con código 0 sin romper a Claude.

    python -m asistente.claude_statusline --out "<carpeta de datos>/claude-limits.json"
    Asistente.exe --claude-statusline --out "<...>"           (versión empaquetada)
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path
from typing import Any

WINDOWS = ("five_hour", "seven_day")


def extract(payload: Any, now: float) -> dict[str, Any]:
    """Ventanas válidas (`{"used": %, "resets_at": s}`) del JSON que entrega Claude Code."""
    limits = payload.get("rate_limits") if isinstance(payload, dict) else None
    out: dict[str, Any] = {}
    if not isinstance(limits, dict):
        return out
    for name in WINDOWS:
        window = limits.get(name)
        if not isinstance(window, dict):
            continue
        used, resets = window.get("used_percentage"), window.get("resets_at")
        if isinstance(used, (int, float)) and isinstance(resets, (int, float)) and resets > now:
            out[name] = {"used": float(used), "resets_at": float(resets)}
    return out


def merge(previous: Any, fresh: dict[str, Any], now: float) -> dict[str, Any]:
    """Lo nuevo manda; de lo anterior se conserva solo lo que no ha vencido (otra sesión pudo guardarlo)."""
    data: dict[str, Any] = {}
    if isinstance(previous, dict):
        for name in WINDOWS:
            window = previous.get(name)
            if isinstance(window, dict) and isinstance(window.get("resets_at"), (int, float)) and window["resets_at"] > now:
                data[name] = window
    data.update(fresh)
    return data


def summary(data: dict[str, Any]) -> str:
    parts = []
    for name, label in (("five_hour", "5 h"), ("seven_day", "7 d")):
        if name in data:
            parts.append(f"{label} {round(data[name]['used'])} %")
    return " · ".join(parts)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", required=True, help="fichero donde guardar los límites")
    args = parser.parse_args()
    try:
        payload = json.loads(sys.stdin.buffer.read().decode("utf-8-sig"))
        now = time.time()
        fresh = extract(payload, now)
        out = Path(args.out)
        try:
            previous = json.loads(out.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            previous = None
        data = merge(previous, fresh, now)
        if fresh:  # sin datos nuevos (cuenta sin límites, primera respuesta pendiente) no se toca el fichero
            data["updated"] = now
            out.parent.mkdir(parents=True, exist_ok=True)
            tmp = out.with_name(out.name + ".tmp")
            tmp.write_text(json.dumps(data), encoding="utf-8")
            os.replace(tmp, out)
        line = summary(data)
        if line:  # Claude Code lee la salida como UTF-8 (la consola de Windows usaría otra codificación)
            data_out = (line + "\n").encode("utf-8")
            if sys.stdout is not None:
                sys.stdout.buffer.write(data_out)
                sys.stdout.buffer.flush()
            else:  # el exe empaquetado no tiene consola: se escribe directo en la salida heredada
                os.write(1, data_out)
    except Exception:
        if os.environ.get("ASISTENTE_DEBUG"):
            import traceback

            traceback.print_exc()
    return 0


if __name__ == "__main__":
    sys.exit(main())
