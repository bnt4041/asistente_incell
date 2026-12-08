"""Iconos originales de los atajos: el de la aplicación instalada en el PC o el favicon de la web.

* Atajo `app` del PC: se le pide a Windows el icono que usa el propio Shell (el mismo del menú Inicio),
  tanto para un `.exe` como para una aplicación de la Tienda / Office (`shell:AppsFolder\\<AppID>`).
* Atajo `url` (`http`/`https`): se descarga el icono de la propia web (`<link rel="icon">` o
  `/favicon.ico`). Solo se contacta con el dominio del atajo, nunca con servicios de terceros.
* Las apps del móvil no pasan por aquí: la app Android usa el icono real del paquete instalado.

El resultado es siempre un PNG, que se guarda en disco (`icons/`) para no repetir el trabajo. Todo
lo que toca el sistema o la red es inyectable para probarlo sin Windows ni conexión.
"""

from __future__ import annotations

import hashlib
import re
import struct
import sys
import threading
import time
import zlib
from collections.abc import Callable
from pathlib import Path
from typing import Any
from urllib.parse import urljoin, urlparse

MAX_ICON_BYTES = 512 * 1024
MAX_PAGE_BYTES = 256 * 1024
FETCH_TIMEOUT = 5.0
FAILURE_SECONDS = 600  # no se reintenta un icono que acaba de fallar
ICON_PX = 128

PNG_MAGIC = b"\x89PNG\r\n\x1a\n"

Fetcher = Callable[[str], "tuple[bytes, str] | None"]
Extractor = Callable[[str], "bytes | None"]


# --- PNG ------------------------------------------------------------------------------------


def encode_png(width: int, height: int, rgba: bytes) -> bytes:
    """PNG RGBA de 8 bits sin depender de Pillow."""
    if width <= 0 or height <= 0 or len(rgba) != width * height * 4:
        raise ValueError("imagen no válida")
    stride = width * 4
    raw = b"".join(b"\x00" + rgba[y * stride : (y + 1) * stride] for y in range(height))

    def chunk(kind: bytes, data: bytes) -> bytes:
        body = kind + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)

    return (
        PNG_MAGIC
        + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(raw, 9))
        + chunk(b"IEND", b"")
    )


def png_size(data: bytes) -> tuple[int, int] | None:
    if len(data) >= 24 and data.startswith(PNG_MAGIC) and data[12:16] == b"IHDR":
        return struct.unpack(">II", data[16:24])
    return None


