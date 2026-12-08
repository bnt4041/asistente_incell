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


def card(title: str | None = None, *children: dict[str, Any]) -> dict[str, Any]:
    return {"type": "card", "title": title, "children": list(children)}


def text(value: str, *, style: str = "body") -> dict[str, Any]:
    return {"type": "text", "value": value, "style": style}


def stat(label: str, value: str, *, unit: str = "") -> dict[str, Any]:
    return {"type": "stat", "label": label, "value": value, "unit": unit}


def gauge(label: str, value: float, *, max: float = 100.0, unit: str = "%") -> dict[str, Any]:
    return {"type": "gauge", "label": label, "value": round(value, 1), "max": max, "unit": unit}


def progress(label: str, value: float, *, max: float = 100.0) -> dict[str, Any]:
    return {"type": "progress", "label": label, "value": round(value, 1), "max": max}


def item_list(items: list[dict[str, Any]]) -> dict[str, Any]:
    # items: [{"title": ..., "subtitle": ...}]
    return {"type": "list", "items": items}
