import asyncio
import json
from pathlib import Path

import numpy as np
import pytest

from asistente.ai import AIService
from asistente.appsys import audio as audio_mod
from asistente.appsys.manager import AppManager
from asistente.appsys.package import read_zip
from asistente.appsys.runtime import Services
from asistente.hub import Hub
from asistente.secrets_store import MemoryStore

from test_apps_runtime import FakeClient, FakeWhisper, stt_with, tone, silence

BUILTIN = Path(__file__).resolve().parents[1] / "asistente" / "builtin_apps"
ALL = ["audio.pc", "audio.mic", "audio.phone", "stt", "ai"]


async def wait_for(predicate, timeout=3.0):
    end = asyncio.get_running_loop().time() + timeout
    while asyncio.get_running_loop().time() < end:
        if predicate():
            return True
        await asyncio.sleep(0.02)
    return False


def ui_text(hub):
    return json.dumps(hub._widgets["traductor"]["ui"], ensure_ascii=False)


def fake_blocks(monkeypatch, per_source):
    """Sustituye la captura real: cada fuente emite una frase y luego se queda esperando."""
    started = []

    async def pc_blocks(source, device=""):
        started.append((source, device))
        for chunk in per_source.get(source, []):
            yield chunk
        await asyncio.Event().wait()

    monkeypatch.setattr(audio_mod, "pc_blocks", pc_blocks)
    return started


@pytest.fixture
def setup(tmp_path):
    hub = Hub()
    prompts = []

    def complete(system, user):
        prompts.append((system, user))
        return "  hola mundo  "

    services = Services(ai=AIService(MemoryStore(), complete=complete, environ={}), stt=stt_with(FakeWhisper()))
    return hub, AppManager(hub, services, tmp_path, BUILTIN), prompts


def phrase():
    return [silence(0.3), tone(1.0), silence(1.0)]


def test_builtin_translator_is_a_valid_safe_package():
    files = {p.name: p.read_bytes() for p in (BUILTIN / "translator").iterdir() if p.suffix in (".json", ".py")}
    import io
    import zipfile

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name, data in files.items():
            z.writestr(name, data)
    pkg = read_zip(buf.getvalue())
    assert pkg.manifest.id == "traductor" and pkg.level == "safe"
    assert set(pkg.manifest.permissions) == set(ALL)


async def test_translator_listens_transcribes_and_translates(setup, monkeypatch):
    hub, manager, prompts = setup
    started = fake_blocks(monkeypatch, {"pc": phrase()})
    await hub.start()
    listed = {a["id"]: a for a in manager.list()["apps"]}
    assert listed["traductor"]["builtin"] and listed["traductor"]["level"] == "builtin"

    await manager.enable("traductor", ALL)
    await wait_for(lambda: "traductor" in hub._widgets)
    assert "Parado" in ui_text(hub) and "Traducir al español" in ui_text(hub)

    await hub.plugins["traductor"].on_action(hub, "toggle", {})
    assert await wait_for(lambda: "hola mundo" in ui_text(hub)), ui_text(hub)
    text = ui_text(hub)
    assert "hello world" in text and "Parar" in text and "Escuchando" in text  # original + traducción + estado
    assert started == [("pc", "")]
    system, user = prompts[0]
    assert "español" in system and user == "hello world"

    await hub.plugins["traductor"].on_action(hub, "toggle", {})
    assert await wait_for(lambda: "Parado" in ui_text(hub))
    await hub.shutdown()


async def test_translator_skips_translation_when_already_in_target_language(setup, monkeypatch):
    hub, manager, prompts = setup
    manager.services.stt._models["base"] = FakeWhisper(text="buenos días", language="es")
    fake_blocks(monkeypatch, {"pc": phrase()})
    await hub.start()
    await manager.enable("traductor", ALL)
    await hub.plugins["traductor"].on_action(hub, "toggle", {})
    assert await wait_for(lambda: "buenos días" in ui_text(hub))
    assert prompts == []
    await hub.shutdown()


async def test_translator_sources_chips_and_settings(setup, monkeypatch):
    hub, manager, prompts = setup
    started = fake_blocks(monkeypatch, {"mic": phrase()})
    await hub.start()
    await manager.enable("traductor", ALL)
    plugin = hub.plugins["traductor"]
    await manager.set_settings("traductor", {"target": "fr", "mic_device": "Mi micro", "model": "tiny"})
    assert "Traducir al francés" in ui_text(hub)
    await plugin.on_action(hub, "source", {"id": "mic"})   # se suma al sonido del PC
    await plugin.on_action(hub, "source", {"id": "pc"})    # se quita (queda solo el micro)
    await plugin.on_action(hub, "source", {"id": "pc"})    # ya hay otra: se puede volver a poner
    await plugin.on_action(hub, "source", {"id": "xx"})    # ignorada
    await plugin.on_action(hub, "toggle", {})
    assert await wait_for(lambda: "hola mundo" in ui_text(hub))
    assert ("mic", "Mi micro") in started and ("pc", "") in started
    assert "tiny" in str(manager.services.stt.status()) and any("francés" in s for s, _ in prompts)
    saved = json.loads((Path(manager.data_dir) / "app-data" / "traductor.json").read_text())
    assert sorted(saved["sources"]) == ["mic", "pc"]
    await hub.shutdown()


