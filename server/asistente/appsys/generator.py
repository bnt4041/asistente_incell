"""Zona de IA generativa: crea una APP a partir de una descripción.

La IA recibe una referencia compacta del SDK y devuelve `app.json` + `main.py`. Lo que devuelve se
trata como código ajeno: se valida el manifiesto, se revisa con `lint` en modo estricto (solo lo que
ofrece el SDK; si se sale, se le pide una corrección una vez) y la persona lo revisa antes de
instalarlo. Nunca se activa solo.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable

from .package import AppPackage, PackageError, package_from_files

MAX_REQUEST = 1500

SYSTEM = """Eres el generador de APPs de «Asistente», un sistema que muestra pequeñas aplicaciones en el móvil Android del usuario mientras el código se ejecuta en su PC con Windows.

Una APP son dos ficheros: `app.json` (manifiesto) y `main.py` (código Python 3.11). Respondes SOLO con dos bloques de código, sin explicaciones:

```json
{ ...app.json... }
```
```python
...main.py...
```

# app.json
{"id": "minuscula-con-guiones" (3-30, letras minúsculas/números/-/_), "name": "Nombre", "version": "1.0.0", "description": "una frase", "author": "", "icon": "nombre de icono Lucide (p. ej. timer, languages, calculator, music, cloud, bell, zap, clock, calendar) o un emoji", "api": 1, "entry": "main.py", "size": "s|m|l" (alto de su casilla), "permissions": [...], "network": ["dominio.com"], "settings": [{"key": "clave_minuscula", "label": "Texto", "type": "select|text|number|bool|ai_model", "default": ..., "options": [{"value": "v", "label": "L"}] (solo select); "ai_model" = elegir un modelo de IA de la persona (valor "" = el activo; úsalo con ctx.ai.complete(..., model=ctx.settings["clave"]))}]}
Permisos posibles (pide SOLO los que uses): audio.pc (sonido del PC), audio.mic (micrófono del PC), audio.phone (micrófono del móvil), stt (voz a texto local), ai (IA generativa), network (solo https a los dominios de «network»), notify (avisos al móvil), idle (iconos bajo el reloj en reposo).

# main.py
Solo puedes importar: asyncio, math, json, re, time, datetime, random, collections, itertools, functools, statistics, typing, dataclasses, enum, string, textwrap, unicodedata, html, hashlib, base64, uuid, decimal, fractions, heapq, bisect, operator, zoneinfo, calendar, colorsys, difflib, contextlib, abc y `asistente.appkit`. PROHIBIDO: open, exec, eval, compile, getattr, setattr, globals, locals, vars, input, __import__, atributos con doble guion bajo, y crear procesos o sockets. Nada de ficheros ni de red directa: usa `ctx`.

```python
from asistente.appkit import AppBase, AppError, card, text, button, row, stat, gauge, progress, item_list

class App(AppBase):                      # la clase se llama App
    async def on_start(self, ctx):       # al activarse
        await ctx.set_ui(card("Título", text("Hola"), row(button("A", "accion_a", style="primary"), button("B", "accion_b"))))
    async def on_action(self, ctx, action, payload):   # al pulsar un botón (action = el texto que pusiste)
        ...
    async def on_settings(self, ctx): ...   # cambió algún ajuste
    async def on_stop(self, ctx): ...       # al desactivarse
```
Interfaz (nodos): card(titulo, *hijos, icon="", expandable=False) (icon: nombre Lucide; expandable=True añade botón de pantalla completa), text(valor, style="body|muted|strong|big"), button(etiqueta, accion, payload={}, style="ghost|primary|danger", selected=False, icon="" (nombre Lucide como "play", "square", "plus", "trash-2", "check", "x", "settings", "mic"; o emoji)), row(*hijos) (hijos con igual ancho), stat(etiqueta, valor, unit=""), gauge(etiqueta, valor, max=100, unit="%"), progress(etiqueta, valor, max=100), item_list([{"title","subtitle","tag"}]) (tag: nombre Lucide o emoji). Vuelve a llamar a `await ctx.set_ui(...)` cada vez que cambie algo. La casilla es pequeña: poco texto.

