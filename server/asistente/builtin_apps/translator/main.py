"""Traductor en directo: escucha el sonido del PC y/o los micrófonos, transcribe con Whisper
(en el PC) y traduce el texto con la IA. Se maneja desde su casilla del launcher.

Es también un ejemplo de APP completa: usa interfaz con botones, audio, voz a texto, IA y estado.
"""

import asyncio
from collections import deque

from asistente.appkit import AppBase, AppError, button, card, item_list, row, text

LANGUAGES = {
    "es": "español", "en": "inglés", "fr": "francés", "de": "alemán", "it": "italiano", "pt": "portugués",
    "ca": "catalán", "nl": "neerlandés", "pl": "polaco", "ru": "ruso", "zh": "chino", "ja": "japonés",
    "ko": "coreano", "ar": "árabe",
}
# Iconos Lucide (nombres): los clientes los dibujan; si alguno no los conociera, mostrarían el nombre como texto.
SOURCES = (("pc", "Sonido", "volume-2"), ("mic", "Micro", "mic"), ("phone", "Móvil", "smartphone"))
TAGS = {"pc": "volume-2", "mic": "mic", "phone": "smartphone"}
MAX_LINES = 6
MAX_PENDING = 6

SYSTEM = (
    "Eres un intérprete simultáneo. Traduce al {target} el texto que te da el usuario. "
    "Responde SOLO con la traducción, sin comillas ni comentarios. Si el texto ya está en {target}, "
    "devuélvelo igual. El texto viene de un reconocimiento de voz y puede tener errores evidentes: "
    "corrígelos si el contexto lo deja claro. Conserva los nombres propios."
)


