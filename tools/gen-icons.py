"""Genera los iconos del asistente a partir de Lucide (https://lucide.dev, licencia ISC).

    python tools/gen-icons.py            # descarga los SVG de la lista y regenera los ficheros

Salidas (los dos con los mismos datos; son ficheros generados, no se editan a mano):
  server/asistente/static/icons.js                          módulo web: `icon(nombre, opciones)`
  android/app/src/main/java/dev/asistente/app/LucideData.kt  trazados para Compose

Cada icono se reduce a una lista de trazados («d» de SVG) en una cuadrícula de 24×24, para dibujarse con
trazo redondeado de 2 px: así no hace falta ninguna biblioteca en tiempo de ejecución.
Para añadir un icono: ponlo en ICONS, ejecuta el script y úsalo por su nombre.
"""

from __future__ import annotations

import json
import re
import sys
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BASE = "https://cdn.jsdelivr.net/npm/lucide-static@1.89.0/icons/{name}.svg"
NS = "{http://www.w3.org/2000/svg}"

ICONS = """
languages volume-2 mic smartphone play square maximize minimize trash-2 sparkles x check triangle-alert plus
settings chevron-left chevron-right external-link sun moon sun-moon monitor undo-2 rectangle-vertical
rectangle-horizontal layout-grid app-window puzzle timer brain cloud cpu key-round download rotate-ccw copy bell
globe zap send circle-check circle-x eye eye-off pencil save search house calculator folder mail message-square
music camera wifi clock calendar link qr-code power refresh-cw info circle-help upload keyboard terminal store
package file-code shield-check bot server hard-drive mic-off volume-x subtitles captions pause arrow-right
arrow-left chevrons-up-down grip scan-line type video video-off hand phone-off users briefcase
compass file-pen chart-column presentation notebook-pen file-text code-xml message-circle git-branch folder-open
map lock scissors shuffle panels-top-left minus clipboard clipboard-paste circle-play skip-forward skip-back
volume-1 alarm-clock layers image bookmark heart star share-2 printer wrench shield battery lightbulb rocket
gamepad-2 tv headphones film newspaper shopping-cart wallet phone bluetooth plane car coffee book-open
graduation-cap calendar-days contact credit-card database download-cloud lock-open maximize-2 mouse-pointer-click
power-off radio sliders-horizontal sticker tag trophy webcam
""".split()


def num(value: str | None, default: float = 0.0) -> float:
    return float(value) if value not in (None, "") else default


def fmt(x: float) -> str:
    return f"{x:.4f}".rstrip("0").rstrip(".") or "0"


def element_to_path(el: ET.Element) -> str | None:
    tag = el.tag.removeprefix(NS)
    a = el.attrib
    if tag == "path":
        return a["d"]
    if tag == "line":
        return f"M{fmt(num(a.get('x1')))} {fmt(num(a.get('y1')))}L{fmt(num(a.get('x2')))} {fmt(num(a.get('y2')))}"
    if tag in ("polyline", "polygon"):
        pts = [float(n) for n in re.findall(r"-?\d*\.?\d+", a["points"])]
        pairs = [f"{fmt(pts[i])} {fmt(pts[i + 1])}" for i in range(0, len(pts), 2)]
        return "M" + "L".join(pairs) + ("Z" if tag == "polygon" else "")
    if tag in ("circle", "ellipse"):
        cx, cy = num(a.get("cx")), num(a.get("cy"))
        rx = num(a.get("r") or a.get("rx"))
        ry = num(a.get("r") or a.get("ry"))
        return (f"M{fmt(cx - rx)} {fmt(cy)}a{fmt(rx)} {fmt(ry)} 0 1 0 {fmt(2 * rx)} 0"
                f"a{fmt(rx)} {fmt(ry)} 0 1 0 {fmt(-2 * rx)} 0Z")
    if tag == "rect":
        x, y, w, h = (num(a.get(k)) for k in ("x", "y", "width", "height"))
        rx = num(a.get("rx"), num(a.get("ry")))
        ry = num(a.get("ry"), rx)
        rx, ry = min(rx, w / 2), min(ry, h / 2)
        if rx == 0 and ry == 0:
            return f"M{fmt(x)} {fmt(y)}h{fmt(w)}v{fmt(h)}h{fmt(-w)}Z"
        return (f"M{fmt(x + rx)} {fmt(y)}h{fmt(w - 2 * rx)}a{fmt(rx)} {fmt(ry)} 0 0 1 {fmt(rx)} {fmt(ry)}"
                f"v{fmt(h - 2 * ry)}a{fmt(rx)} {fmt(ry)} 0 0 1 {fmt(-rx)} {fmt(ry)}"
                f"h{fmt(-(w - 2 * rx))}a{fmt(rx)} {fmt(ry)} 0 0 1 {fmt(-rx)} {fmt(-ry)}"
                f"v{fmt(-(h - 2 * ry))}a{fmt(rx)} {fmt(ry)} 0 0 1 {fmt(rx)} {fmt(-ry)}Z")
    return None


