"""Motor local de modelos de lenguaje: llama.cpp gestionado por el asistente.

- El *runtime* (`llama-server.exe` y sus bibliotecas, de los binarios oficiales de llama.cpp) se
  descarga una sola vez desde GitHub, con versión y huella SHA-256 fijadas en este fichero: si el fichero
  descargado no coincide, se descarta. No se ejecuta nada que no sea exactamente ese paquete.
- Los *modelos* son ficheros GGUF de Hugging Face. Se verifica la huella SHA-256 que publica Hugging Face.
- El servidor (`llama-server`) solo escucha en 127.0.0.1, con una clave aleatoria por ejecución, se
  arranca al primer uso, y se apaga solo tras un rato sin usarse o al cerrar el asistente.

Nada de esto ocurre sin que la persona lo pida con un botón del panel.
"""

from __future__ import annotations

import contextlib
import hashlib
import os
import platform
import re
import secrets
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import zipfile
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .chat import ChatError, openai_complete
from .providers import LOCAL_FILE_RE

RUNTIME_TAG = "b13077"
RUNTIMES: dict[str, dict[str, Any]] = {
    "cpu": {
        "label": "CPU (funciona en cualquier PC)",
        "file": f"llama-{RUNTIME_TAG}-bin-win-cpu-x64.zip",
        "sha256": "19dacdc381efc6791e5100e12ffa7708591a4c2ef22fac3149d135e0e036df26",
        "size": 25640500,
        "gpu": False,
    },
    "vulkan": {
        "label": "GPU con Vulkan (Intel, AMD, NVIDIA: suele ser mucho más rápido)",
        "file": f"llama-{RUNTIME_TAG}-bin-win-vulkan-x64.zip",
        "sha256": "fa068c7ffe6c52a3f4b1ecc91e169078f4790a0b171666e8f9990bd6078386ee",
        "size": 38722530,
        "gpu": True,
    },
}
RUNTIME_URL = "https://github.com/ggml-org/llama.cpp/releases/download/{tag}/{file}"
MODEL_URL = "https://huggingface.co/{repo}/resolve/main/{file}"

# Modelos sugeridos (cuantización Q4_K_M: buen equilibrio entre tamaño y calidad). Todos existen en Hugging Face
# y se verifican con su huella al descargar. `ram` es una orientación de la memoria que conviene tener libre.
CATALOG: tuple[dict[str, Any], ...] = (
    {"id": "qwen3-4b", "label": "Qwen3 4B Instruct", "repo": "unsloth/Qwen3-4B-Instruct-2507-GGUF",
     "file": "Qwen3-4B-Instruct-2507-Q4_K_M.gguf", "size_mb": 2382, "ram": "6 GB",
     "note": "Recomendado: la mejor calidad para su tamaño; bueno traduciendo."},
    {"id": "qwen2.5-1.5b", "label": "Qwen2.5 1.5B Instruct", "repo": "Qwen/Qwen2.5-1.5B-Instruct-GGUF",
     "file": "qwen2.5-1.5b-instruct-q4_k_m.gguf", "size_mb": 1066, "ram": "3 GB",
     "note": "Muy ligero y rápido; para pruebas o PCs modestos."},
    {"id": "llama3.2-3b", "label": "Llama 3.2 3B Instruct", "repo": "unsloth/Llama-3.2-3B-Instruct-GGUF",
     "file": "Llama-3.2-3B-Instruct-Q4_K_M.gguf", "size_mb": 1926, "ram": "5 GB",
     "note": "Equilibrado, de Meta."},
    {"id": "qwen2.5-3b", "label": "Qwen2.5 3B Instruct", "repo": "Qwen/Qwen2.5-3B-Instruct-GGUF",
     "file": "qwen2.5-3b-instruct-q4_k_m.gguf", "size_mb": 2007, "ram": "5 GB",
     "note": "Equilibrado y multilingüe."},
    {"id": "gemma3-4b", "label": "Gemma 3 4B Instruct", "repo": "unsloth/gemma-3-4b-it-GGUF",
     "file": "gemma-3-4b-it-Q4_K_M.gguf", "size_mb": 2375, "ram": "6 GB",
     "note": "De Google; muy buen español."},
    {"id": "qwen2.5-7b", "label": "Qwen2.5 7B Instruct", "repo": "bartowski/Qwen2.5-7B-Instruct-GGUF",
     "file": "Qwen2.5-7B-Instruct-Q4_K_M.gguf", "size_mb": 4466, "ram": "10 GB",
     "note": "El más capaz de la lista; necesita un PC con memoria de sobra."},
)

