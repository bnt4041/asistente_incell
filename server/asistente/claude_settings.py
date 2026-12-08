"""Instala y quita los hooks del asistente en el `settings.json` de Claude Code.

Formato (documentación de hooks de Claude Code): evento -> lista de grupos -> lista de manejadores.
Se usa la forma "exec" (`command` + `args`), que no pasa por ninguna shell y evita los problemas
de comillas entre Git Bash y PowerShell en Windows.

Reglas de seguridad para el fichero del usuario:
- Solo se toca lo que es nuestro (manejadores cuyo `args` contiene el módulo `asistente.claude_hook`).
- Si el JSON no se puede leer, no se escribe nada.
- Antes de cambiar el fichero se guarda una copia con marca de hora.
- La escritura es atómica (fichero temporal + reemplazo).
"""

from __future__ import annotations

import json
import shutil
import sys
import time
from pathlib import Path
from typing import Any

HOOK_MODULE = "asistente.claude_hook"  # python -m asistente.claude_hook ...
HOOK_FLAG = "--claude-hook"  # Asistente.exe --claude-hook ...  (versión empaquetada)
EVENTS = ("Stop", "Notification")
HOOK_TIMEOUT = 10  # segundos; el hook solo hace un POST local


class SettingsError(Exception):
    """El fichero de ajustes de Claude no se puede leer o tiene una forma inesperada."""


def settings_path() -> Path:
    return Path.home() / ".claude" / "settings.json"


def hook_handler(config_file: Path, python: str | None = None) -> dict[str, Any]:
    """Manejador que se registra. Rutas con `/`, válidas en Windows, Linux y macOS.

    Con el exe empaquetado, el propio ejecutable atiende el hook (`--claude-hook`): no hace
    falta que haya Python instalado.
    """
    config = Path(config_file).as_posix()
    if python is None and getattr(sys, "frozen", False):
        args = [HOOK_FLAG, "--config", config]
    else:
        args = ["-m", HOOK_MODULE, "--config", config]
    return {
        "type": "command",
        "command": Path(python or sys.executable).as_posix(),
        "args": args,
        "timeout": HOOK_TIMEOUT,
    }


def _is_ours(handler: Any) -> bool:
    return (
        isinstance(handler, dict)
        and isinstance(handler.get("args"), list)
        and (HOOK_MODULE in handler["args"] or HOOK_FLAG in handler["args"])
    )