async def test_translator_phone_microphone_end_to_end(setup):
    hub, manager, prompts = setup
    phone = FakeClient()
    await hub.connect(phone, {"features": ["layout", "mic"]})
    await hub.start()
    await manager.enable("traductor", ALL)
    plugin = hub.plugins["traductor"]
    await plugin.on_action(hub, "source", {"id": "phone"})
    await plugin.on_action(hub, "source", {"id": "pc"})
    await plugin.on_action(hub, "toggle", {})
    assert await wait_for(lambda: {"t": "mic", "on": True, "rate": 16000} in phone.sent)
    for chunk in phrase():
        for i in range(0, chunk.size, 1600):
            hub.phone_mic.feed(audio_mod.float_to_pcm16(chunk[i : i + 1600]))
            await asyncio.sleep(0)
    assert await wait_for(lambda: "hola mundo" in ui_text(hub)), ui_text(hub)
    assert "smartphone" in ui_text(hub)
    await plugin.on_action(hub, "toggle", {})
    assert await wait_for(lambda: phone.sent[-1] == {"t": "mic", "on": False})
    await hub.shutdown()


async def test_translator_reports_phone_without_mic_support(setup):
    hub, manager, _ = setup
    await hub.start()
    await manager.enable("traductor", ALL)
    plugin = hub.plugins["traductor"]
    await plugin.on_action(hub, "source", {"id": "phone"})
    await plugin.on_action(hub, "source", {"id": "pc"})
    await plugin.on_action(hub, "toggle", {})
    assert await wait_for(lambda: "⚠" in ui_text(hub) and "móvil" in ui_text(hub)), ui_text(hub)
    assert "Parado" not in ui_text(hub) or "⚠" in ui_text(hub)
    await hub.shutdown()


async def test_translator_denied_mic_permission_on_phone(setup):
    hub, manager, _ = setup
    await hub.connect(FakeClient(), {"features": ["mic"]})
    await hub.start()
    await manager.enable("traductor", ALL)
    plugin = hub.plugins["traductor"]
    await plugin.on_action(hub, "source", {"id": "phone"})
    await plugin.on_action(hub, "source", {"id": "pc"})
    await plugin.on_action(hub, "toggle", {})
    await asyncio.sleep(0.1)
    hub.phone_mic.state(False, "denied")
    assert await wait_for(lambda: "permiso" in ui_text(hub)), ui_text(hub)
    await hub.shutdown()


async def test_translator_without_ai_key_shows_untranslated_text(tmp_path, monkeypatch):
    from asistente.ai import AIError

    hub = Hub()

    def no_key(system, user):
        raise AIError("Falta la clave")

    manager = AppManager(hub, Services(ai=AIService(MemoryStore(), complete=no_key, environ={}), stt=stt_with(FakeWhisper())), tmp_path, BUILTIN)
    fake_blocks(monkeypatch, {"pc": phrase()})
    await hub.start()
    await manager.enable("traductor", ALL)
    await hub.plugins["traductor"].on_action(hub, "toggle", {})
    assert await wait_for(lambda: "hello world" in ui_text(hub))
    assert "Sin traducir" in ui_text(hub) or "Falta la clave" in ui_text(hub)
    await hub.shutdown()


async def test_translator_model_download_failure_is_shown(tmp_path):
    from asistente.appsys.stt import SttError, SttService

    def broken(name, directory):
        raise SttError("No hay internet")

    hub = Hub()
    manager = AppManager(hub, Services(ai=AIService(MemoryStore(), complete=lambda s, u: "x", environ={}), stt=SttService(None, loader=broken)), tmp_path, BUILTIN)
    await hub.start()
    await manager.enable("traductor", ALL)
    await hub.plugins["traductor"].on_action(hub, "toggle", {})
    assert await wait_for(lambda: "No hay internet" in ui_text(hub)), ui_text(hub)
    assert "Traducir al" in ui_text(hub)  # vuelve al estado parado
    await hub.shutdown()


async def test_translator_uses_the_ai_model_chosen_in_its_settings(tmp_path, monkeypatch):
    from asistente import ai as ai_mod

    calls = []
    monkeypatch.setattr(ai_mod, "openai_complete", lambda base, key, model, s, u, **kw: calls.append((base, model)) or "hola mundo")
    ai = AIService(MemoryStore(), environ={})
    ai.set_provider_key("deepseek", "sk-" + "d" * 30)
    ai.set_provider_key("openai", "sk-" + "o" * 30)
    ai.registry.add("deepseek", "deepseek-chat", "DeepSeek")
    ai.registry.add("openai", "gpt-4o-mini", "Mini")
    ai.registry.set_active("openai/gpt-4o-mini")
    hub = Hub()
    manager = AppManager(hub, Services(ai=ai, stt=stt_with(FakeWhisper())), tmp_path, BUILTIN)
    fake_blocks(monkeypatch, {"pc": phrase()})
    await hub.start()
    await manager.enable("traductor", ALL)

    setting = next(s for s in next(a for a in manager.list()["apps"] if a["id"] == "traductor")["settings"] if s["key"] == "ai_model")
    assert [o["value"] for o in setting["options"]] == ["", "deepseek/deepseek-chat", "openai/gpt-4o-mini"]
    assert setting["options"][0]["label"].startswith("El modelo activo")

    await manager.set_settings("traductor", {"ai_model": "deepseek/deepseek-chat"})
    await hub.plugins["traductor"].on_action(hub, "toggle", {})
    assert await wait_for(lambda: "hola mundo" in ui_text(hub))
    assert calls == [("https://api.deepseek.com", "deepseek-chat")]  # el elegido, no el activo
    assert '"expandable": true' in ui_text(hub) and '"icon": "languages"' in ui_text(hub)

    await manager.set_settings("traductor", {"ai_model": "no/existe"})  # modelo quitado: vuelve al activo
    await hub.plugins["traductor"].on_action(hub, "clear", {})
    await hub.shutdown()