IDLE_SECONDS = 600
START_TIMEOUT = 180
CONTEXT_SIZE = 4096
CHUNK = 1 << 20


class LocalError(Exception):
    def __init__(self, message: str, status: int = 502) -> None:
        super().__init__(message)
        self.status = status


@dataclass
class Job:
    id: str
    kind: str  # runtime | model
    name: str
    state: str = "running"  # running | done | error | canceled
    phase: str = "descargando"
    done: int = 0
    total: int = 0
    error: str = ""
    cancel: threading.Event = field(default_factory=threading.Event, repr=False)

    def public(self) -> dict[str, Any]:
        return {"id": self.id, "kind": self.kind, "name": self.name, "state": self.state, "phase": self.phase,
                "done": self.done, "total": self.total, "error": self.error}


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        return None


class _HttpsRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req: Any, fp: Any, code: int, msg: str, headers: Any, newurl: str) -> Any:
        if not newurl.lower().startswith("https://"):
            raise urllib.error.URLError("Redirección a una dirección sin https")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


class Http:
    """Acceso a la red del motor (sustituible en las pruebas)."""

    def open(self, url: str, headers: dict[str, str] | None = None, timeout: float = 30) -> Any:
        request = urllib.request.Request(url, headers={"user-agent": "asistente", **(headers or {})})
        return urllib.request.build_opener(_HttpsRedirect).open(request, timeout=timeout)

    def head(self, url: str, timeout: float = 30) -> dict[str, str]:
        """Cabeceras de la primera respuesta (sin seguir redirecciones: Hugging Face publica ahí la huella)."""
        request = urllib.request.Request(url, method="HEAD", headers={"user-agent": "asistente"})
        try:
            with urllib.request.build_opener(_NoRedirect).open(request, timeout=timeout) as response:
                return {k.lower(): v for k, v in response.headers.items()}
        except urllib.error.HTTPError as exc:
            if 300 <= exc.code < 400:
                return {k.lower(): v for k, v in exc.headers.items()}
            raise


def runtime_supported() -> bool:
    return sys.platform == "win32" and platform.machine().lower() in ("amd64", "x86_64")


