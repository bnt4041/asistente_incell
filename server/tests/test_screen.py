"""Aspecto del móvil: reloj en reposo, borde y fondo de los avisos, y los iconos que ponen las APPs."""

import json

import pytest
from conftest import ADMIN

from asistente import protocol
from asistente.appsys.manager import AppManager
from asistente.appsys.package import package_from_files
from asistente.appsys.runtime import Services
from asistente.appsys.stt import SttService
from asistente.ai import AIService
from asistente.config import Config, load_config, save_config
from asistente.hub import Hub, clean_idle_items
from asistente.secrets_store import MemoryStore


class FakeClient:
    def __init__(self):
        self.sent = []

    async def send_json(self, data):
        self.sent.append(data)


def screens(client):
    return [m for m in client.sent if m["t"] == "screen"]


# --- configuración ----------------------------------------------------------------------------------


def test_config_guarda_y_limita_los_ajustes_de_pantalla(tmp_path):
    path = tmp_path / "config.json"
    cfg = Config(path=path, glow=False, blur=False, idle_clock=False, idle_seconds=120, clock_24h=False, clock_seconds=True)
    save_config(cfg)
    back = load_config(path)
    assert (back.glow, back.blur, back.idle_clock, back.idle_seconds, back.clock_24h, back.clock_seconds) == (False, False, False, 120, False, True)
    path.write_text(json.dumps({"idle_seconds": 1}), encoding="utf-8")
    assert load_config(path).idle_seconds == 10
    path.write_text(json.dumps({"idle_seconds": "mucho"}), encoding="utf-8")
    assert load_config(path).idle_seconds == 60
    assert load_config(path).glow is True  # por omisión


def test_el_timbre_se_guarda_y_lo_invalido_vuelve_al_de_serie(tmp_path):
    path = tmp_path / "config.json"
    save_config(Config(path=path, chime="off"))
    assert load_config(path).chime == "off"
    for bad in ("sirena", 3, None, ["bell"]):
        path.write_text(json.dumps({"chime": bad}), encoding="utf-8")
        assert load_config(path).chime == "bell"
    assert load_config(tmp_path / "otro.json").chime == "bell"


def test_el_panel_rechaza_un_timbre_desconocido(client):
    assert client.post("/admin/settings", json={"chime": "sirena"}, headers=ADMIN).status_code == 422
    assert client.post("/admin/settings", json={"chime": "off"}, headers=ADMIN).status_code == 200


# --- protocolo ----------------------------------------------------------------------------------------


async def test_screen_solo_a_los_clientes_que_lo_declaran():
    hub = Hub()
    old, new = FakeClient(), FakeClient()
    await hub.connect(old, {"features": ["layout"]})
    await hub.connect(new, {"features": ["layout", "screen"]})
    assert screens(old) == []
    first = screens(new)[0]
    assert first["clock"] == {"enabled": True, "idle_seconds": 60, "hour24": True, "seconds": False}
    assert first["notices"] == {"glow": True, "blur": True, "speak": True, "chime": "bell"}
    assert first["idle"] == []


async def test_screen_refleja_la_voz_y_se_reenvia_al_cambiar():
    hub = Hub()
    phone = FakeClient()
    await hub.connect(phone, {"features": ["screen"]})
    hub.apply_config(Config(speak=False, glow=False, chime="alert", idle_seconds=30))
    await hub.push_screen()
    last = screens(phone)[-1]
    assert last["notices"] == {"glow": False, "blur": True, "speak": False, "chime": "alert"}
    assert last["clock"]["idle_seconds"] == 30
    assert protocol.screen({"clock": {}, "notices": {}}, [])["t"] == "screen"


# --- iconos del reposo -------------------------------------------------------------------------------


def test_clean_idle_items_valida():
    items = clean_idle_items("mail", [
        {"icon": "mail", "text": "3 correos", "level": "warning"},
        {"text": "solo texto", "level": "raro"},
        {"icon": "x" * 99, "text": "y" * 99},
    ] + [{"icon": "a"}] * 10 + [{}, "no es un dict"])
    assert len(items) == 6  # máximo por APP
    assert clean_idle_items("a", [{}, "no es un dict", {"icon": ""}]) == []  # vacíos o de otro tipo
    assert items[0] == {"id": "mail:0", "app": "mail", "icon": "mail", "text": "3 correos", "level": "warning"}
    assert items[1]["level"] == "info" and items[1]["icon"] == ""
    assert len(items[2]["icon"]) == 30 and len(items[2]["text"]) == 40
    assert clean_idle_items("a", "nada") == []


