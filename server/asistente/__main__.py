"""Arranque: `python -m asistente`, el comando `asistente` o el exe empaquetado.

El exe (PyInstaller) se comporta como una aplicación de bandeja: arranca el servidor, muestra el
icono junto al reloj y abre el panel. Si ya hay una instancia en marcha, solo abre su panel.
"""

from __future__ import annotations

import argparse
import json
import socket
import sys
import threading
import urllib.request

import uvicorn

from .admin import lan_ip
from .app import create_app
from .config import config_path, data_dir, load_config, save_config
from .window import open_app_window

FROZEN = bool(getattr(sys, "frozen", False))
MAX_LOG_BYTES = 1_000_000


def _setup_stdio() -> None:
    """Sin consola (exe sin ventana) no hay stdout/stderr: se redirigen a un fichero de registro."""
    if sys.stdout is not None and sys.stderr is not None:
        return
    log = data_dir() / "asistente.log"
    if log.exists() and log.stat().st_size > MAX_LOG_BYTES:
        log.replace(log.with_suffix(".log.old"))
    stream = open(log, "a", encoding="utf-8", buffering=1)  # noqa: SIM115 - vive todo el proceso
    if sys.stdout is None:
        sys.stdout = stream
    if sys.stderr is None:
        sys.stderr = stream


def _fatal(message: str) -> None:
    print(message, file=sys.stderr)
    if sys.platform == "win32" and FROZEN:
        import ctypes

        ctypes.windll.user32.MessageBoxW(None, message, "Asistente", 0x10)  # MB_ICONERROR
    raise SystemExit(1)


def _already_running(port: int) -> bool:
    """¿Hay ya un servidor del asistente en este puerto? (sin pasar por el proxy del sistema)"""
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(f"http://127.0.0.1:{port}/health", timeout=1.5) as response:
            return "protocol" in json.load(response)
    except Exception:
        return False


def _port_is_free(port: int, host: str) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        try:
            s.bind((host, port))
            return True
        except OSError:
            return False


def main() -> None:
    # El exe también hace de hook de Claude Code: `Asistente.exe --claude-hook --config <ruta>`.
    if "--claude-hook" in sys.argv:
        from .claude_hook import main as hook_main

        sys.argv.remove("--claude-hook")
        raise SystemExit(hook_main())

    # ... y de línea de estado de Claude Code (límites del plan): `Asistente.exe --claude-statusline --out <ruta>`.
    if "--claude-statusline" in sys.argv:
        from .claude_statusline import main as statusline_main

        sys.argv.remove("--claude-statusline")
        raise SystemExit(statusline_main())

    _setup_stdio()

    parser = argparse.ArgumentParser(prog="asistente", description="Servidor del asistente IA")
    parser.add_argument("--host", default="0.0.0.0", help="interfaz de escucha (por defecto, toda la LAN)")
    parser.add_argument("--port", type=int, help="puerto (por defecto, el de la configuración)")
    parser.add_argument("--tray", action="store_true", help="icono en la bandeja del sistema (extra [tray])")
    parser.add_argument("--no-tray", action="store_true", help="sin icono de bandeja (el exe lo muestra por defecto)")
    parser.add_argument("--open", action="store_true", help="abrir el panel al arrancar")
    parser.add_argument("--background", action="store_true", help="arrancar sin abrir ninguna ventana")
    args = parser.parse_args()

    use_tray = (args.tray or FROZEN) and not args.no_tray
    open_panel = (args.open or FROZEN) and not args.background

    cfg = load_config()
    port = args.port or cfg.port
    panel_url = f"http://127.0.0.1:{port}/"

    if _already_running(port):
        if open_panel or not args.background:
            open_app_window(panel_url)
        return
    if not _port_is_free(port, args.host):
        _fatal(f"El puerto {port} está ocupado por otro programa. Cambia el puerto con --port.")

    if port != cfg.port:
        # Los hooks de Claude leen el puerto de config.json: debe reflejar el puerto real.
        cfg.port = port
        save_config(cfg)

    print(f"Configuración: {config_path()}")
    print(f"Panel:         {panel_url}   (solo desde este equipo)")
    print(f"WebSocket:     ws://{lan_ip()}:{port}/ws   (desarrollo, sin TLS)")

    app = create_app(cfg, advertise=True)
    server = uvicorn.Server(
        uvicorn.Config(app, host=args.host, port=port, log_level="info", access_log=False)
    )

    if open_panel:
        threading.Timer(1.5, open_app_window, args=[panel_url]).start()

    if use_tray:
        from .tray import run_tray

        def status() -> str:
            n = app.state.hub.client_count
            return "sin dispositivos" if n == 0 else f"{n} dispositivo{'s' if n != 1 else ''} conectado{'s' if n != 1 else ''}"

        thread = threading.Thread(target=server.run, name="uvicorn", daemon=True)
        thread.start()
        run_tray(panel_url, on_quit=lambda: setattr(server, "should_exit", True), status=status)
        thread.join(timeout=5)
    else:
        server.run()


if __name__ == "__main__":
    main()
