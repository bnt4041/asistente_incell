"""SDK público para escribir APPs del asistente.

Una APP es una clase que hereda de `AppBase` y se llama `App` en su fichero de entrada. Todo lo
que necesita lo recibe en `ctx` (ver `asistente.appsys.runtime.AppContext`): no hace falta importar
nada más que este módulo. Guía completa: `docs/APPS.md`.

    from asistente.appkit import AppBase, card, text, button

    class App(AppBase):
        async def on_start(self, ctx):
            await ctx.set_ui(card("Hola", text("¡Funciona!"), button("Pulsa", "hi")))

        async def on_action(self, ctx, action, payload):
            if action == "hi":
                await ctx.notify("Hola", "Me has pulsado")
"""

from __future__ import annotations

from typing import Any

from .protocol import button, card, gauge, item_list, progress, row, stat, text

__all__ = [
    "AppBase", "PermissionDenied", "AppError",
    "button", "card", "gauge", "item_list", "progress", "row", "stat", "text",
]


class AppError(Exception):
    """Error de una APP que se mostrará a la persona (el servidor sigue funcionando)."""


class PermissionDenied(AppError):
    """La APP usa algo para lo que no pidió (o no se le concedió) permiso."""


class AppBase:
    """Clase base de las APPs. Sobrescribe lo que necesites; todo es opcional."""

    async def on_start(self, ctx: Any) -> None:
        """Se llama una vez al activar la APP (o al arrancar el asistente si ya estaba activa)."""

    async def on_action(self, ctx: Any, action: str, payload: dict[str, Any]) -> None:
        """La persona pulsó un `button` de tu interfaz en el móvil o en el emulador."""

    async def on_settings(self, ctx: Any) -> None:
        """Se cambió algún ajuste desde el panel (los valores nuevos están en `ctx.settings`)."""

    async def on_stop(self, ctx: Any) -> None:
        """Se desactiva la APP o se cierra el asistente: libera lo que hayas abierto."""