class App(AppBase):
    def __init__(self):
        self.sources = {"pc"}
        self.running = False
        self.status = "Parado"
        self.warning = ""  # aviso que se mantiene mientras siga ocurriendo (p. ej. falta la clave de la IA)
        self.lines = deque(maxlen=MAX_LINES)  # (etiqueta, original, traducción)
        self.queue = None
        self.listeners = {}
        self.worker = None

    # --- ciclo de vida ---------------------------------------------------------------------------

    async def on_start(self, ctx):
        saved = ctx.load_state().get("sources")
        if isinstance(saved, list) and all(s in TAGS for s in saved) and saved:
            self.sources = set(saved)
        await self.render(ctx)

    async def on_stop(self, ctx):
        self.running = False

    async def on_settings(self, ctx):
        await self.render(ctx)

    async def on_action(self, ctx, action, payload):
        if action == "toggle":
            if self.running:
                await self.stop(ctx, "Parado")
            else:
                await self.start(ctx)
        elif action == "source":
            source = payload.get("id")
            if source not in TAGS:
                return
            if source in self.sources and len(self.sources) > 1:
                self.sources.discard(source)
                self.stop_listener(source)
            elif source not in self.sources:
                self.sources.add(source)
                if self.running:
                    self.start_listener(ctx, source)
            ctx.save_state({"sources": sorted(self.sources)})
            await self.render(ctx)
        elif action == "clear":
            self.lines.clear()
            await self.render(ctx)

    # --- arrancar y parar ------------------------------------------------------------------------

    async def start(self, ctx):
        self.running = True
        self.queue = asyncio.Queue()
        self.status = "Preparando el reconocimiento de voz…"
        await self.render(ctx)
        await ctx.ai.warm(model=ctx.settings.get("ai_model", ""))  # si la IA es local, carga mientras se prepara Whisper
        self.worker = ctx.spawn(self.work(ctx), name="worker")
        for source in sorted(self.sources):
            self.start_listener(ctx, source)

    async def stop(self, ctx, message):
        self.running = False
        for source in list(self.listeners):
            self.stop_listener(source)
        if self.worker is not None:
            if self.worker is not asyncio.current_task():  # puede llamarse desde el propio trabajador
                self.worker.cancel()
            self.worker = None
        self.status = message
        await self.render(ctx)

    def start_listener(self, ctx, source):
        self.stop_listener(source)
        self.listeners[source] = ctx.spawn(self.listen(ctx, source), name=f"listen-{source}")

    def stop_listener(self, source):
        task = self.listeners.pop(source, None)
        if task is not None:
            task.cancel()

    # --- escuchar -> transcribir -> traducir -------------------------------------------------------

    async def listen(self, ctx, source):
        device = ctx.settings.get("pc_device" if source == "pc" else "mic_device", "") if source != "phone" else ""
        try:
            async for utterance in ctx.audio.utterances(source, device=device):
                if self.queue.qsize() >= MAX_PENDING:
                    self.queue.get_nowait()  # va retrasado: se descarta lo más viejo
                self.queue.put_nowait(utterance)
        except AppError as exc:
            self.listeners.pop(source, None)
            if not self.listeners and self.running:
                await self.stop(ctx, f"⚠ {exc}")
            else:
                self.status = f"⚠ {exc}"
                await self.render(ctx)

    async def work(self, ctx):
        settings = ctx.settings
        model = settings.get("model", "base")
        try:
            if not any(m["downloaded"] for m in ctx.stt.status()["models"] if m["id"] == model):
                self.status = f"Descargando el modelo de voz «{model}» (solo la primera vez)…"
                await self.render(ctx)
            await ctx.stt.prepare(model)
        except AppError as exc:
            await self.stop(ctx, f"⚠ {exc}")
            return
        self.status = "Escuchando…"
        await self.render(ctx)
        while True:
            utterance = await self.queue.get()
            settings = ctx.settings
            language = settings.get("source", "auto")
            try:
                heard = await ctx.stt.transcribe(utterance.pcm, model=model, language=None if language == "auto" else language)
            except AppError as exc:
                self.status = f"⚠ {exc}"
                await self.render(ctx)
                continue
            original = heard.text.strip()
            if not original:
                continue
            target = settings.get("target", "es")
            translated = await self.translate(ctx, original, heard.language, target)
            self.lines.appendleft((TAGS[utterance.source], original, translated))
            self.status = self.warning or ("Escuchando…" if self.queue.empty() else "Escuchando… (con retraso)")
            await self.render(ctx)

    async def translate(self, ctx, original, language, target):
        if language == target:
            self.warning = ""
            return original
        context = " | ".join(line[1] for line in list(self.lines)[:2][::-1])
        prompt = f"Contexto anterior (no lo traduzcas): {context}\n\nTexto a traducir:\n{original}" if context else original
        try:
            result = await ctx.ai.complete(
                SYSTEM.format(target=LANGUAGES.get(target, target)), prompt, max_tokens=400, model=ctx.settings.get("ai_model", "")
            )
        except AppError as exc:
            self.warning = f"⚠ Sin traducir: {exc}"
            return original
        self.warning = ""
        return result.strip()

    # --- interfaz --------------------------------------------------------------------------------

    async def render(self, ctx):
        target = LANGUAGES.get(ctx.settings.get("target", "es"), "español")
        chips = row(*(button(label, "source", payload={"id": key}, selected=key in self.sources, icon=icon) for key, label, icon in SOURCES))
        main = button("Parar" if self.running else f"Traducir al {target}", "toggle", style="danger" if self.running else "primary", icon="square" if self.running else "play")
        items = [{"tag": tag, "title": translated, "subtitle": original if original != translated else ""} for tag, original, translated in self.lines]
        children = [text(self.status, style="muted"), chips, main]
        if items:
            children.append(item_list(items))
        elif self.running:
            children.append(text("Habla o reproduce algo: aparecerá aquí traducido.", style="muted"))
        # `expandable`: los clientes ofrecen pantalla completa (útil para leerlo de lejos).
        await ctx.set_ui(card("Traductor", *children, icon="languages", expandable=True))
