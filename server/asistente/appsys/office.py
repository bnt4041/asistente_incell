"""Servicios de Office y Teams para las APPs (`ctx.office`, `ctx.teams`).

- **Outlook de escritorio** (el clásico, con COM): correos sin leer y agenda de hoy y mañana. Se lee con
  PowerShell (`GetActiveObject`): si Outlook no está abierto **no se abre** ni se toca. Todo es local, sin
  cuentas ni registro en la nube. El «nuevo Outlook» no tiene COM y no se puede leer así.
- **Teams** (cliente nuevo): su API local para aplicaciones de terceros (WebSocket en este mismo PC). Hay
  que activarla en *Teams → Ajustes → Privacidad → API de aplicaciones de terceros*; la primera vez Teams
  pide permitir la conexión y entrega un token que se guarda en el almacén de credenciales.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import json
import os
import re
import subprocess
import urllib.parse
from collections.abc import Callable
from datetime import datetime
from typing import Any

import websockets

from ..secrets_store import SecretStore
from .winteams import TeamsKeys, TeamsNotices

OUTLOOK_TIMEOUT = 25.0
MAX_EVENTS = 12
TEAMS_URL = "ws://127.0.0.1:8124"
TEAMS_TOKEN_KEY = "teams-api-token"
# Enlaces de reunión que se pueden abrir desde el móvil: solo los de Teams (nada que ejecutar, solo la web de Teams).
JOIN_RE = re.compile(r"^https://(teams\.microsoft\.com|teams\.live\.com)/(l/meetup-join|meet)/[A-Za-z0-9%._~:/?#@!$&'()*+,;=\-\[\]]{8,1500}$")
# Acciones de reunión que se aceptan (la API de Teams las llama así).
TEAMS_ACTIONS = ("toggle-mute", "toggle-video", "toggle-hand", "leave-call", "toggle-blur")

OUTLOOK_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
function Out-Json($o) { [Console]::Out.Write(($o | ConvertTo-Json -Compress -Depth 6)) }
try { $ol = [System.Runtime.InteropServices.Marshal]::GetActiveObject('Outlook.Application') }
catch { Out-Json @{ running = $false }; exit 0 }
try {
  $ns = $ol.GetNamespace('MAPI')
  $unread = [int]$ns.GetDefaultFolder(6).UnReadItemCount
  $items = $ns.GetDefaultFolder(9).Items
  $items.IncludeRecurrences = $true
  $items.Sort('[Start]')
  $from = (Get-Date).Date
  $to = $from.AddDays(2)
  $found = $items.Restrict("[Start] < '" + $to.ToString('g') + "' AND [End] > '" + $from.ToString('g') + "'")
  $events = @()
  $item = $found.GetFirst()
  while ($item -ne $null -and $events.Count -lt 12) {
    $url = ''
    try { $m = [regex]::Match(([string]$item.Location + ' ' + [string]$item.Body), 'https://teams\.(microsoft|live)\.com/(l/meetup-join|meet)/[^\s<>"\]\)]+'); if ($m.Success) { $url = $m.Value } } catch {}
    $events += @{ subject = [string]$item.Subject; start = $item.Start.ToString('s'); end = $item.End.ToString('s');
                  location = [string]$item.Location; all_day = [bool]$item.AllDayEvent; busy = [int]$item.BusyStatus; url = $url }
    $item = $found.GetNext()
  }
  Out-Json @{ running = $true; unread = $unread; events = $events }
} catch { Out-Json @{ running = $true; error = $_.Exception.Message } }
"""


def _run_powershell(script: str) -> str:
    """Ejecuta un script de PowerShell sin ventana y devuelve su salida estándar."""
    encoded = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    done = subprocess.run(  # noqa: S603 - ejecutable y argumentos fijos
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-EncodedCommand", encoded],
        capture_output=True, timeout=OUTLOOK_TIMEOUT, creationflags=flags, stdin=subprocess.DEVNULL, check=False,
    )
    return done.stdout.decode("utf-8", errors="replace").strip()


def _clean_event(raw: Any) -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        return None
    try:
        start = datetime.fromisoformat(str(raw["start"]))
        end = datetime.fromisoformat(str(raw["end"]))
    except (KeyError, ValueError):
        return None
    url = str(raw.get("url") or "")
    return {
        "subject": " ".join(str(raw.get("subject") or "(sin asunto)").split())[:120],
        "start": start.isoformat(timespec="minutes"), "end": end.isoformat(timespec="minutes"),
        "location": " ".join(str(raw.get("location") or "").split())[:80],
        "all_day": bool(raw.get("all_day")),
        "busy": raw.get("busy") if isinstance(raw.get("busy"), int) else 2,
        "url": url if JOIN_RE.match(url) else "",
    }


