"""Códigos de vinculación temporales y la página pública `/pair/<código>`.

Flujo: el panel genera un código y lo muestra como QR (`http://<ip>:<puerto>/pair/<código>`).
El móvil lo abre, descarga el APK y pulsa "Abrir en la app", que usa el enlace
`asistente://pair?host=…&port=…&token=…`. El token solo se entrega a quien presente un código
válido; los códigos son aleatorios (128 bits), caducan y hay límite de intentos fallidos.

Nota: hoy todo viaja por HTTP en la LAN (sin TLS). Es el mismo nivel de exposición que el
WebSocket de desarrollo; el emparejamiento con TLS lo sustituirá.
"""

from __future__ import annotations

import html
import re
import secrets
import socket
import time
from collections import deque
from collections.abc import Callable
from urllib.parse import urlencode

CODE_TTL = 600  # segundos
MAX_FAILS = 10  # intentos fallidos por ventana
FAIL_WINDOW = 60  # segundos
_HOST_RE = re.compile(r"^[A-Za-z0-9.\-]{1,253}$")


class PairingStore:
    def __init__(self, ttl: int = CODE_TTL, clock: Callable[[], float] = time.monotonic) -> None:
        self.ttl = ttl
        self._clock = clock
        self._codes: dict[str, float] = {}
        self._fails: deque[float] = deque()

    def create(self) -> tuple[str, int]:
        self._prune()
        code = secrets.token_urlsafe(16)
        self._codes[code] = self._clock() + self.ttl
        return code, self.ttl

    def locked(self) -> bool:
        now = self._clock()
        while self._fails and now - self._fails[0] > FAIL_WINDOW:
            self._fails.popleft()
        return len(self._fails) >= MAX_FAILS

    def validate(self, code: str) -> bool:
        """`True` si el código existe y no ha caducado. Los fallos cuentan para el bloqueo."""
        self._prune()
        valid = False
        for known in self._codes:  # comparación en tiempo constante
            if secrets.compare_digest(known, code):
                valid = True
        if not valid:
            self._fails.append(self._clock())
        return valid

    def _prune(self) -> None:
        now = self._clock()
        for code in [c for c, expires in self._codes.items() if expires <= now]:
            del self._codes[code]


def safe_host(host_header: str, fallback: str) -> str:
    """Nombre de host con el que el móvil alcanzó al servidor (sin puerto), o `fallback`."""
    host = host_header.rsplit(":", 1)[0] if host_header.count(":") == 1 else host_header
    return host if _HOST_RE.match(host) else fallback


def pc_name() -> str:
    """Nombre de este equipo en la red (el que el móvil puede usar en lugar de la IP), o vacío si no es válido."""
    name = socket.gethostname().strip().rstrip(".")
    return name if _HOST_RE.match(name) else ""


def pair_link(
    host: str, port: int, token: str, name: str = "", server_id: str = "", bridge: str = "", bridge_key: str = ""
) -> str:
    query: dict[str, object] = {"host": host, "port": port, "token": token}
    if name:
        query["name"] = name  # permite reconectar por nombre si la IP cambia
    if server_id:
        query["id"] = server_id  # y reconocer este servidor si hay que buscarlo por la red
    if bridge and bridge_key:
        query["bridge"] = bridge  # relé por internet (último recurso si la LAN falla)
        query["bk"] = bridge_key
    return "asistente://pair?" + urlencode(query)


def render_pair_page(*, link: str, apk_mb: float | None) -> str:
    esc = html.escape(link, quote=True)
    if apk_mb is not None:
        install = (
            f'<a class="btn" href="/download/asistente.apk">Descargar la app ({apk_mb} MB)</a>'
            "<p>Android te pedirá permiso para instalar apps desde el navegador: es normal. "
            "Si ya la tienes instalada, salta al paso 2.</p>"
        )
    else:
        install = "<p>No hay APK disponible en este PC todavía.</p>"
    return f"""<!doctype html>
<html lang="es"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Asistente · Vincular</title><link rel="stylesheet" href="/static/pair.css"></head>
<body><main>
<h1><img src="/static/logo.svg" alt="" width="40" height="40">Asistente</h1>
<section><h2>1. Instala la app</h2>{install}</section>
<section><h2>2. Vincula con este PC</h2>
<a class="btn" href="{esc}">Abrir en la app</a>
<p>Se abrirá la app y te pedirá confirmar la conexión. Este enlace caduca en unos minutos.</p>
</section>
</main></body></html>
"""


def render_error_page(message: str) -> str:
    return f"""<!doctype html>
<html lang="es"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Asistente</title><link rel="stylesheet" href="/static/pair.css"></head>
<body><main><h1><img src="/static/logo.svg" alt="" width="40" height="40">Asistente</h1><section><p>{html.escape(message)}</p></section></main></body></html>
"""
