"""Catálogo de APPs publicadas en un repositorio.

Un catálogo es un `index.json` con una lista de APPs (ver `apps/index.json` y `docs/APPS.md`).
Cada entrada apunta a un repositorio de GitHub (o a un .zip) y, opcionalmente, a una subcarpeta.
Instalar desde el catálogo pasa por el mismo flujo de revisión que cualquier otro origen.
"""

from __future__ import annotations

import json
import re
import time
from collections.abc import Callable
from typing import Any

from .manifest import ID_RE
from .package import PackageError, http_fetch, zip_candidates

DEFAULT_INDEX_URL = "https://raw.githubusercontent.com/bnt4041/asistente_incell/main/apps/index.json"
INDEX_LIMIT = 200_000
CACHE_SECONDS = 600
MAX_ENTRIES = 100
SUBDIR_RE = re.compile(r"^[\w.\- ]+(/[\w.\- ]+)*$")


def parse_index(raw: bytes) -> list[dict[str, str]]:
    """Entradas válidas de un `index.json`; lo que no cumple el formato se descarta."""
    try:
        data = json.loads(raw.decode("utf-8-sig"))
    except (ValueError, UnicodeDecodeError) as exc:
        raise PackageError("El catálogo no es un JSON válido") from exc
    items = data.get("apps") if isinstance(data, dict) else None
    if not isinstance(items, list):
        raise PackageError("El catálogo debe tener una lista «apps»")
    out: list[dict[str, str]] = []
    for item in items[:MAX_ENTRIES]:
        if not isinstance(item, dict):
            continue
        app_id, name, repo = (str(item.get(k, "")).strip() for k in ("id", "name", "repo"))
        subdir = str(item.get("subdir", "")).strip().strip("/")
        if not ID_RE.match(app_id) or not name or len(name) > 40:
            continue
        try:
            zip_candidates(repo, subdir)
        except PackageError:
            continue
        if subdir and (not SUBDIR_RE.match(subdir) or ".." in subdir.split("/")):
            continue
        out.append({
            "id": app_id, "name": name, "repo": repo, "subdir": subdir,
            "description": str(item.get("description", ""))[:300],
            "author": str(item.get("author", ""))[:60],
            "icon": str(item.get("icon", "▦"))[:8],
            "version": str(item.get("version", ""))[:30],
        })
    return out


class RemoteCatalog:
    def __init__(self, url: str = DEFAULT_INDEX_URL, fetch: Callable[..., bytes] = http_fetch) -> None:
        self.url = url
        self._fetch = fetch
        self._cache: tuple[float, list[dict[str, str]]] | None = None

    def get(self, *, refresh: bool = False) -> list[dict[str, str]]:
        """Bloqueante (red): llamar desde un hilo. Lanza `PackageError` si no hay catálogo."""
        now = time.monotonic()
        if not refresh and self._cache is not None and now - self._cache[0] < CACHE_SECONDS:
            return self._cache[1]
        entries = parse_index(self._fetch(self.url, INDEX_LIMIT))
        self._cache = (now, entries)
        return entries

    def status(self) -> dict[str, Any]:
        return {"url": self.url}