class LocalEngine:
    def __init__(
        self,
        root: Path | None,
        *,
        http: Http | None = None,
        popen: Callable[..., Any] | None = None,
        on_model_added: Callable[[str], None] | None = None,
        on_model_removed: Callable[[str], None] | None = None,
        idle_seconds: float = IDLE_SECONDS,
    ) -> None:
        self.root = root
        self._http = http or Http()
        self._popen = popen or subprocess.Popen
        self._on_added = on_model_added or (lambda _f: None)
        self._on_removed = on_model_removed or (lambda _f: None)
        self._idle_seconds = idle_seconds
        self._lock = threading.RLock()
        self._jobs: dict[str, Job] = {}
        self._proc: Any = None
        self._port = 0
        self._key = ""
        self._loaded = ""
        self._timer: threading.Timer | None = None
        self._last_error = ""
        self._loading = ""
        # Con `keep_ready` el modelo no se descarga por inactividad: queda en memoria esperando la siguiente pregunta.
        self.keep_ready = False

    # --- rutas -----------------------------------------------------------------------------------

    @property
    def models_dir(self) -> Path:
        assert self.root is not None
        return self.root / "models"

    def _runtime_dir(self, variant: str) -> Path:
        assert self.root is not None
        return self.root / "runtime" / f"{RUNTIME_TAG}-{variant}"

    def runtime_variant(self) -> str | None:
        if self.root is None:
            return None
        for variant in ("vulkan", "cpu"):
            if (self._runtime_dir(variant) / "llama-server.exe").is_file():
                return variant
        return None

    def available(self) -> bool:
        return self.root is not None and runtime_supported()

    def model_path(self, file: str) -> Path:
        if not LOCAL_FILE_RE.match(file):
            raise LocalError("Nombre de modelo no válido", 422)
        return self.models_dir / file

    def models(self) -> list[dict[str, Any]]:
        if self.root is None or not self.models_dir.is_dir():
            return []
        out = []
        for path in sorted(self.models_dir.glob("*.gguf")):
            if LOCAL_FILE_RE.match(path.name):
                out.append({"file": path.name, "size": path.stat().st_size})
        return out

    # --- estado ----------------------------------------------------------------------------------

    def status(self) -> dict[str, Any]:
        variant = self.runtime_variant()
        downloaded = {m["file"] for m in self.models()}
        # Sin bloqueo: mientras se carga un modelo `ensure_server` tiene el cerrojo (hasta minutos) y el panel debe poder ver el estado.
        proc, loaded = self._proc, self._loaded
        # «Cargado» solo cuando ya responde: mientras `llama-server` lee el modelo, `loading` dice cuál.
        running = loaded if proc is not None and proc.poll() is None and not self._loading else ""
        job = max(list(self._jobs.values()), key=lambda j: j.id, default=None)
        return {
            "available": self.available(),
            "reason": "" if self.available() else "El motor local solo está disponible en Windows de 64 bits.",
            "runtime": {
                "tag": RUNTIME_TAG, "installed": variant,
                "options": [{"id": k, "label": v["label"], "mb": round(v["size"] / 1e6)} for k, v in RUNTIMES.items()],
            },
            "models": self.models(),
            "catalog": [{**c, "downloaded": c["file"] in downloaded} for c in CATALOG],
            "running": running,
            "loading": self._loading,
            "keep_ready": self.keep_ready,
            "job": job.public() if job else None,
            "error": self._last_error,
        }

    # --- descargas -------------------------------------------------------------------------------

    def _start_job(self, kind: str, name: str, target: Callable[[Job], None]) -> Job:
        if not self.available():
            raise LocalError("El motor local no está disponible en este equipo.", 409)
        with self._lock:
            if any(j.state == "running" for j in self._jobs.values()):
                raise LocalError("Ya hay una descarga en curso: espera a que termine o cancélala.", 409)
            job = Job(id=f"{int(time.time() * 1000)}", kind=kind, name=name)
            self._jobs = {job.id: job}  # solo interesa la última

        def run() -> None:
            try:
                target(job)
                job.state = "done"
                job.phase = "listo"
            except _Canceled:
                job.state, job.phase = "canceled", "cancelada"
            except (LocalError, OSError, urllib.error.URLError, zipfile.BadZipFile, ValueError) as exc:
                job.state, job.phase = "error", "error"
                job.error = str(exc) if isinstance(exc, LocalError) else _network_message(exc)

        threading.Thread(target=run, name=f"llm-{kind}", daemon=True).start()
        return job

    def wait(self, timeout: float = 30) -> None:
        """Espera a que acabe el trabajo en curso (pruebas)."""
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            if not any(j.state == "running" for j in self._jobs.values()):
                return
            time.sleep(0.02)

    def cancel(self) -> bool:
        with self._lock:
            jobs = [j for j in self._jobs.values() if j.state == "running"]
        for job in jobs:
            job.cancel.set()
        return bool(jobs)

    def install_runtime(self, variant: str) -> Job:
        spec = RUNTIMES.get(variant)
        if spec is None:
            raise LocalError("Variante desconocida", 422)
        return self._start_job("runtime", spec["label"], lambda job: self._install_runtime(job, variant, spec))

    def _install_runtime(self, job: Job, variant: str, spec: dict[str, Any]) -> None:
        target = self._runtime_dir(variant)
        target.parent.mkdir(parents=True, exist_ok=True)
        archive = target.parent / f"{spec['file']}.part"
        url = RUNTIME_URL.format(tag=RUNTIME_TAG, file=spec["file"])
        try:
            self._download(job, url, archive, spec["size"])
            job.phase = "verificando"
            if _sha256(archive, job) != spec["sha256"]:
                raise LocalError("El paquete descargado no coincide con la huella esperada: se descarta.")
            job.phase = "instalando"
            staging = target.parent / f"{target.name}.tmp"
            shutil.rmtree(staging, ignore_errors=True)
            _extract(archive, staging)
            if not (staging / "llama-server.exe").is_file():
                raise LocalError("El paquete no contiene llama-server.exe")
            shutil.rmtree(target, ignore_errors=True)
            os.replace(staging, target)
        finally:
            with contextlib.suppress(OSError):
                archive.unlink()
            shutil.rmtree(target.parent / f"{target.name}.tmp", ignore_errors=True)
        # Una variante nueva sustituye a la anterior (ocupan espacio y solo se usa una).
        for other in RUNTIMES:
            if other != variant:
                shutil.rmtree(self._runtime_dir(other), ignore_errors=True)
        self.stop()

    def download_model(self, repo: str, file: str) -> Job:
        if not re.match(r"^[A-Za-z0-9][A-Za-z0-9._\-]{0,95}/[A-Za-z0-9][A-Za-z0-9._\-]{0,95}$", repo) or not LOCAL_FILE_RE.match(file):
            raise LocalError("Repositorio o fichero no válido (hace falta un .gguf de Hugging Face).", 422)
        return self._start_job("model", file, lambda job: self._download_model(job, repo, file))

    def _download_model(self, job: Job, repo: str, file: str) -> None:
        url = MODEL_URL.format(repo=repo, file=file)
        self.models_dir.mkdir(parents=True, exist_ok=True)
        meta = self._http.head(url)
        expected = (meta.get("x-linked-etag") or "").strip('"').lower()
        total = int(meta.get("x-linked-size") or 0)
        if len(expected) != 64 or not total:
            raise LocalError("Hugging Face no ofrece ese fichero (¿repositorio y nombre correctos?).")
        part = self.models_dir / f"{file}.part"
        final = self.model_path(file)
        self._download(job, url, part, total)  # si falla o se cancela, el .part queda para reanudar
        job.phase = "verificando"
        if _sha256(part, job) != expected:
            with contextlib.suppress(OSError):
                part.unlink()
            raise LocalError("El modelo descargado no coincide con su huella: se descarta.")
        os.replace(part, final)
        self._on_added(file)

    def _download(self, job: Job, url: str, dest: Path, total: int) -> None:
        """Descarga con reanudación si hay un `.part` anterior. Lanza `_Canceled` si se cancela."""
        have = dest.stat().st_size if dest.exists() else 0
        if have > total:
            dest.unlink()
            have = 0
        headers = {"Range": f"bytes={have}-"} if have else {}
        job.total, job.done = total, have
        if have == total and total:
            return
        with self._http.open(url, headers) as response:
            status = getattr(response, "status", 200)
            if have and status != 206:  # el servidor no admite reanudar: se empieza de nuevo
                have, job.done = 0, 0
            with open(dest, "ab" if have else "wb") as out:
                while True:
                    if job.cancel.is_set():
                        raise _Canceled
                    block = response.read(CHUNK)
                    if not block:
                        break
                    out.write(block)
                    job.done += len(block)
        if job.done != total:
            raise LocalError("La descarga quedó incompleta: vuelve a intentarlo (se reanuda donde se quedó).")

    def delete_model(self, file: str) -> bool:
        path = self.model_path(file)
        with self._lock:
            if self._loaded == file:
                self.stop()
        existed = path.is_file()
        with contextlib.suppress(OSError):
            path.unlink()
        self._on_removed(file)
        return existed

    # --- servidor --------------------------------------------------------------------------------

    def ensure_server(self, file: str) -> tuple[str, str]:
        """(dirección base, clave) del servidor con `file` cargado. Bloqueante: puede tardar al cargar."""
        variant = self.runtime_variant()
        if variant is None:
            raise LocalError("Falta instalar el motor local: Ajustes → IA → En este PC.", 409)
        path = self.model_path(file)
        if not path.is_file():
            raise LocalError(f"El modelo «{file}» no está descargado.", 409)
        with self._lock:
            if self._proc is not None and self._proc.poll() is None and self._loaded == file:
                self._touch()
                return f"http://127.0.0.1:{self._port}/v1", self._key
            self.stop()
            exe = self._runtime_dir(variant) / "llama-server.exe"
            port = _free_port()
            key = secrets.token_urlsafe(24)
            args = [str(exe), "-m", str(path), "--host", "127.0.0.1", "--port", str(port), "--api-key", key,
                    "-c", str(CONTEXT_SIZE), "--jinja", "--no-webui"]
            if RUNTIMES[variant]["gpu"]:
                args += ["-ngl", "99"]
            log = open(self.root / "server.log", "ab") if self.root else subprocess.DEVNULL  # noqa: SIM115
            flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            try:
                self._proc = self._popen(args, stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                         creationflags=flags, cwd=str(exe.parent))
            except OSError as exc:
                raise LocalError(f"No se pudo arrancar el motor local: {exc}") from exc
            finally:
                if hasattr(log, "close"):
                    log.close()
            self._port, self._key, self._loaded = port, key, file
            self._loading = file
            try:
                self._wait_ready()
            except LocalError:
                self.stop()
                raise
            finally:
                self._loading = ""
            self._last_error = ""
            self._touch()
            return f"http://127.0.0.1:{port}/v1", key

    def preload(self, file: str) -> bool:
        """Carga el modelo en segundo plano (no espera). False si ya está cargado, cargándose o no se puede."""
        if self.runtime_variant() is None or not LOCAL_FILE_RE.match(file) or not self.model_path(file).is_file():
            return False
        if self._loading or (self._proc is not None and self._proc.poll() is None and self._loaded == file):
            return False

        self._loading = file  # ya visible en el estado que devuelve la llamada, antes de que arranque el hilo

        def run() -> None:
            try:
                self.ensure_server(file)
            except LocalError:
                pass  # queda en `error` del estado; la primera pregunta lo volverá a intentar
            finally:
                self._loading = ""

        threading.Thread(target=run, name="llm-preload", daemon=True).start()
        return True

    def set_keep_ready(self, value: bool) -> None:
        self.keep_ready = bool(value)
        with self._lock:
            if self._proc is not None and self._proc.poll() is None:
                self._touch()  # con `keep_ready` anula el temporizador; sin él, lo arma de nuevo

    def process_id(self) -> int | None:
        """PID de `llama-server` si hay un modelo cargado (para medir su consumo)."""
        proc = self._proc
        return proc.pid if proc is not None and proc.poll() is None else None

    def _wait_ready(self) -> None:
        end = time.monotonic() + START_TIMEOUT
        url = f"http://127.0.0.1:{self._port}/health"
        while time.monotonic() < end:
            if self._proc.poll() is not None:
                self._last_error = "El motor local se cerró al arrancar (¿poca memoria o modelo no compatible?). Mira server.log."
                raise LocalError(self._last_error)
            try:
                request = urllib.request.Request(url, headers={"authorization": f"Bearer {self._key}"})
                with urllib.request.urlopen(request, timeout=2) as response:  # noqa: S310 (127.0.0.1)
                    if response.status == 200:
                        return
            except (urllib.error.URLError, OSError, TimeoutError):
                pass
            time.sleep(0.5)
        self._last_error = "El motor local tardó demasiado en cargar el modelo."
        raise LocalError(self._last_error)

    def _touch(self) -> None:
        if self._timer is not None:
            self._timer.cancel()
            self._timer = None
        if self.keep_ready:
            return
        self._timer = threading.Timer(self._idle_seconds, self.stop)
        self._timer.daemon = True
        self._timer.start()

    def stop(self) -> None:
        with self._lock:
            if self._timer is not None:
                self._timer.cancel()
                self._timer = None
            proc, self._proc, self._loaded = self._proc, None, ""
        if proc is not None and proc.poll() is None:
            with contextlib.suppress(Exception):
                proc.terminate()
                proc.wait(timeout=5)
            if proc.poll() is None:
                with contextlib.suppress(Exception):
                    proc.kill()

    def complete(self, file: str, system: str, user: str, *, max_tokens: int = 4096) -> str:
        base, key = self.ensure_server(file)
        try:
            text = openai_complete(base, key, file, system, user, max_tokens=max_tokens, timeout=300, who="el motor local")
        except ChatError as exc:
            raise LocalError(str(exc), exc.status) from exc
        self._touch()
        return text


class _Canceled(Exception):
    pass


def _network_message(exc: Exception) -> str:
    if isinstance(exc, urllib.error.HTTPError):
        return f"El servidor respondió con el error {exc.code}."
    if isinstance(exc, (urllib.error.URLError, TimeoutError)):
        return "No se pudo descargar (¿hay internet?). Se reanudará donde se quedó."
    return str(exc) or "Error al descargar."


def _sha256(path: Path, job: Job) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        while block := fh.read(CHUNK):
            if job.cancel.is_set():
                raise _Canceled
            digest.update(block)
    return digest.hexdigest()


def _extract(archive: Path, dest: Path) -> None:
    """Descomprime sin salirse de `dest` (rutas absolutas, `..`, enlaces)."""
    root = dest.resolve()
    dest.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(archive) as zf:
        for info in zf.infolist():
            if info.is_dir():
                continue
            target = (dest / info.filename).resolve()
            if root not in target.parents:
                raise LocalError("El paquete trae rutas no permitidas.")
            target.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(info) as src, open(target, "wb") as out:
                shutil.copyfileobj(src, out)


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])
