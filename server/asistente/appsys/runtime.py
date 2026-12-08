"""Ejecución de una APP: el contexto (`ctx`) que recibe y el plugin que la conecta con el hub.

El contexto es la única puerta de la APP al resto del sistema, y cada servicio comprueba el
permiso que se le concedió a la persona al activarla.
"""

from __future__ import annotations

import asyncio
import contextlib
import importlib.util
import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import deque
from collections.abc import AsyncIterator, Callable, Coroutine
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

from .. import protocol as p
from ..appkit import AppBase, AppError, PermissionDenied
from ..plugins import Plugin
from . import audio as audio_mod
from .manifest import Manifest
from .office import OfficeService, TeamsService
from .stt import SttError, SttResult, SttService

if TYPE_CHECKING:
    from ..ai import AIService
    from ..hub import Hub

HTTP_LIMIT = 1_000_000
HTTP_TIMEOUT = 10.0
AI_CALLS_PER_MINUTE = 40
HTTP_CALLS_PER_MINUTE = 30
OFFICE_CALLS_PER_MINUTE = 12
ON_STOP_TIMEOUT = 5.0


@dataclass
class Services:
    """Lo que el sistema ofrece a las APPs."""

    ai: AIService
    stt: SttService
    office: OfficeService = field(default_factory=OfficeService)
    teams: TeamsService = field(default_factory=TeamsService)


class _RateLimit:
    def __init__(self, per_minute: int) -> None:
        self.per_minute = per_minute
        self._calls: deque[float] = deque()

    def hit(self, what: str) -> None:
        now = time.monotonic()
        while self._calls and now - self._calls[0] > 60:
            self._calls.popleft()
        if len(self._calls) >= self.per_minute:
            raise AppError(f"Demasiadas llamadas a {what} (máximo {self.per_minute} por minuto)")
        self._calls.append(now)


class _Api:
    def __init__(self, ctx: AppContext) -> None:
        self._ctx = ctx


class _AiApi(_Api):
    """`ctx.ai.complete(system, user)`: texto a la IA con la clave de la persona."""

    def __init__(self, ctx: AppContext) -> None:
        super().__init__(ctx)
        self._limit = _RateLimit(AI_CALLS_PER_MINUTE)

    async def complete(self, system: str, user: str, *, max_tokens: int = 1024, model: str = "") -> str:
        """`model`: id de un modelo de la pestaña IA (p. ej. el de un ajuste `ai_model`); vacío = el activo."""
        self._ctx._require("ai")
        if not isinstance(system, str) or not isinstance(user, str) or len(system) + len(user) > 60_000:
            raise AppError("Texto demasiado largo para la IA")
        self._limit.hit("la IA")
        from ..ai import AIError

        try:
            return await asyncio.to_thread(
                self._ctx._services.ai.complete, system, user, max_tokens=max(16, min(int(max_tokens), 4096)),
                model_id=model if isinstance(model, str) and model else None,
            )
        except AIError as exc:
            raise AppError(str(exc)) from exc


    async def warm(self, model: str = "") -> bool:
        """Pide cargar ya el modelo local (si lo es) para que la primera pregunta no espere. No bloquea ni falla."""
        self._ctx._require("ai")
        return await asyncio.to_thread(
            self._ctx._services.ai.warm, model if isinstance(model, str) and model else None
        )


class _SttApi(_Api):
    """`ctx.stt.transcribe(pcm)`: voz a texto con Whisper local."""

    def status(self) -> dict[str, Any]:
        self._ctx._require("stt")
        return self._ctx._services.stt.status()

    async def transcribe(self, pcm16: bytes, *, model: str = "base", language: str | None = None) -> SttResult:
        self._ctx._require("stt")
        try:
            return await asyncio.to_thread(self._ctx._services.stt.transcribe, pcm16, model=model, language=language)
        except SttError as exc:
            raise AppError(str(exc)) from exc

    async def prepare(self, model: str = "base") -> None:
        """Descarga y carga el modelo (puede tardar la primera vez)."""
        self._ctx._require("stt")
        try:
            await asyncio.to_thread(self._ctx._services.stt.load, model)
        except SttError as exc:
            raise AppError(str(exc)) from exc


