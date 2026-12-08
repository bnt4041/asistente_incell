"""Protocolo v1 entre servidor y app (JSON sobre WebSocket).

Los mensajes son diccionarios con un campo `t` (tipo). Se construyen con las
funciones de este módulo para mantener el formato en un único sitio.
"""

from __future__ import annotations

import uuid
from typing import Any

PROTOCOL_VERSION = 1

# --- servidor -> cliente ---------------------------------------------------


def welcome(server_version: str, widgets: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "t": "welcome",
        "protocol": PROTOCOL_VERSION,
        "server_version": server_version,
        "widgets": widgets,
    }


def widgets(widgets: list[dict[str, Any]]) -> dict[str, Any]:
    """Lista completa de widgets activos (se envía cuando un plugin se activa o desactiva)."""
    return {"t": "widgets", "widgets": widgets}


def widget_state(widget: str, rev: int, ui: dict[str, Any]) -> dict[str, Any]:
    return {"t": "widget.state", "widget": widget, "rev": rev, "ui": ui}


def layout(layout: dict[str, Any], shortcuts: list[dict[str, Any]]) -> dict[str, Any]:
    """Diseño del launcher (páginas + rejilla) y atajos disponibles (vista pública).

    Mensaje aditivo de v1: los clientes que no lo conocen lo ignoran y siguen mostrando la lista.
    """
    return {"t": "layout", "layout": layout, "shortcuts": shortcuts}


def screen(settings: dict[str, Any], idle: list[dict[str, Any]]) -> dict[str, Any]:
    """Cómo se ve el móvil: reloj en reposo, avisos y lo que las APPs ponen en el reposo.

    Mensaje aditivo de v1 (solo para los clientes que declaran la capacidad `"screen"`):
    `settings` = `{"clock": {"enabled", "idle_seconds", "hour24", "seconds"}, "notices": {"glow", "blur", "speak", "chime"}}` (`chime`: `off|bell|soft|alert`, el timbre que suena al llegar un aviso);
    `idle` = iconos y avisos bajo el reloj, `[{"id", "app", "icon", "text", "level"}]`.
    """
    return {"t": "screen", **settings, "idle": idle}


def notify(
    title: str,
    body: str = "",
    *,
    level: str = "info",
    speak: bool = False,
    actions: list[dict[str, str]] | None = None,
    expires_in: int | None = None,
    id: str | None = None,
) -> dict[str, Any]:
    return {
        "t": "notify",
        "id": id or uuid.uuid4().hex[:12],
        "level": level,  # info | success | warning | error | attention
        "title": title,
        "body": body,
        "speak": speak,
        "actions": actions or [],  # [{"id": "allow", "label": "Aceptar"}, ...]
        "expires_in": expires_in,
    }


def notify_clear(id: str) -> dict[str, Any]:
    return {"t": "notify.clear", "id": id}


def error(message: str) -> dict[str, Any]:
    return {"t": "error", "message": message}


# --- componentes de UI v1 --------------------------------------------------
# Cada nodo: {"type": ..., props..., "children": [...]}


def card(title: str | None = None, *children: dict[str, Any], icon: str = "", expandable: bool = False) -> dict[str, Any]:
    """Tarjeta. Opcionales y aditivos en v1: `icon` (nombre de icono Lucide o un emoji, junto al título) y
    `expandable` (el cliente ofrece un botón de pantalla completa que muestra la misma tarjeta, más grande)."""
    node: dict[str, Any] = {"type": "card", "title": title, "children": list(children)}
    if icon:
        node["icon"] = icon
    if expandable:
        node["expandable"] = True
    return node


def text(value: str, *, style: str = "body") -> dict[str, Any]:
    return {"type": "text", "value": value, "style": style}


def stat(label: str, value: str, *, unit: str = "") -> dict[str, Any]:
    return {"type": "stat", "label": label, "value": value, "unit": unit}


def gauge(label: str, value: float, *, max: float = 100.0, unit: str = "%") -> dict[str, Any]:
    return {"type": "gauge", "label": label, "value": round(value, 1), "max": max, "unit": unit}


def progress(label: str, value: float, *, max: float = 100.0) -> dict[str, Any]:
    return {"type": "progress", "label": label, "value": round(value, 1), "max": max}


def item_list(items: list[dict[str, Any]]) -> dict[str, Any]:
    # items: [{"title": ..., "subtitle": ..., "tag": ... (opcional)}]
    return {"type": "list", "items": items}


def row(*children: dict[str, Any]) -> dict[str, Any]:
    """Hijos en horizontal, con el mismo ancho (aditivo en v1)."""
    return {"type": "row", "children": list(children)}


def button(
    label: str,
    action: str,
    *,
    payload: dict[str, Any] | None = None,
    style: str = "ghost",
    selected: bool = False,
    icon: str = "",
) -> dict[str, Any]:
    """Botón (`icon`: nombre de icono Lucide, p. ej. "play", o un emoji): al pulsarlo la app envía `{"t": "action", "widget": <id>, "action": action, "payload": payload}`.

    `style`: ghost | primary | danger. `selected` lo resalta (para opciones tipo «chip»).
    """
    node: dict[str, Any] = {"type": "button", "label": label, "action": action, "style": style, "selected": selected}
    if payload:
        node["payload"] = payload
    if icon:
        node["icon"] = icon
    return node