def fetch(name: str) -> list[str] | None:
    try:
        with urllib.request.urlopen(BASE.format(name=name), timeout=30) as response:  # noqa: S310
            svg = response.read().decode("utf-8")
    except urllib.error.HTTPError:
        return None
    root = ET.fromstring(svg)
    paths = [p for el in root if (p := element_to_path(el))]
    return paths or None


def main() -> int:
    data: dict[str, list[str]] = {}
    missing = []
    for name in sorted(set(ICONS)):
        paths = fetch(name)
        if paths is None:
            missing.append(name)
        else:
            data[name] = paths
    if missing:
        print("No existen en Lucide (se omiten):", ", ".join(missing), file=sys.stderr)

    web = ROOT / "server/asistente/static/icons.js"
    js = (
        "// GENERADO por tools/gen-icons.py a partir de Lucide (ISC, ver LICENSE-lucide.txt). No editar a mano.\n"
        "// Cada icono es una lista de trazados SVG en una cuadrícula de 24×24 (trazo redondeado de 2 px).\n"
        f"export const ICONS = {json.dumps(data, ensure_ascii=False, separators=(',', ':'))};\n"
        "\n"
        "const SVG = \"http://www.w3.org/2000/svg\";\n"
        "const NAME = /^[a-z][a-z0-9-]*$/;\n"
        "\n"
        "/** ¿Es el nombre de un icono conocido? (si no, el texto se muestra tal cual: emojis y símbolos siguen valiendo) */\n"
        "export const hasIcon = (name) => typeof name === \"string\" && NAME.test(name) && name in ICONS;\n"
        "\n"
        "/** Elemento `<svg>` del icono `name`, o `null` si no existe. Hereda el color y el tamaño del texto. */\n"
        "export function icon(name, { size = \"1.15em\", className = \"\" } = {}) {\n"
        "  if (!hasIcon(name)) return null;\n"
        "  const svg = document.createElementNS(SVG, \"svg\");\n"
        "  for (const [k, v] of Object.entries({ viewBox: \"0 0 24 24\", width: size, height: size, fill: \"none\", stroke: \"currentColor\",\n"
        "    \"stroke-width\": \"2\", \"stroke-linecap\": \"round\", \"stroke-linejoin\": \"round\", \"aria-hidden\": \"true\", focusable: \"false\" })) svg.setAttribute(k, v);\n"
        "  svg.setAttribute(\"class\", `icon ${className}`.trim());\n"
        "  for (const d of ICONS[name]) {\n"
        "    const path = document.createElementNS(SVG, \"path\");\n"
        "    path.setAttribute(\"d\", d);\n"
        "    svg.append(path);\n"
        "  }\n"
        "  return svg;\n"
        "}\n"
        "\n"
        "/** Icono si `value` es un nombre conocido; si no, el texto (emoji o símbolo) en un `<span>`. */\n"
        "export function glyph(value, options) {\n"
        "  const svg = icon(value, options);\n"
        "  if (svg) return svg;\n"
        "  const span = document.createElement(\"span\");\n"
        "  span.textContent = value ?? \"\";\n"
        "  return span;\n"
        "}\n"
    )
    web.write_text(js, encoding="utf-8")

    kt = ROOT / "android/app/src/main/java/dev/asistente/app/LucideData.kt"
    lines = [
        "// GENERADO por tools/gen-icons.py a partir de Lucide (ISC). No editar a mano.",
        "package dev.asistente.app",
        "",
        "/** Iconos Lucide: nombre → trazados SVG («d») en una cuadrícula de 24×24 (trazo redondeado de 2 px). */",
        "val LUCIDE_PATHS: Map<String, List<String>> = mapOf(",
    ]
    for name, paths in data.items():
        items = ", ".join('"' + p.replace("\\", "\\\\").replace('"', '\\"').replace("$", "\\$") + '"' for p in paths)
        lines.append(f'    "{name}" to listOf({items}),')
    lines.append(")")
    kt.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"{len(data)} iconos -> {web.relative_to(ROOT)} y {kt.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
