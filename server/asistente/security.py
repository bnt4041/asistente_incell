"""Control de acceso para lo que solo debe usarse desde el propio PC (panel y hooks).

El servidor escucha en toda la LAN por el WebSocket de la app móvil, pero el panel de
administración y el endpoint de hooks nunca deben ser alcanzables desde otro equipo ni desde
una página web abierta en el navegador del usuario:

- Se exige conexión desde loopback.
- Se valida la cabecera `Host` (impide DNS rebinding: una web maliciosa que resuelva su dominio a
  127.0.0.1 enviaría su propio nombre en `Host`).
- Las peticiones que cambian algo exigen la cabecera `X-Asistente-Admin`. Un navegador no puede
  añadirla en una petición entre orígenes sin pasar por CORS, que el servidor no concede (anti-CSRF).
"""

from __future__ import annotations

from fastapi import HTTPException, Request

LOOPBACK_CLIENTS = frozenset({"127.0.0.1", "::1"})
LOCAL_HOST_NAMES = frozenset({"127.0.0.1", "localhost", "::1"})
ADMIN_HEADER = "x-asistente-admin"


def _host_name(request: Request) -> str:
    host = request.headers.get("host", "").lower()
    if host.startswith("["):  # IPv6 literal: [::1]:8765
        return host[1:].split("]", 1)[0]
    return host.rsplit(":", 1)[0] if host.count(":") == 1 else host


def require_local(request: Request) -> None:
    """Dependencia de FastAPI: solo loopback y con un `Host` local."""
    if request.client is None or request.client.host not in LOOPBACK_CLIENTS:
        raise HTTPException(status_code=403, detail="solo desde este equipo")
    if _host_name(request) not in LOCAL_HOST_NAMES:
        raise HTTPException(status_code=403, detail="host no permitido")


def require_admin(request: Request) -> None:
    """Dependencia para el panel: además de local, las escrituras exigen la cabecera propia."""
    require_local(request)
    if request.method not in ("GET", "HEAD") and request.headers.get(ADMIN_HEADER) != "1":
        raise HTTPException(status_code=403, detail="falta la cabecera de administración")
