"""Panel local de control: API `/admin/*` y página web en `/` (solo desde este equipo)."""

from __future__ import annotations

import asyncio
import socket
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter, Depends, FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
import segno
from pydantic import BaseModel

from . import __version__, claude_settings, protocol
from .apk import apk_info
from .ai import AIError, AIService
from .apps import AppsCache
from .arrange import ArrangeError, build_prompt, items_of, pack, parse_response, sanitize
from .config import Config, config_path, data_dir, save_config
from .hub import Hub
from .layout import LayoutError, LayoutStore, auto_landscape, normalize_layout, prune
from .pairing import PairingStore
from .secrets_store import default_store
from .security import require_admin, require_local
from .shortcuts import Runner, ShortcutError, ShortcutStore, catalog

STATIC_DIR = Path(__file__).parent / "static"

# Evita que el navegador cargue nada que no sea del propio panel (los textos de los avisos
# pueden venir de nombres de carpeta o mensajes ajenos: se pintan siempre como texto).
PANEL_CSP = (
    "default-src 'self'; style-src 'self'; script-src 'self'; img-src 'self' data:; "
    "connect-src 'self' ws://127.0.0.1:* ws://localhost:*; "
    "frame-ancestors 'none'; base-uri 'none'; form-action 'none'"
)


