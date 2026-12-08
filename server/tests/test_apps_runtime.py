import asyncio
import json
import types

import numpy as np
import pytest

from asistente import protocol
from asistente.ai import AIError, AIService
from asistente.appsys import audio as audio_mod
from asistente.appsys.audio import PhoneMic, Segmenter, float_to_pcm16, pcm16_to_float, to_mono_16k
from asistente.appsys.manager import AppManager, ManagerError
from asistente.appsys.package import package_from_files
from asistente.appsys.runtime import Services
from asistente.appsys.stt import SttError, SttService
from asistente.hub import Hub
from asistente.secrets_store import MemoryStore

RATE = 16000


def tone(seconds, amp=0.3, freq=220):
    t = np.arange(int(RATE * seconds)) / RATE
    return (amp * np.sin(2 * np.pi * freq * t)).astype(np.float32)


def silence(seconds):
    return np.zeros(int(RATE * seconds), dtype=np.float32)


# --- audio ------------------------------------------------------------------------------------------


def test_to_mono_16k_from_48k_stereo():
    stereo = np.stack([np.ones(4800), -np.ones(4800)], axis=1).astype(np.float32)
    out = to_mono_16k(stereo, 48000)
    assert out.shape == (1600,) and float(abs(out).max()) < 1e-6  # los canales se compensan


def test_to_mono_16k_other_rates_and_empty():
    assert to_mono_16k(np.ones(44100, dtype=np.float32), 44100).shape[0] == 16000
    assert to_mono_16k(np.zeros(0, dtype=np.float32), 48000).size == 0
    same = np.arange(10, dtype=np.float32)
    assert to_mono_16k(same, 16000) is not None and to_mono_16k(same, 16000).size == 10


def test_pcm_roundtrip():
    x = np.array([0.0, 0.5, -0.5, 1.0], dtype=np.float32)
    back = pcm16_to_float(float_to_pcm16(x))
    assert np.allclose(back, x, atol=1e-3)


def test_segmenter_cuts_a_phrase_after_silence():
    seg = Segmenter("pc")
    out = []
    for chunk in (silence(0.5), tone(1.0), silence(1.0)):
        out += seg.feed(chunk)
    assert len(out) == 1
    u = out[0]
    assert u.source == "pc" and 1.0 < u.seconds < 1.9 and len(u.pcm) == int(u.seconds * RATE) * 2


def test_segmenter_two_phrases():
    seg = Segmenter()
    out = []
    for chunk in (tone(0.8), silence(1.0), tone(0.8), silence(1.0)):
        out += seg.feed(chunk)
    assert len(out) == 2


def test_segmenter_ignores_clicks_and_silence():
    seg = Segmenter()
    out = seg.feed(silence(1.0)) + seg.feed(tone(0.1)) + seg.feed(silence(1.0))
    assert out == []


def test_segmenter_forces_cut_at_max_length_and_flush():
    seg = Segmenter(max_utterance=2.0)
    assert len(seg.feed(tone(5.0))) >= 2
    seg2 = Segmenter()
    seg2.feed(tone(1.0))
    assert seg2.active and len(seg2.flush()) == 1 and not seg2.active
    assert seg2.flush() == []


def test_segmenter_chunk_boundaries_do_not_matter():
    audio = np.concatenate([silence(0.5), tone(1.0), silence(1.0)])
    whole = Segmenter().feed(audio)
    seg = Segmenter()
    pieces = []
    for i in range(0, audio.size, 777):
        pieces += seg.feed(audio[i : i + 777])
    assert len(whole) == len(pieces) == 1


def test_segmenter_adapts_to_noise_floor():
    rng = np.random.default_rng(1)
    noise = (rng.standard_normal(RATE * 3) * 0.01).astype(np.float32)
    seg = Segmenter()
    assert seg.feed(noise) == []  # el ruido constante no es voz


async def test_utterances_pipeline():
    async def blocks():
        for chunk in (silence(0.3), tone(1.0), silence(1.0)):
            yield chunk

    got = [u async for u in audio_mod.utterances(blocks(), "mic")]
    assert len(got) == 1 and got[0].source == "mic"


# --- micrófono del móvil ------------------------------------------------------------------------------


class FakeClient:
    def __init__(self):
        self.sent = []

    async def send_json(self, data):
        self.sent.append(data)


async def test_phone_mic_requires_a_capable_client():
    hub = Hub()
    with pytest.raises(audio_mod.AudioUnavailable):
        await hub.phone_mic.subscribe()
    await hub.connect(FakeClient(), {"features": ["layout"]})
    with pytest.raises(audio_mod.AudioUnavailable):
        await hub.phone_mic.subscribe()