class _AudioApi(_Api):
    """`ctx.audio`: dispositivos y frases de voz del PC o del móvil."""

    async def devices(self) -> dict[str, list[str]]:
        self._ctx._require("audio.pc")
        try:
            return await asyncio.to_thread(audio_mod.list_devices)
        except audio_mod.AudioUnavailable as exc:
            raise AppError(str(exc)) from exc

    def phone_available(self) -> bool:
        return self._ctx._hub.phone_mic.supported()

    def utterances(self, source: str, *, device: str = "") -> AsyncIterator[audio_mod.Utterance]:
        """Frases (`Utterance`) de `source`: «pc» (sonido del PC), «mic» (micrófono del PC) o «phone»."""
        if source not in audio_mod.SOURCES:
            raise AppError(f"Fuente de audio desconocida: {source}")
        self._ctx._require({"pc": "audio.pc", "mic": "audio.mic", "phone": "audio.phone"}[source])
        return self._stream(source, device)

    async def _stream(self, source: str, device: str) -> AsyncIterator[audio_mod.Utterance]:
        blocks = (
            audio_mod.phone_blocks(self._ctx._hub.phone_mic)
            if source == "phone"
            else audio_mod.pc_blocks(source, device)
        )
        try:
            async for utterance in audio_mod.utterances(blocks, source):
                yield utterance
        except audio_mod.AudioUnavailable as exc:
            raise AppError(str(exc)) from exc
        finally:
            with contextlib.suppress(Exception):
                await blocks.aclose()  # type: ignore[attr-defined]


class _HttpApi(_Api):
    """`ctx.http.get_text(url)`: solo https y solo a los dominios que el manifiesto declara en `network`."""

    def __init__(self, ctx: AppContext) -> None:
        super().__init__(ctx)
        self._limit = _RateLimit(HTTP_CALLS_PER_MINUTE)

    def _check(self, url: str) -> None:
        parts = urllib.parse.urlsplit(url)
        if parts.scheme != "https" or (parts.hostname or "") not in self._ctx.manifest.network:
            raise PermissionDenied(f"La APP no declaró el dominio «{parts.hostname}» en «network»")

    def _fetch(self, url: str, headers: dict[str, str]) -> bytes:
        ctx = self._ctx

        class Redirects(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, req, fp, code, msg, hdrs, newurl):  # type: ignore[no-untyped-def]
                _HttpApi._check(http, newurl)
                return super().redirect_request(req, fp, code, msg, hdrs, newurl)

        http = self
        request = urllib.request.Request(url, headers={"User-Agent": f"Asistente-APP/{ctx.id}", **headers})
        try:
            with urllib.request.build_opener(Redirects).open(request, timeout=HTTP_TIMEOUT) as response:
                data = response.read(HTTP_LIMIT + 1)
        except urllib.error.HTTPError as exc:
            raise AppError(f"El servidor respondió con el error {exc.code}") from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise AppError("No se pudo conectar con el servidor") from exc
        if len(data) > HTTP_LIMIT:
            raise AppError("La respuesta es demasiado grande")
        return data

    async def get_text(self, url: str, headers: dict[str, str] | None = None) -> str:
        self._ctx._require("network")
        self._check(url)
        self._limit.hit("la red")
        data = await asyncio.to_thread(self._fetch, url, headers or {})
        return data.decode("utf-8", errors="replace")

    async def get_json(self, url: str, headers: dict[str, str] | None = None) -> Any:
        try:
            return json.loads(await self.get_text(url, headers))
        except ValueError as exc:
            raise AppError("La respuesta no es JSON") from exc


class _OfficeApi(_Api):
    """`ctx.office`: Outlook de escritorio (correos sin leer y agenda). Permiso `office`."""

    def __init__(self, ctx: AppContext) -> None:
        super().__init__(ctx)
        self._limit = _RateLimit(OFFICE_CALLS_PER_MINUTE)

    async def snapshot(self) -> dict[str, Any]:
        """`{"running", "unread", "events": [{subject, start, end, location, all_day, busy, url}], "error"}`.

        Si Outlook no está abierto, `running` es False (no se abre solo). Las horas son ISO locales.
        """
        self._ctx._require("office")
        self._limit.hit("Outlook")
        return await asyncio.to_thread(self._ctx._services.office.snapshot)

    async def join(self, url: str) -> bool:
        """Abre en el PC un enlace de reunión de Teams (solo `teams.microsoft.com`/`teams.live.com`)."""
        self._ctx._require("office")
        return await asyncio.to_thread(self._ctx._services.office.join, url)


