"""Hub central: conexiones de clientes, plugins, estado de widgets y avisos."""

from __future__ import annotations

import asyncio
import contextlib
import time
from collections import deque
from collections.abc import Callable, Iterable
from typing import TYPE_CHECKING, Any, Protocol

from . import protocol
from .appsys.audio import PhoneMic

if TYPE_CHECKING:
    from .plugins import Plugin


class ClientConnection(Protocol):
    async def send_json(self, data: Any) -> None: ...


IDLE_ITEMS_PER_APP = 6
IDLE_ITEMS_TOTAL = 12
IDLE_LEVELS = ("info", "success", "warning", "error", "attention")


def default_screen_settings(speak: bool = True) -> dict[str, Any]:
    return {
        "clock": {"enabled": True, "idle_seconds": 60, "hour24": True, "seconds": False},
        "notices": {"glow": True, "blur": True, "speak": speak, "chime": "bell"},
    }


def clean_idle_items(app: str, items: Any) -> list[dict[str, Any]]:
    """Valida lo que una APP quiere mostrar bajo el reloj: icono (Lucide o emoji), texto corto y nivel."""
    if not isinstance(items, (list, tuple)):
        return []
    clean: list[dict[str, Any]] = []
    for index, item in enumerate(items[:IDLE_ITEMS_PER_APP]):
        if not isinstance(item, dict):
            continue
        icon, text, level = str(item.get("icon", ""))[:30], str(item.get("text", ""))[:40], str(item.get("level", "info"))
        if not icon and not text:
            continue
        clean.append(
            {
                "id": f"{app}:{str(item.get('id', index))[:20]}",
                "app": app,
                "icon": icon,
                "text": text,
                "level": level if level in IDLE_LEVELS else "info",
            }
        )
    return clean


