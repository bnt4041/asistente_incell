"""Manifiesto de una APP (`app.json`): qué es, qué permisos pide y qué ajustes tiene.

Una APP es una carpeta con `app.json` y un script Python (`main.py` por defecto). El manifiesto se
valida con mucho cuidado porque viene de fuera (un repositorio, un zip o la IA generativa).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

API_VERSION = 1
ID_RE = re.compile(r"^[a-z][a-z0-9_-]{2,29}$")
VERSION_RE = re.compile(r"^\d{1,4}(\.\d{1,4}){0,3}([-+][0-9A-Za-z.-]{1,20})?$")
ENTRY_RE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_./-]{0,60}\.py$")
HOST_RE = re.compile(r"^[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+$")
SIZES = ("s", "m", "l")
# `ai_model`: elegir uno de los modelos de IA de la pestaña IA ("" = el modelo activo). El panel rellena las opciones.
SETTING_TYPES = ("select", "text", "number", "bool", "ai_model")
MAX_SETTINGS = 20

# Permisos que una APP puede pedir. La persona los acepta al activarla.
PERMISSIONS: dict[str, str] = {
    "audio.pc": "Escuchar el sonido que sale por los altavoces del PC",
    "audio.mic": "Escuchar el micrófono del PC",
    "audio.phone": "Escuchar el micrófono del móvil",
    "stt": "Convertir voz en texto en el PC (Whisper local)",
    "ai": "Enviar texto a la IA generativa (el modelo que hayas elegido en la pestaña IA)",
    "network": "Acceder a los sitios web que declare en «network»",
    "notify": "Enviar avisos al móvil",
    "idle": "Mostrar iconos y textos cortos bajo el reloj del móvil en reposo",
    "office": "Leer del Outlook de escritorio los correos sin leer y tus reuniones de hoy y mañana (asunto, hora y enlace), y abrir enlaces de reuniones de Teams",
    "teams": "Ver si estás en una reunión de Teams (micro, cámara, mano) y controlarla: silenciar, cámara, mano y colgar (si la API de Teams no está disponible, pone Teams en primer plano y le manda sus atajos de teclado)",
    "teams.chat": "Leer de Windows los avisos que muestra Teams (remitente y texto de mensajes y llamadas) para reenviarlos al móvil",
}


class ManifestError(ValueError):
    """El manifiesto no es válido."""


@dataclass(frozen=True)
class Setting:
    key: str
    label: str
    type: str
    default: Any
    options: tuple[tuple[str, str], ...] = ()  # (valor, etiqueta) para `select`

    def public(self) -> dict[str, Any]:
        out: dict[str, Any] = {"key": self.key, "label": self.label, "type": self.type, "default": self.default}
        if self.type == "select":
            out["options"] = [{"value": v, "label": label} for v, label in self.options]
        return out

    def coerce(self, value: Any) -> Any:
        """Valida un valor guardado o recibido; lanza `ManifestError` si no encaja."""
        if self.type == "bool":
            if not isinstance(value, bool):
                raise ManifestError(f"«{self.label}» debe ser sí o no")
            return value
        if self.type == "number":
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise ManifestError(f"«{self.label}» debe ser un número")
            return value
        if not isinstance(value, str) or len(value) > 200 or any(ord(c) < 32 for c in value):
            raise ManifestError(f"«{self.label}» no es un texto válido")
        if self.type == "select" and value not in {v for v, _ in self.options}:
            raise ManifestError(f"«{self.label}»: opción no válida")
        return value


@dataclass(frozen=True)
class Manifest:
    id: str
    name: str
    version: str
    description: str
    author: str
    icon: str
    entry: str
    size: str
    permissions: tuple[str, ...]
    network: tuple[str, ...]
    settings: tuple[Setting, ...] = field(default_factory=tuple)
    homepage: str = ""

    def public(self) -> dict[str, Any]:
        return {
            "id": self.id, "name": self.name, "version": self.version, "description": self.description,
            "author": self.author, "icon": self.icon, "size": self.size, "homepage": self.homepage,
            "permissions": [{"id": p, "text": PERMISSIONS[p]} for p in self.permissions],
            "network": list(self.network),
            "settings": [s.public() for s in self.settings],
        }

    def defaults(self) -> dict[str, Any]:
        return {s.key: s.default for s in self.settings}

    def clean_settings(self, values: dict[str, Any]) -> dict[str, Any]:
        """Ajustes válidos: lo desconocido se descarta; lo no válido lanza `ManifestError`."""
        by_key = {s.key: s for s in self.settings}
        return {k: by_key[k].coerce(v) for k, v in values.items() if k in by_key}


def _text(data: dict[str, Any], key: str, limit: int, *, required: bool = False, default: str = "") -> str:
    value = data.get(key, default)
    if value is None:
        value = default
    if not isinstance(value, str):
        raise ManifestError(f"«{key}» debe ser un texto")
    value = value.strip()
    if required and not value:
        raise ManifestError(f"Falta «{key}»")
    if len(value) > limit:
        raise ManifestError(f"«{key}» es demasiado largo (máximo {limit} caracteres)")
    if any(ord(c) < 32 and c != "\n" for c in value):
        raise ManifestError(f"«{key}» tiene caracteres no permitidos")
    return value


def _setting(raw: Any) -> Setting:
    if not isinstance(raw, dict):
        raise ManifestError("Cada ajuste debe ser un objeto")
    key = _text(raw, "key", 30, required=True)
    if not re.match(r"^[a-z][a-z0-9_]{0,29}$", key):
        raise ManifestError(f"Ajuste «{key}»: la clave solo admite minúsculas, números y _")
    label = _text(raw, "label", 100, required=True)
    kind = raw.get("type")
    if kind not in SETTING_TYPES:
        raise ManifestError(f"Ajuste «{key}»: el tipo debe ser uno de {', '.join(SETTING_TYPES)}")
    options: tuple[tuple[str, str], ...] = ()
    if kind == "select":
        raw_options = raw.get("options")
        if not isinstance(raw_options, list) or not 1 <= len(raw_options) <= 60:
            raise ManifestError(f"Ajuste «{key}»: «options» debe ser una lista de 1 a 60 opciones")
        pairs = []
        for option in raw_options:
            if not isinstance(option, dict):
                raise ManifestError(f"Ajuste «{key}»: opción no válida")
            pairs.append((_text(option, "value", 40, required=True), _text(option, "label", 60, required=True)))
        options = tuple(pairs)
    default = raw.get("default", {"bool": False, "number": 0, "select": options[0][0] if options else "", "text": "", "ai_model": ""}[kind])
    setting = Setting(key, label, kind, default, options)
    setting.coerce(default)
    return setting


def parse_manifest(data: Any) -> Manifest:
    """Valida el contenido de `app.json`."""
    if not isinstance(data, dict):
        raise ManifestError("app.json debe ser un objeto JSON")
    app_id = _text(data, "id", 30, required=True)
    if not ID_RE.match(app_id):
        raise ManifestError("«id»: de 3 a 30 caracteres, minúsculas, números, - o _, empezando por letra")
    api = data.get("api", API_VERSION)
    if api != API_VERSION:
        raise ManifestError(f"Esta APP usa la API {api}; este asistente entiende la API {API_VERSION}")
    version = _text(data, "version", 30, required=True)
    if not VERSION_RE.match(version):
        raise ManifestError("«version» debe parecerse a 1.0.0")
    entry = _text(data, "entry", 60, default="main.py")
    if not ENTRY_RE.match(entry) or ".." in entry or entry.startswith("/") or "//" in entry:
        raise ManifestError("«entry» debe ser un fichero .py dentro de la carpeta de la APP")
    size = _text(data, "size", 1, default="m")
    if size not in SIZES:
        raise ManifestError("«size» debe ser s, m o l")
    perms = data.get("permissions", [])
    if not isinstance(perms, list) or not all(isinstance(p, str) for p in perms):
        raise ManifestError("«permissions» debe ser una lista de textos")
    unknown = [p for p in perms if p not in PERMISSIONS]
    if unknown:
        raise ManifestError(f"Permisos desconocidos: {', '.join(unknown)}")
    network = data.get("network", [])
    if not isinstance(network, list) or len(network) > 10 or not all(isinstance(h, str) for h in network):
        raise ManifestError("«network» debe ser una lista de hasta 10 dominios")
    hosts = tuple(h.strip().lower() for h in network)
    if any(not HOST_RE.match(h) for h in hosts):
        raise ManifestError("«network» solo admite nombres de dominio (por ejemplo api.ejemplo.com)")
    if hosts and "network" not in perms:
        raise ManifestError("Para usar «network» hay que pedir el permiso «network»")
    if "network" in perms and not hosts:
        raise ManifestError("El permiso «network» necesita al menos un dominio en «network»")
    raw_settings = data.get("settings", [])
    if not isinstance(raw_settings, list) or len(raw_settings) > MAX_SETTINGS:
        raise ManifestError(f"«settings» debe ser una lista de hasta {MAX_SETTINGS} ajustes")
    settings = tuple(_setting(s) for s in raw_settings)
    if len({s.key for s in settings}) != len(settings):
        raise ManifestError("Hay ajustes con la misma clave")
    homepage = _text(data, "homepage", 200)
    if homepage and not homepage.lower().startswith(("https://", "http://")):
        raise ManifestError("«homepage» debe ser una dirección web")
    return Manifest(
        id=app_id,
        name=_text(data, "name", 40, required=True),
        version=version,
        description=_text(data, "description", 400),
        author=_text(data, "author", 60),
        icon=_text(data, "icon", 30, default="▦"),
        entry=entry,
        size=size,
        permissions=tuple(dict.fromkeys(perms)),
        network=hosts,
        settings=settings,
        homepage=homepage,
    )
