"""Plugins (widgets). Cada plugin publica estado y avisos en el hub."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from ..hub import Hub


class Plugin:
    """Base de todos los plugins.

    Atributos de clase obligatorios: `id` y `title`. `size` es una pista para la app
    ("s", "m" o "l").
    """

    id: str = ""
    title: str = ""
    size: str = "m"
    # False: el plugin no pinta tarjeta en el móvil (solo atiende acciones).
    tile: bool = True

    async def run(self, hub: Hub) -> None:
        """Tarea de larga duración (se cancela al cerrar el servidor)."""

    async def on_action(self, hub: Hub, action: str, payload: dict) -> None:
        """Acción enviada desde la app para este widget."""


def default_plugins() -> list[Plugin]:
    from .claude_events import ClaudeEvents
    from .system_stats import SystemStats

    return [SystemStats(), ClaudeEvents()]