class Hub:
    def __init__(self, *, speak: bool = True) -> None:
        self._clients: dict[ClientConnection, dict[str, Any]] = {}
        self._widgets: dict[str, dict[str, Any]] = {}
        self._rev: dict[str, int] = {}
        self._pending: dict[str, asyncio.Future[str]] = {}
        self._enabled: set[str] = set()
        self._tasks: dict[str, asyncio.Task[None]] = {}
        self.plugins: dict[str, Plugin] = {}
        self.speak_enabled = speak
        # Aspecto del móvil (reloj en reposo, borde y fondo de los avisos): lo fija la aplicación.
        self.screen_settings: dict[str, Any] = default_screen_settings(speak)
        # Iconos y avisos que las APPs ponen bajo el reloj, por APP.
        self._idle: dict[str, list[dict[str, Any]]] = {}
        self.started_at = time.time()
        self.recent: deque[dict[str, Any]] = deque(maxlen=50)
        # Devuelve el mensaje `layout` actual (lo fija la aplicación al crearse).
        self.layout_message: Callable[[], dict[str, Any]] | None = None
        # Micrófono del móvil: audio binario que llega por el WebSocket, para las APPs.
        self.phone_mic = PhoneMic(self)

    # --- plugins -----------------------------------------------------------

    def register(self, plugin: Plugin) -> None:
        self.plugins[plugin.id] = plugin

    def is_enabled(self, plugin_id: str) -> bool:
        return plugin_id in self._enabled

    def widget_list(self) -> list[dict[str, Any]]:
        return [
            {"id": p.id, "title": p.title, "size": p.size}
            for p in self.plugins.values()
            if p.id in self._enabled and p.tile
        ]

    async def start(self, disabled: Iterable[str] = ()) -> None:
        skip = set(disabled)
        for plugin_id in self.plugins:
            if plugin_id not in skip:
                self._start_plugin(plugin_id)

    def _start_plugin(self, plugin_id: str) -> None:
        self._enabled.add(plugin_id)
        self._tasks[plugin_id] = asyncio.create_task(
            self.plugins[plugin_id].run(self), name=f"plugin:{plugin_id}"
        )

    async def enable_plugin(self, plugin_id: str) -> None:
        if plugin_id not in self.plugins or plugin_id in self._enabled:
            return
        self._start_plugin(plugin_id)
        await self.broadcast(protocol.widgets(self.widget_list()))

    async def disable_plugin(self, plugin_id: str) -> None:
        if plugin_id not in self._enabled:
            return
        self._enabled.discard(plugin_id)
        await self._cancel(plugin_id)
        self._widgets.pop(plugin_id, None)
        await self.set_idle(plugin_id, [])
        await self.broadcast(protocol.widgets(self.widget_list()))

    async def _cancel(self, plugin_id: str) -> None:
        task = self._tasks.pop(plugin_id, None)
        if task is not None:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await task

    async def shutdown(self) -> None:
        for plugin_id in list(self._tasks):
            await self._cancel(plugin_id)

    # --- clientes ----------------------------------------------------------

    async def connect(self, client: ClientConnection, info: dict[str, Any] | None = None) -> None:
        """Alta de un cliente ya autenticado: envía `welcome` y el estado actual."""
        from . import __version__

        await client.send_json(protocol.welcome(__version__, self.widget_list()))
        if self.layout_message is not None and "layout" in (info or {}).get("features", []):
            await client.send_json(self.layout_message())
        if "screen" in (info or {}).get("features", []):
            await client.send_json(self.screen_message())
        for widget_id, msg in list(self._widgets.items()):
            if widget_id in self._enabled:
                await client.send_json(msg)
        self._clients[client] = {**(info or {}), "since": time.time()}
        await self.phone_mic.on_connect(client, self._clients[client])

    def disconnect(self, client: ClientConnection) -> None:
        self._clients.pop(client, None)

    @property
    def client_count(self) -> int:
        return len(self._clients)

    def clients_info(self) -> list[dict[str, Any]]:
        return list(self._clients.values())

    def clients(self) -> dict[ClientConnection, dict[str, Any]]:
        return dict(self._clients)

    async def push_layout(self) -> None:
        """Reenvía el diseño a todos los clientes conectados."""
        if self.layout_message is None:
            return
        msg = self.layout_message()
        for client, info in list(self._clients.items()):
            if "layout" not in info.get("features", []):
                continue
            try:
                await client.send_json(msg)
            except Exception:
                self._clients.pop(client, None)

    # --- pantalla: reloj en reposo y avisos -------------------------------------------------------

    def apply_config(self, config: Any) -> None:
        """Toma de la configuración el aspecto del móvil y la voz de los avisos."""
        self.speak_enabled = config.speak
        self.screen_settings = {
            "clock": {
                "enabled": config.idle_clock,
                "idle_seconds": config.idle_seconds,
                "hour24": config.clock_24h,
                "seconds": config.clock_seconds,
            },
            "notices": {"glow": config.glow, "blur": config.blur, "speak": config.speak, "chime": config.chime},
        }

    def idle_items(self) -> list[dict[str, Any]]:
        items = [item for app_items in self._idle.values() for item in app_items]
        return items[:IDLE_ITEMS_TOTAL]

    def screen_message(self) -> dict[str, Any]:
        settings = {**self.screen_settings, "notices": {**self.screen_settings["notices"], "speak": self.speak_enabled}}
        return protocol.screen(settings, self.idle_items())

    async def push_screen(self) -> None:
        """Reenvía el aspecto del móvil (ajustes e iconos del reposo) a los clientes que lo entienden."""
        msg = self.screen_message()
        for client, info in list(self._clients.items()):
            if "screen" not in info.get("features", []):
                continue
            try:
                await client.send_json(msg)
            except Exception:
                self._clients.pop(client, None)

    async def set_idle(self, app: str, items: Any) -> None:
        """Iconos y avisos de una APP bajo el reloj del móvil (lista vacía para quitarlos)."""
        clean = clean_idle_items(app, items)
        if clean == self._idle.get(app, []):
            return
        if clean:
            self._idle[app] = clean
        else:
            self._idle.pop(app, None)
        await self.push_screen()

    async def broadcast(self, msg: dict[str, Any]) -> None:
        for client in list(self._clients):
            try:
                await client.send_json(msg)
            except Exception:
                self._clients.pop(client, None)

    # --- widgets -----------------------------------------------------------

    async def set_widget(self, widget_id: str, ui: dict[str, Any]) -> None:
        rev = self._rev.get(widget_id, 0) + 1
        self._rev[widget_id] = rev
        msg = protocol.widget_state(widget_id, rev, ui)
        self._widgets[widget_id] = msg
        await self.broadcast(msg)

    # --- avisos ------------------------------------------------------------

    def log(self, level: str, title: str, body: str, note: str = "") -> None:
        """Anota una línea en la actividad reciente del panel."""
        self.recent.appendleft(
            {"ts": time.time(), "level": level, "title": title, "body": body, "note": note}
        )

    _log = log

    def _speak(self, kwargs: dict[str, Any]) -> dict[str, Any]:
        kwargs["speak"] = bool(kwargs.get("speak", False)) and self.speak_enabled
        return kwargs

    async def notify(self, title: str, body: str = "", **kwargs: Any) -> str:
        msg = protocol.notify(title, body, **self._speak(kwargs))
        self._log(msg["level"], title, body)
        await self.broadcast(msg)
        return msg["id"]

    async def ask(
        self,
        title: str,
        body: str,
        actions: list[dict[str, str]],
        *,
        timeout: float = 60.0,
        **kwargs: Any,
    ) -> str | None:
        """Envía un aviso con botones y espera la elección (id de acción) o `None` si vence."""
        msg = protocol.notify(
            title, body, actions=actions, expires_in=int(timeout), **self._speak(kwargs)
        )
        fut: asyncio.Future[str] = asyncio.get_running_loop().create_future()
        self._pending[msg["id"]] = fut
        await self.broadcast(msg)
        answer: str | None = None
        try:
            answer = await asyncio.wait_for(fut, timeout)
            return answer
        except TimeoutError:
            return None
        finally:
            self._pending.pop(msg["id"], None)
            self._log(msg["level"], title, body, note=f"respuesta: {answer or 'sin respuesta'}")
            await self.broadcast(protocol.notify_clear(msg["id"]))

    def resolve(self, notify_id: str, action: str) -> bool:
        fut = self._pending.get(notify_id)
        if fut is None or fut.done():
            return False
        fut.set_result(action)
        return True
