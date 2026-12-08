"""Diseño del launcher: páginas (pantallas) con una rejilla de casillas.

Cada página es una rejilla de `columns` × `rows` celdas. Cada casilla (`tile`) ocupa un
rectángulo de celdas y muestra un widget (`widget`: id de plugin) o un atajo (`shortcut`: id).
El diseño se guarda en `layout.json` y se envía a la app con el mensaje `layout`.
"""

from __future__ import annotations

import copy
import json
import os
import re
import uuid
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any

MIN_COLUMNS, MAX_COLUMNS, DEFAULT_COLUMNS = 2, 8, 4
MIN_ROWS, MAX_ROWS, DEFAULT_ROWS = 3, 12, 6
MAX_PAGES = 8
MAX_TILES = 60
TILE_TYPES = ("widget", "shortcut")
ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,32}$")


class LayoutError(ValueError):
    """Diseño no válido."""


def default_layout() -> dict[str, Any]:
    return {
        "version": 1,
        "columns": DEFAULT_COLUMNS,
        "rows": DEFAULT_ROWS,
        "pages": [
            {
                "id": "inicio",
                "title": "Inicio",
                "tiles": [
                    {"id": "t-stats", "type": "widget", "ref": "system_stats", "x": 0, "y": 0, "w": 4, "h": 3},
                    {"id": "t-claude", "type": "widget", "ref": "claude_events", "x": 0, "y": 3, "w": 4, "h": 3},
                ],
            }
        ],
    }


def _int(value: Any, name: str, low: int, high: int | None = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int | float) or int(value) != value:
        raise LayoutError(f"«{name}» debe ser un número entero")
    n = int(value)
    if n < low or (high is not None and n > high):
        raise LayoutError(f"«{name}» debe estar entre {low} y {high}" if high else f"«{name}» debe ser ≥ {low}")
    return n


def _unique_id(candidate: Any, used: set[str], prefix: str) -> str:
    cid = str(candidate) if candidate is not None else ""
    if not ID_RE.match(cid) or cid in used:
        cid = f"{prefix}{uuid.uuid4().hex[:6]}"
    used.add(cid)
    return cid


def normalize_layout(data: Any) -> dict[str, Any]:
    """Valida y limpia un diseño. Lanza `LayoutError` con un mensaje apto para mostrar.

    Solo se guarda el diseño vertical. El horizontal se deriva de él (`auto_landscape`) con las
    mismas páginas, así que cualquier `landscape` que llegue en `data` se ignora.
    """
    if not isinstance(data, dict):
        raise LayoutError("El diseño debe ser un objeto")
    out = _normalize_grid(data)
    out["version"] = 1
    return out


def _normalize_grid(data: dict[str, Any]) -> dict[str, Any]:
    columns = _int(data.get("columns", DEFAULT_COLUMNS), "columnas", MIN_COLUMNS, MAX_COLUMNS)
    rows = _int(data.get("rows", DEFAULT_ROWS), "filas", MIN_ROWS, MAX_ROWS)
    pages_in = data.get("pages")
    if not isinstance(pages_in, list) or not pages_in:
        raise LayoutError("Hace falta al menos una página")
    if len(pages_in) > MAX_PAGES:
        raise LayoutError(f"Máximo {MAX_PAGES} páginas")

    pages: list[dict[str, Any]] = []
    page_ids: set[str] = set()
    for p_index, page in enumerate(pages_in, start=1):
        if not isinstance(page, dict):
            raise LayoutError("Página no válida")
        title = str(page.get("title") or f"Pantalla {p_index}").strip()[:24] or f"Pantalla {p_index}"
        tiles_in = page.get("tiles", [])
        if not isinstance(tiles_in, list):
            raise LayoutError("Las casillas de una página deben ser una lista")
        if len(tiles_in) > MAX_TILES:
            raise LayoutError(f"Máximo {MAX_TILES} casillas por página")
        tile_ids: set[str] = set()
        tiles: list[dict[str, Any]] = []
        occupied: dict[tuple[int, int], str] = {}
        for tile in tiles_in:
            if not isinstance(tile, dict):
                raise LayoutError("Casilla no válida")
            kind = tile.get("type")
            ref = str(tile.get("ref", "")).strip()
            if kind not in TILE_TYPES or not ref or len(ref) > 64:
                raise LayoutError("Cada casilla necesita un tipo (widget o atajo) y una referencia")
            x = _int(tile.get("x"), "x", 0)
            y = _int(tile.get("y"), "y", 0)
            w = _int(tile.get("w"), "ancho", 1)
            h = _int(tile.get("h"), "alto", 1)
            if x + w > columns or y + h > rows:
                raise LayoutError(f"La casilla «{ref}» se sale de la rejilla de {columns}×{rows}")
            tid = _unique_id(tile.get("id"), tile_ids, "t")
            for cx in range(x, x + w):
                for cy in range(y, y + h):
                    if (cx, cy) in occupied:
                        raise LayoutError(f"«{ref}» se solapa con «{occupied[(cx, cy)]}» en «{title}»")
                    occupied[(cx, cy)] = ref
            tiles.append({"id": tid, "type": kind, "ref": ref, "x": x, "y": y, "w": w, "h": h})
        pages.append({"id": _unique_id(page.get("id"), page_ids, "p"), "title": title, "tiles": tiles})
    return {"columns": columns, "rows": rows, "pages": pages}


