"""Eventos de Claude Code (hooks) -> avisos y widget de actividad reciente.

El script `claude_hook.py` envía a `/hooks/claude` el JSON que Claude Code entrega al hook
por stdin. Aquí se traduce a avisos para la app.
"""

from __future__ import annotations

import time
from collections import deque
from pathlib import PurePath
from typing import TYPE_CHECKING, Any

from .. import protocol as p
from . import Plugin

if TYPE_CHECKING:
    from ..hub import Hub

MAX_RECENT = 6


def _project(payload: dict[str, Any]) -> str:
    cwd = payload.get("cwd") or ""
    return PurePath(cwd).name or "sesión"


class ClaudeEvents(Plugin):
    id = "claude_events"
    title = "Claude"
    size = "m"

    def __init__(self) -> None:
        self._recent: deque[dict[str, str]] = deque(maxlen=MAX_RECENT)

    async def run(self, hub: Hub) -> None:
        await self._publish(hub)

    async def handle_hook(self, hub: Hub, payload: dict[str, Any]) -> None:
        event = payload.get("hook_event_name", "")
        project = _project(payload)

        if event == "Stop":
            title, body, level = "Tarea terminada", project, "success"
        elif event == "Notification":
            title = "Claude te necesita"
            body = f"{project}: {payload.get('message', '')}".strip(": ")
            level = "attention"
        else:
            return  # otros eventos se ignoran por ahora

        self._recent.appendleft(
            {"title": title, "subtitle": f"{body} · {time.strftime('%H:%M')}"}
        )
        await hub.notify(title, body, level=level, speak=True)
        await self._publish(hub)

    async def _publish(self, hub: Hub) -> None:
        if self._recent:
            content = p.item_list(list(self._recent))
        else:
            content = p.text("Sin actividad reciente", style="muted")
        await hub.set_widget(self.id, p.card(self.title, content))
