"""Iconos Lucide y fuente Manrope: ficheros generados coherentes entre web y Android, y bien enlazados."""

import json
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
STATIC = ROOT / "server" / "asistente" / "static"
KOTLIN = ROOT / "android" / "app" / "src" / "main" / "java" / "dev" / "asistente" / "app" / "LucideData.kt"
SOURCES = ROOT / "server" / "asistente" / "builtin_apps" / "translator"


def web_icons() -> dict[str, list[str]]:
    text = (STATIC / "icons.js").read_text(encoding="utf-8")
    return json.loads(re.search(r"export const ICONS = (\{.*?\});\n", text, re.DOTALL).group(1))


def test_web_icons_are_well_formed():
    icons = web_icons()
    assert len(icons) >= 80
    path_chars = re.compile(r"^[MmLlHhVvCcSsQqTtAaZz0-9eE.,\s+-]+$")
    for name, paths in icons.items():
        assert re.match(r"^[a-z][a-z0-9-]*$", name) and paths, name
        assert all(path_chars.match(d) for d in paths), name  # solo datos de trazado: nada de código


@pytest.mark.skipif(not KOTLIN.is_file(), reason="sin proyecto Android")
def test_android_icons_match_the_web_ones():
    kotlin_names = set(re.findall(r'^\s+"([a-z0-9-]+)" to listOf\(', KOTLIN.read_text(encoding="utf-8"), re.MULTILINE))
    assert kotlin_names == set(web_icons())


def test_translator_icons_exist():
    names = set(web_icons())
    manifest = json.loads((SOURCES / "app.json").read_text(encoding="utf-8"))
    used = {manifest["icon"]} | set(re.findall(r'(?:icon=|"icon": ?)"([a-z][a-z0-9-]*)"', (SOURCES / "main.py").read_text(encoding="utf-8")))
    used |= set(re.findall(r'"[a-z]+": "([a-z][a-z0-9-]+)"', next(l for l in (SOURCES / "main.py").read_text(encoding="utf-8").splitlines() if l.startswith("TAGS"))))
    used |= {icon for _, _, icon in re.findall(r'\("(\w+)", "(\w+)", "([a-z0-9-]+)"\)', (SOURCES / "main.py").read_text(encoding="utf-8"))}
    assert used and used <= names, used - names


def test_font_files_and_css_are_wired():
    for name in ("manrope-latin.woff2", "manrope-latin-ext.woff2", "OFL-Manrope.txt"):
        assert (STATIC / "fonts" / name).stat().st_size > 1000
    css = (STATIC / "style.css").read_text(encoding="utf-8")
    assert 'font-family: "Manrope"' in css and "fonts/manrope-latin.woff2" in css
    assert (STATIC / "LICENSE-lucide.txt").is_file()
    assert "fonts/manrope-latin.woff2" in (STATIC / "pair.css").read_text(encoding="utf-8")


def test_fonts_are_served(client):
    response = client.get("/static/fonts/manrope-latin.woff2")
    assert response.status_code == 200 and response.headers["content-type"] == "font/woff2"
    assert client.get("/static/icons.js").status_code == 200
