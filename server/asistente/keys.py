"""Envío de combinaciones de teclas al PC (Windows, vía `keybd_event`).

Formato: `ctrl+shift+t`, `win+d`, `playpause`, `f11`… Se valida al guardar el atajo, así que
a la hora de ejecutar solo se pulsan teclas ya comprobadas.
"""

from __future__ import annotations

import sys
from typing import Any

KEYEVENTF_EXTENDEDKEY = 0x0001
KEYEVENTF_KEYUP = 0x0002

MODIFIERS = {"ctrl": 0x11, "alt": 0x12, "shift": 0x10, "win": 0x5B}

NAMED = {
    "enter": 0x0D, "esc": 0x1B, "tab": 0x09, "space": 0x20, "backspace": 0x08,
    "delete": 0x2E, "insert": 0x2D, "home": 0x24, "end": 0x23, "pageup": 0x21, "pagedown": 0x22,
    "left": 0x25, "up": 0x26, "right": 0x27, "down": 0x28, "printscreen": 0x2C,
    "playpause": 0xB3, "next": 0xB0, "prev": 0xB1, "stop": 0xB2,
    "mute": 0xAD, "voldown": 0xAE, "volup": 0xAF,
}
NAMED.update({f"f{n}": 0x70 + n - 1 for n in range(1, 25)})

# Teclas "extendidas" de Windows (grupo de navegación).
EXTENDED = {0x2D, 0x2E, 0x24, 0x23, 0x21, 0x22, 0x25, 0x26, 0x27, 0x28}


class KeyComboError(ValueError):
    """La combinación no es válida."""


def _vk(name: str) -> int:
    if name in MODIFIERS:
        return MODIFIERS[name]
    if name in NAMED:
        return NAMED[name]
    if len(name) == 1 and name.isalpha() and name.isascii():
        return ord(name.upper())
    if len(name) == 1 and name.isdigit():
        return ord(name)
    raise KeyComboError(f"Tecla desconocida: «{name}»")


def parse_combo(text: str) -> list[int]:
    """Convierte `ctrl+shift+t` en códigos de tecla virtual (modificadores primero)."""
    parts = [p.strip().lower() for p in text.split("+")]
    if not text.strip():
        raise KeyComboError("La combinación está vacía")
    if any(not p for p in parts):
        raise KeyComboError("Combinación mal formada (sobra un «+»)")
    if len(parts) != len(set(parts)):
        raise KeyComboError("Hay teclas repetidas")
    mods = [p for p in parts if p in MODIFIERS]
    keys = [p for p in parts if p not in MODIFIERS]
    if len(keys) != 1:
        raise KeyComboError("Hace falta una tecla (más modificadores opcionales: ctrl, alt, shift, win)")
    return [_vk(p) for p in mods + keys]


def supported() -> bool:
    return sys.platform == "win32"


def send_combo(text: str, *, user32: Any | None = None) -> None:
    """Pulsa la combinación y la suelta en orden inverso."""
    codes = parse_combo(text)
    if user32 is None:
        if not supported():
            raise KeyComboError("El envío de teclas solo está disponible en Windows")
        import ctypes

        user32 = ctypes.windll.user32

    def flags(vk: int, up: bool) -> int:
        return (KEYEVENTF_EXTENDEDKEY if vk in EXTENDED else 0) | (KEYEVENTF_KEYUP if up else 0)

    for vk in codes:
        user32.keybd_event(vk, 0, flags(vk, False), 0)
    for vk in reversed(codes):
        user32.keybd_event(vk, 0, flags(vk, True), 0)
