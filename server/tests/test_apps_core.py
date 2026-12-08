import io
import json
import zipfile

import pytest

from asistente.appsys.lint import lint_source
from asistente.appsys.manifest import ManifestError, parse_manifest
from asistente.appsys.package import (
    PackageError,
    export_zip,
    fetch_package,
    package_from_files,
    read_zip,
    zip_candidates,
)

GOOD = {"id": "demo-app", "name": "Demo", "version": "1.0.0", "description": "x"}
CODE = "from asistente.appkit import AppBase, card, text\n\nclass App(AppBase):\n    async def on_start(self, ctx):\n        await ctx.set_ui(card('x', text('hola')))\n"


def make_zip(files, prefix=""):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for name, data in files.items():
            z.writestr(prefix + name, data)
    return out.getvalue()


def app_files(**extra):
    return {"app.json": json.dumps({**GOOD, **extra}), "main.py": CODE}


# --- manifiesto -------------------------------------------------------------------------------------


def test_manifest_minimal_defaults():
    m = parse_manifest(GOOD)
    assert (m.entry, m.size, m.permissions, m.icon) == ("main.py", "m", (), "▦")


@pytest.mark.parametrize("bad", [
    {"id": "A"}, {"id": "ab"}, {"id": "con espacio"}, {"id": "demo-app", "name": ""},
    {"version": "x"}, {"entry": "../x.py"}, {"entry": "/etc/x.py"}, {"entry": "main.exe"},
    {"size": "xl"}, {"permissions": ["root"]}, {"permissions": "ai"}, {"api": 2},
    {"permissions": ["network"]}, {"network": ["a.com"]}, {"permissions": ["network"], "network": ["no es dominio"]},
    {"homepage": "ftp://x"}, {"settings": [{"key": "A", "label": "x", "type": "text"}]},
    {"settings": [{"key": "k", "label": "x", "type": "raro"}]},
    {"settings": [{"key": "k", "label": "x", "type": "select"}]},
    {"settings": [{"key": "k", "label": "x", "type": "text"}, {"key": "k", "label": "y", "type": "text"}]},
    {"settings": [{"key": "k", "label": "x", "type": "number", "default": "a"}]},
])
def test_manifest_rejects(bad):
    with pytest.raises(ManifestError):
        parse_manifest({**GOOD, **bad})


def test_manifest_not_an_object():
    with pytest.raises(ManifestError):
        parse_manifest([])


def test_manifest_settings_defaults_and_coerce():
    m = parse_manifest({**GOOD, "settings": [
        {"key": "lang", "label": "Idioma", "type": "select", "options": [{"value": "es", "label": "ES"}, {"value": "en", "label": "EN"}]},
        {"key": "n", "label": "N", "type": "number", "default": 3},
        {"key": "on", "label": "On", "type": "bool"},
    ]})
    assert m.defaults() == {"lang": "es", "n": 3, "on": False}
    assert m.clean_settings({"lang": "en", "zzz": 1}) == {"lang": "en"}
    for bad in ({"lang": "fr"}, {"n": "x"}, {"on": "si"}, {"n": True}):
        with pytest.raises(ManifestError):
            m.clean_settings(bad)


def test_manifest_network_needs_permission_and_hosts():
    m = parse_manifest({**GOOD, "permissions": ["network", "ai"], "network": ["API.Ejemplo.com"]})
    assert m.network == ("api.ejemplo.com",) and m.permissions == ("network", "ai")


# --- revisión de código ------------------------------------------------------------------------------


def test_lint_safe_code():
    assert lint_source(CODE).level == "safe"


@pytest.mark.parametrize("code", [
    "import os\n", "import subprocess\n", "from socket import socket\n", "import urllib.request\n",
    "open('x')\n", "eval('1')\n", "exec('1')\n", "__import__('os')\n", "getattr(x, 'y')\n",
    "x.__class__\n", "x.__globals__['os']\n", "import asyncio\nasyncio.create_subprocess_exec('x')\n",
    "from asyncio import open_connection\n", "import asyncio.subprocess\n", "from . import x\n",
    "import ctypes\n", "import importlib\n", "globals()\n", "().__class__.__bases__\n",
    "x.__subclasses__()\n", "e.__traceback__.tb_frame.f_back\n", "f.__code__\n", "x.__dict__\n",
])
def test_lint_flags_dangerous(code):
    report = lint_source(code)
    assert report.level == "advanced", code


def test_lint_allows_harmless_dunders():
    code = (
        "class A:\n"
        "    def __init__(self):\n"
        "        super().__init__()\n"
        "    def __str__(self):\n"
        "        return type(self).__name__\n"
    )
    assert lint_source(code).level == "safe"


def test_lint_syntax_error():
    report = lint_source("def (:\n")
    assert not report.ok and report.level == "advanced"


def test_lint_local_modules_allowed():
    assert lint_source("import helper\n", local_modules=frozenset({"helper"})).level == "safe"
    assert lint_source("import helper\n").level == "advanced"


def test_lint_too_big():
    assert not lint_source("x = 1\n" * 100_000).ok


