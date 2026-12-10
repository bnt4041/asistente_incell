"""Configuración persistente del servidor (puerto, token de emparejamiento, secreto de hooks)."""

from __future__ import annotations

import json
import os
import secrets
from dataclasses import asdict, dataclass, field
from pathlib import Path

from platformdirs import user_data_dir

APP_NAME = "asistente"
DEFAULT_PORT = 8765


def data_dir() -> Path:
    """Carpeta de datos del usuario. `ASISTENTE_DATA_DIR` la sustituye (pruebas, instalación portátil)."""
    override = os.environ.get("ASISTENTE_DATA_DIR")
    if override:
        path = Path(override)
        path.mkdir(parents=True, exist_ok=True)
        return path
    return Path(user_data_dir(APP_NAME, appauthor=False, ensure_exists=True))


def config_path() -> Path:
    return data_dir() / "config.json"


@dataclass
class Config:
    port: int = DEFAULT_PORT
    # Token que presenta la app al conectar (sustituido por emparejamiento QR más adelante).
    token: str = field(default_factory=lambda: secrets.token_urlsafe(24))
    # Identificador estable de este servidor: el móvil lo usa para reconocerlo en la red si cambia su IP.
    server_id: str = field(default_factory=lambda: secrets.token_hex(8))
    # Secreto que presenta el script de hooks de Claude al endpoint local.
    hook_secret: str = field(default_factory=lambda: secrets.token_urlsafe(24))
    # Lectura en voz alta de los avisos (el móvil o la vista previa la ejecutan).
    speak: bool = True
    # Pantalla del móvil: avisos con borde que pulsa y fondo difuminado, y reloj en reposo.
    glow: bool = True
    chime: str = "bell"  # sonido al llegar un aviso: off | bell | soft | alert
    blur: bool = True
    idle_clock: bool = True
    idle_seconds: int = 60  # sin tocar la pantalla durante tanto tiempo -> reloj
    clock_24h: bool = True
    clock_seconds: bool = False
    # Puente por internet (relé de Dash): el PC se conecta hacia fuera; la clave va en el almacén de secretos.
    bridge_enabled: bool = False
    bridge_url: str = ""
    # Plugins desactivados desde el panel.
    disabled_plugins: list[str] = field(default_factory=list)
    # Ruta de este fichero (no se guarda): la usa el panel para generar el comando del hook.
    path: Path | None = field(default=None, repr=False, compare=False)


CHIMES = ("off", "bell", "soft", "alert")


def clean_chime(value: object) -> str:
    return value if isinstance(value, str) and value in CHIMES else "bell"


def clamp_idle(value: object) -> int:
    """Segundos sin tocar el móvil antes de mostrar el reloj (entre 10 s y 1 h)."""
    try:
        return max(10, min(3600, int(value)))  # type: ignore[call-overload]
    except (TypeError, ValueError):
        return Config.idle_seconds


def load_config(path: Path | None = None) -> Config:
    """Lee la configuración; si no existe, la crea con secretos nuevos."""
    path = path or config_path()
    if path.exists():
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        defaults = Config()
        return Config(
            port=int(data.get("port", defaults.port)),
            token=data.get("token") or defaults.token,
            server_id=data.get("server_id") or defaults.server_id,
            hook_secret=data.get("hook_secret") or defaults.hook_secret,
            speak=bool(data.get("speak", defaults.speak)),
            glow=bool(data.get("glow", defaults.glow)),
            chime=clean_chime(data.get("chime", defaults.chime)),
            blur=bool(data.get("blur", defaults.blur)),
            idle_clock=bool(data.get("idle_clock", defaults.idle_clock)),
            idle_seconds=clamp_idle(data.get("idle_seconds", defaults.idle_seconds)),
            clock_24h=bool(data.get("clock_24h", defaults.clock_24h)),
            clock_seconds=bool(data.get("clock_seconds", defaults.clock_seconds)),
            bridge_enabled=bool(data.get("bridge_enabled", defaults.bridge_enabled)),
            bridge_url=str(data.get("bridge_url", defaults.bridge_url)),
            disabled_plugins=[str(p) for p in data.get("disabled_plugins", [])],
            path=path,
        )
    cfg = Config(path=path)
    save_config(cfg, path)
    return cfg


def save_config(cfg: Config, path: Path | None = None) -> None:
    path = path or cfg.path or config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    data = asdict(cfg)
    data.pop("path", None)
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")
    cfg.path = path
