"""Arranque automático con la sesión de Windows (clave `Run` del usuario).

Solo lo activa o desactiva la persona desde el menú de la bandeja. No requiere administrador:
afecta únicamente a su cuenta.
"""

from __future__ import annotations

import sys
from pathlib import Path

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
VALUE_NAME = "Asistente"


def supported() -> bool:
    return sys.platform == "win32"


def default_command() -> str:
    """Comando de arranque: el exe empaquetado, o Python sin consola en desarrollo."""
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}" --background'
    pythonw = Path(sys.executable).with_name("pythonw.exe")
    exe = pythonw if pythonw.exists() else Path(sys.executable)
    return f'"{exe}" -m asistente --tray --background'


def is_enabled(key: str = RUN_KEY, name: str = VALUE_NAME) -> bool:
    if not supported():
        return False
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as handle:
            winreg.QueryValueEx(handle, name)
            return True
    except FileNotFoundError:
        return False


def set_enabled(
    enabled: bool,
    key: str = RUN_KEY,
    name: str = VALUE_NAME,
    command: str | None = None,
) -> None:
    if not supported():
        return
    import winreg

    if enabled:
        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, key, 0, winreg.KEY_SET_VALUE) as handle:
            winreg.SetValueEx(handle, name, 0, winreg.REG_SZ, command or default_command())
    else:
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key, 0, winreg.KEY_SET_VALUE) as handle:
                winreg.DeleteValue(handle, name)
        except FileNotFoundError:
            pass
