"""Localización del APK de la app móvil que ofrece el panel para descargar.

Orden de búsqueda:
1. `<datos del usuario>/apk/asistente.apk`  (permite sustituirlo sin recompilar el exe)
2. `asistente/apk/asistente.apk`             (el que se empaqueta con el servidor)

Junto al APK, `asistente.json` (lo escribe `tools/build-exe.ps1`) dice qué versión es:
`{"versionCode", "versionName", "sha256"}`. Sirve para que la app instalada sepa si hay una
versión más nueva. Si el APK se sustituyó a mano y ya no coincide con el `sha256` anotado, la
versión se considera desconocida (la app no ofrecerá actualizar a ciegas).
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from .config import data_dir

APK_NAME = "asistente.apk"
META_NAME = "asistente.json"
BUNDLED_DIR = Path(__file__).parent / "apk"


def find_apk() -> Path | None:
    for candidate in (data_dir() / "apk" / APK_NAME, BUNDLED_DIR / APK_NAME):
        if candidate.is_file():
            return candidate
    return None


_hash_cache: dict[Path, tuple[tuple[int, int], str]] = {}


def apk_sha256(path: Path) -> str:
    """SHA-256 del APK (en caché mientras no cambie su tamaño ni su fecha)."""
    stat = path.stat()
    key = (stat.st_size, stat.st_mtime_ns)
    cached = _hash_cache.get(path)
    if cached and cached[0] == key:
        return cached[1]
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            digest.update(chunk)
    _hash_cache[path] = (key, digest.hexdigest())
    return digest.hexdigest()


def apk_version(path: Path) -> tuple[int, str] | None:
    """`(versionCode, versionName)` del APK según su `asistente.json`, o `None` si no consta."""
    try:
        meta = json.loads((path.parent / META_NAME).read_text(encoding="utf-8-sig"))
        code, name, sha = meta["versionCode"], str(meta["versionName"]), str(meta["sha256"])
    except (OSError, ValueError, KeyError, TypeError):
        return None
    if isinstance(code, bool) or not isinstance(code, int) or code < 1:
        return None
    if sha.lower() != apk_sha256(path):
        return None
    return code, name[:40]


def apk_info(path: Path | None) -> dict[str, Any]:
    if path is None or not path.is_file():
        return {"available": False}
    stat = path.stat()
    version = apk_version(path)
    return {
        "available": True,
        "size_mb": round(stat.st_size / 1e6, 1),
        "modified": int(stat.st_mtime),
        "version_code": version[0] if version else None,
        "version_name": version[1] if version else None,
    }


def update_info(path: Path | None) -> dict[str, Any]:
    """Respuesta de `/api/app/version`: lo que la app necesita para decidir si actualiza."""
    if path is None or not path.is_file():
        return {"available": False}
    version = apk_version(path)
    return {
        "available": True,
        "version_code": version[0] if version else None,
        "version_name": version[1] if version else None,
        "sha256": apk_sha256(path),
        "size": path.stat().st_size,
    }
