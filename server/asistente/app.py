"""Aplicación FastAPI: WebSocket para la app móvil, endpoint de hooks y panel local."""

from __future__ import annotations

import asyncio
import contextlib
import hmac
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, Header, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse

from . import protocol
from .admin import build_admin_router, lan_ip, mount_panel
from .ai import AIService
from .apk import apk_info, find_apk, update_info
from .apps import AppsCache
from .config import Config
from .hub import Hub
from .layout import LayoutStore, prune, with_landscape
from .pairing import PairingStore, pair_link, render_error_page, render_pair_page, safe_host
from .plugins import Plugin, default_plugins
from .plugins.claude_events import ClaudeEvents
from .plugins.shortcuts import Shortcuts
from .security import require_local
from .shortcuts import Runner, ShortcutStore, public_view

HELLO_TIMEOUT = 5.0

# La página pública de vinculación solo carga su propia hoja de estilos.
PAIR_PAGE_HEADERS = {
    "Cache-Control": "no-store",
    "Referrer-Policy": "no-referrer",
    "Content-Security-Policy": "default-src 'none'; style-src 'self'; img-src 'self'",
}


def create_app(
    config: Config,
    plugins: list[Plugin] | None = None,
    claude_settings_file: Path | None = None,
    apk_file: Path | None = None,
    runner: Runner | None = None,
    apps_cache: AppsCache | None = None,
    ai_service: AIService | None = None,
) -> FastAPI:
    hub = Hub(speak=config.speak)
    pairing_store = PairingStore()

    def apk_provider() -> Path | None:
        candidate = apk_file if apk_file is not None else find_apk()
        return candidate if candidate is not None and candidate.is_file() else None

    # Atajos y diseño del launcher viven junto a la configuración (en memoria si no hay fichero).
    base = config.path.parent if config.path else None
    shortcut_store = ShortcutStore(base / "shortcuts.json" if base else None)
    layout_store = LayoutStore(base / "layout.json" if base else None)
    runner = runner or Runner()
    apps_cache = apps_cache or AppsCache()

    def layout_message() -> dict[str, Any]:
        stored = shortcut_store.list()
        # El horizontal se deriva del vertical (mismas páginas): el móvil elige según su orientación.
        layout = with_landscape(prune(layout_store.get(), [s["id"] for s in stored]))
        grids = [layout, layout["landscape"]]
        used = {t["ref"] for g in grids for page in g["pages"] for t in page["tiles"] if t["type"] == "shortcut"}
        return protocol.layout(layout, [public_view(s) for s in stored if s["id"] in used])

    hub.layout_message = layout_message

    plugin_list = list(plugins if plugins is not None else default_plugins())
    plugin_list.append(Shortcuts(shortcut_store, runner))
    for plugin in plugin_list:
        hub.register(plugin)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        await hub.start(config.disabled_plugins)
        try:
            yield
        finally:
            await hub.shutdown()

    app = FastAPI(title="asistente", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.hub = hub
    app.state.pairing = pairing_store

    @app.get("/health")
    async def health() -> dict[str, Any]:
        return {"ok": True, "protocol": protocol.PROTOCOL_VERSION, "clients": hub.client_count}

    # --- Rutas públicas en la LAN: las usa el móvil antes de tener token ----------------------

    @app.get("/download/asistente.apk")
    async def download_apk() -> FileResponse:
        apk = apk_provider()
        if apk is None:
            raise HTTPException(status_code=404, detail="APK no disponible en este PC")
        return FileResponse(apk, media_type="application/vnd.android.package-archive", filename="asistente.apk")

    @app.get("/api/app/version")
    async def app_version() -> JSONResponse:
        """Versión del APK que ofrece este PC: la app instalada la consulta para actualizarse."""
        return JSONResponse(update_info(apk_provider()), headers={"Cache-Control": "no-store"})

    @app.get("/api/pair/{code}")
    async def pair_exchange(code: str, request: Request) -> JSONResponse:
        """Canjea el código del QR por los datos de conexión (lo usa «Escanear QR» de la app)."""
        headers = {"Cache-Control": "no-store"}
        if pairing_store.locked():
            return JSONResponse({"error": "demasiados intentos"}, status_code=429, headers=headers)
        if not pairing_store.validate(code):
            return JSONResponse({"error": "código no válido o caducado"}, status_code=404, headers=headers)
        host = safe_host(request.headers.get("host", ""), lan_ip())
        return JSONResponse({"host": host, "port": config.port, "token": config.token}, headers=headers)

    @app.get("/pair/{code}", response_class=HTMLResponse)
    async def pair_page(code: str, request: Request) -> HTMLResponse:
        if pairing_store.locked():
            return HTMLResponse(
                render_error_page("Demasiados intentos. Espera un minuto."),
                status_code=429,
                headers=PAIR_PAGE_HEADERS,
            )
        if not pairing_store.validate(code):
            return HTMLResponse(
                render_error_page("Código no válido o caducado. Genera uno nuevo en el panel del PC."),
                status_code=404,
                headers=PAIR_PAGE_HEADERS,
            )
        host = safe_host(request.headers.get("host", ""), lan_ip())
        link = pair_link(host, config.port, config.token)
        apk = apk_provider()
        size = apk_info(apk).get("size_mb") if apk else None
        return HTMLResponse(render_pair_page(link=link, apk_mb=size), headers=PAIR_PAGE_HEADERS)

    @app.post("/hooks/claude", dependencies=[Depends(require_local)])
    async def claude_hook(
        payload: dict[str, Any], x_asistente_secret: str = Header(default="")
    ) -> dict[str, Any]:
        # Solo desde la propia máquina (require_local) y con el secreto local.
        if not hmac.compare_digest(x_asistente_secret, config.hook_secret):
            raise HTTPException(status_code=401, detail="secreto inválido")
        plugin = hub.plugins.get("claude_events")
        if isinstance(plugin, ClaudeEvents) and hub.is_enabled(plugin.id):
            await plugin.handle_hook(hub, payload)
        return {"ok": True}

    @app.websocket("/ws")
    async def ws_endpoint(ws: WebSocket) -> None:
        await ws.accept()
        try:
            hello = await asyncio.wait_for(ws.receive_json(), HELLO_TIMEOUT)
        except (TimeoutError, WebSocketDisconnect, ValueError):
            with contextlib.suppress(Exception):
                await ws.close(code=4400)
            return

        if hello.get("t") != "hello" or not hmac.compare_digest(
            str(hello.get("token", "")), config.token
        ):
            await ws.send_json(protocol.error("autenticación fallida"))
            await ws.close(code=4401)
            return
        if hello.get("protocol") != protocol.PROTOCOL_VERSION:
            await ws.send_json(protocol.error(f"protocolo no soportado (servidor: v{protocol.PROTOCOL_VERSION})"))
            await ws.close(code=4426)
            return

        device = hello.get("device") or {}
        await hub.connect(
            ws,
            {
                "name": str(device.get("name", "dispositivo")),
                "model": str(device.get("model", "")),
                "app_version": str(device.get("app_version", "")),
                "remote": ws.client.host if ws.client else "",
                # Capacidades opcionales del cliente (hoy: "layout" = launcher con páginas y rejilla).
                "features": [str(f) for f in hello.get("features", []) if isinstance(f, str)][:16]
                if isinstance(hello.get("features"), list)
                else [],
                # Útil para distinguir pestañas o ventanas del panel desde la misma máquina.
                "agent": ws.headers.get("user-agent", "")[:160],
            },
        )
        try:
            while True:
                msg = await ws.receive_json()
                kind = msg.get("t")
                if kind == "ping":
                    await ws.send_json({"t": "pong"})
                elif kind == "action":
                    # Respuesta a un aviso con botones, o acción de un widget.
                    if not hub.resolve(str(msg.get("id", "")), str(msg.get("action", ""))):
                        plugin = hub.plugins.get(str(msg.get("widget", "")))
                        if plugin is not None and hub.is_enabled(plugin.id):
                            await plugin.on_action(hub, str(msg.get("action", "")), msg.get("payload") or {})
        except WebSocketDisconnect:
            pass
        finally:
            hub.disconnect(ws)

    app.state.shortcuts = shortcut_store
    app.state.layout = layout_store
    app.include_router(
        build_admin_router(
            hub,
            config,
            pairing_store,
            apk_provider,
            claude_settings_file,
            shortcut_store=shortcut_store,
            layout_store=layout_store,
            runner=runner,
            apps_cache=apps_cache,
            ai_service=ai_service,
        )
    )
    mount_panel(app)
    return app