def _load(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as exc:
        raise SettingsError(f"No se puede leer {path}: {exc}") from exc
    if not isinstance(data, dict):
        raise SettingsError(f"{path} no contiene un objeto JSON")
    hooks = data.get("hooks")
    if hooks is not None and not isinstance(hooks, dict):
        raise SettingsError(f"La clave 'hooks' de {path} no es un objeto")
    return data


def _groups(data: dict[str, Any], event: str) -> list[Any]:
    groups = data.get("hooks", {}).get(event, [])
    return groups if isinstance(groups, list) else []


def _our_handlers(data: dict[str, Any], event: str) -> list[dict[str, Any]]:
    found = []
    for group in _groups(data, event):
        handlers = group.get("hooks") if isinstance(group, dict) else None
        if isinstance(handlers, list):
            found.extend(h for h in handlers if _is_ours(h))
    return found


def status(path: Path, expected: dict[str, Any]) -> dict[str, Any]:
    """Estado por evento: `ok`, `outdated` (existe con otra ruta) o `missing`."""
    result: dict[str, Any] = {
        "path": str(path),
        "exists": path.exists(),
        "events": {},
        "installed": False,
        "error": None,
    }
    try:
        data = _load(path)
    except SettingsError as exc:
        result["error"] = str(exc)
        return result
    for event in EVENTS:
        ours = _our_handlers(data, event)
        if not ours:
            result["events"][event] = "missing"
        elif any(h == expected for h in ours):
            result["events"][event] = "ok"
        else:
            result["events"][event] = "outdated"
    result["installed"] = all(state == "ok" for state in result["events"].values())
    return result


def _write(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        stamp = time.strftime("%Y%m%d-%H%M%S")
        shutil.copy2(path, path.with_name(f"{path.name}.bak-{stamp}"))
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    tmp.replace(path)


def _strip_ours(data: dict[str, Any]) -> None:
    """Quita nuestros manejadores y poda grupos/eventos que queden vacíos."""
    hooks = data.get("hooks")
    if not isinstance(hooks, dict):
        return
    for event in list(hooks):
        groups = hooks[event]
        if not isinstance(groups, list):
            continue
        kept = []
        for group in groups:
            handlers = group.get("hooks") if isinstance(group, dict) else None
            if isinstance(handlers, list):
                remaining = [h for h in handlers if not _is_ours(h)]
                if len(remaining) != len(handlers):
                    if not remaining:
                        continue  # el grupo solo tenía nuestro manejador
                    group = {**group, "hooks": remaining}
            kept.append(group)
        if kept:
            hooks[event] = kept
        else:
            del hooks[event]
    if not hooks:
        del data["hooks"]


def install(path: Path, handler: dict[str, Any]) -> None:
    data = _load(path)
    before = json.dumps(data, sort_keys=True)
    _strip_ours(data)  # sustituye una instalación anterior (p. ej. con otra ruta de Python)
    hooks = data.setdefault("hooks", {})
    for event in EVENTS:
        hooks.setdefault(event, []).append({"hooks": [dict(handler)]})
    if json.dumps(data, sort_keys=True) != before:
        _write(path, data)


def uninstall(path: Path) -> None:
    if not path.exists():
        return
    data = _load(path)
    before = json.dumps(data, sort_keys=True)
    _strip_ours(data)
    if json.dumps(data, sort_keys=True) != before:
        _write(path, data)


# --- línea de estado (límites del plan para el widget «Equipo») -------------------------------------------

STATUSLINE_MODULE = "asistente.claude_statusline"
STATUSLINE_FLAG = "--claude-statusline"


def statusline_command(out_file: Path, python: str | None = None) -> str:
    """Comando de la línea de estado. Va en una sola cadena (la ejecuta la shell de Claude Code), con rutas con
    `/` y solo entre comillas si tienen espacios, para que valga igual en Git Bash y en PowerShell."""

    def quote(value: str) -> str:
        return f'"{value}"' if " " in value else value

    exe = Path(python or sys.executable).as_posix()
    out = Path(out_file).as_posix()
    if python is None and getattr(sys, "frozen", False):
        return f"{quote(exe)} {STATUSLINE_FLAG} --out {quote(out)}"
    return f"{quote(exe)} -m {STATUSLINE_MODULE} --out {quote(out)}"


def _is_our_statusline(value: Any) -> bool:
    command = value.get("command") if isinstance(value, dict) else None
    return isinstance(command, str) and (STATUSLINE_MODULE in command or STATUSLINE_FLAG in command)


def statusline_status(path: Path, expected: str) -> dict[str, Any]:
    """`state`: `ok` (la nuestra, al día), `outdated` (la nuestra con otra ruta), `missing` (ninguna) o `other`
    (el usuario ya tiene una línea de estado propia, que no se toca)."""
    result: dict[str, Any] = {"state": "missing", "installed": False, "error": None}
    try:
        data = _load(path)
    except SettingsError as exc:
        result["error"] = str(exc)
        return result
    current = data.get("statusLine")
    if current is None:
        return result
    if not _is_our_statusline(current):
        result["state"] = "other"
    elif current.get("command") == expected:
        result.update(state="ok", installed=True)
    else:
        result["state"] = "outdated"
    return result


def install_statusline(path: Path, command: str) -> None:
    data = _load(path)
    current = data.get("statusLine")
    if current is not None and not _is_our_statusline(current):
        raise SettingsError("Ya tienes una línea de estado propia en Claude Code: no la sustituyo.")
    new = {"type": "command", "command": command}
    if current != new:
        data["statusLine"] = new
        _write(path, data)


def uninstall_statusline(path: Path) -> None:
    if not path.exists():
        return
    data = _load(path)
    if _is_our_statusline(data.get("statusLine")):
        del data["statusLine"]
        _write(path, data)
