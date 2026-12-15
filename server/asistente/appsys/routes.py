"""Rutas del panel para las APPs (`/admin/store/...`): catálogo, instalación, activación y IA."""

from __future__ import annotations

import asyncio
import secrets
import time
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field

from ..ai import AIError, AIService
from ..layout import LayoutError, LayoutStore, add_widget
from . import audio as audio_mod
from .catalog import RemoteCatalog
from .generator import GeneratorError, generate
from .manager import AppManager, ManagerError
from .package import MAX_ZIP_BYTES, AppPackage, PackageError, fetch_package, read_zip
from .stt import SttService

if TYPE_CHECKING:
    from ..hub import Hub

STAGING_SECONDS = 900
STAGING_MAX = 6
SIZES = {"s": (4, 2), "m": (4, 3), "l": (4, 4)}


class EnableIn(BaseModel):
    granted: list[str] = Field(default_factory=list, max_length=20)


class SettingsIn(BaseModel):
    values: dict[str, Any]


class InspectIn(BaseModel):
    url: str = Field(max_length=300)
    subdir: str = Field(default="", max_length=120)
    sha256: str = Field(default="", max_length=64, pattern=r"^([0-9a-fA-F]{64})?$")


class InstallIn(BaseModel):
    token: str = Field(max_length=64)
    accept_risk: bool = False


class GenerateIn(BaseModel):
    prompt: str = Field(max_length=2000)


class Staging:
    """Paquetes revisados que esperan a que la persona confirme su instalación."""

    def __init__(self) -> None:
        self._items: dict[str, tuple[float, AppPackage]] = {}

    def put(self, pkg: AppPackage) -> str:
        now = time.monotonic()
        self._items = {k: v for k, v in self._items.items() if now - v[0] < STAGING_SECONDS}
        while len(self._items) >= STAGING_MAX:
            self._items.pop(next(iter(self._items)))
        token = secrets.token_urlsafe(12)
        self._items[token] = (now, pkg)
        return token

    def take(self, token: str) -> AppPackage:
        item = self._items.pop(token, None)
        if item is None or time.monotonic() - item[0] > STAGING_SECONDS:
            raise HTTPException(status_code=404, detail="La revisión caducó: vuelve a obtener la APP")
        return item[1]


def review(pkg: AppPackage, token: str) -> dict[str, Any]:
    """Lo que se le enseña a la persona antes de instalar: manifiesto, permisos, avisos y código."""
    sources = {n: d.decode("utf-8", errors="replace") for n, d in pkg.files.items() if n.endswith((".py", ".json"))}
    return {**pkg.report(), "token": token, "sources": sources}


