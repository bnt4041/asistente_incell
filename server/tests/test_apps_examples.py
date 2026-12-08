"""La APP de ejemplo y el catálogo del repositorio (`apps/`) deben seguir siendo válidos con el SDK."""

import asyncio
import json
from pathlib import Path

import pytest

from asistente.ai import AIService
from asistente.appsys.catalog import parse_index
from asistente.appsys.manager import AppManager
from asistente.appsys.package import package_from_files
from asistente.appsys.runtime import Services
from asistente.appsys.stt import SttService
from asistente.hub import Hub
from asistente.secrets_store import MemoryStore

ROOT = Path(__file__).resolve().parents[2] / "apps"
pytestmark = pytest.mark.skipif(not ROOT.is_dir(), reason="carpeta apps/ no disponible (instalación empaquetada)")


def package_of(folder: str):
    files = {p.name: p.read_bytes() for p in (ROOT / folder).iterdir() if p.is_file()}
    return package_from_files(files, source="test")


def test_repo_index_is_valid_and_points_at_existing_folders():
    entries = parse_index((ROOT / "index.json").read_bytes())
    assert entries, "el catálogo del repositorio no puede estar vacío"
    for entry in entries:
        assert entry["subdir"].startswith("apps/")
        assert (ROOT.parent / entry["subdir"] / "app.json").is_file()
        manifest = json.loads((ROOT.parent / entry["subdir"] / "app.json").read_text(encoding="utf-8"))
        assert manifest["id"] == entry["id"]


def test_cronometro_is_strictly_safe():
    pkg = package_of("cronometro")
    assert pkg.level == "safe", pkg.report


async def test_cronometro_runs(tmp_path):
    hub = Hub()
    services = Services(ai=AIService(MemoryStore(), environ={}), stt=SttService(None))
    manager = AppManager(hub, services, tmp_path, tmp_path / "builtin")
    await manager.install(package_of("cronometro"))
    await hub.start()
    await manager.enable("cronometro", ["notify", "idle"])
    await asyncio.sleep(0.05)
    plugin = hub.plugins["cronometro"]
    assert "00:00:00" in json.dumps(hub._widgets["cronometro"]["ui"])
    assert hub.idle_items() == []
    await plugin.on_action(hub, "toggle", {})
    assert [i["icon"] for i in hub.idle_items()] == ["timer"]  # corriendo: se ve bajo el reloj del móvil
    await plugin.on_action(hub, "lap", {})
    await plugin.on_action(hub, "toggle", {})
    assert hub.idle_items() == []  # parado: se quita
    ui = json.dumps(hub._widgets["cronometro"]["ui"], ensure_ascii=False)
    assert "Vuelta 1" in ui and "Iniciar" in ui
    await plugin.on_action(hub, "reset", {})
    assert "Vuelta 1" not in json.dumps(hub._widgets["cronometro"]["ui"])
    await hub.shutdown()