class OfficeService:
    """Outlook de escritorio: `snapshot()` (bloqueante: llamar desde un hilo) y abrir un enlace de reunión."""

    def __init__(self, run: Callable[[str], str] | None = None, opener: Callable[[str], None] | None = None) -> None:
        self._run = run or _run_powershell
        self._open = opener or (lambda url: os.startfile(url))  # type: ignore[attr-defined]  # noqa: S606 (solo enlaces de Teams, ver `join`)
        self.available = run is not None or os.name == "nt"

    def snapshot(self) -> dict[str, Any]:
        """`{"running", "unread", "events": [...], "error"}`. Nunca lanza: un fallo va en `error`."""
        if not self.available:
            return {"running": False, "unread": 0, "events": [], "error": "Outlook solo se puede leer en Windows."}
        try:
            raw = json.loads(self._run(OUTLOOK_SCRIPT) or "{}")
        except subprocess.TimeoutExpired:
            return {"running": True, "unread": 0, "events": [], "error": "Outlook tarda demasiado en responder."}
        except (OSError, ValueError):
            return {"running": False, "unread": 0, "events": [], "error": "No se pudo leer Outlook."}
        if not isinstance(raw, dict) or not raw.get("running"):
            return {"running": False, "unread": 0, "events": [], "error": ""}
        events = [e for e in (_clean_event(x) for x in (raw.get("events") or [])[:MAX_EVENTS]) if e]
        unread = raw.get("unread")
        return {
            "running": True, "unread": unread if isinstance(unread, int) and unread >= 0 else 0,
            "events": events, "error": str(raw.get("error") or "")[:200],
        }

    def join(self, url: str) -> bool:
        """Abre en el PC un enlace de reunión de Teams. False si no es un enlace de Teams."""
        if not isinstance(url, str) or not JOIN_RE.match(url):
            return False
        self._open(url)
        return True


# --- Teams -------------------------------------------------------------------------------------------------

_EMPTY_STATE: dict[str, Any] = {
    "connected": False, "paired": False, "in_meeting": False, "muted": False, "camera": False, "hand": False,
    "sharing": False, "recording": False, "blurred": False, "unread": False,
    "can": {"mute": False, "camera": False, "hand": False, "leave": False, "blur": False},
}


def parse_teams_message(message: Any, state: dict[str, Any]) -> tuple[dict[str, Any], str | None]:
    """Aplica un mensaje de Teams al estado. Devuelve el estado nuevo y un token nuevo, si venía uno.

    Es tolerante: ignora lo que no entiende (Teams puede añadir campos).
    """
    token = None
    new = {**state, "can": dict(state["can"])}
    if not isinstance(message, dict):
        return new, None
    refreshed = message.get("tokenRefresh")
    if isinstance(refreshed, str) and 8 <= len(refreshed) <= 200:
        token = refreshed
        new["paired"] = True
    update = message.get("meetingUpdate")
    if isinstance(update, dict):
        meeting = update.get("meetingState")
        if isinstance(meeting, dict):
            for key, name in (("isInMeeting", "in_meeting"), ("isMuted", "muted"), ("isCameraOn", "camera"),
                              ("isHandRaised", "hand"), ("isSharing", "sharing"), ("isRecordingOn", "recording"),
                              ("isBackgroundBlurred", "blurred"), ("hasUnreadMessages", "unread")):
                if isinstance(meeting.get(key), bool):
                    new[name] = meeting[key]
        permissions = update.get("meetingPermissions")
        if isinstance(permissions, dict):
            for key, name in (("canToggleMute", "mute"), ("canToggleVideo", "camera"), ("canToggleHand", "hand"),
                              ("canLeave", "leave"), ("canToggleBlur", "blur")):
                if isinstance(permissions.get(key), bool):
                    new["can"][name] = permissions[key]
    if not new["in_meeting"]:
        new.update(muted=False, camera=False, hand=False, sharing=False, recording=False, blurred=False)
        new["can"] = dict(_EMPTY_STATE["can"])
    return new, token


