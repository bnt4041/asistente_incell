"""Icono de la bandeja del sistema (junto al reloj) con el menú del asistente.

Requiere los extras opcionales:  pip install "asistente[tray]"
"""

from __future__ import annotations

import threading
from collections.abc import Callable

from . import autostart
from .window import open_app_window

TOOLTIP_REFRESH = 5.0  # segundos


def icon_image(size: int = 64):  # -> PIL.Image.Image
    """Logo: rejilla de casillas (el launcher) con un punto amarillo (el asistente).

    Mismo dibujo que `static/logo.svg`. Se pinta al cuádruple y se reduce para suavizar los bordes.
    """
    from PIL import Image, ImageDraw

    big = size * 4
    k = big / 128

    # Degradado diagonal violeta → azul, recortado con la forma redondeada del icono.
    top, bottom = (124, 92, 255), (47, 125, 246)
    ramp = Image.linear_gradient("L").resize((big, big))  # vertical: suficiente de 16 a 256 px
    base = Image.composite(Image.new("RGB", (big, big), bottom), Image.new("RGB", (big, big), top), ramp)

    mask = Image.new("L", (big, big), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, big - 1, big - 1), radius=30 * k, fill=255)
    image = base.convert("RGBA")
    image.putalpha(mask)

    draw = ImageDraw.Draw(image)
    white = (255, 255, 255, 242)
    for x, y in ((26, 26), (67, 26), (26, 67)):
        draw.rounded_rectangle((x * k, y * k, (x + 35) * k, (y + 35) * k), radius=10 * k, fill=white)
    draw.ellipse((67 * k, 67 * k, 102 * k, 102 * k), fill=(255, 209, 102, 255))
    return image.resize((size, size), Image.LANCZOS)


def run_tray(
    panel_url: str,
    on_quit: Callable[[], None],
    status: Callable[[], str] | None = None,
) -> None:
    """Bloquea hasta que la persona elige "Salir". Debe llamarse desde el hilo principal."""
    try:
        import pystray
    except ImportError as exc:  # pragma: no cover - depende del entorno
        raise SystemExit('Falta pystray: instala los extras con  pip install "asistente[tray]"') from exc

    base = panel_url.rstrip("/")

    def open_panel(icon=None, item=None) -> None:
        open_app_window(base + "/", 1100, 820)

    def open_emulator(icon=None, item=None) -> None:
        open_app_window(base + "/emulator", 430, 880)

    def open_pairing(icon=None, item=None) -> None:
        open_app_window(base + "/#vincular", 1100, 820)

    def toggle_autostart(icon, item) -> None:
        autostart.set_enabled(not autostart.is_enabled())

    def quit_app(icon, item) -> None:
        on_quit()
        icon.stop()

    items = [
        pystray.MenuItem("Abrir panel", open_panel, default=True),
        pystray.MenuItem("Emulador del móvil", open_emulator),
        pystray.MenuItem("Vincular móvil / descargar APK", open_pairing),
        pystray.Menu.SEPARATOR,
    ]
    if autostart.supported():
        items += [
            pystray.MenuItem(
                "Iniciar con Windows",
                toggle_autostart,
                checked=lambda item: autostart.is_enabled(),
            ),
            pystray.Menu.SEPARATOR,
        ]
    items.append(pystray.MenuItem("Salir", quit_app))

    icon = pystray.Icon("asistente", icon_image(), "Asistente", menu=pystray.Menu(*items))

    def refresh_tooltip(icon) -> None:
        icon.visible = True
        if status is None:
            return
        stop = threading.Event()
        while icon.visible and not stop.wait(TOOLTIP_REFRESH):
            try:
                icon.title = f"Asistente — {status()}"
            except Exception:
                pass

    icon.run(setup=lambda icon: threading.Thread(target=refresh_tooltip, args=(icon,), daemon=True).start())
