"""Atajos: botones que lanzan algo en el PC o en el móvil.

Un atajo tiene un destino (`pc` o `phone`) y un tipo:

* PC:     `app` (aplicación instalada o ruta), `url`, `keys` (combinación de teclas), `command`
* Móvil:  `app` (paquete Android), `url`

El móvil solo puede pedir «ejecuta el atajo con este id»; qué se ejecuta (ruta, comando, teclas)
lo decide siempre lo guardado en el PC. A la app se le envía una vista pública sin esos datos.
"""

from __future__ import annotations

import json
import os
import re
import shlex
import subprocess
import sys
import uuid
import webbrowser
from collections.abc import Callable
from pathlib import Path
from typing import Any

from . import keys
from .apps import CREATE_NO_WINDOW, find_app
from .icons import logo_version

MAX_SHORTCUTS = 200
URL_SCHEMES = {"pc": ("http", "https", "mailto", "ms-settings"), "phone": ("http", "https", "mailto", "tel", "geo")}
COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
PACKAGE_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]*(\.[A-Za-z][A-Za-z0-9_]*)+$")
KINDS = {"pc": ("app", "url", "keys", "command"), "phone": ("app", "url")}


class ShortcutError(ValueError):
    """Datos de atajo no válidos."""


def _clean(text: Any, limit: int) -> str:
    value = str(text or "").strip()
    if len(value) > limit:
        raise ShortcutError(f"Texto demasiado largo (máximo {limit} caracteres)")
    if any(ord(c) < 32 for c in value):
        raise ShortcutError("Hay caracteres no permitidos")
    return value


def normalize(data: dict[str, Any]) -> dict[str, str]:
    """Valida un atajo y devuelve sus campos limpios (sin `id`)."""
    target = str(data.get("target", ""))
    kind = str(data.get("kind", ""))
    if target not in KINDS:
        raise ShortcutError("El destino debe ser «pc» o «phone»")
    if kind not in KINDS[target]:
        raise ShortcutError(f"Tipo «{kind}» no válido para el destino «{target}»")
    label = _clean(data.get("label"), 40)
    if not label:
        raise ShortcutError("Falta el nombre del atajo")
    icon = _clean(data.get("icon"), 32)
    color = _clean(data.get("color"), 7)
    if color and not COLOR_RE.match(color):
        raise ShortcutError("El color debe tener el formato #RRGGBB")
    value = _clean(data.get("value"), 500)
    if not value:
        raise ShortcutError("Falta el valor del atajo (aplicación, dirección, teclas o comando)")

    if kind == "url":
        scheme = value.split(":", 1)[0].lower() if ":" in value else ""
        if scheme not in URL_SCHEMES[target]:
            raise ShortcutError("Direcciones admitidas: " + ", ".join(f"{s}:" for s in URL_SCHEMES[target]))
    elif kind == "keys":
        try:
            keys.parse_combo(value)
        except keys.KeyComboError as exc:
            raise ShortcutError(str(exc)) from exc
        value = "+".join(p.strip().lower() for p in value.split("+"))
    elif kind == "app" and target == "phone" and not PACKAGE_RE.match(value):
        raise ShortcutError("El paquete Android debe tener el formato com.empresa.app")
    elif kind == "command" and not command_argv(value):
        raise ShortcutError("El comando está vacío")

    out = {"label": label, "icon": icon, "color": color.lower(), "target": target, "kind": kind, "value": value}
    preset = _clean(data.get("preset"), 40)
    if preset:
        out["preset"] = preset
    return out


def command_argv(value: str) -> list[str]:
    """Divide una línea de comando en argumentos (sin shell, sin expandir nada)."""
    try:
        parts = shlex.split(value, posix=False)
    except ValueError as exc:
        raise ShortcutError(f"Comando mal formado: {exc}") from exc
    return [p[1:-1] if len(p) >= 2 and p[0] == p[-1] and p[0] in "\"'" else p for p in parts]


def public_view(sc: dict[str, str]) -> dict[str, str]:
    """Lo que ve la app: nada de rutas, comandos ni teclas del PC."""
    view = {k: sc.get(k, "") for k in ("id", "label", "icon", "color", "target", "kind")}
    # Huella del icono original (vacía si no lo hay): la app lo pide a `/api/shortcut-icon/<id>`.
    view["logo"] = logo_version(sc)
    if sc["target"] == "phone":
        view["value"] = sc["value"]
    return view