def bgra_to_rgba(bgra: bytes) -> bytes:
    """BGRA (lo que devuelve GDI) → RGBA recto. Si parece premultiplicado, lo deshace."""
    out = bytearray(bgra)
    out[0::4], out[2::4] = bgra[2::4], bgra[0::4]
    alphas = bgra[3::4]
    if not any(alphas):  # mapa de bits sin canal alfa: opaco
        out[3::4] = b"\xff" * len(alphas)
        return bytes(out)
    premultiplied = all(
        max(bgra[i], bgra[i + 1], bgra[i + 2]) <= bgra[i + 3] for i in range(0, len(bgra), 4)
    )
    if premultiplied:
        for i in range(0, len(out), 4):
            a = out[i + 3]
            if 0 < a < 255:
                for c in (i, i + 1, i + 2):
                    out[c] = min(255, (out[c] * 255 + a // 2) // a)
    return bytes(out)


# --- ICO → PNG --------------------------------------------------------------------------------


def ico_to_png(data: bytes) -> bytes | None:
    """Toma la imagen más grande de un `.ico` y la devuelve como PNG (None si no se entiende)."""
    if data.startswith(PNG_MAGIC):
        return data
    if len(data) < 22 or data[:4] != b"\x00\x00\x01\x00":
        return None
    count = struct.unpack_from("<H", data, 4)[0]
    best: tuple[int, int, int] | None = None  # (área, desplazamiento, tamaño)
    for i in range(min(count, 64)):
        pos = 6 + 16 * i
        if pos + 16 > len(data):
            break
        w, h = data[pos] or 256, data[pos + 1] or 256
        size, offset = struct.unpack_from("<II", data, pos + 8)
        if offset + size > len(data) or size <= 0:
            continue
        if best is None or w * h > best[0]:
            best = (w * h, offset, size)
    if best is None:
        return None
    image = data[best[1] : best[1] + best[2]]
    if image.startswith(PNG_MAGIC):
        return image
    return _dib_to_png(image)


def _dib_to_png(dib: bytes) -> bytes | None:
    """Imagen BMP sin cabecera de fichero (la de dentro de un `.ico`), con su máscara AND."""
    if len(dib) < 40:
        return None
    header, width, height2, _planes, bpp, compression = struct.unpack_from("<IiiHHI", dib, 0)
    if header < 40 or compression != 0 or width <= 0 or width > 512 or bpp not in (24, 32):
        return None
    height = abs(height2) // 2  # la altura incluye la máscara
    if height <= 0 or height > 512:
        return None
    row = ((width * bpp + 31) // 32) * 4
    pixels = dib[header : header + row * height]
    if len(pixels) < row * height:
        return None
    rgba = bytearray(width * height * 4)
    has_alpha = False
    for y in range(height):
        src = row * (height - 1 - y)  # las filas van de abajo arriba
        for x in range(width):
            s = src + x * (bpp // 8)
            d = (y * width + x) * 4
            rgba[d], rgba[d + 1], rgba[d + 2] = pixels[s + 2], pixels[s + 1], pixels[s]
            a = pixels[s + 3] if bpp == 32 else 255
            rgba[d + 3] = a
            has_alpha = has_alpha or a != 0
    if bpp == 32 and not has_alpha:  # sin alfa real: se usa la máscara AND
        mask_row = ((width + 31) // 32) * 4
        mask = dib[header + row * height : header + row * height + mask_row * height]
        for y in range(height):
            for x in range(width):
                idx = mask_row * (height - 1 - y) + x // 8
                opaque = not (idx < len(mask) and mask[idx] & (0x80 >> (x % 8)))
                rgba[(y * width + x) * 4 + 3] = 255 if opaque else 0
    return encode_png(width, height, bytes(rgba))


# --- icono de una aplicación de Windows ---------------------------------------------------------


def windows_icon(parsing_name: str, size: int = ICON_PX) -> bytes | None:
    """PNG con el icono que muestra el Shell para esa ruta o `shell:AppsFolder\\<AppID>`."""
    if sys.platform != "win32":
        return None
    import ctypes
    from ctypes import wintypes

    class GUID(ctypes.Structure):
        _fields_ = [("a", ctypes.c_uint32), ("b", ctypes.c_uint16), ("c", ctypes.c_uint16), ("d", ctypes.c_ubyte * 8)]

    class BITMAPINFOHEADER(ctypes.Structure):
        _fields_ = [
            ("biSize", wintypes.DWORD), ("biWidth", wintypes.LONG), ("biHeight", wintypes.LONG),
            ("biPlanes", wintypes.WORD), ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD),
            ("biSizeImage", wintypes.DWORD), ("biXPelsPerMeter", wintypes.LONG),
            ("biYPelsPerMeter", wintypes.LONG), ("biClrUsed", wintypes.DWORD), ("biClrImportant", wintypes.DWORD),
        ]

    class BITMAP(ctypes.Structure):
        _fields_ = [
            ("bmType", wintypes.LONG), ("bmWidth", wintypes.LONG), ("bmHeight", wintypes.LONG),
            ("bmWidthBytes", wintypes.LONG), ("bmPlanes", wintypes.WORD), ("bmBitsPixel", wintypes.WORD),
            ("bmBits", ctypes.c_void_p),
        ]

    class SIZE(ctypes.Structure):
        _fields_ = [("cx", wintypes.LONG), ("cy", wintypes.LONG)]

    # IID_IShellItemImageFactory = {BCC18B79-BA16-442F-80C4-8A59C30C463B}
    iid = GUID(0xBCC18B79, 0xBA16, 0x442F, (ctypes.c_ubyte * 8)(0x80, 0xC4, 0x8A, 0x59, 0xC3, 0x0C, 0x46, 0x3B))
    ole32, shell32, gdi32, user32 = ctypes.windll.ole32, ctypes.windll.shell32, ctypes.windll.gdi32, ctypes.windll.user32
    shell32.SHCreateItemFromParsingName.argtypes = [
        wintypes.LPCWSTR, ctypes.c_void_p, ctypes.POINTER(GUID), ctypes.POINTER(ctypes.c_void_p)]
    shell32.SHCreateItemFromParsingName.restype = ctypes.c_long
    gdi32.GetObjectW.argtypes = [wintypes.HGDIOBJ, ctypes.c_int, ctypes.c_void_p]
    gdi32.GetDIBits.argtypes = [
        wintypes.HDC, wintypes.HBITMAP, wintypes.UINT, wintypes.UINT, ctypes.c_void_p, ctypes.c_void_p, wintypes.UINT]
    gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
    user32.GetDC.restype = wintypes.HDC
    user32.GetDC.argtypes = [wintypes.HWND]
    user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]

    ole32.CoInitializeEx(None, 2)  # COINIT_APARTMENTTHREADED; si ya estaba iniciado, no pasa nada
    factory = ctypes.c_void_p()
    if shell32.SHCreateItemFromParsingName(parsing_name, None, ctypes.byref(iid), ctypes.byref(factory)) != 0:
        return None
    vtable = ctypes.cast(factory, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
    get_image = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, SIZE, ctypes.c_int, ctypes.POINTER(wintypes.HBITMAP))(
        vtable[3])
    release = ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(vtable[2])
    hbitmap = wintypes.HBITMAP()
    try:
        # SIIGBF_BIGGERSIZEOK | SIIGBF_ICONONLY: el icono, no una vista previa del contenido.
        if get_image(factory, SIZE(size, size), 0x01 | 0x04, ctypes.byref(hbitmap)) != 0 or not hbitmap:
            return None
        bmp = BITMAP()
        gdi32.GetObjectW(hbitmap, ctypes.sizeof(BITMAP), ctypes.byref(bmp))
        width, height = bmp.bmWidth, bmp.bmHeight
        if not (0 < width <= 1024 and 0 < height <= 1024):
            return None
        info = BITMAPINFOHEADER(ctypes.sizeof(BITMAPINFOHEADER), width, -height, 1, 32, 0)
        buf = (ctypes.c_ubyte * (width * height * 4))()
        hdc = user32.GetDC(None)
        try:
            if gdi32.GetDIBits(hdc, hbitmap, 0, height, buf, ctypes.byref(info), 0) == 0:
                return None
        finally:
            user32.ReleaseDC(None, hdc)
        return encode_png(width, height, bgra_to_rgba(bytes(buf)))
    finally:
        if hbitmap:
            gdi32.DeleteObject(hbitmap)
        release(factory)


def app_parsing_name(value: str) -> str:
    """Una ruta absoluta se consulta tal cual; el resto es un AppID del menú Inicio."""
    import os

    return value if os.path.isabs(value) else f"shell:AppsFolder\\{value}"


# --- favicon de una web ------------------------------------------------------------------------

_LINK_RE = re.compile(r"<link\b[^>]*>", re.IGNORECASE)
_ATTR_RE = re.compile(r"""([a-zA-Z-]+)\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s>]+))""")


def icon_links(html: str) -> list[str]:
    """`href` de los `<link rel="…icon…">` de una página, los de mayor tamaño primero."""
    found: list[tuple[int, str]] = []
    for tag in _LINK_RE.findall(html):
        attrs = {m[0].lower(): (m[1] or m[2] or m[3]) for m in _ATTR_RE.findall(tag)}
        rel = attrs.get("rel", "").lower()
        href = attrs.get("href", "").strip()
        if "icon" not in rel or not href or href.startswith("data:"):
            continue
        sizes = re.findall(r"(\d+)x\d+", attrs.get("sizes", ""))
        score = max((int(s) for s in sizes), default=0)
        if "apple-touch" in rel:
            score = max(score, 180)
        found.append((score, href))
    found.sort(key=lambda item: -item[0])
    return [href for _, href in found]


def _image_to_png(data: bytes, content_type: str) -> bytes | None:
    if data.startswith(PNG_MAGIC):
        return data
    if data[:4] == b"\x00\x00\x01\x00":
        return ico_to_png(data)
    return None  # SVG, JPEG, WebP…: se queda sin icono (hay un emoji de reserva)


def fetch_favicon(url: str, fetch: Fetcher) -> bytes | None:
    """PNG del icono de la web de `url`, o None. `fetch(url)` devuelve `(cuerpo, tipo)` o None."""
    parts = urlparse(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        return None
    origin = f"{parts.scheme}://{parts.netloc}"
    candidates: list[str] = []
    page = fetch(origin + "/")
    if page is not None:
        html = page[0][:MAX_PAGE_BYTES].decode("utf-8", errors="replace")
        for href in icon_links(html):
            absolute = urljoin(origin + "/", href)
            # Solo se sigue dentro del mismo dominio; nada de redirigir la petición a terceros.
            if urlparse(absolute).hostname == parts.hostname and absolute not in candidates:
                candidates.append(absolute)
    candidates.append(origin + "/favicon.ico")
    for candidate in candidates[:4]:
        got = fetch(candidate)
        if got is None:
            continue
        png = _image_to_png(*got)
        if png is not None and png_size(png) is not None:
            return png
    return None


def http_fetch(url: str) -> tuple[bytes, str] | None:  # pragma: no cover - red real
    import urllib.error
    import urllib.request

    request = urllib.request.Request(url, headers={"User-Agent": "Asistente/0.2 (icono de atajo)"})
    try:
        with urllib.request.urlopen(request, timeout=FETCH_TIMEOUT) as response:  # noqa: S310 - http(s) validado
            data = response.read(MAX_ICON_BYTES + 1)
            if len(data) > MAX_ICON_BYTES:
                return None
            return data, response.headers.get("Content-Type", "")
    except (urllib.error.URLError, OSError, ValueError):
        return None


# --- servicio ----------------------------------------------------------------------------------


def logo_version(sc: dict[str, Any]) -> str:
    """Huella del origen del icono; vacía si el atajo no puede tener icono original en el PC.

    Cambia cuando cambia el valor del atajo, así la app sabe cuándo volver a pedirlo.
    """
    kind, value, target = sc.get("kind"), sc.get("value", ""), sc.get("target")
    if kind == "app" and target == "pc" and value:
        return hashlib.sha1(f"app|{value}".encode()).hexdigest()[:10]  # noqa: S324 - solo una huella
    if kind == "url" and value.lower().startswith(("http://", "https://")):
        host = urlparse(value).hostname or ""
        return hashlib.sha1(f"url|{host}".encode()).hexdigest()[:10] if host else ""  # noqa: S324
    return ""


class IconService:
    """Obtiene (y guarda en disco) el icono PNG de un atajo."""

    def __init__(
        self,
        cache_dir: Path | None = None,
        *,
        extractor: Extractor | None = None,
        fetcher: Fetcher | None = None,
    ) -> None:
        self.cache_dir = cache_dir
        self._extract = extractor or (lambda name: windows_icon(name))
        self._fetch = fetcher or http_fetch
        self._memory: dict[str, bytes] = {}
        self._failed: dict[str, float] = {}
        self._lock = threading.Lock()

    def _compute(self, sc: dict[str, Any]) -> bytes | None:
        if sc.get("kind") == "app":
            return self._extract(app_parsing_name(sc["value"]))
        return fetch_favicon(sc["value"], self._fetch)

    def get(self, sc: dict[str, Any]) -> bytes | None:
        """PNG del icono o None. Puede tardar (disco, Windows, red): llamar desde un hilo."""
        version = logo_version(sc)
        if not version:
            return None
        with self._lock:
            if version in self._memory:
                return self._memory[version]
            failed_at = self._failed.get(version)
            if failed_at is not None and time.monotonic() - failed_at < FAILURE_SECONDS:
                return None
            path = self.cache_dir / f"{version}.png" if self.cache_dir else None
            if path is not None and path.is_file():
                try:
                    self._memory[version] = data = path.read_bytes()
                    return data
                except OSError:
                    pass
            try:
                data = self._compute(sc)
            except Exception:  # noqa: BLE001 - un icono que falla nunca debe tirar el servidor
                data = None
            if not data or png_size(data) is None or len(data) > MAX_ICON_BYTES:
                self._failed[version] = time.monotonic()
                return None
            self._memory[version] = data
            if path is not None:
                try:
                    path.parent.mkdir(parents=True, exist_ok=True)
                    tmp = path.with_suffix(".tmp")
                    tmp.write_bytes(data)
                    tmp.replace(path)
                except OSError:
                    pass
            return data