async def test_phone_mic_start_stop_and_frames():
    hub = Hub()
    phone = FakeClient()
    await hub.connect(phone, {"features": ["layout", "mic"]})
    queue = await hub.phone_mic.subscribe()
    assert phone.sent[-1] == {"t": "mic", "on": True, "rate": 16000}
    second = await hub.phone_mic.subscribe()  # el segundo oyente no reenvía «on»
    assert sum(1 for m in phone.sent if m.get("t") == "mic") == 1
    hub.phone_mic.feed(float_to_pcm16(tone(0.1)))
    assert queue.qsize() == 1 and second.qsize() == 1
    await hub.phone_mic.unsubscribe(queue)
    assert phone.sent[-1].get("on") is not False
    await hub.phone_mic.unsubscribe(second)
    assert phone.sent[-1] == {"t": "mic", "on": False}


async def test_phone_mic_reconnecting_phone_is_told_to_resume():
    hub = Hub()
    first = FakeClient()
    await hub.connect(first, {"features": ["mic"]})
    await hub.phone_mic.subscribe()
    again = FakeClient()
    await hub.connect(again, {"features": ["mic"]})
    assert {"t": "mic", "on": True, "rate": 16000} in again.sent


async def test_phone_mic_denied_reaches_listener():
    hub = Hub()
    await hub.connect(FakeClient(), {"features": ["mic"]})
    stream = audio_mod.phone_blocks(hub.phone_mic)
    task = asyncio.create_task(stream.__anext__())
    await asyncio.sleep(0.05)
    hub.phone_mic.state(False, "denied")
    with pytest.raises(audio_mod.AudioUnavailable, match="permiso"):
        await asyncio.wait_for(task, 1)


# --- voz a texto --------------------------------------------------------------------------------------


class FakeWhisper:
    def __init__(self, text="hello world", language="en", no_speech=0.0, logprob=-0.3):
        self.calls = []
        self.segment = types.SimpleNamespace(text=f" {text} ", no_speech_prob=no_speech, avg_logprob=logprob)
        self.info = types.SimpleNamespace(language=language, language_probability=0.9)

    def transcribe(self, audio, **kwargs):
        self.calls.append((audio.shape, kwargs))
        return [self.segment], self.info


def stt_with(model):
    return SttService(None, loader=lambda name, d: model)


def test_stt_transcribes_and_passes_options():
    model = FakeWhisper()
    result = stt_with(model).transcribe(float_to_pcm16(tone(1.0)), language="en")
    assert (result.text, result.language) == ("hello world", "en")
    shape, kwargs = model.calls[0]
    assert shape == (16000,) and kwargs["language"] == "en" and kwargs["vad_filter"] is True


def test_stt_filters_hallucinations():
    pcm = float_to_pcm16(tone(1.0))
    assert stt_with(FakeWhisper(no_speech=0.9)).transcribe(pcm).text == ""
    assert stt_with(FakeWhisper(logprob=-3.0)).transcribe(pcm).text == ""


def test_stt_ignores_tiny_audio():
    model = FakeWhisper()
    assert stt_with(model).transcribe(float_to_pcm16(tone(0.05))).text == "" and not model.calls


def test_stt_wraps_failures_and_status():
    class Broken:
        def transcribe(self, *a, **k):
            raise RuntimeError("boom")

    with pytest.raises(SttError, match="boom"):
        stt_with(Broken()).transcribe(float_to_pcm16(tone(1.0)))
    with pytest.raises(SttError, match="desconocido"):
        stt_with(FakeWhisper()).load("enorme")
    service = stt_with(FakeWhisper())
    service.load("base")
    status = service.status()
    assert status["available"] and {m["id"]: m["downloaded"] for m in status["models"]}["base"] is True


def test_stt_loader_error_is_remembered():
    def loader(name, d):
        raise SttError("sin red")

    service = SttService(None, loader=loader)
    with pytest.raises(SttError):
        service.load("base")
    assert service.status()["error"] == "sin red"


# --- gestor + una APP de verdad -----------------------------------------------------------------------