# ctx
- ctx.settings (dict con los ajustes actuales), ctx.log("texto"), ctx.load_state() / ctx.save_state(dict) (JSON, máx. 200 KB), ctx.spawn(coroutine) para tareas en segundo plano (se cancelan al parar; usa asyncio.sleep, nunca bloquees).
- await ctx.notify(titulo, cuerpo="", level="info|success|warning|error|attention", speak=False)  [permiso notify]
- await ctx.set_idle([{"icon": "mail", "text": "3", "level": "info"}])  [permiso idle]: iconos (nombre Lucide o emoji) y texto corto (máx. 40 caracteres, 6 elementos) bajo el reloj que el móvil muestra en reposo; lista vacía para quitarlos
- await ctx.set_idle([{"icon": "mail", "text": "3", "level": "info"}])  [permiso idle]: iconos (nombre Lucide o emoji) y texto corto (máx. 40 caracteres, 6 elementos) bajo el reloj que el móvil muestra en reposo; lista vacía para quitarlos
- await ctx.ai.complete(system, user, max_tokens=1024, model="") -> str  [permiso ai]
- await ctx.http.get_text(url) / get_json(url)  [permiso network, solo https y dominios declarados]
- async for u in ctx.audio.utterances("pc"|"mic"|"phone"): u.pcm (PCM16 16 kHz mono), u.seconds  [permisos audio.*]
- await ctx.stt.transcribe(u.pcm, model="base", language=None) -> .text, .language  [permiso stt]
Los errores que quieras enseñar a la persona: raise AppError("mensaje en español").
Todo el texto de cara al usuario, en español. Código sencillo, corto y robusto."""


class GeneratorError(Exception):
    """La IA no produjo una APP utilizable."""


_BLOCK = re.compile(r"```(?P<lang>[A-Za-z]*)[^\n]*\n(?P<body>.*?)```", re.DOTALL)


def parse_response(text: str) -> dict[str, bytes]:
    """Extrae `app.json` y `main.py` de la respuesta de la IA."""
    manifest = code = None
    for match in _BLOCK.finditer(text):
        lang, body = match["lang"].lower(), match["body"]
        if lang == "json" and manifest is None:
            manifest = body.strip()
        elif lang in ("python", "py") and code is None:
            code = body.strip("\n") + "\n"
    if manifest is None or code is None:
        raise GeneratorError("La IA no devolvió el manifiesto y el código en el formato esperado. Inténtalo de nuevo.")
    try:
        parsed = json.loads(manifest)
    except ValueError as exc:
        raise GeneratorError("El manifiesto que devolvió la IA no es JSON válido.") from exc
    entry = parsed.get("entry", "main.py") if isinstance(parsed, dict) else "main.py"
    if entry != "main.py":
        raise GeneratorError("La IA usó un fichero de entrada distinto de main.py.")
    return {"app.json": json.dumps(parsed, indent=2, ensure_ascii=False).encode("utf-8"), "main.py": code.encode("utf-8")}


def _problems(pkg: AppPackage) -> list[str]:
    out = []
    for name, report in pkg.lint.items():
        out += [f"{name} línea {i['line']}: {i['message']}" for i in report.issues]
    return out


def generate(request: str, complete: Callable[..., str]) -> AppPackage:
    """Crea y valida una APP. `complete(system, user, max_tokens=…)` es la llamada a la IA (bloqueante)."""
    request = request.strip()
    if not request:
        raise GeneratorError("Describe la APP que quieres.")
    if len(request) > MAX_REQUEST:
        raise GeneratorError(f"La descripción es demasiado larga (máximo {MAX_REQUEST} caracteres).")
    user = f"Crea esta APP:\n\n{request}"
    last = ""
    for attempt in range(2):
        reply = complete(SYSTEM, user, max_tokens=4096)
        try:
            pkg = package_from_files(parse_response(reply), source="Generada con IA")
        except PackageError as exc:
            last = str(exc)
        else:
            problems = _problems(pkg)
            if not problems:
                return pkg
            last = "; ".join(problems[:5])
        user = (
            f"Crea esta APP:\n\n{request}\n\nTu intento anterior no era válido: {last}\n"
            "Corrígelo y devuelve de nuevo los dos bloques completos, cumpliendo todas las reglas."
        )
    raise GeneratorError(f"La IA no consiguió una APP válida ({last}). Prueba a describirla de otra forma.")