class ShortcutStore:
    """Atajos guardados en `shortcuts.json` (en memoria si no se indica fichero)."""

    def __init__(self, path: Path | None = None) -> None:
        self.path = path
        self._items: dict[str, dict[str, str]] = {}
        self._listeners: list[Callable[[], None]] = []
        self._load()

    def _load(self) -> None:
        if self.path is None or not self.path.exists():
            return
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            return
        for item in raw.get("shortcuts", []) if isinstance(raw, dict) else []:
            try:
                clean = normalize(item)
            except (ShortcutError, AttributeError):
                continue
            sid = str(item.get("id", "")) or uuid.uuid4().hex[:8]
            self._items[sid] = {"id": sid, **clean}

    def _save(self) -> None:
        if self.path is not None:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(
                json.dumps({"version": 1, "shortcuts": list(self._items.values())}, indent=2, ensure_ascii=False),
                encoding="utf-8",
            )
            os.replace(tmp, self.path)
        for listener in self._listeners:
            listener()

    def on_change(self, listener: Callable[[], None]) -> None:
        self._listeners.append(listener)

    def list(self) -> list[dict[str, str]]:
        return list(self._items.values())

    def get(self, sid: str) -> dict[str, str] | None:
        return self._items.get(sid)

    def create(self, data: dict[str, Any]) -> dict[str, str]:
        if len(self._items) >= MAX_SHORTCUTS:
            raise ShortcutError(f"Máximo {MAX_SHORTCUTS} atajos")
        item = {"id": uuid.uuid4().hex[:8], **normalize(data)}
        self._items[item["id"]] = item
        self._save()
        return item

    def update(self, sid: str, data: dict[str, Any]) -> dict[str, str]:
        if sid not in self._items:
            raise KeyError(sid)
        item = {"id": sid, **normalize(data)}
        self._items[sid] = item
        self._save()
        return item

    def delete(self, sid: str) -> bool:
        if self._items.pop(sid, None) is None:
            return False
        self._save()
        return True

    def presets_added(self) -> set[str]:
        return {i["preset"] for i in self._items.values() if i.get("preset")}


# --- ejecución en el PC -------------------------------------------------------------------


class Runner:
    """Ejecuta atajos del PC. Las acciones del sistema son inyectables para probarlas sin efectos."""

    def __init__(
        self,
        *,
        popen: Callable[..., Any] = subprocess.Popen,
        startfile: Callable[[str], Any] | None = None,
        open_url: Callable[[str], Any] | None = None,
        send_keys: Callable[[str], Any] = keys.send_combo,
    ) -> None:
        self._popen = popen
        self._startfile = startfile or getattr(os, "startfile", None)
        self._open_url = open_url or webbrowser.open
        self._send_keys = send_keys

    def _spawn(self, argv: list[str]) -> None:
        flags = CREATE_NO_WINDOW if sys.platform == "win32" else 0
        self._popen(
            argv,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=flags,
        )

    def run(self, sc: dict[str, str]) -> None:
        if sc["target"] != "pc":
            raise ShortcutError("Este atajo se ejecuta en el móvil")
        kind, value = sc["kind"], sc["value"]
        if kind == "keys":
            self._send_keys(value)
        elif kind == "url":
            if self._startfile is not None and sys.platform == "win32":
                self._startfile(value)
            else:
                self._open_url(value)
        elif kind == "command":
            self._spawn(command_argv(value))
        elif kind == "app":
            if os.path.isabs(value):
                if self._startfile is not None:
                    self._startfile(value)
                else:
                    self._spawn([value])
            elif sys.platform == "win32" and self._startfile is not None:
                # AppID del menú Inicio (UWP, Office, Chrome…). `explorer.exe shell:…` lanzado como
                # proceso falla en silencio en algunos equipos; `startfile` sí funciona.
                self._startfile(f"shell:AppsFolder\\{value}")
            else:
                self._spawn([value])


# --- catálogo de atajos predefinidos --------------------------------------------------------

# group, key, icon, label, kind, value / patrones de búsqueda en el menú Inicio
_PC_APPS: list[tuple[str, str, str, list[str]]] = [
    ("chrome", "globe", "Chrome", [r"^Google Chrome$"]),
    ("edge", "compass", "Edge", [r"^Microsoft Edge$"]),
    ("firefox", "globe", "Firefox", [r"^Firefox$"]),
    ("claude", "sparkles", "Claude", [r"^Claude$"]),
    ("outlook", "mail", "Outlook", [r"^Outlook \(new\)$", r"^Outlook$", r"^Outlook \(classic\)$"]),
    ("teams", "message-square", "Teams", [r"^Microsoft Teams$", r"Teams"]),
    ("word", "file-pen", "Word", [r"^Word$"]),
    ("excel", "chart-column", "Excel", [r"^Excel$"]),
    ("powerpoint", "presentation", "PowerPoint", [r"^PowerPoint$"]),
    ("onenote", "notebook-pen", "OneNote", [r"^OneNote$"]),
    ("mail", "mail", "Correo", [r"^(Correo|Mail)$"]),
    ("calendar", "calendar", "Calendario", [r"^(Calendario|Calendar)$"]),
    ("calculator", "calculator", "Calculadora", [r"^(Calculadora|Calculator)$"]),
    ("notepad", "file-text", "Bloc de notas", [r"^(Bloc de notas|Notepad)$"]),
    ("terminal", "terminal", "Terminal", [r"^(Terminal|Windows Terminal)$"]),
    ("vscode", "code-xml", "VS Code", [r"^Visual Studio Code$"]),
    ("explorer", "folder", "Explorador", [r"^(Explorador de archivos|File Explorer)$"]),
    ("spotify", "music", "Spotify", [r"^Spotify$"]),
    ("whatsapp", "message-circle", "WhatsApp", [r"^WhatsApp$"]),
]

