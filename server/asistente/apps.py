"""Aplicaciones instaladas en el PC (menú Inicio de Windows), con caché.

`Get-StartApps` tarda un par de segundos, así que se consulta solo cuando hace falta
y el resultado se guarda unos minutos. El cargador es inyectable para las pruebas.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterable

CREATE_NO_WINDOW = 0x08000000
CACHE_SECONDS = 600

AppList = list[dict[str, str]]


def load_start_apps() -> AppList:
    """Lista `[{"name", "id"}]` de las aplicaciones del menú Inicio (vacía fuera de Windows)."""
    if sys.platform != "win32":
        return []
    script = "[Console]::OutputEncoding=[Text.Encoding]::UTF8; Get-StartApps | ConvertTo-Json -Compress"
    try:
        proc = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script],
            capture_output=True,
            stdin=subprocess.DEVNULL,
            timeout=30,
            creationflags=CREATE_NO_WINDOW,
            check=False,
        )
        data = json.loads(proc.stdout.decode("utf-8-sig") or "[]")
    except (OSError, subprocess.SubprocessError, ValueError):
        return []
    if isinstance(data, dict):
        data = [data]
    apps = [
        {"name": str(d.get("Name", "")), "id": str(d.get("AppID", ""))}
        for d in data
        if isinstance(d, dict) and d.get("Name") and d.get("AppID")
    ]
    return sorted(apps, key=lambda a: a["name"].lower())


class AppsCache:
    def __init__(self, loader: Callable[[], AppList] = load_start_apps, ttl: float = CACHE_SECONDS) -> None:
        self._loader = loader
        self._ttl = ttl
        self._apps: AppList = []
        self._loaded_at: float | None = None
        self._lock = threading.Lock()

    def get(self, *, refresh: bool = False) -> AppList:
        """Bloqueante la primera vez (o al refrescar): llamar desde un hilo."""
        with self._lock:
            stale = self._loaded_at is None or time.monotonic() - self._loaded_at > self._ttl
            if refresh or stale:
                self._apps = self._loader()
                self._loaded_at = time.monotonic()
            return list(self._apps)


def find_app(apps: Iterable[dict[str, str]], patterns: Iterable[str]) -> dict[str, str] | None:
    """Primera aplicación cuyo nombre cumple algún patrón (se prueban en orden de preferencia)."""
    apps = list(apps)
    for pattern in patterns:
        rx = re.compile(pattern, re.IGNORECASE)
        for app in apps:
            if rx.search(app["name"]):
                return app
    return None
