"""Widget de rendimiento del equipo (CPU, RAM, disco, red, batería)."""

from __future__ import annotations

import asyncio
import time
from pathlib import Path
from typing import TYPE_CHECKING

import psutil

from .. import protocol as p
from . import Plugin

if TYPE_CHECKING:
    from ..hub import Hub

INTERVAL = 2.0


class SystemStats(Plugin):
    id = "system_stats"
    title = "Equipo"
    size = "m"

    def snapshot(self, prev_net: tuple[float, int, int] | None) -> tuple[dict, tuple[float, int, int]]:
        cpu = psutil.cpu_percent(interval=None)
        mem = psutil.virtual_memory()
        disk = psutil.disk_usage(Path.home().anchor or "/")
        net = psutil.net_io_counters()
        now = time.monotonic()

        down = up = 0.0
        if prev_net is not None:
            dt = max(now - prev_net[0], 1e-6)
            down = (net.bytes_recv - prev_net[1]) / dt / 1e6
            up = (net.bytes_sent - prev_net[2]) / dt / 1e6

        children = [
            p.gauge("CPU", cpu),
            p.gauge("RAM", mem.percent),
            p.gauge("Disco", disk.percent),
            p.stat("Red ↓", f"{down:.1f}", unit="MB/s"),
            p.stat("Red ↑", f"{up:.1f}", unit="MB/s"),
        ]
        battery = psutil.sensors_battery()
        if battery is not None:
            state = "enchufado" if battery.power_plugged else "descargando"
            children.append(p.progress(f"Batería ({state})", battery.percent))

        return p.card(self.title, *children), (now, net.bytes_recv, net.bytes_sent)

    async def run(self, hub: Hub) -> None:
        psutil.cpu_percent(interval=None)  # la primera lectura siempre es 0.0
        prev: tuple[float, int, int] | None = None
        while True:
            ui, prev = self.snapshot(prev)
            await hub.set_widget(self.id, ui)
            await asyncio.sleep(INTERVAL)