async def test_set_idle_envia_solo_si_cambia_y_se_quita():
    hub = Hub()
    phone = FakeClient()
    await hub.connect(phone, {"features": ["screen"]})
    await hub.set_idle("mail", [{"icon": "mail", "text": "2"}])
    await hub.set_idle("mail", [{"icon": "mail", "text": "2"}])  # igual: no se reenvía
    assert len(screens(phone)) == 2
    assert [i["text"] for i in screens(phone)[-1]["idle"]] == ["2"]
    await hub.set_idle("clima", [{"icon": "sun", "text": "21°"}])
    assert [i["app"] for i in hub.idle_items()] == ["mail", "clima"]
    await hub.set_idle("mail", [])
    assert [i["app"] for i in screens(phone)[-1]["idle"]] == ["clima"]


async def test_el_total_de_iconos_esta_limitado():
    hub = Hub()
    for n in range(5):
        await hub.set_idle(f"app{n}", [{"icon": "a"}] * 6)
    assert len(hub.idle_items()) == 12


# --- APP con permiso `idle` ---------------------------------------------------------------------------

IDLE_APP = {"id": "avisos", "name": "Avisos", "version": "1.0.0", "icon": "bell", "size": "s", "permissions": ["idle"]}
IDLE_CODE = """
from asistente.appkit import AppBase, card, text

class App(AppBase):
    async def on_start(self, ctx):
        await ctx.set_ui(card("Avisos", text("hola")))
        await ctx.set_idle([{"icon": "mail", "text": "7"}])
"""


@pytest.fixture
def manager(tmp_path):
    hub = Hub()
    ai = AIService(MemoryStore(), complete=lambda s, u: "x", environ={})
    services = Services(ai=ai, stt=SttService(None, loader=lambda *a, **k: None))
    return hub, AppManager(hub, services, tmp_path, tmp_path / "builtin")


async def test_una_app_pone_iconos_en_el_reposo_y_se_quitan_al_desactivarla(manager):
    import asyncio

    hub, mgr = manager
    phone = FakeClient()
    await hub.connect(phone, {"features": ["screen"]})
    await hub.start()
    package = package_from_files({"app.json": json.dumps(IDLE_APP).encode(), "main.py": IDLE_CODE.encode()}, source="test")
    await mgr.install(package)
    await mgr.enable("avisos", ["idle"])
    await asyncio.sleep(0.05)
    assert [i["text"] for i in hub.idle_items()] == ["7"] and hub.idle_items()[0]["app"] == "avisos"
    await mgr.disable("avisos")
    await asyncio.sleep(0.05)
    assert hub.idle_items() == []
    assert screens(phone)[-1]["idle"] == []


async def test_sin_el_permiso_idle_no_se_puede(manager):
    import asyncio

    hub, mgr = manager
    app = {**IDLE_APP, "permissions": ["notify"]}
    await hub.start()
    await mgr.install(package_from_files({"app.json": json.dumps(app).encode(), "main.py": IDLE_CODE.encode()}, source="test"))
    await mgr.enable("avisos", ["notify"])
    await asyncio.sleep(0.05)
    assert hub.idle_items() == []  # la APP falló con PermissionDenied


# --- panel ----------------------------------------------------------------------------------------------


def test_el_panel_cambia_los_ajustes_y_los_reenvia(client):
    status = client.get("/admin/status").json()
    assert status["screen"]["clock"]["enabled"] is True and status["idle"] == []
    with client.websocket_connect("/ws") as ws:
        ws.send_json({"t": "hello", "protocol": 1, "token": "tok", "device": {"name": "t"}, "features": ["screen"]})
        assert ws.receive_json()["t"] == "welcome"
        assert ws.receive_json()["t"] == "screen"
        r = client.post("/admin/settings", json={"glow": False, "chime": "soft", "idle_seconds": 90, "clock_24h": False, "speak": False}, headers=ADMIN)
        assert r.status_code == 200
        pushed = ws.receive_json()
        while pushed["t"] != "screen":  # antes pueden llegar los estados iniciales de los widgets
            pushed = ws.receive_json()
        assert pushed["notices"] == {"glow": False, "blur": True, "speak": False, "chime": "soft"}
        assert pushed["clock"] == {"enabled": True, "idle_seconds": 90, "hour24": False, "seconds": False}
    assert client.get("/admin/status").json()["speak"] is False


def test_el_panel_rechaza_tiempos_absurdos(client):
    assert client.post("/admin/settings", json={"idle_seconds": 2}, headers=ADMIN).status_code == 422
    assert client.post("/admin/settings", json={"idle_seconds": 99999}, headers=ADMIN).status_code == 422
