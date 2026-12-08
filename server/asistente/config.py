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
    # Secreto que presenta el script de hooks de Claude al endpoint local.
    hook_secret: str = field(default_factory=lambda: secrets.token_urlsafe(24))
    # Lectura en voz alta de los avisos (el móvil o la vista previa la ejecutan).
    speak: bool = True
    # Plugins desactivados desde el panel.
    disabled_plugins: list[str] = field(default_factory=list)
    # Ruta de este fichero (no se guarda): la usa el panel para generar el comando del hook.
    path: Path | None = field(default=None, repr=False, compare=False)


def load_config(path: Path | None = None) -> Config:
    """Lee la configuración; si no existe, la crea con secretos nuevos."""
    path = path or config_path()
    if path.exists():
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        defaults = Config()
        return Config(
            port=int(data.get("port", defaults.port)),
            token=data.get("token") or defaults.token,
            hook_secret=data.get("hook_secret") or defaults.hook_secret,
            speak=bool(data.get("speak", defaults.speak)),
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