_PC_WEB: list[tuple[str, str, str, str]] = [
    ("web-claude", "sparkles", "claude.ai", "https://claude.ai"),
    ("web-gmail", "mail", "Gmail", "https://mail.google.com"),
    ("web-outlook", "mail", "Outlook web", "https://outlook.office.com/mail"),
    ("web-calendar", "calendar", "Calendario web", "https://outlook.office.com/calendar"),
    ("web-teams", "message-square", "Teams web", "https://teams.microsoft.com"),
    ("web-github", "git-branch", "GitHub", "https://github.com"),
    ("web-youtube", "play", "YouTube", "https://www.youtube.com"),
    ("web-drive", "folder-open", "Drive", "https://drive.google.com"),
    ("web-maps", "map", "Maps", "https://maps.google.com"),
    ("web-settings", "settings", "Ajustes de Windows", "ms-settings:"),
]

_PC_KEYS: list[tuple[str, str, str, str]] = [
    ("keys-desktop", "monitor", "Mostrar escritorio", "win+d"),
    ("keys-lock", "lock", "Bloquear PC", "win+l"),
    ("keys-snip", "scissors", "Captura de pantalla", "win+shift+s"),
    ("keys-switch", "shuffle", "Cambiar de ventana", "alt+tab"),
    ("keys-taskview", "panels-top-left", "Vista de tareas", "win+tab"),
    ("keys-close", "circle-x", "Cerrar ventana", "alt+f4"),
    ("keys-dictate", "mic", "Dictado de Windows", "win+h"),
    ("keys-newtab", "plus", "Nueva pestaña", "ctrl+t"),
    ("keys-closetab", "minus", "Cerrar pestaña", "ctrl+w"),
    ("keys-reopentab", "undo-2", "Reabrir pestaña", "ctrl+shift+t"),
    ("keys-fullscreen", "maximize", "Pantalla completa", "f11"),
    ("keys-copy", "clipboard", "Copiar", "ctrl+c"),
    ("keys-paste", "clipboard-paste", "Pegar", "ctrl+v"),
    ("keys-playpause", "circle-play", "Reproducir / pausa", "playpause"),
    ("keys-next", "skip-forward", "Siguiente pista", "next"),
    ("keys-prev", "skip-back", "Pista anterior", "prev"),
    ("keys-mute", "volume-x", "Silenciar", "mute"),
    ("keys-volup", "volume-2", "Subir volumen", "volup"),
    ("keys-voldown", "volume-1", "Bajar volumen", "voldown"),
]

_PHONE_APPS: list[tuple[str, str, str, str]] = [
    ("phone-chrome", "globe", "Chrome", "com.android.chrome"),
    ("phone-youtube", "play", "YouTube", "com.google.android.youtube"),
    ("phone-gmail", "mail", "Gmail", "com.google.android.gm"),
    ("phone-outlook", "mail", "Outlook", "com.microsoft.office.outlook"),
    ("phone-teams", "message-square", "Teams", "com.microsoft.teams"),
    ("phone-maps", "map", "Maps", "com.google.android.apps.maps"),
    ("phone-calendar", "calendar", "Calendario", "com.google.android.calendar"),
    ("phone-spotify", "music", "Spotify", "com.spotify.music"),
    ("phone-whatsapp", "message-circle", "WhatsApp", "com.whatsapp"),
    ("phone-claude", "sparkles", "Claude", "com.anthropic.claude"),
    ("phone-camera", "camera", "Cámara", "com.sec.android.app.camera"),
    ("phone-clock", "alarm-clock", "Reloj", "com.sec.android.app.clockpackage"),
    ("phone-calc", "calculator", "Calculadora", "com.sec.android.app.popupcalculator"),
    ("phone-settings", "settings", "Ajustes", "com.android.settings"),
]


def catalog(apps: list[dict[str, str]]) -> list[dict[str, Any]]:
    """Atajos predefinidos. Las aplicaciones del PC se resuelven contra las instaladas (`apps`)."""
    out: list[dict[str, Any]] = []
    for key, icon, label, patterns in _PC_APPS:
        found = find_app(apps, patterns)
        out.append(
            {
                "key": key, "group": "Aplicaciones del PC", "icon": icon, "label": label,
                "target": "pc", "kind": "app", "value": found["id"] if found else "",
                "available": found is not None,
            }
        )
    for key, icon, label, value in _PC_WEB:
        out.append({"key": key, "group": "Web (en el PC)", "icon": icon, "label": label,
                    "target": "pc", "kind": "url", "value": value, "available": True})
    for key, icon, label, value in _PC_KEYS:
        out.append({"key": key, "group": "Teclas del PC", "icon": icon, "label": label,
                    "target": "pc", "kind": "keys", "value": value, "available": True})
    for key, icon, label, value in _PHONE_APPS:
        out.append({"key": key, "group": "Aplicaciones del móvil", "icon": icon, "label": label,
                    "target": "phone", "kind": "app", "value": value, "available": True})
    return out