APP_JSON = {
    "id": "eco", "name": "Eco", "version": "1.0.0", "icon": "🔁", "size": "s",
    "permissions": ["ai", "notify"],
    "settings": [{"key": "mode", "label": "Modo", "type": "select", "options": [{"value": "a", "label": "A"}, {"value": "b", "label": "B"}]}],
}
APP_CODE = """
from asistente.appkit import AppBase, AppError, card, text, button, PermissionDenied

class App(AppBase):
    def __init__(self):
        self.count = 0
    async def on_start(self, ctx):
        self.count = ctx.load_state().get("n", 0)
        await self.show(ctx)
    async def show(self, ctx):
        await ctx.set_ui(card("Eco", text(f"{ctx.settings['mode']}:{self.count}"), button("+", "inc")))
    async def on_action(self, ctx, action, payload):
        if action == "inc":
            self.count += int(payload.get("by", 1))
            ctx.save_state({"n": self.count})
            await self.show(ctx)
        elif action == "ai":
            await ctx.set_ui(card("Eco", text(await ctx.ai.complete("s", "u"))))
        elif action == "perm":
            await ctx.stt.prepare("tiny")
        elif action == "boom":
            raise ValueError("kaboom")
    async def on_settings(self, ctx):
        await self.show(ctx)
"""


def eco_package():
    return package_from_files({"app.json": json.dumps(APP_JSON).encode(), "main.py": APP_CODE.encode()}, source="test")


@pytest.fixture
def parts(tmp_path):
    hub = Hub()
    ai = AIService(MemoryStore(), complete=lambda s, u: "respuesta IA", environ={})
    services = Services(ai=ai, stt=stt_with(FakeWhisper()))
    manager = AppManager(hub, services, tmp_path, tmp_path / "builtin")
    return hub, manager, tmp_path


def widget_text(hub, app_id):
    ui = hub._widgets[app_id]["ui"]
    return json.dumps(ui, ensure_ascii=False)


async def test_install_enable_run_actions_and_state(parts):
    hub, manager, tmp = parts
    await hub.start()
    await manager.install(eco_package())
    assert (tmp / "apps" / "eco" / "main.py").is_file()
    listed = {a["id"]: a for a in manager.list()["apps"]}
    assert listed["eco"]["enabled"] is False and listed["eco"]["level"] == "safe" and listed["eco"]["settings_values"] == {"mode": "a"}

    with pytest.raises(ManagerError, match="permisos"):
        await manager.enable("eco", ["ai"])  # faltan permisos
    await manager.enable("eco", ["ai", "notify"])
    await asyncio.sleep(0.05)
    assert hub.is_enabled("eco") and "a:0" in widget_text(hub, "eco")

    await hub.plugins["eco"].on_action(hub, "inc", {"by": 2})
    assert "a:2" in widget_text(hub, "eco")
    assert json.loads((tmp / "app-data" / "eco.json").read_text())["n"] == 2

    await manager.set_settings("eco", {"mode": "b"})
    assert "b:2" in widget_text(hub, "eco")
    with pytest.raises(ManagerError):
        await manager.set_settings("eco", {"mode": "zzz"})

    await hub.plugins["eco"].on_action(hub, "ai", {})
    assert "respuesta IA" in widget_text(hub, "eco")
    await hub.shutdown()


async def test_permissions_are_enforced_and_errors_are_contained(parts):
    hub, manager, _ = parts
    await hub.start()
    await manager.install(eco_package())
    await manager.enable("eco", ["ai", "notify"])
    plugin = hub.plugins["eco"]
    await plugin.on_action(hub, "perm", {})  # usa stt sin permiso
    assert "stt" in plugin.ctx.error
    await plugin.on_action(hub, "boom", {})  # excepción cualquiera: el servidor sigue vivo
    await asyncio.sleep(0.05)
    assert "kaboom" in plugin.ctx.error and "kaboom" in widget_text(hub, "eco")
    assert manager.list()["apps"][0]["error"]
    await hub.shutdown()


async def test_enabled_apps_survive_restart_and_disable_persists(parts):
    hub, manager, tmp = parts
    await hub.start()
    await manager.install(eco_package())
    await manager.enable("eco", ["ai", "notify"])
    await hub.shutdown()

    hub2 = Hub()
    manager2 = AppManager(hub2, Services(ai=manager.services.ai, stt=manager.services.stt), tmp, tmp / "builtin")
    manager2.load_enabled()
    assert "eco" in hub2.plugins
    await hub2.start()
    await asyncio.sleep(0.05)
    assert "a:0" in widget_text(hub2, "eco")
    await manager2.disable("eco")
    assert "eco" not in hub2.plugins and not hub2.is_enabled("eco")
    await hub2.shutdown()

    manager3 = AppManager(Hub(), manager.services, tmp, tmp / "builtin")
    manager3.load_enabled()
    assert "eco" not in manager3._plugins