def lan_ip() -> str:
    """IP local usada para salir a la red (no envía tráfico)."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("10.255.255.255", 1))
            return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"


class SettingsIn(BaseModel):
    speak: bool | None = None


class PluginIn(BaseModel):
    enabled: bool


class HooksIn(BaseModel):
    action: Literal["install", "uninstall"]


class TestIn(BaseModel):
    kind: Literal["success", "attention", "info", "ask"]


class ShortcutIn(BaseModel):
    label: str
    target: Literal["pc", "phone"]
    kind: str
    value: str
    icon: str = ""
    color: str = ""


class PresetsIn(BaseModel):
    keys: list[str]


class ArrangeIn(BaseModel):
    layout: dict[str, Any]
    mode: Literal["ai", "pack"] = "ai"
    hint: str = ""


class AIKeyIn(BaseModel):
    api_key: str


def build_admin_router(
    hub: Hub,
    config: Config,
    pairing_store: PairingStore,
    apk_provider: Callable[[], Path | None],
    claude_settings_file: Path | None = None,
    *,
    shortcut_store: ShortcutStore | None = None,
    layout_store: LayoutStore | None = None,
    runner: Runner | None = None,
    apps_cache: AppsCache | None = None,
    ai_service: AIService | None = None,
) -> APIRouter:
    ai_service = ai_service or AIService(default_store(config.path.parent if config.path else data_dir()))
    shortcut_store = shortcut_store or ShortcutStore()
    layout_store = layout_store or LayoutStore()
    runner = runner or Runner()
    apps_cache = apps_cache or AppsCache()
    router = APIRouter(prefix="/admin", dependencies=[Depends(require_admin)])
    settings_file = claude_settings_file or claude_settings.settings_path()
    background: set[asyncio.Task[Any]] = set()

    def hook_handler() -> dict[str, Any]:
        return claude_settings.hook_handler(config.path or config_path())

    def hooks_status() -> dict[str, Any]:
        return claude_settings.status(settings_file, hook_handler())

    @router.get("/status")
    async def status() -> dict[str, Any]:
        return {
            "version": __version__,
            "protocol": protocol.PROTOCOL_VERSION,
            "uptime": round(time.time() - hub.started_at),
            "port": config.port,
            "host": lan_ip(),
            "speak": hub.speak_enabled,
            "clients": hub.clients_info(),
            "plugins": [
                {"id": p.id, "title": p.title, "enabled": hub.is_enabled(p.id)}
                for p in hub.plugins.values()
            ],
            "hooks": hooks_status(),
            "apk": {**apk_info(apk_provider()), "drop_dir": str(data_dir() / "apk")},
            "recent": list(hub.recent)[:20],
        }

    @router.post("/pair")
    async def new_pairing_code() -> dict[str, Any]:
        """Código temporal + QR. El QR abre en el móvil la página de descarga y vinculación."""
        code, ttl = pairing_store.create()
        url = f"http://{lan_ip()}:{config.port}/pair/{code}"
        qr = segno.make(url, error="m").svg_data_uri(scale=6, border=2, dark="#000", light="#fff")
        return {"url": url, "qr": qr, "expires_in": ttl}

    @router.get("/pairing")
    async def pairing() -> dict[str, Any]:
        host = lan_ip()
        return {"host": host, "port": config.port, "token": config.token, "url": f"ws://{host}:{config.port}/ws"}

    @router.post("/settings")
    async def update_settings(body: SettingsIn) -> dict[str, Any]:
        if body.speak is not None:
            config.speak = body.speak
            hub.speak_enabled = body.speak
        save_config(config)
        return {"ok": True, "speak": hub.speak_enabled}

    @router.post("/plugins/{plugin_id}")
    async def set_plugin(plugin_id: str, body: PluginIn) -> dict[str, Any]:
        if plugin_id not in hub.plugins:
            raise HTTPException(status_code=404, detail="plugin desconocido")
        disabled = set(config.disabled_plugins)
        if body.enabled:
            disabled.discard(plugin_id)
            await hub.enable_plugin(plugin_id)
        else:
            disabled.add(plugin_id)
            await hub.disable_plugin(plugin_id)
        config.disabled_plugins = sorted(disabled)
        save_config(config)
        return {"ok": True, "enabled": hub.is_enabled(plugin_id)}

    @router.post("/hooks")
    async def hooks(body: HooksIn) -> dict[str, Any]:
        try:
            if body.action == "install":
                claude_settings.install(settings_file, hook_handler())
            else:
                claude_settings.uninstall(settings_file)
        except claude_settings.SettingsError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        return hooks_status()

    @router.post("/test")
    async def test(body: TestIn) -> dict[str, Any]:
        if body.kind == "success":
            await hub.notify("Tarea terminada", "Prueba desde el panel", level="success", speak=True)
        elif body.kind == "attention":
            await hub.notify("Claude te necesita", "Prueba desde el panel", level="attention", speak=True)
        elif body.kind == "info":
            await hub.notify("Aviso de prueba", "Sin voz", level="info")
        else:
            task = asyncio.create_task(
                hub.ask(
                    "Prueba con botones",
                    "¿Aceptas?",
                    [{"id": "allow", "label": "Aceptar"}, {"id": "deny", "label": "Rechazar"}],
                    timeout=30,
                    level="attention",
                    speak=True,
                )
            )
            background.add(task)
            task.add_done_callback(background.discard)
        return {"ok": True}

    # --- atajos ------------------------------------------------------------------------------

    def find_shortcut(sid: str) -> dict[str, str]:
        item = shortcut_store.get(sid)
        if item is None:
            raise HTTPException(status_code=404, detail="atajo desconocido")
        return item

    @router.get("/shortcuts")
    async def list_shortcuts() -> dict[str, Any]:
        return {"shortcuts": shortcut_store.list()}

    @router.get("/shortcuts/catalog")
    async def shortcut_catalog(refresh: bool = False) -> dict[str, Any]:
        apps = await asyncio.to_thread(apps_cache.get, refresh=refresh)
        added = shortcut_store.presets_added()
        return {"catalog": [{**c, "added": c["key"] in added} for c in catalog(apps)]}

    @router.get("/apps")
    async def installed_apps(refresh: bool = False) -> dict[str, Any]:
        return {"apps": await asyncio.to_thread(apps_cache.get, refresh=refresh)}

    @router.post("/shortcuts")
    async def create_shortcut(body: ShortcutIn) -> dict[str, Any]:
        try:
            item = shortcut_store.create(body.model_dump())
        except ShortcutError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        await hub.push_layout()
        return item

    @router.put("/shortcuts/{sid}")
    async def update_shortcut(sid: str, body: ShortcutIn) -> dict[str, Any]:
        find_shortcut(sid)
        try:
            item = shortcut_store.update(sid, {**body.model_dump(), "preset": find_shortcut(sid).get("preset", "")})
        except ShortcutError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        await hub.push_layout()
        return item

    @router.delete("/shortcuts/{sid}")
    async def delete_shortcut(sid: str) -> dict[str, Any]:
        find_shortcut(sid)
        shortcut_store.delete(sid)
        await hub.push_layout()
        return {"ok": True}

    @router.post("/shortcuts/{sid}/run")
    async def run_shortcut(sid: str) -> dict[str, Any]:
        """Prueba desde el panel (los atajos del móvil los ejecuta la propia app)."""
        item = find_shortcut(sid)
        if item["target"] != "pc":
            raise HTTPException(status_code=409, detail="Este atajo se ejecuta en el móvil")
        try:
            await asyncio.to_thread(runner.run, item)
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(status_code=500, detail=f"No se pudo ejecutar: {exc}") from exc
        hub.log("info", "Atajo ejecutado", item["label"], note="desde el panel")
        return {"ok": True}

    @router.post("/shortcuts/presets")
    async def add_presets(body: PresetsIn) -> dict[str, Any]:
        apps = await asyncio.to_thread(apps_cache.get)
        by_key = {c["key"]: c for c in catalog(apps)}
        have = shortcut_store.presets_added()
        added: list[dict[str, str]] = []
        skipped: list[str] = []
        for key in body.keys:
            entry = by_key.get(key)
            if entry is None or not entry["available"] or key in have:
                skipped.append(key)
                continue
            added.append(
                shortcut_store.create(
                    {k: entry[k] for k in ("label", "icon", "target", "kind", "value")} | {"preset": key}
                )
            )
            have.add(key)
        if added:
            await hub.push_layout()
        return {"added": added, "skipped": skipped}

    # --- launcher ----------------------------------------------------------------------------

    def layout_reply(layout: dict[str, Any]) -> dict[str, Any]:
        """Diseño vertical + el horizontal que se deriva de él (solo para previsualizar)."""
        return {"layout": layout, "landscape": auto_landscape(layout)}

    @router.get("/layout")
    async def get_layout() -> dict[str, Any]:
        return {
            **layout_reply(layout_store.get()),
            "widgets": [{"id": p.id, "title": p.title} for p in hub.plugins.values() if p.tile],
            "shortcuts": shortcut_store.list(),
        }

    @router.put("/layout")
    async def put_layout(body: dict[str, Any]) -> dict[str, Any]:
        try:
            layout = layout_store.set(body)
        except LayoutError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        await hub.push_layout()
        return layout_reply(layout)

    @router.post("/layout/preview")
    async def preview_layout(body: dict[str, Any]) -> dict[str, Any]:
        """Horizontal automático de un diseño sin guardar (el que se está editando)."""
        try:
            return layout_reply(normalize_layout(body))
        except LayoutError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @router.post("/layout/reset")
    async def reset_layout() -> dict[str, Any]:
        layout = layout_store.reset()
        await hub.push_layout()
        return layout_reply(layout)

    @router.post("/layout/arrange")
    async def arrange_layout(body: ArrangeIn) -> dict[str, Any]:
        """Propone una colocación nueva del diseño que se está editando; no guarda nada."""
        try:
            draft = normalize_layout(body.layout)
        except LayoutError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        stored = {s["id"]: s for s in shortcut_store.list()}
        widgets = {p.id: p.title for p in hub.plugins.values() if p.tile}
        draft = prune(draft, stored)
        items = [i for i in items_of(draft) if i[0] == "shortcut" or i[1] in widgets]
        if not items:
            raise HTTPException(status_code=422, detail="No hay widgets ni atajos que ordenar.")
        columns, rows = draft["columns"], draft["rows"]
        if body.mode == "pack":
            return {**layout_reply(pack(items, columns, rows)), "source": "pack"}
        names = {
            ("widget", wid): {"name": title} for wid, title in widgets.items()
        } | {
            ("shortcut", sid): {"name": s["label"], "where": s["target"]} for sid, s in stored.items()
        }
        system, user = build_prompt(items, names, columns, rows, body.hint)
        try:
            text = await asyncio.to_thread(ai_service.complete, system, user)
            proposal = sanitize(parse_response(text), items, columns, rows)
        except AIError as exc:
            raise HTTPException(status_code=exc.status, detail=str(exc)) from exc
        except ArrangeError as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc
        return {**layout_reply(proposal), "source": "ai"}

    # --- IA ----------------------------------------------------------------------------------

    @router.get("/ai")
    async def ai_status() -> dict[str, Any]:
        return ai_service.status()

    @router.put("/ai")
    async def ai_set_key(body: AIKeyIn) -> dict[str, Any]:
        try:
            await asyncio.to_thread(ai_service.set_key, body.api_key)
        except AIError as exc:
            raise HTTPException(status_code=exc.status, detail=str(exc)) from exc
        except OSError as exc:
            raise HTTPException(status_code=500, detail=str(exc)) from exc
        return ai_service.status()

    @router.delete("/ai")
    async def ai_clear_key() -> dict[str, Any]:
        await asyncio.to_thread(ai_service.clear_key)
        return ai_service.status()

    return router


class RevalidatedStatic(StaticFiles):
    """Ficheros del panel que el navegador revalida siempre: al actualizar el exe no queda JS antiguo."""

    async def get_response(self, path: str, scope: Any) -> Any:
        response = await super().get_response(path, scope)
        response.headers["Cache-Control"] = "no-cache"
        return response


def mount_panel(app: FastAPI) -> None:
    @app.get("/", dependencies=[Depends(require_local)], include_in_schema=False)
    async def index() -> FileResponse:
        return FileResponse(
            STATIC_DIR / "index.html",
            headers={"Cache-Control": "no-store", "Content-Security-Policy": PANEL_CSP},
        )

    @app.get("/emulator", dependencies=[Depends(require_local)], include_in_schema=False)
    async def emulator() -> FileResponse:
        return FileResponse(
            STATIC_DIR / "emulator.html",
            headers={"Cache-Control": "no-store", "Content-Security-Policy": PANEL_CSP},
        )

    app.mount("/static", RevalidatedStatic(directory=STATIC_DIR), name="static")