def build_apps_router(
    manager: AppManager,
    hub: Hub,
    layout_store: LayoutStore,
    ai_service: AIService,
    stt: SttService,
    remote: RemoteCatalog,
    *,
    fetch: Callable[..., AppPackage] | None = None,
) -> APIRouter:
    router = APIRouter(prefix="/store")
    staging = Staging()

    def fail(exc: Exception, status: int = 422) -> HTTPException:
        return HTTPException(status_code=status, detail=str(exc))

    @router.get("")
    async def list_apps() -> dict[str, Any]:
        return {**manager.list(), "stt": stt.status()}

    @router.get("/catalog")
    async def catalog(refresh: bool = False) -> dict[str, Any]:
        installed = {a["id"] for a in manager.list()["apps"]}
        try:
            entries = await asyncio.to_thread(remote.get, refresh=refresh)
        except PackageError as exc:
            return {"entries": [], "error": str(exc), "url": remote.url}
        return {"entries": [{**e, "installed": e["id"] in installed} for e in entries], "error": "", "url": remote.url}

    @router.get("/devices")
    async def devices() -> dict[str, Any]:
        try:
            return {**await asyncio.to_thread(audio_mod.list_devices), "error": ""}
        except audio_mod.AudioUnavailable as exc:
            return {"mic": [], "pc": [], "error": str(exc)}

    # --- instalar ------------------------------------------------------------------------------

    @router.post("/inspect")
    async def inspect(body: InspectIn) -> dict[str, Any]:
        try:
            extra = {"sha256": body.sha256} if body.sha256 else {}
            pkg = await asyncio.to_thread(fetch or fetch_package, body.url, body.subdir, **extra)
        except PackageError as exc:
            raise fail(exc) from exc
        return review(pkg, staging.put(pkg))

    @router.post("/inspect-zip")
    async def inspect_zip(request: Request) -> dict[str, Any]:
        declared = request.headers.get("content-length")
        if declared and declared.isdigit() and int(declared) > MAX_ZIP_BYTES:
            raise HTTPException(status_code=413, detail="El zip es demasiado grande")
        data = await request.body()
        try:
            pkg = await asyncio.to_thread(read_zip, data, source="Fichero .zip")
        except PackageError as exc:
            raise fail(exc) from exc
        return review(pkg, staging.put(pkg))

    @router.post("/install")
    async def install(body: InstallIn) -> dict[str, Any]:
        pkg = staging.take(body.token)
        try:
            entry = await manager.install(pkg, accept_risk=body.accept_risk)
        except ManagerError as exc:
            staging._items[body.token] = (time.monotonic(), pkg)  # se puede reintentar (p. ej. aceptando el riesgo)
            raise fail(exc, 409) from exc
        return {"ok": True, "id": entry.manifest.id}

    @router.post("/generate")
    async def generate_app(body: GenerateIn) -> dict[str, Any]:
        try:
            pkg = await asyncio.to_thread(generate, body.prompt, ai_service.complete)
        except AIError as exc:
            raise HTTPException(status_code=exc.status, detail=str(exc)) from exc
        except (GeneratorError, PackageError) as exc:
            raise fail(exc) from exc
        return review(pkg, staging.put(pkg))

    # --- gestionar -----------------------------------------------------------------------------

    @router.post("/{app_id}/enable")
    async def enable(app_id: str, body: EnableIn) -> dict[str, Any]:
        try:
            await manager.enable(app_id, body.granted)
        except ManagerError as exc:
            raise fail(exc, 409) from exc
        return {"ok": True}

    @router.post("/{app_id}/disable")
    async def disable(app_id: str) -> dict[str, Any]:
        await manager.disable(app_id)
        return {"ok": True}

    @router.put("/{app_id}/settings")
    async def settings(app_id: str, body: SettingsIn) -> dict[str, Any]:
        try:
            return {"values": await manager.set_settings(app_id, body.values)}
        except ManagerError as exc:
            raise fail(exc) from exc

    @router.delete("/{app_id}")
    async def remove(app_id: str) -> dict[str, Any]:
        try:
            await manager.remove(app_id)
        except ManagerError as exc:
            raise fail(exc, 409) from exc
        return {"ok": True}

    @router.post("/{app_id}/pin")
    async def pin(app_id: str) -> dict[str, Any]:
        """Añade la casilla de la APP al launcher (primer hueco libre)."""
        try:
            entry = manager.entry(app_id)
        except ManagerError as exc:
            raise fail(exc, 404) from exc
        if app_id not in hub.plugins:
            raise HTTPException(status_code=409, detail="Activa la APP antes de añadirla al launcher")
        w, h = SIZES[entry.manifest.size]
        try:
            layout_store.set(add_widget(layout_store.get(), app_id, w, h, entry.manifest.name))
        except LayoutError as exc:
            raise fail(exc, 409) from exc
        await hub.push_layout()
        return {"ok": True}

    @router.get("/{app_id}/export")
    async def export(app_id: str) -> Response:
        try:
            data = await asyncio.to_thread(manager.export, app_id)
        except ManagerError as exc:
            raise fail(exc, 404) from exc
        return Response(data, media_type="application/zip", headers={"Content-Disposition": f'attachment; filename="{app_id}.zip"'})

    @router.get("/{app_id}/source")
    async def source(app_id: str) -> dict[str, Any]:
        try:
            return {"files": manager.source(app_id)}
        except ManagerError as exc:
            raise fail(exc, 404) from exc

    return router
