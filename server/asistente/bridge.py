"""Cliente del puente (relé de Dash): saca el asistente del PC a internet sin abrir puertos.

El PC mantiene una conexión de control SALIENTE con el relé (`wss://…/pc`, cabecera `X-Puente-Key`). Cuando un móvil
entra por el relé, este avisa por esa conexión (`{"t":"open","sid":…,"kind":"ws"|"http",…}`) y el PC abre una sesión
(`/pc/<sid>`) que une con su propio servidor local:

- `ws`:   tubería transparente con `ws://127.0.0.1:<puerto>/ws` (el móvil sigue presentando su token en el `hello`).
- `http`: solo `GET` de una lista cerrada de rutas (versión de la app, APK e iconos de atajos), que se vuelve a
          comprobar aquí: no se confía en el relé. El panel de administración nunca se expone.

Protocolo completo en el servidor (`app/relay.py` del repositorio de Dash).
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import re
import urllib.error
import urllib.request
from collections.abc import Callable
from typing import Any
from urllib.parse import urlparse

from websockets.asyncio.client import ClientConnection, connect
from websockets.exceptions import ConnectionClosed, InvalidStatus

log = logging.getLogger("asistente.bridge")

ALLOWED_HTTP = tuple(
    re.compile(p)
    for p in (
        r"^/api/app/version$",
        r"^/download/asistente\.apk$",
        r"^/api/shortcut-icon/[A-Za-z0-9_-]{1,64}$",
    )
)
FORWARD_HEADERS = {"authorization", "accept", "range", "if-none-match"}
BACK_HEADERS = {"content-type", "content-length", "etag", "cache-control", "content-disposition"}
SID_RE = re.compile(r"^[A-Za-z0-9_-]{8,64}$")
MAX_BODY = 64 * 1024 * 1024
CHUNK = 64 * 1024
MAX_SESSIONS = 16
KEY_MIN = 32

CLOSE_REASONS = {
    4401: "El puente no acepta la clave (revocada o incorrecta).",
    4409: "Ya hay otro PC conectado con esta clave.",
    4429: "Puente bloqueado: demasiados intentos o límite de uso diario superado.",
}


class BridgeFatal(Exception):
    """Error que no se arregla reintentando: se muestra y se espera a que cambien los ajustes."""


def clean_url(raw: object) -> str | None:
    """`https://dominio[:puerto]` sin ruta (http solo hacia este equipo, para pruebas)."""
    if not isinstance(raw, str):
        return None
    parsed = urlparse(raw.strip())
    host = parsed.hostname or ""
    local = host in ("localhost", "127.0.0.1", "::1")
    if parsed.scheme not in ("https", "http") or (parsed.scheme == "http" and not local):
        return None
    if not host or parsed.path not in ("", "/") or parsed.query or parsed.fragment or parsed.username:
        return None
    return f"{parsed.scheme}://{parsed.netloc}"


def clean_key(raw: object) -> str | None:
    if isinstance(raw, str):
        key = raw.strip()
        if len(key) >= KEY_MIN and re.fullmatch(r"[A-Za-z0-9_\-]+", key):
            return key
    return None


def ws_url(base: str, path: str) -> str:
    return ("wss" if base.startswith("https") else "ws") + base[base.index("://"):] + path


def local_get(port: int, path: str, headers: dict[str, str]) -> tuple[int, dict[str, str], bytes]:
    """GET al servidor local (sin proxy del sistema). Devuelve (estado, cabeceras, cuerpo)."""
    req = urllib.request.Request(
        f"http://127.0.0.1:{port}{path}", headers={k: v for k, v in headers.items() if k.lower() in FORWARD_HEADERS}
    )
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        resp = opener.open(req, timeout=30)
        status = resp.status
    except urllib.error.HTTPError as err:
        resp, status = err, err.code
    with resp:
        body = resp.read(MAX_BODY + 1)
        if len(body) > MAX_BODY:
            return 502, {}, b""
        return status, {k.lower(): v for k, v in resp.headers.items() if k.lower() in BACK_HEADERS}, body


class BridgeClient:
    def __init__(
        self,
        settings: Callable[[], tuple[bool, str, str]],
        local_port: Callable[[], int],
        identity: Callable[[], dict[str, Any]] | None = None,
    ) -> None:
        self._settings = settings
        self._identity = identity
        self._port = local_port
        self.state = "off"  # off | connecting | online | error
        self.detail = ""
        self.sessions = 0
        self._task: asyncio.Task[None] | None = None
        self._wake = asyncio.Event()
        self._children: set[asyncio.Task[None]] = set()

    # --- ciclo de vida ------------------------------------------------------------------------

    async def start(self) -> None:
        self._task = asyncio.create_task(self._run(), name="bridge")

    async def stop(self) -> None:
        tasks = [t for t in (self._task, *self._children) if t is not None]
        for task in tasks:
            task.cancel()
        for task in tasks:
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await task

    def poke(self) -> None:
        """Los ajustes cambiaron: reconectar ahora."""
        self._wake.set()

    def status(self) -> dict[str, Any]:
        return {"state": self.state, "detail": self.detail, "sessions": self.sessions}

    def _set(self, state: str, detail: str = "") -> None:
        self.state, self.detail = state, detail

    async def _pause(self, seconds: float | None) -> None:
        """Espera `seconds` (o indefinidamente) o hasta que cambien los ajustes."""
        self._wake.clear()
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(self._wake.wait(), seconds)

    async def _run(self) -> None:
        delay = 2.0
        while True:
            enabled, url, key = self._settings()
            if not (enabled and url and key):
                self._set("off")
                await self._pause(None)
                continue
            self._set("connecting")
            try:
                if await self._control(url, key):
                    delay = 2.0
                    continue  # los ajustes cambiaron con la conexión abierta: se vuelve a conectar ya, con los nuevos
                delay = 2.0
            except BridgeFatal as err:
                self._set("error", str(err))
                await self._pause(300)
                continue
            except asyncio.CancelledError:
                raise
            except Exception as err:  # red caída, DNS, relé reiniciando…
                self._set("connecting", f"Sin conexión con el puente ({type(err).__name__}). Reintentando…")
                log.info("puente: %s", err)
            await self._pause(delay)
            delay = min(delay * 2, 60.0)

    # --- conexión de control ------------------------------------------------------------------

    async def _control(self, url: str, key: str) -> bool:
        """Mantiene la conexión de control. Devuelve `True` si se cerró porque cambiaron los ajustes."""
        changed = False
        try:
            async with connect(
                ws_url(url, "/pc"),
                additional_headers={"X-Puente-Key": key},
                open_timeout=15,
                ping_interval=20,
                ping_timeout=20,
                max_size=1 << 20,
            ) as ws:
                self._set("online")
                # Registra en el relé los datos de vinculación (token, nombre…) para el QR de la zona personal.
                if self._identity is not None:
                    with contextlib.suppress(Exception):
                        await ws.send(json.dumps({"t": "register", **self._identity()}))
                watcher = asyncio.create_task(self._watch_settings(ws, url, key), name="bridge-watch")
                try:
                    async for raw in ws:
                        self._on_message(url, key, raw)
                finally:
                    watcher.cancel()
                    with contextlib.suppress(asyncio.CancelledError, Exception):
                        changed = bool(await watcher)
        except InvalidStatus as err:
            raise BridgeFatal(f"El puente respondió {err.response.status_code}: comprueba la dirección.") from err
        if changed:
            return True
        # La conexión terminó: ¿con un código que no merece reintento?
        reason = CLOSE_REASONS.get(getattr(ws, "close_code", None) or 0)
        if reason:
            raise BridgeFatal(reason)
        raise ConnectionError("conexión de control cerrada")

    async def _watch_settings(self, ws: ClientConnection, url: str, key: str) -> bool:
        """Cierra la conexión si cambian la dirección, la clave o el interruptor mientras está abierta.

        La conexión de control dura horas: sin esto, una clave nueva no se usaba hasta que se cortara por su cuenta y
        el relé seguía viendo al PC con la clave anterior («pc desconectado» para el móvil).
        """
        while True:
            self._wake.clear()  # primero se limpia y luego se compara: un aviso que llegue entre medias no se pierde
            if self._settings() != (True, url, key):
                for task in list(self._children):  # las sesiones abiertas con la clave anterior ya no valen
                    task.cancel()
                with contextlib.suppress(Exception):
                    await ws.close()
                return True
            await self._wake.wait()

    def _on_message(self, url: str, key: str, raw: str | bytes) -> None:
        try:
            msg = json.loads(raw)
        except ValueError:
            return
        if not isinstance(msg, dict) or msg.get("t") != "open":
            return
        sid, kind = msg.get("sid"), msg.get("kind")
        if not isinstance(sid, str) or not SID_RE.match(sid) or kind not in ("ws", "http"):
            return
        if self.sessions >= MAX_SESSIONS:
            return
        task = asyncio.create_task(self._session(url, key, sid, kind, msg), name=f"bridge-{kind}")
        self._children.add(task)
        task.add_done_callback(self._children.discard)

    # --- sesiones -----------------------------------------------------------------------------

    async def _session(self, url: str, key: str, sid: str, kind: str, msg: dict[str, Any]) -> None:
        self.sessions += 1
        try:
            async with connect(
                ws_url(url, f"/pc/{sid}"),
                additional_headers={"X-Puente-Key": key},
                open_timeout=10,
                ping_interval=None,
                max_size=None,
            ) as relay:
                if kind == "ws":
                    await self._pipe_ws(relay)
                else:
                    await self._serve_http(relay, msg)
        except asyncio.CancelledError:
            raise
        except Exception as err:
            log.info("puente: sesión %s terminada: %s", kind, err)
        finally:
            self.sessions -= 1

    async def _pipe_ws(self, relay: ClientConnection) -> None:
        async with connect(
            f"ws://127.0.0.1:{self._port()}/ws", open_timeout=5, ping_interval=None, max_size=None
        ) as local:

            async def forward(src: ClientConnection, dst: ClientConnection) -> None:
                with contextlib.suppress(ConnectionClosed):
                    async for message in src:
                        await dst.send(message)
                # El código de cierre llega al otro extremo (p. ej. 4401 «token incorrecto» hasta el móvil).
                code = src.close_code
                with contextlib.suppress(Exception):
                    await dst.close(code=code if code == 1000 or (code and 4000 <= code <= 4999) else 1000)

            tasks = [asyncio.create_task(forward(relay, local)), asyncio.create_task(forward(local, relay))]
            try:
                await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            finally:
                for task in tasks:
                    task.cancel()
                with contextlib.suppress(Exception):
                    await asyncio.gather(*tasks, return_exceptions=True)

    async def _serve_http(self, relay: ClientConnection, msg: dict[str, Any]) -> None:
        path = msg.get("path")
        headers = msg.get("headers") if isinstance(msg.get("headers"), dict) else {}
        if msg.get("method") != "GET" or not isinstance(path, str) or not any(r.match(path) for r in ALLOWED_HTTP):
            await relay.send(json.dumps({"status": 404, "headers": {}}))
            return
        clean = {str(k).lower(): str(v)[:512] for k, v in headers.items()}
        try:
            status, back, body = await asyncio.to_thread(local_get, self._port(), path, clean)
        except Exception:
            status, back, body = 502, {}, b""
        await relay.send(json.dumps({"status": status, "headers": back}))
        for i in range(0, len(body), CHUNK):
            await relay.send(body[i : i + CHUNK])
        with contextlib.suppress(ConnectionClosed):
            await relay.close()
