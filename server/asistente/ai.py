"""Acceso a la IA generativa (API de Anthropic) con la clave del propio usuario.

La clave se guarda en el almacén de secretos del sistema (`secrets_store`) o, si no hay, se
lee de la variable de entorno `ANTHROPIC_API_KEY`. Nunca se devuelve por la API del panel.
Solo se envía a la API lo que la persona pide con un botón (hoy: los nombres de los widgets y
atajos de su launcher, nunca rutas, comandos ni teclas).
"""

from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.request
from collections.abc import Callable
from typing import Any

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


def anthropic_complete(api_key: str, model: str, system: str, user: str, *, timeout: float = TIMEOUT) -> str:
    """Una llamada a la API de mensajes; devuelve el texto de la respuesta."""
    body = json.dumps(
        {"model": model, "max_tokens": 4096, "system": system, "messages": [{"role": "user", "content": user}]}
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
    ) -> None:
        self._store = store
        self._complete = complete
        self._environ = os.environ if environ is None else environ
        self.model = model or self._environ.get("ASISTENTE_AI_MODEL") or DEFAULT_MODEL

    def _key(self) -> tuple[str | None, str | None]:
        stored = self._store.get(SECRET_NAME)
        if stored:
            return stored, "store"
        env = self._environ.get("ANTHROPIC_API_KEY", "").strip()
        return (env, "env") if env else (None, None)

    def status(self) -> dict[str, Any]:
        key, source = self._key()
        return {"configured": bool(key or self._complete), "source": source, "model": self.model}

    def set_key(self, key: str) -> None:
        key = key.strip()
        if not KEY_RE.match(key):
            raise AIError("Esa clave no tiene el formato de una clave de API.", 422)
        self._store.set(SECRET_NAME, key)

    def clear_key(self) -> None:
        self._store.delete(SECRET_NAME)

    def complete(self, system: str, user: str) -> str:
        """Bloqueante: llamar desde un hilo (`asyncio.to_thread`)."""
        if self._complete is not None:
            return self._complete(system, user)
        key, _ = self._key()
        if not key:
            raise AIError("Falta la clave de la API de Anthropic: añádela en Ajustes del panel.", 409)
        return anthropic_complete(key, self.model, system, user)