# --- paquetes ---------------------------------------------------------------------------------------


def test_read_zip_ok_and_strips_repo_folder():
    pkg = read_zip(make_zip(app_files(), prefix="repo-main/"), source="s")
    assert pkg.manifest.id == "demo-app" and set(pkg.files) == {"app.json", "main.py"} and pkg.level == "safe"
    assert len(pkg.sha256) == 64


def test_read_zip_subdir():
    files = {f"apps/demo/{k}": v for k, v in app_files().items()} | {"README.md": "x"}
    pkg = read_zip(make_zip(files, prefix="repo-main/"), subdir="apps/demo")
    assert pkg.manifest.id == "demo-app"


def test_read_zip_ignores_unknown_and_hidden_files():
    pkg = read_zip(make_zip(app_files() | {"notas.xyz": "a", ".env": "b", "__pycache__/x.py": "c", "README.md": "ok"}))
    assert set(pkg.files) == {"app.json", "main.py", "README.md"}


@pytest.mark.parametrize("name", ["evil.exe", "run.bat", "x.ps1", "lib.dll", "a.js", "s.sh", "m.pyc"])
def test_read_zip_rejects_executables(name):
    with pytest.raises(PackageError, match="ejecutable"):
        read_zip(make_zip(app_files() | {name: "x"}))


@pytest.mark.parametrize("name", ["../evil.py", "a/../../evil.py", "/abs.py", "C:/x.py", "C:\\x.py"])
def test_read_zip_rejects_path_tricks(name):
    with pytest.raises(PackageError):
        read_zip(make_zip(app_files() | {name: "x"}))


def test_read_zip_rejects_symlink():
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for k, v in app_files().items():
            z.writestr(k, v)
        info = zipfile.ZipInfo("link.py")
        info.external_attr = (0o120777) << 16
        z.writestr(info, "main.py")
    with pytest.raises(PackageError, match="simbólico"):
        read_zip(out.getvalue())


def test_read_zip_rejects_missing_manifest_entry_and_bad_json():
    with pytest.raises(PackageError, match="app.json"):
        read_zip(make_zip({"main.py": CODE}))
    with pytest.raises(PackageError, match="entrada"):
        read_zip(make_zip({"app.json": json.dumps({**GOOD, "entry": "otro.py"}), "main.py": CODE}))
    with pytest.raises(PackageError, match="JSON"):
        read_zip(make_zip({"app.json": "{", "main.py": CODE}))
    with pytest.raises(PackageError):
        read_zip(make_zip({"app.json": json.dumps({"id": "x"}), "main.py": CODE}))


def test_read_zip_limits():
    with pytest.raises(PackageError, match="válido"):
        read_zip(b"no es zip")
    with pytest.raises(PackageError, match="grande"):
        read_zip(b"0" * (6 * 1024 * 1024))
    many = {f"f{i}.txt": "x" for i in range(250)} | app_files()
    with pytest.raises(PackageError, match="Demasiados"):
        read_zip(make_zip(many))


def test_read_zip_flags_dangerous_code():
    pkg = read_zip(make_zip({"app.json": json.dumps(GOOD), "main.py": "import os\n" + CODE}))
    assert pkg.level == "advanced" and "main.py" in pkg.report()["lint"]


def test_package_from_files_and_export_roundtrip():
    pkg = package_from_files({k: v.encode() for k, v in app_files().items()})
    again = read_zip(export_zip(pkg.files))
    assert again.manifest.id == pkg.manifest.id and again.files == pkg.files


@pytest.mark.parametrize("url,expected_first", [
    ("https://github.com/u/r", "https://codeload.github.com/u/r/zip/refs/heads/main"),
    ("https://github.com/u/r.git", "https://codeload.github.com/u/r/zip/refs/heads/main"),
    ("https://github.com/u/r/tree/dev/apps/x", "https://codeload.github.com/u/r/zip/refs/heads/dev"),
    ("https://example.com/a/b.zip", "https://example.com/a/b.zip"),
])
def test_zip_candidates(url, expected_first):
    assert zip_candidates(url)[0][0] == expected_first


def test_zip_candidates_subdir_from_tree_url():
    assert zip_candidates("https://github.com/u/r/tree/dev/apps/x")[0][1] == "apps/x"


@pytest.mark.parametrize("url", ["http://github.com/u/r", "ftp://x/y.zip", "https://example.com/page", "javascript:1", ""])
def test_zip_candidates_reject(url):
    with pytest.raises(PackageError):
        zip_candidates(url)


def test_fetch_package_tries_main_then_master():
    calls = []

    def fetch(url):
        calls.append(url)
        if url.endswith("/main"):
            raise PackageError("404")
        return make_zip(app_files(), prefix="r-master/")

    pkg = fetch_package("https://github.com/u/r", fetch=fetch)
    assert pkg.manifest.id == "demo-app" and calls[0].endswith("/main") and calls[1].endswith("/master")


def test_fetch_package_reports_last_error():
    def fetch(url):
        raise PackageError("no hay")

    with pytest.raises(PackageError, match="no hay"):
        fetch_package("https://github.com/u/r", fetch=fetch)
