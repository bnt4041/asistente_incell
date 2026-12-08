"""Acceso a la IA generativa: la de la nube con la clave del propio usuario, o un modelo local.

Proveedores (`llm/providers.py`): Anthropic, OpenAI, DeepSeek, cualquier API compatible con OpenAI y el
motor local (llama.cpp, `llm/local.py`). La persona añade modelos y elige el activo desde el panel
(Ajustes → IA); si no ha elegido ninguno se usa Claude con la clave de Anthropic, como siempre.

Las claves se guardan en el almacén de secretos del sistema (`secrets_store`) o, si no hay, se leen de
la variable de entorno del proveedor (`ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, `DEEPSEEK_API_KEY`). Nunca
se devuelven por la API del panel. Solo se envía a un modelo lo que la persona pide con un botón.
"""

from __future__ import annotations

import json
import os
import re
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import Any

from .llm.chat import ChatError, openai_complete
from .llm.local import CATALOG, Http, LocalEngine, LocalError
from .llm.providers import KEY_RE as PROVIDER_KEY_RE
from .llm.providers import PROVIDERS, Provider, ProviderError
from .llm.registry import Registry
from .secrets_store import SecretStore

API_URL = "https://api.anthropic.com/v1/messages"
API_VERSION = "2023-06-01"
DEFAULT_MODEL = "claude-haiku-5-5"
SECRET_NAME = "anthropic-api-key"
KEY_RE = re.compile(r"^[A-Za-z0-9._\-]{20,400}$")
TIMEOUT = 60


class AIError(Exception):
    """Fallo al usar la IA. `status` es el código HTTP que el panel debe recibir."""

    def __init__(self, message: str, status: int = 502) -> None:
        super().__init__(message)
        self.status = status


