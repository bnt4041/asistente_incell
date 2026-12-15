"""Paquetes de APPs: leer un zip con seguridad, descargarlo de un repositorio y exportarlo.

Todo lo que entra viene de fuera, así que: tamaño y número de ficheros acotados, nada de rutas
absolutas, `..` ni enlaces simbólicos, y se rechazan los ficheros ejecutables.
"""

from __future__ import annotations

import hashlib
import io
import json
import re
import stat
import urllib.error
import urllib.request
import zipfile
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import PurePosixPath
from typing import Any

from .lint import LintReport, lint_source
from .manifest import Manifest, ManifestError, parse_manifest

MAX_ZIP_BYTES = 5 * 1024 * 1024
MAX_UNPACKED_BYTES = 20 * 1024 * 1024
MAX_FILES = 200
ALLOWED_EXT = frozenset({".py", ".json", ".md", ".txt", ".png", ".svg", ".jpg", ".jpeg", ".webp"})
BLOCKED_EXT = frozenset({
    ".exe", ".dll", ".bat", ".cmd", ".ps1", ".vbs", ".js", ".msi", ".pyd", ".so", ".dylib", ".sh", ".lnk",
    ".scr", ".com", ".jar", ".apk", ".pyc",
})
FETCH_TIMEOUT = 20.0

GITHUB_RE = re.compile(
    r"^https://github\.com/(?P<user>[\w.-]+)/(?P<repo>[\w.-]+?)(?:\.git)?(?:/tree/(?P<ref>[\w.\-]+)(?P<sub>(?:/[\w.\- ]+)*))?/?$"
)


class PackageError(ValueError):
    """El paquete no es válido o no se pudo obtener."""


@dataclass
class AppPackage:
    manifest: Manifest
    files: dict[str, bytes]
    sha256: str = ""
    source: str = ""
    lint: dict[str, LintReport] = field(default_factory=dict)

    @property
    def level(self) -> str:
        return "advanced" if any(r.level != "safe" for r in self.lint.values()) else "safe"

    def report(self) -> dict[str, Any]:
        return {
            "manifest": self.manifest.public(),
            "sha256": self.sha256,
            "source": self.source,
            "level": self.level,
            "files": sorted(self.files),
            "lint": {name: r.public() for name, r in self.lint.items() if r.issues or not r.ok},
            "size": sum(len(d) for d in self.files.values()),
        }


def _clean_name(name: str) -> str | None:
    """Ruta relativa normalizada, o None si es un directorio; lanza error si es peligrosa."""
    name = name.replace("\\", "/")
    if name.endswith("/"):
        return None
    path = PurePosixPath(name)
    if path.is_absolute() or re.match(r"^[A-Za-z]:", name):
        raise PackageError(f"Ruta absoluta en el paquete: {name}")
    if any(part in ("..", "") for part in path.parts) or any(":" in part for part in path.parts):
        raise PackageError(f"Ruta no permitida en el paquete: {name}")
    return str(path)


def _review(files: dict[str, bytes], source: str, sha256: str) -> AppPackage:
    raw = files.get("app.json")
    if raw is None:
        raise PackageError("Falta app.json en la raíz de la APP")
    try:
        manifest = parse_manifest(json.loads(raw.decode("utf-8-sig")))
    except (ValueError, UnicodeDecodeError) as exc:
        if isinstance(exc, ManifestError):
            raise PackageError(str(exc)) from exc
        raise PackageError("app.json no es un JSON válido") from exc
    if manifest.entry not in files:
        raise PackageError(f"No existe el fichero de entrada «{manifest.entry}»")
    modules = frozenset(PurePosixPath(n).stem for n in files if n.endswith(".py") and "/" not in n)
    pkg = AppPackage(manifest, files, sha256=sha256, source=source)
    for name, data in files.items():
        if name.endswith(".py"):
            try:
                text = data.decode("utf-8")
            except UnicodeDecodeError as exc:
                raise PackageError(f"{name} no está en UTF-8") from exc
            pkg.lint[name] = lint_source(text, filename=name, local_modules=modules)
    return pkg


def package_from_files(files: dict[str, bytes], source: str = "") -> AppPackage:
    """Paquete a partir de ficheros ya en memoria (APP generada por la IA)."""
    digest = hashlib.sha256()
    for name in sorted(files):
        digest.update(name.encode() + b"\0" + files[name])
    return _review(dict(files), source, digest.hexdigest())


