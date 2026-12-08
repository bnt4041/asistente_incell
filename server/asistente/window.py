"""Abrir el panel o el emulador como una ventana de aplicación (sin barra de pestañas)."""

from __future__ import annotations

import os
import shutil
import subprocess
import webbrowser
from pathlib import Path


def _browser_candidates() -> list[str]:
    candidates: list[str] = []
    for env in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA"):
        base = os.environ.get(env)
        if base:
            candidates += [
                str(Path(base) / "Microsoft/Edge/Application/msedge.exe"),
                str(Path(base) / "Google/Chrome/Application/chrome.exe"),
            ]
    for name in ("microsoft-edge", "google-chrome", "chromium", "chromium-browser"):
        found = shutil.which(name)
        if found:
            candidates.append(found)
    return candidates


def find_app_browser() -> str | None:
    """Edge o Chrome (ambos admiten `--app=`). Edge viene con Windows 10 y 11."""
    return next((c for c in _browser_candidates() if Path(c).is_file()), None)


def open_app_window(url: str, width: int = 1100, height: int = 820) -> None:
    exe = find_app_browser()
    if exe:
        try:
            subprocess.Popen(  # noqa: S603 - ruta fija de un navegador instalado
                [exe, f"--app={url}", f"--window-size={width},{height}"],
                close_fds=True,
            )
            return
        except OSError:
            pass
    webbrowser.open(url)
