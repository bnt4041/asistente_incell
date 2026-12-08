"""Office y Teams: correos sin leer y agenda del Outlook de escritorio, avisos de reuniones y control de
las reuniones de Teams desde el móvil. Todo local: Outlook por COM y la API local de Teams.

Es también un ejemplo de APP que usa `ctx.office`, `ctx.teams`, avisos y el reloj de reposo (`set_idle`).
"""

import asyncio
from datetime import datetime

from asistente.appkit import AppBase, button, card, item_list, row, stat, text

REFRESH_SECONDS = 30  # se repinta (cuenta atrás) cada vez; Outlook se consulta una de cada dos
MAX_LISTED = 4
CHAT_SECONDS = 3  # cada cuánto se miran los avisos de Teams en Windows
JOIN_BEFORE = 10 # minutos antes de empezar en los que aparece «Unirse»
TEAMS_ACTIONS = {"mute": "toggle-mute", "video": "toggle-video", "hand": "toggle-hand", "leave": "leave-call"}


def hhmm(iso):
    return iso[11:16]


def minutes_to(iso, now):
    return int((datetime.fromisoformat(iso) - now).total_seconds() // 60)


def countdown(minutes):
    if minutes <= 0:
        return "ahora"
    if minutes < 60:
        return f"en {minutes} min"
    return f"en {minutes // 60} h {minutes % 60:02d} min" if minutes % 60 else f"en {minutes // 60} h"


class App(AppBase):
    def __init__(self):
        self.running = None  # ¿Outlook abierto? (None = aún sin saber)
        self.unread = 0
        self.events = []
        self.error = ""
        self.teams = {}
        self.chat_unread = None  # contador del icono de Teams (None = no disponible)
        self.hint = ""
        self.warned = []  # reuniones ya avisadas (inicio + asunto)
        self.last_unread = None

    async def on_start(self, ctx):
        saved = ctx.load_state().get("warned")
        if isinstance(saved, list):
            self.warned = [k for k in saved if isinstance(k, str)][-40:]
        await self.render(ctx)
        ctx.spawn(self.watch_outlook(ctx), name="outlook")
        if ctx.settings.get("usar_teams", True):
            ctx.spawn(self.watch_teams(ctx), name="teams")
            ctx.spawn(self.watch_chat(ctx), name="chat")

    async def on_settings(self, ctx):
        await self.render(ctx)

    # --- acciones ----------------------------------------------------------------------------------

    async def on_action(self, ctx, action, payload):
        if action in TEAMS_ACTIONS:
            if not await ctx.teams.act(TEAMS_ACTIONS[action]):
                self.hint = "No se pudo: ¿está Teams abierto?"
                await self.render(ctx)
                ctx.spawn(self.clear_hint(ctx), name="hint")
        elif action == "join":
            index = payload.get("i")
            upcoming = self.listed()
            if isinstance(index, int) and 0 <= index < len(upcoming) and upcoming[index]["url"]:
                await ctx.office.join(upcoming[index]["url"])
        elif action == "refresh":
            await self.poll(ctx)
            await self.render(ctx)

    # --- Outlook -------------------------------------------------------------------------------------

    async def watch_outlook(self, ctx):
        tick = 0
        while True:
            if tick % 2 == 0:
                await self.poll(ctx)
            await self.alert_meetings(ctx)
            await self.render(ctx)
            tick += 1
            await asyncio.sleep(REFRESH_SECONDS)

    async def poll(self, ctx):
        snap = await ctx.office.snapshot()
        self.running, self.error = snap["running"], snap["error"]
        self.events = snap["events"]
        previous = self.unread
        self.unread = snap["unread"]
        if self.running and self.last_unread is not None and self.unread > previous and ctx.settings.get("avisar_correo", True):
            new = self.unread - previous
            await ctx.notify("Correo nuevo" if new == 1 else f"{new} correos nuevos", f"{self.unread} sin leer en total",
                             speak=bool(ctx.settings.get("leer_en_voz")))
        self.last_unread = self.unread if self.running else None

    async def alert_meetings(self, ctx):
        if not ctx.settings.get("avisar_reuniones", True):
            return
        ahead = max(1, min(int(ctx.settings.get("minutos_antes", 5) or 5), 60))
        now = datetime.now()
        for event in self.events:
            key = event["start"] + "|" + event["subject"]
            if event["all_day"] or key in self.warned or event["busy"] == 0:
                continue
            minutes = minutes_to(event["start"], now)
            if -1 <= minutes <= ahead:
                self.warned = (self.warned + [key])[-40:]
                ctx.save_state({"warned": self.warned})
                await ctx.notify(f"Reunión {countdown(minutes)}", f"{event['subject']} · {hhmm(event['start'])}",
                                 level="attention", speak=bool(ctx.settings.get("leer_en_voz")))

    def listed(self):
        """Reuniones que se muestran: las que no han terminado, empezando por las de hoy."""
        now = datetime.now()
        pending = [e for e in self.events if datetime.fromisoformat(e["end"]) > now and not e["all_day"]]
        return pending[:MAX_LISTED]

    # --- Teams ---------------------------------------------------------------------------------------

    async def watch_teams(self, ctx):
        """Estado de la reunión por la API de Teams (si la organización la deja activar)."""
        async for state in ctx.teams.updates():
            self.teams = state
            await self.render(ctx)

    async def watch_chat(self, ctx):
        """Mensajes y llamadas de Teams: los avisos que Windows muestra, reenviados al móvil."""
        while True:
            try:
                found = await ctx.teams.notices()
            except Exception:  # noqa: BLE001 - un fallo leyendo los avisos no debe parar la APP
                found = {"available": False, "unread": None, "new": []}
            changed = found["unread"] != self.chat_unread
            self.chat_unread = found["unread"]
            if ctx.settings.get("avisar_teams", True):
                for notice in found["new"]:
                    title = "Llamada de Teams" if notice["call"] else "Teams · " + notice["title"]
                    body = notice["title"] if notice["call"] else notice["text"]
                    await ctx.notify(title, body, level="attention" if notice["call"] else "info", speak=bool(ctx.settings.get("leer_en_voz")))
            if changed:
                await self.render(ctx)
            await asyncio.sleep(CHAT_SECONDS)

    async def clear_hint(self, ctx):
        await asyncio.sleep(5)
        self.hint = ""
        await self.render(ctx)

    # --- interfaz --------------------------------------------------------------------------------------

    async def render(self, ctx):
        now = datetime.now()
        upcoming = self.listed()
        nxt = upcoming[0] if upcoming else None
        children = []

        if self.running:
            if nxt:
                minutes = minutes_to(nxt["start"], now)
                nxt_stat = stat("Próxima reunión", hhmm(nxt["start"]), unit=countdown(minutes) if minutes > -1 else "en curso")
            else:
                nxt_stat = stat("Próxima reunión", "—", unit="sin más")
            children.append(row(stat("Correos sin leer", str(self.unread)), nxt_stat))
            items = []
            for event in upcoming:
                day = "" if event["start"][:10] == now.strftime("%Y-%m-%d") else "Mañana "
                where = f" · {event['location']}" if event["location"] and not event["url"] else ""
                items.append({"tag": "video" if event["url"] else "calendar", "title": event["subject"],
                              "subtitle": f"{day}{hhmm(event['start'])}–{hhmm(event['end'])}{where}"})
            if items:
                children.append(item_list(items))
            else:
                children.append(text("Sin reuniones pendientes hoy ni mañana.", style="muted"))
            for index, event in enumerate(upcoming):
                if event["url"] and minutes_to(event["start"], now) <= JOIN_BEFORE:
                    children.append(button(f"Unirse: {event['subject'][:26]}", "join", payload={"i": index}, style="primary", icon="video"))
                    break
            if self.error:
                children.append(text(f"⚠ {self.error}", style="muted"))
        elif self.running is None:
            children.append(text("Leyendo Outlook…", style="muted"))
        else:
            children.append(text("Outlook está cerrado: ábrelo (el clásico, no el «nuevo Outlook») para ver tus correos y reuniones.", style="muted"))
            children.append(button("Comprobar de nuevo", "refresh", icon="refresh-cw"))

        if ctx.settings.get("usar_teams", True):
            children.extend(self.teams_ui())

        await ctx.set_ui(card("Office y Teams", *children, icon="briefcase", expandable=True))
        await ctx.set_idle(self.idle_items(upcoming, now))

    def teams_ui(self):
        t = self.teams
        if t.get("in_meeting"):
            tags = ["en reunión"] + (["grabando"] if t.get("recording") else []) + (["compartiendo"] if t.get("sharing") else []) + (["mensajes sin leer"] if t.get("unread") else [])
            return [
                text("Teams · " + ", ".join(tags), style="strong"),
                row(
                    button("Silenciado" if t.get("muted") else "Micro", "mute", icon="mic-off" if t.get("muted") else "mic", selected=bool(t.get("muted"))),
                    button("Cámara" if t.get("camera") else "Sin cámara", "video", icon="video" if t.get("camera") else "video-off", selected=bool(t.get("camera"))),
                    button("Mano", "hand", icon="hand", selected=bool(t.get("hand"))),
                    button("Colgar", "leave", icon="phone-off", style="danger"),
                ),
            ]
        unread = f" · {self.chat_unread} sin leer" if self.chat_unread else ""
        if t.get("connected"):
            note = "Teams conectado · sin reunión" + unread
            if not t.get("paired"):
                note += ". Al entrar en una reunión, Teams pedirá permitir la conexión: pulsa Permitir."
            return [text(note, style="muted")]
        # Sin la API: control básico (manda los atajos de teclado de Teams; no se ve el estado).
        out = [
            text("Teams · control básico (atajos de teclado)" + unread, style="muted"),
            row(
                button("Micro", "mute", icon="mic"),
                button("Cámara", "video", icon="video"),
                button("Mano", "hand", icon="hand"),
                button("Colgar", "leave", icon="phone-off", style="danger"),
            ),
        ]
        if self.hint:
            out.append(text("⚠ " + self.hint, style="muted"))
        return out

    def idle_items(self, upcoming, now):
        items = []
        if self.running and self.unread:
            items.append({"icon": "mail", "text": str(self.unread), "level": "attention"})
        if upcoming:
            nxt = upcoming[0]
            if minutes_to(nxt["start"], now) <= 180:
                items.append({"icon": "calendar", "text": hhmm(nxt["start"]), "level": "info"})
        if self.chat_unread:
            items.append({"icon": "message-square", "text": str(self.chat_unread), "level": "attention"})
        if self.teams.get("in_meeting"):
            items.append({"icon": "mic-off" if self.teams.get("muted") else "mic", "text": "Teams", "level": "warning" if self.teams.get("muted") else "success"})
        return items
