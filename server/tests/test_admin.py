import json

from conftest import ADMIN, make_client

from asistente import protocol


def hello():
    return {"t": "hello", "protocol": protocol.PROTOCOL_VERSION, "token": "tok", "device": {"name": "t"}}


# --- Seguridad --------------------------------------------------------------


def test_panel_rechaza_peticiones_de_otros_equipos(cfg, settings_file):
    with make_client(cfg, settings_file, remote=True) as remote:
        assert remote.get("/admin/status").status_code == 403
        assert remote.get("/").status_code == 403
        assert remote.get("/admin/pairing").status_code == 403


def test_panel_rechaza_host_que_no_es_local(client):
    # DNS rebinding: la petición llega por loopback pero con el nombre de otra web.
    r = client.get("/admin/pairing", headers={"host": "evil.example.com"})
    assert r.status_code == 403
    assert client.get("/", headers={"host": "evil.example.com:8765"}).status_code == 403


def test_escrituras_exigen_cabecera_de_administracion(client):
    # Sin la cabecera propia (lo que enviaría una web ajena): rechazado.
    assert client.post("/admin/test", json={"kind": "info"}).status_code == 403
    assert client.post("/admin/settings", json={"speak": False}).status_code == 403
    assert client.post("/admin/hooks", json={"action": "install"}).status_code == 403
    assert client.post("/admin/test", json={"kind": "info"}, headers=ADMIN).status_code == 200


def test_lecturas_locales_permitidas_y_ws_sigue_abierto_a_la_lan(cfg, settings_file):
    # El WebSocket de la app móvil se autentica con token, no por origen.
    with make_client(cfg, settings_file, remote=True) as remote:
        with remote.websocket_connect("/ws") as ws:
            ws.send_json(hello())
            assert ws.receive_json()["t"] == "welcome"


# --- Panel ------------------------------------------------------------------


def test_index_se_sirve_con_csp(client):
    r = client.get("/")
    assert r.status_code == 200
    assert "default-src 'self'" in r.headers["content-security-policy"]
    assert "no-store" in r.headers["cache-control"]


def test_status(client):
    s = client.get("/admin/status").json()
    assert s["protocol"] == protocol.PROTOCOL_VERSION and s["port"] == 8765
    assert s["plugins"] == [
        {"id": "claude_events", "title": "Claude", "enabled": True},
        {"id": "shortcuts", "title": "Atajos desde el móvil", "enabled": True},
    ]
    assert s["hooks"]["installed"] is False and s["hooks"]["events"]["Stop"] == "missing"
    assert s["clients"] == [] and s["speak"] is True


def test_pairing_incluye_token(client):
    p = client.get("/admin/pairing").json()
    assert p["token"] == "tok" and p["port"] == 8765 and p["url"].endswith(":8765/ws")


def test_aviso_de_prueba_llega_al_dispositivo_y_queda_en_actividad(client):
    with client.websocket_connect("/ws") as ws:
        ws.send_json(hello())
        ws.receive_json()
        ws.receive_json()
        client.post("/admin/test", json={"kind": "attention"}, headers=ADMIN)
        msg = ws.receive_json()
        assert msg["t"] == "notify" and msg["title"] == "Claude te necesita" and msg["speak"] is True
    assert client.get("/admin/status").json()["recent"][0]["title"] == "Claude te necesita"


def test_aviso_con_botones_se_resuelve_desde_el_dispositivo(client):
    with client.websocket_connect("/ws") as ws:
        ws.send_json(hello())
        ws.receive_json()
        ws.receive_json()
        client.post("/admin/test", json={"kind": "ask"}, headers=ADMIN)
        msg = ws.receive_json()
        assert [a["id"] for a in msg["actions"]] == ["allow", "deny"]
        ws.send_json({"t": "action", "id": msg["id"], "action": "allow"})
        assert ws.receive_json() == {"t": "notify.clear", "id": msg["id"]}
    notes = [e["note"] for e in client.get("/admin/status").json()["recent"]]
    assert "respuesta: allow" in notes


def test_voz_global_se_guarda_y_se_aplica(client, cfg):
    assert client.post("/admin/settings", json={"speak": False}, headers=ADMIN).json()["speak"] is False
    assert json.loads(cfg.path.read_text(encoding="utf-8"))["speak"] is False
    with client.websocket_connect("/ws") as ws:
        ws.send_json(hello())
        ws.receive_json()
        ws.receive_json()
        client.post("/admin/test", json={"kind": "success"}, headers=ADMIN)
        assert ws.receive_json()["speak"] is False


def test_desactivar_plugin_avisa_al_dispositivo_y_persiste(client, cfg):
    with client.websocket_connect("/ws") as ws:
        ws.send_json(hello())
        ws.receive_json()
        ws.receive_json()
        r = client.post("/admin/plugins/claude_events", json={"enabled": False}, headers=ADMIN)
        assert r.json() == {"ok": True, "enabled": False}
        assert ws.receive_json() == {"t": "widgets", "widgets": []}
    assert json.loads(cfg.path.read_text(encoding="utf-8"))["disabled_plugins"] == ["claude_events"]

    client.post("/admin/plugins/claude_events", json={"enabled": True}, headers=ADMIN)
    assert json.loads(cfg.path.read_text(encoding="utf-8"))["disabled_plugins"] == []


def test_plugin_desconocido(client):
    assert client.post("/admin/plugins/nada", json={"enabled": True}, headers=ADMIN).status_code == 404


def test_instalar_y_quitar_hooks_en_el_fichero_indicado(client, settings_file):
    s = client.post("/admin/hooks", json={"action": "install"}, headers=ADMIN).json()
    assert s["installed"] is True
    hooks = json.loads(settings_file.read_text(encoding="utf-8"))["hooks"]
    assert hooks["Stop"][0]["hooks"][0]["args"][:2] == ["-m", "asistente.claude_hook"]

    s = client.post("/admin/hooks", json={"action": "uninstall"}, headers=ADMIN).json()
    assert s["installed"] is False
    assert "hooks" not in json.loads(settings_file.read_text(encoding="utf-8"))


def test_hooks_con_json_invalido_devuelve_409(client, settings_file):
    settings_file.parent.mkdir(parents=True)
    settings_file.write_text("{ roto", encoding="utf-8")
    r = client.post("/admin/hooks", json={"action": "install"}, headers=ADMIN)
    assert r.status_code == 409
    assert settings_file.read_text(encoding="utf-8") == "{ roto"


def test_los_ficheros_estaticos_se_revalidan_siempre(client):
    r = client.get("/static/phone.js")
    assert r.status_code == 200 and r.headers["cache-control"] == "no-cache"
