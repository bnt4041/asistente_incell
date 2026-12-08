import asyncio

import pytest
from conftest import make_client
from starlette.websockets import WebSocketDisconnect

from asistente import protocol
from asistente.hub import Hub
from asistente.plugins.system_stats import SystemStats


def hello(token="tok", version=protocol.PROTOCOL_VERSION):
    return {
        "t": "hello",
        "protocol": version,
        "token": token,
        "device": {"name": "test", "model": "M1", "app_version": "9"},
    }


# --- WebSocket --------------------------------------------------------------


def test_ws_rechaza_token_incorrecto(client):
    with client.websocket_connect("/ws") as ws:
        ws.send_json(hello(token="malo"))
        assert ws.receive_json()["t"] == "error"
        with pytest.raises(WebSocketDisconnect) as exc:
            ws.receive_json()
        assert exc.value.code == 4401


def test_ws_rechaza_protocolo_distinto(client):
    with client.websocket_connect("/ws") as ws:
        ws.send_json(hello(version=999))
        assert ws.receive_json()["t"] == "error"
        with pytest.raises(WebSocketDisconnect) as exc:
            ws.receive_json()
        assert exc.value.code == 4426


def test_ws_welcome_y_estado_inicial(client):
    with client.websocket_connect("/ws") as ws:
        ws.send_json(hello())
        welcome = ws.receive_json()
        assert welcome["t"] == "welcome"
        assert welcome["protocol"] == protocol.PROTOCOL_VERSION
        assert [w["id"] for w in welcome["widgets"]] == ["claude_events"]
        state = ws.receive_json()
        assert state["t"] == "widget.state" and state["widget"] == "claude_events"


def test_ws_ping_pong(client):
    with client.websocket_connect("/ws") as ws:
        ws.send_json(hello())
        ws.receive_json()  # welcome
        ws.receive_json()  # widget.state
        ws.send_json({"t": "ping"})
        assert ws.receive_json() == {"t": "pong"}


def test_ws_registra_datos_del_dispositivo(client):
    with client.websocket_connect("/ws") as ws:
        ws.send_json(hello())
        ws.receive_json()
        ws.receive_json()
        info = client.app.state.hub.clients_info()
        assert len(info) == 1
        assert info[0]["name"] == "test" and info[0]["model"] == "M1" and info[0]["app_version"] == "9"


# --- Hooks de Claude --------------------------------------------------------


def test_hook_stop_genera_aviso(client):
    with client.websocket_connect("/ws") as ws:
        ws.send_json(hello())
        ws.receive_json()
        ws.receive_json()
        r = client.post(
            "/hooks/claude",
            json={"hook_event_name": "Stop", "cwd": "C:/proyectos/mi-app"},
            headers={"X-Asistente-Secret": "sec"},
        )
        assert r.status_code == 200
        msg = ws.receive_json()
        assert msg["t"] == "notify"
        assert msg["title"] == "Tarea terminada"
        assert msg["body"] == "mi-app"
        assert msg["level"] == "success" and msg["speak"] is True
        # y el widget de actividad se actualiza
        state = ws.receive_json()
        assert state["t"] == "widget.state" and state["rev"] >= 2


def test_hook_notification_pide_atencion(client):
    with client.websocket_connect("/ws") as ws:
        ws.send_json(hello())
        ws.receive_json()
        ws.receive_json()
        client.post(
            "/hooks/claude",
            json={"hook_event_name": "Notification", "cwd": "/x/api", "message": "necesita permiso"},
            headers={"X-Asistente-Secret": "sec"},
        )
        msg = ws.receive_json()
        assert msg["level"] == "attention"
        assert "necesita permiso" in msg["body"]


def test_hook_exige_secreto(client):
    r = client.post("/hooks/claude", json={"hook_event_name": "Stop"}, headers={"X-Asistente-Secret": "no"})
    assert r.status_code == 401


def test_hook_solo_desde_local(cfg, settings_file):
    with make_client(cfg, settings_file, remote=True) as remote:
        r = remote.post("/hooks/claude", json={}, headers={"X-Asistente-Secret": "sec"})
        assert r.status_code == 403


def test_hook_ignorado_si_el_plugin_esta_desactivado(cfg, settings_file):
    cfg.disabled_plugins = ["claude_events"]
    with make_client(cfg, settings_file) as c:
        with c.websocket_connect("/ws") as ws:
            ws.send_json(hello())
            assert ws.receive_json()["widgets"] == []
            c.post("/hooks/claude", json={"hook_event_name": "Stop"}, headers={"X-Asistente-Secret": "sec"})
            ws.send_json({"t": "ping"})
            assert ws.receive_json() == {"t": "pong"}  # ningún aviso intermedio


# --- Hub: avisos con botones ------------------------------------------------


class FakeClient:
    def __init__(self):
        self.sent = []

    async def send_json(self, data):
        self.sent.append(data)


async def test_ask_resuelve_con_la_accion_elegida():
    hub, c = Hub(), FakeClient()
    await hub.connect(c)
    task = asyncio.create_task(hub.ask("Permiso", "Bash: ls", [{"id": "allow", "label": "Aceptar"}], timeout=5))
    await asyncio.sleep(0)
    notify_id = next(m["id"] for m in c.sent if m["t"] == "notify")
    assert hub.resolve(notify_id, "allow") is True
    assert await task == "allow"
    assert c.sent[-1] == {"t": "notify.clear", "id": notify_id}
    assert "allow" in hub.recent[0]["note"]


async def test_ask_devuelve_none_al_vencer():
    hub, c = Hub(), FakeClient()
    await hub.connect(c)
    assert await hub.ask("Permiso", "", [{"id": "allow", "label": "Aceptar"}], timeout=0.05) is None
    assert "sin respuesta" in hub.recent[0]["note"]


async def test_resolve_de_aviso_desconocido():
    assert Hub().resolve("nada", "allow") is False


async def test_voz_global_desactivada_silencia_los_avisos():
    hub, c = Hub(speak=False), FakeClient()
    await hub.connect(c)
    await hub.notify("Hola", speak=True)
    assert c.sent[-1]["speak"] is False


# --- Plugins ----------------------------------------------------------------


def test_system_stats_snapshot():
    ui, state = SystemStats().snapshot(None)
    labels = [c.get("label") for c in ui["children"]]
    assert {"CPU", "RAM", "Disco"} <= set(labels)
    ui2, _ = SystemStats().snapshot(state)
    assert all(0 <= c["value"] <= c["max"] for c in ui2["children"] if c["type"] == "gauge")
