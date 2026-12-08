"""Rutas del panel para los modelos de IA (`/admin/llm/...`): claves, modelos, motor local."""

from __future__ import annotations

import asyncio
import time
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from ..ai import AIError, AIService
from .local import LocalError
from .providers import PROVIDERS, ProviderError


class KeyIn(BaseModel):
    api_key: str = Field(max_length=500)


class UrlIn(BaseModel):
    base_url: str = Field(max_length=300)


class ModelIn(BaseModel):
    provider: str = Field(max_length=30)
    model: str = Field(max_length=120)
    label: str = Field(default="", max_length=80)


class ActiveIn(BaseModel):
    id: str | None = Field(default=None, max_length=200)


class TestIn(BaseModel):
    id: str | None = Field(default=None, max_length=200)


class PreloadIn(BaseModel):
    id: str | None = Field(default=None, max_length=200)


class KeepReadyIn(BaseModel):
    enabled: bool


class RuntimeIn(BaseModel):
    variant: str = Field(max_length=20)


class LocalModelIn(BaseModel):
    catalog_id: str | None = Field(default=None, max_length=40)
    repo: str = Field(default="", max_length=200)
    file: str = Field(default="", max_length=200)


def build_llm_router(ai: AIService) -> APIRouter:
    router = APIRouter(prefix="/llm")

    def fail(exc: Exception, status: int = 422) -> HTTPException:
        return HTTPException(status_code=getattr(exc, "status", status), detail=str(exc))

    def provider_or_404(pid: str) -> None:
        if pid not in PROVIDERS:
            raise HTTPException(status_code=404, detail="Proveedor desconocido")

    @router.get("")
    async def state() -> dict[str, Any]:
        return await asyncio.to_thread(ai.state)

    # --- claves y direcciones ---------------------------------------------------------------------

    @router.put("/providers/{pid}/key")
    async def set_key(pid: str, body: KeyIn) -> dict[str, Any]:
        provider_or_404(pid)
        try:
            await asyncio.to_thread(ai.set_provider_key, pid, body.api_key)
        except AIError as exc:
            raise fail(exc) from exc
        except OSError as exc:
            raise HTTPException(status_code=500, detail=str(exc)) from exc
        return await asyncio.to_thread(ai.state)

    @router.delete("/providers/{pid}/key")
    async def clear_key(pid: str) -> dict[str, Any]:
        provider_or_404(pid)
        await asyncio.to_thread(ai.clear_provider_key, pid)
        return await asyncio.to_thread(ai.state)

    @router.put("/providers/custom/url")
    async def set_url(body: UrlIn) -> dict[str, Any]:
        try:
            ai.registry.set_custom_base_url(body.base_url)
        except ProviderError as exc:
            raise fail(exc) from exc
        return await asyncio.to_thread(ai.state)

    # --- modelos -----------------------------------------------------------------------------------

    @router.post("/models")
    async def add_model(body: ModelIn) -> dict[str, Any]:
        if body.provider == "local":
            raise HTTPException(status_code=422, detail="Los modelos locales se añaden descargándolos")
        try:
            ai.registry.add(body.provider, body.model, body.label)
        except ProviderError as exc:
            raise fail(exc) from exc
        return await asyncio.to_thread(ai.state)

    @router.delete("/models/{model_id:path}")
    async def remove_model(model_id: str) -> dict[str, Any]:
        if model_id.startswith("local/"):
            raise HTTPException(status_code=422, detail="Un modelo local se quita borrando su descarga")
        if not ai.registry.remove(model_id):
            raise HTTPException(status_code=404, detail="Ese modelo no está en la lista")
        return await asyncio.to_thread(ai.state)

    @router.put("/active")
    async def set_active(body: ActiveIn) -> dict[str, Any]:
        try:
            ai.registry.set_active(body.id)
        except ProviderError as exc:
            raise fail(exc) from exc
        if ai.registry.keep_ready:
            await asyncio.to_thread(ai.warm)  # el modelo local recién elegido se carga ya, sin esperar a la primera pregunta
        return await asyncio.to_thread(ai.state)

    @router.post("/test")
    async def test_model(body: TestIn) -> dict[str, Any]:
        """Una pregunta mínima al modelo (el activo, o el indicado) para comprobar que responde."""
        entry = ai.registry.get(body.id) if body.id else None
        if body.id and entry is None:
            raise HTTPException(status_code=404, detail="Ese modelo no está en la lista")
        started = time.monotonic()
        try:
            reply = await asyncio.to_thread(
                (lambda: ai.complete_with(entry, TEST_SYSTEM, TEST_USER, max_tokens=40)) if entry else (lambda: ai.complete(TEST_SYSTEM, TEST_USER, max_tokens=40))
            )
        except AIError as exc:
            return {"ok": False, "error": str(exc), "seconds": round(time.monotonic() - started, 1)}
        return {"ok": True, "reply": reply.strip()[:200], "seconds": round(time.monotonic() - started, 1)}

    # --- motor local ---------------------------------------------------------------------------------

    @router.post("/local/runtime")
    async def install_runtime(body: RuntimeIn) -> dict[str, Any]:
        try:
            ai.local.install_runtime(body.variant)
        except LocalError as exc:
            raise fail(exc) from exc
        return await asyncio.to_thread(ai.state)

    @router.post("/local/models")
    async def download_model(body: LocalModelIn) -> dict[str, Any]:
        repo, file = body.repo.strip(), body.file.strip()
        if body.catalog_id:
            from .local import CATALOG

            item = next((c for c in CATALOG if c["id"] == body.catalog_id), None)
            if item is None:
                raise HTTPException(status_code=404, detail="Ese modelo no está en el catálogo")
            repo, file = item["repo"], item["file"]
        try:
            ai.local.download_model(repo, file)
        except LocalError as exc:
            raise fail(exc) from exc
        return await asyncio.to_thread(ai.state)

    @router.post("/local/cancel")
    async def cancel() -> dict[str, Any]:
        ai.local.cancel()
        return await asyncio.to_thread(ai.state)

    @router.delete("/local/models/{file}")
    async def delete_model(file: str) -> dict[str, Any]:
        try:
            await asyncio.to_thread(ai.local.delete_model, file)
        except LocalError as exc:
            raise fail(exc) from exc
        return await asyncio.to_thread(ai.state)

    @router.post("/local/preload")
    async def preload(body: PreloadIn) -> dict[str, Any]:
        """Carga el modelo local (el indicado o el activo) en segundo plano."""
        if body.id and ai.registry.get(body.id) is None:
            raise HTTPException(status_code=404, detail="Ese modelo no está en la lista")
        await asyncio.to_thread(ai.warm, body.id)
        return await asyncio.to_thread(ai.state)

    @router.put("/local/keep-ready")
    async def keep_ready(body: KeepReadyIn) -> dict[str, Any]:
        await asyncio.to_thread(ai.set_keep_ready, body.enabled)
        return await asyncio.to_thread(ai.state)

    @router.post("/local/stop")
    async def stop() -> dict[str, Any]:
        await asyncio.to_thread(ai.local.stop)
        return await asyncio.to_thread(ai.state)

    return router


TEST_SYSTEM = "Eres un asistente. Responde de forma muy breve."
TEST_USER = "Responde solo con la palabra OK."