def read_zip(data: bytes, *, subdir: str = "", source: str = "") -> AppPackage:
    """Lee un zip (un repositorio descargado, por ejemplo) y lo valida."""
    if len(data) > MAX_ZIP_BYTES:
        raise PackageError(f"El zip es demasiado grande (máximo {MAX_ZIP_BYTES // 1024 // 1024} MB)")
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as exc:
        raise PackageError("No es un zip válido") from exc
    entries = [i for i in archive.infolist() if not i.is_dir()]
    if len(entries) > MAX_FILES:
        raise PackageError(f"Demasiados ficheros (máximo {MAX_FILES})")
    if sum(i.file_size for i in entries) > MAX_UNPACKED_BYTES:
        raise PackageError("El contenido descomprimido es demasiado grande")

    names: dict[str, zipfile.ZipInfo] = {}
    for info in entries:
        if stat.S_ISLNK(info.external_attr >> 16):
            raise PackageError(f"Enlace simbólico en el paquete: {info.filename}")
        name = _clean_name(info.filename)
        if name is None:
            continue
        if name in names:
            raise PackageError(f"Fichero repetido en el paquete: {name}")
        names[name] = info

    # Un repositorio descargado trae una carpeta raíz («repo-main/»): se quita. Luego, el subdirectorio.
    prefix = ""
    if "app.json" not in names:
        tops = {n.split("/", 1)[0] for n in names if "/" in n}
        if len(tops) == 1 and all("/" in n for n in names):
            prefix = tops.pop() + "/"
    if subdir:
        sub = _clean_name(subdir + "/x")
        if sub is None:
            raise PackageError("Subcarpeta no válida")
        prefix += sub[: -len("x")]
    files: dict[str, bytes] = {}
    for name, info in names.items():
        if not name.startswith(prefix):
            continue
        rel = name[len(prefix):]
        ext = PurePosixPath(rel).suffix.lower()
        if ext in BLOCKED_EXT:
            raise PackageError(f"El paquete contiene un fichero ejecutable o de script no permitido: {rel}")
        if ext not in ALLOWED_EXT or rel.startswith(".") or "/." in rel or "__pycache__" in rel:
            continue
        files[rel] = archive.read(info)
    if not files:
        raise PackageError("No se encontró ninguna APP en el paquete (¿falta app.json?)")
    return _review(files, source, hashlib.sha256(data).hexdigest())


def export_zip(files: dict[str, bytes]) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as archive:
        for name in sorted(files):
            archive.writestr(name, files[name])
    return out.getvalue()


# --- descarga ---------------------------------------------------------------------------------

Fetcher = Callable[[str], bytes]


class _HttpsOnly(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # type: ignore[no-untyped-def]
        if not newurl.lower().startswith("https://"):
            raise urllib.error.URLError("redirección a una dirección no cifrada")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def http_fetch(url: str, limit: int = MAX_ZIP_BYTES) -> bytes:  # pragma: no cover - red real
    if not url.lower().startswith("https://"):
        raise PackageError("Solo se admiten direcciones https")
    opener = urllib.request.build_opener(_HttpsOnly)
    request = urllib.request.Request(url, headers={"User-Agent": "Asistente/0.3 (instalador de APPs)"})
    try:
        with opener.open(request, timeout=FETCH_TIMEOUT) as response:
            data = response.read(limit + 1)
    except urllib.error.HTTPError as exc:
        raise PackageError(f"El servidor respondió con el error {exc.code}") from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise PackageError("No se pudo descargar (¿hay internet?)") from exc
    if len(data) > limit:
        raise PackageError("La descarga es demasiado grande")
    return data


def zip_candidates(url: str, subdir: str = "") -> list[tuple[str, str]]:
    """`(url del zip, subcarpeta)` a probar para una dirección de GitHub o de un zip directo."""
    url = url.strip()
    if not url.lower().startswith("https://"):
        raise PackageError("Solo se admiten direcciones https")
    match = GITHUB_RE.match(url)
    if match:
        user, repo = match["user"], match["repo"]
        sub = (match["sub"] or "").strip("/") or subdir
        branches = [match["ref"]] if match["ref"] else ["main", "master"]
        return [(f"https://codeload.github.com/{user}/{repo}/zip/refs/heads/{b}", sub) for b in branches]
    if re.match(r"^https://[^\s]+\.zip(\?[^\s]*)?$", url, re.IGNORECASE):
        return [(url, subdir)]
    raise PackageError("Usa la dirección de un repositorio de GitHub o de un fichero .zip (https)")


def fetch_package(url: str, subdir: str = "", fetch: Fetcher = http_fetch, sha256: str = "") -> AppPackage:
    """Descarga y revisa una APP. Con `sha256` (el del catálogo), el zip descargado debe coincidir."""
    last: PackageError | None = None
    for zip_url, sub in zip_candidates(url, subdir):
        try:
            pkg = read_zip(fetch(zip_url), subdir=sub, source=url if not sub else f"{url} ({sub})")
        except PackageError as exc:
            last = exc
            continue
        if sha256 and pkg.sha256 != sha256.lower():
            raise PackageError("El paquete descargado no coincide con la huella (SHA-256) del catálogo: no se instala")
        return pkg
    raise last or PackageError("No se pudo obtener la APP")
