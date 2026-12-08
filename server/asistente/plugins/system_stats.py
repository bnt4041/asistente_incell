"""Widget de rendimiento del equipo (CPU, RAM, disco, red, batería) y, si los hay, el uso de la IA y de Claude."""

from __future__ import annotations

import asyncio
import contextlib
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any

import psutil

from .. import protocol as p
from ..claude_usage import fmt_remaining, fmt_tokens
from . import Plugin

if TYPE_CHECKING:
    from ..ai import AIService
    from ..claude_usage import ClaudeUsage
    from ..hub import Hub

INTERVAL = 2.0
AI_INFO_EVERY = 10.0  # leer el modelo activo toca el almacén de claves: no hace falta cada 2 s


def _gb(n: float) -> str:
    return f"{n / 1e9:.1f}".replace(".", ",") + " GB"


def ai_children(info: dict[str, Any] | None, local: dict[str, Any] | None) -> list[dict[str, Any]]:
    """Qué IA se está usando. `info`: `{"label", "kind", "calls", "errors"}`; `local`: consumo de llama-server."""
    if not info:
        return []
    children = [p.stat("IA activa", info["label"])]
    if info["kind"] == "local":
        if local:
            children.append(p.stat("IA local", f"{_gb(local['ram'])} · CPU {local['cpu']:.0f} %"))
        else:
            children.append(p.stat("IA local", "apagada"))
    if info["calls"] or info["errors"]:
        extra = f" ({info['errors']} con error)" if info["errors"] else ""
        children.append(p.stat("Llamadas a la IA hoy", f"{info['calls']}{extra}"))
    return children


def claude_children(data: dict[str, Any] | None, now: float) -> list[dict[str, Any]]:
    """Uso de Claude: % de los límites del plan si se conocen (línea de estado) y tokens de las sesiones."""
    if not data:
        return []
    limits = data.get("limits") or {}
    usage = data.get("usage") or {}
    five, week = usage.get("five_hour"), usage.get("seven_day") or {}
    children: list[dict[str, Any]] = []
    for name, label in (("five_hour", "Claude 5 h"), ("seven_day", "Claude 7 días")):
        if name in limits:
            window = limits[name]
            children.append(p.progress(f"{label} · reinicia en {fmt_remaining(window['resets_at'] - now)}", window["used"]))
    if five:
        reset = f" · {fmt_remaining(five['resets_at'] - now)}" if "five_hour" not in limits else ""
        children.append(p.stat("Claude 5 h", f"{fmt_tokens(five['tokens'])} tokens{reset}"))
    if week.get("messages"):
        children.append(p.stat("Claude 7 d", f"{fmt_tokens(week['tokens'])} tokens"))
    return children


class SystemStats(Plugin):
    id = "system_stats"
    title = "Equipo"
    size = "m"

    def __init__(self, ai: AIService | None = None, claude: ClaudeUsage | None = None) -> None:
        self.ai = ai
        self.claude = claude
        self._process: psutil.Process | None = None
        self._ai_info: dict[str, Any] | None = None
        self._ai_next = 0.0

    def snapshot(
        self, prev_net: tuple[float, int, int] | None, extra: list[dict[str, Any]] | None = None
    ) -> tuple[dict, tuple[float, int, int]]:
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
        children.extend(extra or [])

        return p.card(self.title, *children), (now, net.bytes_recv, net.bytes_sent)

    # --- IA y Claude -----------------------------------------------------------------------------

    def _read_ai(self) -> dict[str, Any] | None:
        ai = self.ai
        if ai is None:
            return None
        from ..llm.providers import PROVIDERS

        status = ai.status()
        if not status.get("configured"):
            return None
        kind = PROVIDERS[status["provider"]].kind if status.get("provider") in PROVIDERS else "anthropic"
        use = ai.usage()
        return {
            "label": status.get("label") or status.get("model") or "IA",
            "kind": "local" if kind == "local" else "cloud",
            "calls": use["calls"],
            "errors": use["errors"],
        }

    def _local_usage(self) -> dict[str, Any] | None:
        """CPU y RAM de llama-server (`None` si no hay modelo cargado)."""
        pid = self.ai.local.process_id() if self.ai is not None else None
        if pid is None:
            self._process = None
            return None
        try:
            if self._process is None or self._process.pid != pid:
                self._process = psutil.Process(pid)
                self._process.cpu_percent(interval=None)  # la primera lectura siempre es 0
            # CPU del proceso respecto al total del equipo (como el gauge de CPU).
            cpu = self._process.cpu_percent(interval=None) / (psutil.cpu_count() or 1)
            return {"ram": float(self._process.memory_info().rss), "cpu": cpu}
        except psutil.Error:
            self._process = None
            return None

    async def _extra(self) -> list[dict[str, Any]]:
        now = time.monotonic()
        if self.ai is not None and now >= self._ai_next:
            self._ai_next = now + AI_INFO_EVERY
            with contextlib.suppress(Exception):
                self._ai_info = await asyncio.to_thread(self._read_ai)
        children = ai_children(self._ai_info, self._local_usage() if self._ai_info and self._ai_info["kind"] == "local" else None)
        if self.claude is not None:
            children += claude_children(self.claude.cached(), time.time())
        return children

    async def run(self, hub: Hub) -> None:
        psutil.cpu_percent(interval=None)  # la primera lectura siempre es 0.0
        prev: tuple[float, int, int] | None = None
        while True:
            extra: list[dict[str, Any]] = []
            with contextlib.suppress(Exception):  # la IA o Claude nunca deben tirar el widget
                extra = await self._extra()
            ui, prev = self.snapshot(prev, extra)
            await hub.set_widget(self.id, ui)
            await asyncio.sleep(INTERVAL)
