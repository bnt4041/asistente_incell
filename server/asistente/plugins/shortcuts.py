"""Plugin «Atajos»: ejecuta en el PC los atajos que pide la app (por id, nunca por contenido)."""

from __future__ import annotations

import asyncio
import time
from collections import deque
from typing import TYPE_CHECKING

from ..shortcuts import Runner, ShortcutStore
from . import Plugin

if TYPE_CHECKING:
    from ..hub import Hub

# Freno ante una app que se descontrole: como mucho 10 ejecuciones cada 10 segundos.
MAX_RUNS = 10
WINDOW = 10.0


class Shortcuts(Plugin):
    id = "shortcuts"
    title = "Atajos desde el móvil"
    tile = False  # no es una tarjeta: solo atiende las pulsaciones de los atajos del PC

    def __init__(self, store: ShortcutStore, runner: Runner) -> None:
        self.store = store
        self.runner = runner
        self._runs: deque[float] = deque()

    def _allowed(self) -> bool:
        now = time.monotonic()
        while self._runs and now - self._runs[0] > WINDOW:
            self._runs.popleft()
        if len(self._runs) >= MAX_RUNS:
            return False
        self._runs.append(now)
        return True

    async def on_action(self, hub: Hub, action: str, payload: dict) -> None:
        if action != "run":
            return
        sc = self.store.get(str(payload.get("id", "")))
        if sc is None or sc["target"] != "pc":
            return
        if not self._allowed():
            hub.log("warning", "Atajo ignorado", sc["label"], note="demasiadas pulsaciones seguidas")
            return
        try:
            await asyncio.to_thread(self.runner.run, sc)
            hub.log("info", "Atajo ejecutado", sc["label"], note="desde el móvil")
        except Exception as exc:  # noqa: BLE001 - se informa al usuario, no se rompe la conexión
            hub.log("error", "No se pudo ejecutar el atajo", sc["label"], note=str(exc))
            await hub.notify("No se pudo ejecutar el atajo", f"{sc['label']}: {exc}", level="error")
