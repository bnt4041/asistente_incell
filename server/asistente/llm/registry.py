"""Registro de modelos que la persona ha añadido y cuál está activo (`llm.json`)."""

from __future__ import annotations

import contextlib
import json
import os
import threading
from pathlib import Path
from typing import Any

from .providers import MODEL_RE, PROVIDERS, ProviderError, clean_base_url

MAX_MODELS = 60


class Registry:
    """Lista de modelos + modelo activo + dirección del proveedor «otro compatible».

    Sin `path` vive solo en memoria (pruebas). No guarda claves: esas van al almacén de secretos.
    """

    def __init__(self, path: Path | None = None) -> None:
        self.path = path
        self._lock = threading.Lock()
        self.models: list[dict[str, str]] = []
        self.active: str | None = None
        self.custom_base_url = ""
        # Mantener el modelo local cargado en memoria (y cargarlo al arrancar) para que la primera pregunta no espere.
        self.keep_ready = True
        self._load()

    # --- persistencia ---------------------------------------------------------------------------

    def _load(self) -> None:
        if self.path is None:
            return
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if not isinstance(data, dict):
            return
        for item in data.get("models", [])[:MAX_MODELS] if isinstance(data.get("models"), list) else []:
            if isinstance(item, dict):
                with contextlib.suppress(ProviderError):
                    self._add(str(item.get("provider", "")), str(item.get("model", "")), str(item.get("label", "")))
        active = data.get("active")
        self.active = active if isinstance(active, str) and self.get(active) else None
        if isinstance(data.get("keep_ready"), bool):
            self.keep_ready = data["keep_ready"]
        url = data.get("custom_base_url")
        if isinstance(url, str) and url:
            with contextlib.suppress(ProviderError):
                self.custom_base_url = clean_base_url(url)

    def _save(self) -> None:
        if self.path is None:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(
            json.dumps(
                {"models": self.models, "active": self.active, "custom_base_url": self.custom_base_url, "keep_ready": self.keep_ready},
                ensure_ascii=False, indent=1,
            ),
            encoding="utf-8",
        )
        os.replace(tmp, self.path)

    # --- modelos --------------------------------------------------------------------------------

    @staticmethod
    def model_id(provider: str, model: str) -> str:
        return f"{provider}/{model}"

    def get(self, model_id: str) -> dict[str, str] | None:
        return next((m for m in self.models if m["id"] == model_id), None)

    def _add(self, provider: str, model: str, label: str) -> dict[str, str]:
        if provider not in PROVIDERS:
            raise ProviderError("Proveedor desconocido")
        model = model.strip()
        if provider != "local" and not MODEL_RE.match(model):
            raise ProviderError("El nombre del modelo no es válido (por ejemplo gpt-4o-mini)")
        if provider == "local" and not model:
            raise ProviderError("Falta el fichero del modelo")
        label = " ".join(label.split())[:60] or model
        entry = {"id": self.model_id(provider, model), "provider": provider, "model": model, "label": label}
        existing = self.get(entry["id"])
        if existing:
            existing["label"] = label
            return existing
        if len(self.models) >= MAX_MODELS:
            raise ProviderError("Hay demasiados modelos: quita alguno")
        self.models.append(entry)
        return entry

    def add(self, provider: str, model: str, label: str = "") -> dict[str, str]:
        with self._lock:
            entry = self._add(provider, model, label)
            self._save()
            return entry

    def remove(self, model_id: str) -> bool:
        with self._lock:
            entry = self.get(model_id)
            if entry is None:
                return False
            self.models.remove(entry)
            if self.active == model_id:
                self.active = None
            self._save()
            return True

    def set_active(self, model_id: str | None) -> None:
        with self._lock:
            if model_id is not None and self.get(model_id) is None:
                raise ProviderError("Ese modelo no está en la lista")
            self.active = model_id
            self._save()

    def set_custom_base_url(self, url: str) -> None:
        with self._lock:
            self.custom_base_url = clean_base_url(url) if url.strip() else ""
            self._save()

    def set_keep_ready(self, value: bool) -> None:
        with self._lock:
            self.keep_ready = bool(value)
            self._save()

    def snapshot(self) -> dict[str, Any]:
        return {
            "models": [dict(m) for m in self.models], "active": self.active,
            "custom_base_url": self.custom_base_url, "keep_ready": self.keep_ready,
        }
