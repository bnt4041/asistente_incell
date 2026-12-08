"""Cronómetro con vueltas: el ejemplo más pequeño que usa botones, tareas de fondo y estado guardado."""

import asyncio
import time

from asistente.appkit import AppBase, button, card, item_list, row, stat


def fmt(seconds: float) -> str:
    seconds = int(seconds)
    return f"{seconds // 3600:02d}:{seconds % 3600 // 60:02d}:{seconds % 60:02d}"


class App(AppBase):
    async def on_start(self, ctx):
        self.started = None  # instante (monotonic) en que arrancó; None = parado
        self.elapsed = float(ctx.load_state().get("elapsed", 0))  # lo acumulado antes de la última pausa
        self.laps = []
        self.next_alert = 1
        await self.render(ctx)

    def total(self):
        return self.elapsed + (time.monotonic() - self.started if self.started is not None else 0)

    async def on_action(self, ctx, action, payload):
        if action == "toggle":
            if self.started is None:
                self.started = time.monotonic()
                ctx.spawn(self.tick(ctx), name="tick")
            else:
                self.elapsed = self.total()
                self.started = None
                ctx.save_state({"elapsed": self.elapsed})
        elif action == "lap" and self.started is not None:
            self.laps.insert(0, self.total())
            self.laps = self.laps[:5]
        elif action == "reset":
            self.started, self.elapsed, self.laps, self.next_alert = None, 0.0, [], 1
            ctx.save_state({"elapsed": 0})
        await self.render(ctx)

    async def tick(self, ctx):
        """Repinta cada segundo mientras corre. Se cancela sola al desactivar la APP."""
        while self.started is not None:
            await self.render(ctx)
            minutes = float(ctx.settings.get("aviso_minutos") or 0)
            if minutes > 0 and self.total() >= self.next_alert * minutes * 60:
                self.next_alert += 1
                await ctx.notify("Cronómetro", f"Han pasado {fmt(self.total())}")
            await asyncio.sleep(1)

    async def render(self, ctx):
        running = self.started is not None
        laps = [{"title": f"Vuelta {i}", "subtitle": fmt(t)} for i, t in enumerate(self.laps, 1)]
        # Con el móvil en reposo, el tiempo se ve bajo el reloj (permiso «idle»).
        await ctx.set_idle([{"icon": "timer", "text": fmt(self.total())}] if running else [])
        await ctx.set_ui(card(
            "Cronómetro",
            stat("Tiempo", fmt(self.total())),
            row(
                button("Parar" if running else "Iniciar", "toggle", style="primary"),
                button("Vuelta", "lap"),
                button("A cero", "reset"),
            ),
            *([item_list(laps)] if laps else []),
        ))
