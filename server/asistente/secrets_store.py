"""Almacén de secretos del usuario (clave de la API de IA).

En Windows se usa el Administrador de credenciales del sistema (cifrado con la cuenta de
Windows; nada en claro en nuestros ficheros). En otros sistemas, un fichero `secrets.json`
con permisos de solo lectura para el usuario, hasta integrar el llavero de cada plataforma.
"""

from __future__ import annotations

import contextlib
import json
import os
import sys
from pathlib import Path
from typing import Protocol

TARGET_PREFIX = "asistente/"


class SecretStore(Protocol):
    def get(self, name: str) -> str | None: ...
    def set(self, name: str, value: str) -> None: ...
    def delete(self, name: str) -> None: ...


class MemoryStore:
    """Sin persistencia: para pruebas."""

    def __init__(self) -> None:
        self._data: dict[str, str] = {}

    def get(self, name: str) -> str | None:
        return self._data.get(name)

    def set(self, name: str, value: str) -> None:
        self._data[name] = value

    def delete(self, name: str) -> None:
        self._data.pop(name, None)


class FileStore:
    """`secrets.json` junto a la configuración, legible solo por el usuario."""

    def __init__(self, path: Path) -> None:
        self.path = path

    def _read(self) -> dict[str, str]:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return {str(k): str(v) for k, v in data.items()} if isinstance(data, dict) else {}

    def _write(self, data: dict[str, str]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(data, fh)
        os.replace(tmp, self.path)
        with contextlib.suppress(OSError):
            os.chmod(self.path, 0o600)

    def get(self, name: str) -> str | None:
        return self._read().get(name)

    def set(self, name: str, value: str) -> None:
        data = self._read()
        data[name] = value
        self._write(data)

    def delete(self, name: str) -> None:
        data = self._read()
        if data.pop(name, None) is not None:
            self._write(data)


class WindowsCredentialStore:
    """Credenciales genéricas de Windows (`CredReadW` / `CredWriteW` / `CredDeleteW`)."""

    CRED_TYPE_GENERIC = 1
    CRED_PERSIST_LOCAL_MACHINE = 2

    def __init__(self) -> None:
        import ctypes
        from ctypes import wintypes

        class FILETIME(ctypes.Structure):
            _fields_ = [("dwLowDateTime", wintypes.DWORD), ("dwHighDateTime", wintypes.DWORD)]

        class CREDENTIAL(ctypes.Structure):
            _fields_ = [
                ("Flags", wintypes.DWORD),
                ("Type", wintypes.DWORD),
                ("TargetName", wintypes.LPWSTR),
                ("Comment", wintypes.LPWSTR),
                ("LastWritten", FILETIME),
                ("CredentialBlobSize", wintypes.DWORD),
                ("CredentialBlob", ctypes.POINTER(ctypes.c_ubyte)),
                ("Persist", wintypes.DWORD),
                ("AttributeCount", wintypes.DWORD),
                ("Attributes", ctypes.c_void_p),
                ("TargetAlias", wintypes.LPWSTR),
                ("UserName", wintypes.LPWSTR),
            ]

        self._ctypes = ctypes
        self._cred = CREDENTIAL
        api = ctypes.WinDLL("advapi32", use_last_error=True)  # type: ignore[attr-defined]
        api.CredReadW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.POINTER(ctypes.POINTER(CREDENTIAL))]
        api.CredReadW.restype = wintypes.BOOL
        api.CredWriteW.argtypes = [ctypes.POINTER(CREDENTIAL), wintypes.DWORD]
        api.CredWriteW.restype = wintypes.BOOL
        api.CredDeleteW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD]
        api.CredDeleteW.restype = wintypes.BOOL
        api.CredFree.argtypes = [ctypes.c_void_p]
        api.CredFree.restype = None
        self._api = api

    def get(self, name: str) -> str | None:
        ct = self._ctypes
        pointer = ct.POINTER(self._cred)()
        if not self._api.CredReadW(TARGET_PREFIX + name, self.CRED_TYPE_GENERIC, 0, ct.byref(pointer)):
            return None
        try:
            cred = pointer.contents
            blob = ct.string_at(cred.CredentialBlob, cred.CredentialBlobSize)
            return blob.decode("utf-16-le")
        finally:
            self._api.CredFree(pointer)

    def set(self, name: str, value: str) -> None:
        ct = self._ctypes
        blob = value.encode("utf-16-le")
        buffer = (ct.c_ubyte * len(blob)).from_buffer_copy(blob)
        cred = self._cred()
        cred.Type = self.CRED_TYPE_GENERIC
        cred.TargetName = TARGET_PREFIX + name
        cred.CredentialBlobSize = len(blob)
        cred.CredentialBlob = ct.cast(buffer, ct.POINTER(ct.c_ubyte))
        cred.Persist = self.CRED_PERSIST_LOCAL_MACHINE
        cred.UserName = "asistente"
        if not self._api.CredWriteW(ct.byref(cred), 0):
            raise OSError(f"No se pudo guardar en el Administrador de credenciales (error {ct.get_last_error()})")

    def delete(self, name: str) -> None:
        self._api.CredDeleteW(TARGET_PREFIX + name, self.CRED_TYPE_GENERIC, 0)  # inexistente: sin efecto


def default_store(data_dir: Path) -> SecretStore:
    if sys.platform == "win32":
        return WindowsCredentialStore()
    return FileStore(data_dir / "secrets.json")