def prune(layout: dict[str, Any], shortcut_ids: Iterable[str]) -> dict[str, Any]:
    """Copia del diseño sin las casillas que apuntan a atajos que ya no existen."""
    known = set(shortcut_ids)
    out = copy.deepcopy(layout)
    for page in out.get("pages", []):
        page["tiles"] = [t for t in page["tiles"] if t["type"] != "shortcut" or t["ref"] in known]
    return out


# --- ocupación de una rejilla y horizontal automático -----------------------------------------


class Occupancy:
    """Celdas ocupadas de una página: sirve para colocar casillas sin solapes."""

    def __init__(self, columns: int, rows: int) -> None:
        self.columns, self.rows = columns, rows
        self._cells: set[tuple[int, int]] = set()

    def fits(self, x: int, y: int, w: int, h: int) -> bool:
        if x < 0 or y < 0 or w < 1 or h < 1 or x + w > self.columns or y + h > self.rows:
            return False
        return all((cx, cy) not in self._cells for cx in range(x, x + w) for cy in range(y, y + h))

    def put(self, x: int, y: int, w: int, h: int) -> None:
        self._cells.update((cx, cy) for cx in range(x, x + w) for cy in range(y, y + h))

    def first_fit(self, w: int, h: int) -> tuple[int, int] | None:
        """Primer hueco libre de w×h leyendo de arriba abajo y de izquierda a derecha."""
        for y in range(self.rows - h + 1):
            for x in range(self.columns - w + 1):
                if self.fits(x, y, w, h):
                    return x, y
        return None

    def place_shrinking(self, w: int, h: int) -> tuple[int, int, int, int] | None:
        """Hueco para w×h o, si no cabe, para el tamaño menor más parecido."""
        w, h = min(w, self.columns), min(h, self.rows)
        sizes = sorted(
            ((ww, hh) for ww in range(1, w + 1) for hh in range(1, h + 1)),
            key=lambda s: (-(s[0] * s[1]), abs(s[0] / s[1] - w / h)),
        )
        for ww, hh in sizes:
            spot = self.first_fit(ww, hh)
            if spot:
                return spot[0], spot[1], ww, hh
        return None


def add_widget(layout: dict[str, Any], ref: str, w: int, h: int, title: str = "") -> dict[str, Any]:
    """Copia del diseño con una casilla más para el widget `ref`.

    Va al primer hueco libre de w×h; si no cabe en ninguna página, a una página nueva. Si el widget
    ya está en el diseño no se añade otra vez. Lanza `LayoutError` si no hay sitio.
    """
    out = copy.deepcopy(layout)
    columns, rows = out["columns"], out["rows"]
    w, h = min(w, columns), min(h, rows)
    if any(t["type"] == "widget" and t["ref"] == ref for page in out["pages"] for t in page["tiles"]):
        return out
    for page in out["pages"]:
        occupancy = Occupancy(columns, rows)
        for t in page["tiles"]:
            occupancy.put(t["x"], t["y"], t["w"], t["h"])
        spot = occupancy.first_fit(w, h)
        if spot is not None:
            tile_ids = {t["id"] for p in out["pages"] for t in p["tiles"]}
            page["tiles"].append({"id": _unique_id(f"t-{ref}"[:32], tile_ids, "t"), "type": "widget", "ref": ref, "x": spot[0], "y": spot[1], "w": w, "h": h})
            return out
    if len(out["pages"]) >= MAX_PAGES:
        raise LayoutError("No queda sitio en el launcher: quita algo o crea espacio")
    page_ids = {p["id"] for p in out["pages"]}
    out["pages"].append({
        "id": _unique_id("p-" + ref[:28], page_ids, "p"),
        "title": (title or ref)[:24],
        "tiles": [{"id": f"t-{ref}"[:32], "type": "widget", "ref": ref, "x": 0, "y": 0, "w": w, "h": h}],
    })
    return out