def anthropic_complete(
    api_key: str, model: str, system: str, user: str, *, timeout: float = TIMEOUT, max_tokens: int = 4096
) -> str:
    """Una llamada a la API de mensajes; devuelve el texto de la respuesta."""
    body = json.dumps(
        {"model": model, "max_tokens": max_tokens, "system": system, "messages": [{"role": "user", "content": user}]}
    ).encode()
    request = urllib.request.Request(
        API_URL,
        data=body,
        method="POST",
        headers={
            "content-type": "application/json",
            "x-api-key": api_key,
            "anthropic-version": API_VERSION,
            "user-agent": "asistente",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310 (URL fija, https)
            data = json.loads(response.read())
    except urllib.error.HTTPError as exc:
        detail = ""
        try:
            detail = str(json.loads(exc.read()).get("error", {}).get("message", ""))[:200]
        except (ValueError, AttributeError):
            pass
        if exc.code in (401, 403):
            raise AIError("La API rechazó la clave. Revísala en Ajustes.", 502) from exc
        if exc.code == 429:
            raise AIError("Demasiadas peticiones a la API: espera un momento.", 502) from exc
        raise AIError(f"La API respondió con el error {exc.code}. {detail}".strip(), 502) from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise AIError("No se pudo conectar con la API de Anthropic (¿hay internet?).", 502) from exc
    parts = data.get("content") if isinstance(data, dict) else None
    text = "".join(p.get("text", "") for p in parts or [] if isinstance(p, dict) and p.get("type") == "text")
    if not text.strip():
        raise AIError("La IA devolvió una respuesta vacía.", 502)
    return text


class AIService:
    def __init__(
        self,
        store: SecretStore,
        complete: Callable[[str, str], str] | None = None,
        model: str | None = None,
        environ: dict[str, str] | None = None,
        data_dir: Path | None = None,
        *,
        http: Http | None = None,
        popen: Callable[..., Any] | None = None,
    ) -> None:
        self._store = store
        self._complete = complete
        self._usage_lock = threading.Lock()
        self._usage: dict[str, Any] = {"day": "", "calls": 0, "errors": 0, "last": 0.0}
        self._environ = os.environ if environ is None else environ
        self.model = model or self._environ.get("ASISTENTE_AI_MODEL") or DEFAULT_MODEL
        # Sin `data_dir` (pruebas) el registro vive en memoria y el motor local queda desactivado.
        self.registry = Registry(data_dir / "llm.json" if data_dir else None)
        self.local = LocalEngine(
            data_dir / "llm" if data_dir else None,
            http=http,
            popen=popen,
            on_model_added=self._local_added,
            on_model_removed=lambda file: self.registry.remove(Registry.model_id("local", file)),
        )

        self.local.keep_ready = self.registry.keep_ready

    def shutdown(self) -> None:
        self.local.stop()

    # --- IA local lista (precarga) ---------------------------------------------------------------

    def warm(self, model_id: str | None = None) -> bool:
        """Carga en segundo plano el modelo local (`model_id`, o el activo) para que la primera pregunta no espere.

        No bloquea ni falla: si el modelo no es local, no está listo o ya está cargado, no hace nada (False).
        """
        entry = (self.registry.get(model_id) if model_id else None) or self._active_entry()
        if entry is None or PROVIDERS[entry["provider"]].kind != "local" or not self._usable(entry)[0]:
            return False
        return self.local.preload(entry["model"])

    def warm_on_start(self) -> bool:
        """Al arrancar el asistente: si la persona quiere la IA local lista y el modelo activo es local, la carga."""
        return self.registry.keep_ready and self.warm()

    def set_keep_ready(self, value: bool) -> None:
        self.registry.set_keep_ready(value)
        self.local.set_keep_ready(self.registry.keep_ready)
        if self.registry.keep_ready:
            self.warm()

    def _local_added(self, file: str) -> None:
        label = next((c["label"] for c in CATALOG if c["file"] == file), file.removesuffix(".gguf"))
        self.registry.add("local", file, label)

    # --- claves ----------------------------------------------------------------------------------

    def key_for(self, provider_id: str) -> tuple[str | None, str | None]:
        provider = PROVIDERS[provider_id]
        stored = self._store.get(provider.secret) if provider.secret else None
        if stored:
            return stored, "store"
        env = self._environ.get(provider.env, "").strip() if provider.env else ""
        return (env, "env") if env else (None, None)

    def _key(self) -> tuple[str | None, str | None]:
        return self.key_for("anthropic")

    def set_provider_key(self, provider_id: str, key: str) -> None:
        provider = PROVIDERS.get(provider_id)
        if provider is None or not provider.secret:
            raise AIError("Ese proveedor no usa clave.", 422)
        key = key.strip()
        if not (KEY_RE if provider_id == "anthropic" else PROVIDER_KEY_RE).match(key):
            raise AIError("Esa clave no tiene el formato de una clave de API.", 422)
        self._store.set(provider.secret, key)

    def clear_provider_key(self, provider_id: str) -> None:
        provider = PROVIDERS.get(provider_id)
        if provider is not None and provider.secret:
            self._store.delete(provider.secret)

    def set_key(self, key: str) -> None:
        self.set_provider_key("anthropic", key)

    def clear_key(self) -> None:
        self.clear_provider_key("anthropic")

    # --- estado ----------------------------------------------------------------------------------

    def _usable(self, entry: dict[str, str]) -> tuple[bool, str]:
        """¿Se puede usar este modelo ahora mismo? (y, si no, por qué)."""
        provider = PROVIDERS[entry["provider"]]
        if provider.kind == "local":
            if self.local.runtime_variant() is None:
                return False, "Falta instalar el motor local"
            if not self.local.model_path(entry["model"]).is_file():
                return False, "Modelo no descargado"
            return True, ""
        if provider.needs_key and not self.key_for(provider.id)[0]:
            return False, "Falta la clave de la API"
        if provider.custom_url and not self.registry.custom_base_url:
            return False, "Falta la dirección de la API"
        return True, ""

    def _active_entry(self) -> dict[str, str] | None:
        return self.registry.get(self.registry.active) if self.registry.active else None

    def status(self) -> dict[str, Any]:
        entry = self._active_entry()
        if entry is not None:
            ok, _ = self._usable(entry)
            provider = PROVIDERS[entry["provider"]]
            return {
                "configured": ok or bool(self._complete),
                "source": self.key_for(provider.id)[1] if provider.secret else "local",
                "model": entry["model"], "active": entry["id"], "provider": provider.id, "label": entry["label"],
            }
        key, source = self._key()
        return {
            "configured": bool(key or self._complete), "source": source, "model": self.model,
            "active": None, "provider": "anthropic", "label": self.model,
        }

    def state(self) -> dict[str, Any]:
        """Todo lo que el panel necesita para Ajustes → IA."""
        providers = []
        for p in PROVIDERS.values():
            key, source = self.key_for(p.id) if p.secret else (None, None)
            providers.append({
                "id": p.id, "name": p.name, "kind": p.kind, "needs_key": p.needs_key, "custom_url": p.custom_url,
                "base_url": self.registry.custom_base_url if p.custom_url else p.base_url,
                "key_configured": bool(key), "key_source": source, "key_hint": p.key_hint, "docs": p.docs,
                "suggested": [{"model": m, "label": label} for m, label in p.suggested],
            })
        models = []
        for m in self.registry.models:
            ok, why = self._usable(m)
            models.append({**m, "ready": ok, "why": why})
        return {
            "status": self.status(), "providers": providers, "models": models, "active": self.registry.active,
            "default_model": self.model, "local": self.local.status(), "keep_ready": self.registry.keep_ready,
        }

    # --- llamadas --------------------------------------------------------------------------------

    def complete(self, system: str, user: str, *, max_tokens: int = 4096, model_id: str | None = None) -> str:
        """Bloqueante: llamar desde un hilo (`asyncio.to_thread`). Usa el modelo activo, o `model_id` si existe."""
        if self._complete is not None:
            return self._complete(system, user)
        entry = (self.registry.get(model_id) if model_id else None) or self._active_entry()
        if entry is None:
            key, _ = self._key()
            if not key:
                raise AIError("Falta la clave de la API de Anthropic: añádela en Ajustes del panel.", 409)
            try:
                text = anthropic_complete(key, self.model, system, user, max_tokens=max_tokens)
            except Exception:
                self._count(False)
                raise
            self._count(True)
            return text
        return self.complete_with(entry, system, user, max_tokens=max_tokens)

    # --- uso (para el widget «Equipo») -----------------------------------------------------------

    def _count(self, ok: bool) -> None:
        today = time.strftime("%Y-%m-%d")
        with self._usage_lock:
            if self._usage["day"] != today:
                self._usage.update(day=today, calls=0, errors=0)
            self._usage["calls" if ok else "errors"] += 1
            self._usage["last"] = time.time()

    def usage(self) -> dict[str, Any]:
        """Llamadas a la IA de hoy: `{"calls", "errors", "last"}`."""
        today = time.strftime("%Y-%m-%d")
        with self._usage_lock:
            if self._usage["day"] != today:
                return {"calls": 0, "errors": 0, "last": self._usage["last"]}
            return {"calls": self._usage["calls"], "errors": self._usage["errors"], "last": self._usage["last"]}

    def complete_with(self, entry: dict[str, str], system: str, user: str, *, max_tokens: int = 4096) -> str:
        try:
            text = self._complete_entry(entry, system, user, max_tokens=max_tokens)
        except Exception:
            self._count(False)
            raise
        self._count(True)
        return text

    def _complete_entry(self, entry: dict[str, str], system: str, user: str, *, max_tokens: int = 4096) -> str:
        provider: Provider = PROVIDERS[entry["provider"]]
        try:
            if provider.kind == "local":
                return self.local.complete(entry["model"], system, user, max_tokens=max_tokens)
            key, _ = self.key_for(provider.id)
            if provider.needs_key and not key:
                raise AIError(f"Falta la clave de {provider.name}: añádela en Ajustes → IA.", 409)
            if provider.kind == "anthropic":
                return anthropic_complete(key or "", entry["model"], system, user, max_tokens=max_tokens)
            base = self.registry.custom_base_url if provider.custom_url else provider.base_url
            if not base:
                raise AIError("Falta la dirección de la API en Ajustes → IA.", 409)
            return openai_complete(
                base, key or "", entry["model"], system, user, max_tokens=max_tokens, who=f"la API de {provider.name}"
            )
        except LocalError as exc:
            raise AIError(str(exc), exc.status) from exc
        except ChatError as exc:
            raise AIError(str(exc), exc.status) from exc
        except ProviderError as exc:
            raise AIError(str(exc), 422) from exc