async def test_remove_and_builtin_protection(parts):
    hub, manager, tmp = parts
    builtin = tmp / "builtin" / "base"
    builtin.mkdir(parents=True)
    (builtin / "app.json").write_text(json.dumps({"id": "base", "name": "B", "version": "1.0.0"}))
    (builtin / "main.py").write_text(APP_CODE)
    await manager.install(eco_package())
    await manager.remove("eco")
    assert not (tmp / "apps" / "eco").exists() and "eco" not in {a["id"] for a in manager.list()["apps"]}
    with pytest.raises(ManagerError, match="incluidas"):
        await manager.remove("base")
    clash = package_from_files({"app.json": json.dumps({**APP_JSON, "id": "base"}).encode(), "main.py": APP_CODE.encode()})
    with pytest.raises(ManagerError, match="incluida"):
        await manager.install(clash)


async def test_install_risky_code_needs_acceptance_and_upgrade_resets_permissions(parts):
    hub, manager, _ = parts
    risky = package_from_files({"app.json": json.dumps(APP_JSON).encode(), "main.py": ("import os\n" + APP_CODE).encode()})
    assert risky.level == "advanced"
    with pytest.raises(ManagerError, match="riesgo"):
        await manager.install(risky)
    await manager.install(risky, accept_risk=True)
    assert manager.list()["apps"][0]["level"] == "advanced"
    await hub.start()
    await manager.install(eco_package())  # actualizar con código limpio
    await manager.enable("eco", ["ai", "notify"])
    await manager.install(eco_package())  # al actualizar se desactiva: hay que aceptar de nuevo
    assert not hub.is_enabled("eco") and manager.list()["apps"][0]["enabled"] is False
    await hub.shutdown()


async def test_broken_apps_are_reported_not_fatal(parts):
    hub, manager, tmp = parts
    bad = tmp / "apps" / "roto"
    bad.mkdir(parents=True)
    (bad / "app.json").write_text("{no json")
    (tmp / "apps" / "sinclase").mkdir()
    (tmp / "apps" / "sinclase" / "app.json").write_text(json.dumps({**APP_JSON, "id": "sin-clase"}))
    (tmp / "apps" / "sinclase" / "main.py").write_text("x = 1\n")
    listing = manager.list()
    assert [b["folder"] for b in listing["broken"]] == ["roto"]
    with pytest.raises(ManagerError, match="App"):
        await manager.enable("sin-clase", ["ai", "notify"])


async def test_export_and_source(parts):
    _, manager, _ = parts
    await manager.install(eco_package())
    from asistente.appsys.package import read_zip

    assert read_zip(manager.export("eco")).manifest.id == "eco"
    assert "class App" in manager.source("eco")["main.py"]


async def test_http_api_only_declared_hosts(parts):
    hub, manager, _ = parts
    code = (
        "from asistente.appkit import AppBase, card, text\n"
        "class App(AppBase):\n"
        "    async def on_action(self, ctx, action, payload):\n"
        "        try:\n"
        "            await ctx.http.get_text(payload['url'])\n"
        "        except Exception as exc:\n"
        "            await ctx.set_ui(card('x', text(type(exc).__name__)))\n"
    )
    manifest = {**APP_JSON, "id": "web", "permissions": ["network"], "network": ["api.ejemplo.com"], "settings": []}
    await manager.install(package_from_files({"app.json": json.dumps(manifest).encode(), "main.py": code.encode()}))
    await hub.start()
    await manager.enable("web", ["network"])
    for url in ("https://otro.com/x", "http://api.ejemplo.com/x", "https://evil.test@api.ejemplo.com.evil.test/"):
        await hub.plugins["web"].on_action(hub, "go", {"url": url})
        assert "PermissionDenied" in widget_text(hub, "web")
    await hub.shutdown()


async def test_ai_errors_become_app_errors(tmp_path):
    hub = Hub()

    def broken(s, u):
        raise AIError("sin clave")

    manager = AppManager(hub, Services(ai=AIService(MemoryStore(), complete=broken, environ={}), stt=stt_with(FakeWhisper())), tmp_path, tmp_path / "b")
    await manager.install(eco_package())
    await hub.start()
    await manager.enable("eco", ["ai", "notify"])
    await hub.plugins["eco"].on_action(hub, "ai", {})
    assert hub.plugins["eco"].ctx.error == "sin clave"
    await hub.shutdown()


def test_protocol_builders():
    assert protocol.row(protocol.text("a"))["type"] == "row"
    node = protocol.button("Hola", "go", payload={"a": 1}, style="primary", selected=True, icon="▶")
    assert node == {"type": "button", "label": "Hola", "action": "go", "style": "primary", "selected": True, "payload": {"a": 1}, "icon": "▶"}
    assert "payload" not in protocol.button("x", "y")