class TeamsService:
    """Conexión con la API local de Teams. Solo está abierta mientras alguna APP la usa (`subscribe`)."""

    def __init__(
        self, store: SecretStore | None = None, *, url: str = TEAMS_URL, retry_seconds: float = 5.0,
        keys: TeamsKeys | None = None, notices: TeamsNotices | None = None,
    ) -> None:
        self._store = store
        self.keys = keys or TeamsKeys()  # sin la API: atajos de teclado
        self.notices = notices or TeamsNotices()  # sin la API: avisos que Windows muestra
        self._url = url
        self._retry = retry_seconds
        self.state: dict[str, Any] = {**_EMPTY_STATE, "can": dict(_EMPTY_STATE["can"])}
        self._subscribers: set[asyncio.Queue[dict[str, Any]]] = set()
        self._task: asyncio.Task[None] | None = None
        self._ws: Any = None
        self._request = 0
        self._token = ""

    # --- suscripciones ---------------------------------------------------------------------------------

    def subscribe(self) -> asyncio.Queue[dict[str, Any]]:
        """Cola con el estado cada vez que cambia (el último gana). Abre la conexión si hace falta."""
        queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=1)
        self._subscribers.add(queue)
        queue.put_nowait(self.state)
        if self._task is None or self._task.done():
            self._task = asyncio.get_running_loop().create_task(self._run(), name="teams-api")
        return queue

    def unsubscribe(self, queue: asyncio.Queue[dict[str, Any]]) -> None:
        self._subscribers.discard(queue)
        if not self._subscribers and self._task is not None:
            self._task.cancel()
            self._task = None
            self._set({**_EMPTY_STATE, "can": dict(_EMPTY_STATE["can"])})

    async def shutdown(self) -> None:
        self._subscribers.clear()
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await self._task
            self._task = None

    def _set(self, state: dict[str, Any]) -> None:
        if state == self.state:
            return
        self.state = state
        for queue in self._subscribers:
            if queue.full():
                with contextlib.suppress(asyncio.QueueEmpty):
                    queue.get_nowait()
            queue.put_nowait(state)

    # --- conexión --------------------------------------------------------------------------------------

    def _token_load(self) -> str:
        return (self._store.get(TEAMS_TOKEN_KEY) if self._store else None) or self._token

    def _token_save(self, token: str) -> None:
        self._token = token
        if self._store is not None:
            with contextlib.suppress(Exception):
                self._store.set(TEAMS_TOKEN_KEY, token)

    def _address(self) -> str:
        query = {
            "token": self._token_load(), "protocol-version": "2.0.0", "manufacturer": "Asistente",
            "device": "PC", "app": "Asistente", "app-version": "1.0.0",
        }
        if not query["token"]:
            del query["token"]
        return f"{self._url}?{urllib.parse.urlencode(query)}"

    async def _run(self) -> None:
        while True:
            try:
                async with websockets.connect(self._address(), open_timeout=5, ping_interval=20, max_size=1_000_000) as ws:
                    self._ws = ws
                    self._set({**self.state, "connected": True, "paired": bool(self._token_load())})
                    await self._send("query-state")
                    async for raw in ws:
                        try:
                            message = json.loads(raw)
                        except ValueError:
                            continue
                        state, token = parse_teams_message(message, self.state)
                        if token:
                            self._token_save(token)
                        self._set(state)
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001 - Teams cerrado, API desactivada, conexión perdida…
                pass
            finally:
                self._ws = None
            self._set({**_EMPTY_STATE, "can": dict(_EMPTY_STATE["can"])})
            await asyncio.sleep(self._retry)

    async def _send(self, action: str) -> bool:
        ws = self._ws
        if ws is None:
            return False
        self._request += 1
        await ws.send(json.dumps({"action": action, "parameters": {}, "requestId": self._request}))
        return True

    async def act(self, action: str) -> bool:
        """Manda una acción a la reunión (`TEAMS_ACTIONS`). Por la API si está conectada; si no, con el atajo de
        teclado de Teams (sin saber el estado). False si no hay forma o no es una acción conocida."""
        if action not in TEAMS_ACTIONS:
            return False
        if self._ws is not None:
            try:
                return await self._send(action)
            except Exception:  # noqa: BLE001
                return False
        return await asyncio.to_thread(self.keys.press, action)


def minutes_until(start_iso: str, now: datetime | None = None) -> int:
    """Minutos desde ahora hasta `start_iso` (negativo si ya empezó)."""
    now = now or datetime.now()
    return int((datetime.fromisoformat(start_iso) - now).total_seconds() // 60)