class _TeamsApi(_Api):
    """`ctx.teams`: estado de la reunión de Teams y su control. Permiso `teams`."""

    def state(self) -> dict[str, Any]:
        """Estado actual: `connected`, `in_meeting`, `muted`, `camera`, `hand`, `unread`, `can`… (ver docs)."""
        self._ctx._require("teams")
        return self._ctx._services.teams.state

    async def updates(self) -> AsyncIterator[dict[str, Any]]:
        """Iterador asíncrono: el estado cada vez que cambia. Abre la conexión con Teams mientras lo uses."""
        self._ctx._require("teams")
        teams = self._ctx._services.teams
        queue = teams.subscribe()
        try:
            while True:
                yield await queue.get()
        finally:
            teams.unsubscribe(queue)

    async def act(self, action: str) -> bool:
        """`toggle-mute`, `toggle-video`, `toggle-hand`, `toggle-blur` o `leave-call`. False si no se pudo.

        Sin la API de Teams se manda el atajo de teclado (no hay `toggle-blur`) poniendo Teams en primer plano.
        """
        self._ctx._require("teams")
        return await self._ctx._services.teams.act(action)

    async def notices(self) -> dict[str, Any]:
        """Avisos nuevos de Teams desde la última llamada: `{"available", "unread", "new": [{title, text, call}]}`.

        Se leen de la base de avisos de Windows (solo Teams). `unread` es el contador del icono de Teams.
        Permiso `teams.chat`. La primera llamada solo fija el punto de partida (no devuelve avisos antiguos).
        """
        self._ctx._require("teams.chat")
        return await asyncio.to_thread(self._ctx._services.teams.notices.poll)