def _round(value: float) -> int:
    return int(value + 0.5)


def landscape_size(columns: int, rows: int) -> tuple[int, int]:
    """Rejilla horizontal con celdas casi cuadradas: 4×6 (vertical) → 8×4."""
    return (
        min(MAX_COLUMNS, max(MIN_COLUMNS, _round(rows * 4 / 3))),
        min(MAX_ROWS, max(MIN_ROWS, columns)),
    )


def auto_landscape(layout: dict[str, Any]) -> dict[str, Any]:
    """Diseño para el móvil en horizontal, derivado del vertical.

    Mantiene las mismas páginas (mismos `id` y títulos, mismo orden) y las mismas casillas.
    Cada casilla conserva su **tamaño físico** en pantalla: un widget a ancho completo y un
    tercio de alto sigue siendo una tarjeta de proporciones parecidas, de modo que dos
    widgets apilados en vertical pasan a ir lado a lado. Los atajos de una celda siguen
    siendo de una celda y rellenan los huecos. Si algo no cabe donde le tocaría, se recoloca
    en el primer hueco libre (encogiéndolo si hace falta).
    """
    src_c, src_r = layout["columns"], layout["rows"]
    dst_c, dst_r = landscape_size(src_c, src_r)
    # Pantalla de 9×19 en vertical y 19×9 en horizontal: tamaño físico de una celda en cada caso.
    sx = (9 / src_c) / (19 / dst_c)
    sy = (19 / src_r) / (9 / dst_r)
    pages: list[dict[str, Any]] = []
    for page in layout["pages"]:
        occ = Occupancy(dst_c, dst_r)
        tiles = sorted(page["tiles"], key=lambda t: (t["y"], t["x"]))
        # Primero las casillas grandes (con su sitio «natural»); los atajos de una celda rellenan después.
        ordered = [(t, False) for t in tiles if t["w"] > 1 or t["h"] > 1]
        ordered += [(t, True) for t in tiles if t["w"] == 1 and t["h"] == 1]
        out: list[dict[str, Any]] = []
        for tile, is_small in ordered:
            if is_small:
                spot = occ.first_fit(1, 1)
                placed = (*spot, 1, 1) if spot else None
            else:
                w = max(1, min(dst_c, _round(tile["w"] * sx)))
                h = max(1, min(dst_r, _round(tile["h"] * sy)))
                x, y = min(_round(tile["x"] * sx), dst_c - w), _round(tile["y"] * sy)
                placed = (x, y, w, h) if occ.fits(x, y, w, h) else occ.place_shrinking(w, h)
            if placed is None:
                continue  # no cabe en ninguna parte (no debería ocurrir: hay ≥ 1,3× más celdas)
            occ.put(*placed)
            out.append({"id": tile["id"], "type": tile["type"], "ref": tile["ref"],
                        "x": placed[0], "y": placed[1], "w": placed[2], "h": placed[3]})
        pages.append({"id": page["id"], "title": page["title"], "tiles": out})
    return {"columns": dst_c, "rows": dst_r, "pages": pages}


def with_landscape(layout: dict[str, Any]) -> dict[str, Any]:
    """Copia del diseño vertical con su horizontal automático en `landscape`."""
    out = copy.deepcopy(layout)
    out["landscape"] = auto_landscape(layout)
    return out


class LayoutStore:
    """Diseño guardado en `layout.json` (en memoria si no se indica fichero)."""

    def __init__(self, path: Path | None = None) -> None:
        self.path = path
        self._layout = default_layout()
        self._listeners: list[Callable[[], None]] = []
        self._load()

    def _load(self) -> None:
        if self.path is None or not self.path.exists():
            return
        try:
            self._layout = normalize_layout(json.loads(self.path.read_text(encoding="utf-8-sig")))
        except (OSError, ValueError):
            self._layout = default_layout()

    def on_change(self, listener: Callable[[], None]) -> None:
        self._listeners.append(listener)

    def get(self) -> dict[str, Any]:
        return copy.deepcopy(self._layout)

    def set(self, data: Any) -> dict[str, Any]:
        self._layout = normalize_layout(data)
        if self.path is not None:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self._layout, indent=2, ensure_ascii=False), encoding="utf-8")
            os.replace(tmp, self.path)
        for listener in self._listeners:
            listener()
        return self.get()

    def reset(self) -> dict[str, Any]:
        return self.set(default_layout())