class AppContext:
    """Todo lo que una APP puede usar (ver `docs/APPS.md`)."""

    def __init__(
        self,
        manifest: Manifest,
        hub: Hub,
        services: Services,
        granted: frozenset[str],
        get_settings: Callable[[], dict[str, Any]],
        state_file: Path | None,
    ) -> None:
        self.manifest = manifest
        self.id = manifest.id
        self._hub = hub
        self._services = services
        self._granted = granted
        self._get_settings = get_settings
        self._state_file = state_file
        self._tasks: set[asyncio.Task[Any]] = set()
        self._background: set[asyncio.Task[Any]] = set()
        self.logs: deque[str] = deque(maxlen=100)
        self.error = ""
        self.ai = _AiApi(self)
        self.stt = _SttApi(self)
        self.audio = _AudioApi(self)
        self.http = _HttpApi(self)
        self.office = _OfficeApi(self)
        self.teams = _TeamsApi(self)

    def _require(self, permission: str) -> None:
        if permission not in self._granted or permission not in self.manifest.permissions:
            raise PermissionDenied(f"La APP no tiene el permiso «{permission}»")

    # --- lo que ve la APP ------------------------------------------------------------------------

    @property
    def settings(self) -> dict[str, Any]:
        """Ajustes actuales (ya con los valores por defecto aplicados)."""
        return self._get_settings()

    async def set_ui(self, node: dict[str, Any]) -> None:
        """Pinta la interfaz de la APP en su casilla del launcher (y en el emulador)."""
        await self._hub.set_widget(self.id, node)

    async def notify(self, title: str, body: str = "", *, level: str = "info", speak: bool = False) -> None:
        self._require("notify")
        await self._hub.notify(str(title)[:80], str(body)[:400], level=level if level in ("info", "success", "warning", "error", "attention") else "info", speak=bool(speak))

    async def set_idle(self, items: list[dict[str, Any]]) -> None:
        """Pone iconos y textos cortos bajo el reloj del móvil en reposo (lista vacía para quitarlos).

        Cada elemento: `{"icon": "mail", "text": "3", "level": "info|success|warning|error|attention"}`.
        Máximo 6 por APP; se quitan solos al desactivar la APP.
        """
        self._require("idle")
        await self._hub.set_idle(self.id, items)

    def log(self, message: Any) -> None:
        line = str(message)[:300]
        self.logs.append(f"{time.strftime('%H:%M:%S')} {line}")

    def spawn(self, coro: Coroutine[Any, Any, Any], *, name: str = "") -> asyncio.Task[Any]:
        """Lanza una tarea de fondo; se cancela sola al desactivar la APP y sus errores se anotan."""
        task = asyncio.create_task(coro, name=f"app:{self.id}:{name}")
        self._tasks.add(task)
        task.add_done_callback(self._task_done)
        return task

    def _task_done(self, task: asyncio.Task[Any]) -> None:
        self._tasks.discard(task)
        if task.cancelled():
            return
        exc = task.exception()
        if exc is not None:
            self.fail(exc)

    def load_state(self) -> dict[str, Any]:
        """Datos que la APP guardó con `save_state` (un diccionario JSON)."""
        if self._state_file is None or not self._state_file.is_file():
            return {}
        try:
            data = json.loads(self._state_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return data if isinstance(data, dict) else {}

    def save_state(self, data: dict[str, Any]) -> None:
        if self._state_file is None:
            return
        text = json.dumps(data, ensure_ascii=False)
        if len(text) > 200_000:
            raise AppError("El estado guardado es demasiado grande (máximo 200 KB)")
        self._state_file.parent.mkdir(parents=True, exist_ok=True)
        self._state_file.write_text(text, encoding="utf-8")

    # --- internos ---------------------------------------------------------------------------------

    def fail(self, exc: BaseException) -> None:
        self.error = str(exc) if isinstance(exc, AppError) else f"{type(exc).__name__}: {exc}"
        self.log(f"ERROR: {self.error}")
        self._hub.log("error", f"APP {self.manifest.name}", self.error)
        with contextlib.suppress(RuntimeError):
            task = asyncio.get_running_loop().create_task(
                self._hub.set_widget(self.id, p.card(self.manifest.name, p.text(f"Error: {self.error}", style="muted")))
            )
            self._background.add(task)
            task.add_done_callback(self._background.discard)

    async def shutdown(self) -> None:
        tasks = list(self._tasks)
        for task in tasks:
            task.cancel()
        for task in tasks:
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await task
        with contextlib.suppress(Exception):
            await self._hub.set_idle(self.id, [])


class AppPlugin(Plugin):
    """Une una APP con el hub: su casilla de launcher, sus acciones y su ciclo de vida."""

    tile = True
    is_app = True

    def __init__(self, manifest: Manifest, instance: AppBase, ctx: AppContext) -> None:
        self.id = manifest.id
        self.title = manifest.name
        self.size = manifest.size
        self.manifest = manifest
        self.instance = instance
        self.ctx = ctx

    async def _guard(self, coro: Coroutine[Any, Any, Any]) -> None:
        try:
            await coro
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - una APP que falla no tira el servidor
            self.ctx.fail(exc)

    async def run(self, hub: Hub) -> None:
        await self._guard(self.instance.on_start(self.ctx))
        try:
            await asyncio.Event().wait()
        finally:
            await self.ctx.shutdown()
            with contextlib.suppress(Exception):
                await asyncio.wait_for(self.instance.on_stop(self.ctx), ON_STOP_TIMEOUT)

    async def on_action(self, hub: Hub, action: str, payload: dict) -> None:
        if not isinstance(payload, dict):
            payload = {}
        await self._guard(self.instance.on_action(self.ctx, str(action)[:60], payload))

    async def settings_changed(self) -> None:
        await self._guard(self.instance.on_settings(self.ctx))


def load_app_class(app_dir: Path, manifest: Manifest) -> tuple[type[AppBase], list[str]]:
    """Carga el fichero de entrada y devuelve su clase `App` (y los módulos que quedaron cargados)."""
    entry = (app_dir / manifest.entry).resolve()
    root = app_dir.resolve()
    if root not in entry.parents or not entry.is_file():
        raise AppError("El fichero de entrada no está dentro de la carpeta de la APP")
    name = f"asistente_apps.{manifest.id}"
    spec = importlib.util.spec_from_file_location(name, entry)
    if spec is None or spec.loader is None:
        raise AppError("No se pudo cargar la APP")
    before = set(sys.modules)
    module = importlib.util.module_from_spec(spec)
    sys.path.insert(0, str(root))
    sys.modules[name] = module
    try:
        spec.loader.exec_module(module)
    except Exception as exc:  # noqa: BLE001
        unload_modules([name, *(set(sys.modules) - before)])
        raise AppError(f"La APP no se pudo cargar: {type(exc).__name__}: {exc}") from exc
    finally:
        with contextlib.suppress(ValueError):
            sys.path.remove(str(root))
    app_class = getattr(module, "App", None)
    if not (isinstance(app_class, type) and issubclass(app_class, AppBase)):
        unload_modules([name, *(set(sys.modules) - before)])
        raise AppError("El fichero de entrada debe definir una clase «App» que herede de AppBase")
    return app_class, [name, *sorted(set(sys.modules) - before - {name})]


def unload_modules(names: list[str] | set[str]) -> None:
    for name in names:
        sys.modules.pop(name, None)
