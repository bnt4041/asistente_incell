import pytest

from asistente.bridge import ALLOWED_HTTP, BridgeClient, clean_key, clean_url, local_get, ws_url
from asistente.pairing import pair_link

from conftest import ADMIN

KEY = "k" * 43


def test_clean_url_solo_origen_https():
    assert clean_url("https://dash.pirueta.online") == "https://dash.pirueta.online"
    assert clean_url("https://dash.pirueta.online/") == "https://dash.pirueta.online"
    assert clean_url(" https://dash.pirueta.online:8443 ") == "https://dash.pirueta.online:8443"
    for bad in ("", "dash.pirueta.online", "ftp://x.com", "http://dash.pirueta.online", "https://x.com/ruta",
                "https://x.com?a=1", "https://user@x.com", None, 5):
        assert clean_url(bad) is None
    assert clean_url("http://127.0.0.1:8080") == "http://127.0.0.1:8080"  # solo hacia este equipo (pruebas)


def test_clean_key():
    assert clean_key(KEY) == KEY
    assert clean_key(f"  {KEY}\n") == KEY
    for bad in ("corta", "a b" * 20, "é" * 40, None, 7):
        assert clean_key(bad) is None


def test_ws_url():
    assert ws_url("https://d.org", "/pc") == "wss://d.org/pc"
    assert ws_url("http://127.0.0.1:8080", "/pc/abc") == "ws://127.0.0.1:8080/pc/abc"


@pytest.mark.parametrize("path,ok", [
    ("/api/app/version", True), ("/download/asistente.apk", True), ("/api/shortcut-icon/abc_1-2", True),
    ("/admin/status", False), ("/", False), ("/api/shortcut-icon/", False), ("/api/shortcut-icon/../x", False),
    ("/api/pair/code", False), ("/hooks/claude", False), ("/api/app/version?x=1", False),
])
def test_solo_se_reenvian_las_rutas_de_la_lista(path, ok):
    assert any(r.match(path) for r in ALLOWED_HTTP) is ok


def test_local_get_sin_servidor_falla():
    with pytest.raises(Exception):
        local_get(1, "/api/app/version", {})


def test_estado_inicial_sin_ajustes():
    client = BridgeClient(lambda: (False, "", ""), lambda: 8765)
    assert client.status() == {"state": "off", "detail": "", "sessions": 0}


def test_panel_guarda_la_clave_y_nunca_la_devuelve(client):
    assert client.get("/admin/bridge", headers=ADMIN).json()["has_key"] is False
    r = client.put("/admin/bridge", headers=ADMIN, json={"enabled": True, "url": "https://dash.pirueta.online", "key": KEY})
    assert r.status_code == 200
    body = r.json()
    assert body["enabled"] and body["has_key"] and body["url"] == "https://dash.pirueta.online"
    assert KEY not in r.text and KEY not in client.get("/admin/status", headers=ADMIN).text


@pytest.mark.parametrize("payload", [
    {"enabled": True, "url": "", "key": KEY},                                  # sin dirección
    {"enabled": True, "url": "http://dash.pirueta.online", "key": KEY},        # http no vale
    {"enabled": True, "url": "https://x.com/ruta", "key": KEY},                # con ruta
    {"enabled": True, "url": "https://x.com", "key": "corta"},                 # clave débil
    {"enabled": True, "url": "https://x.com"},                                 # sin clave guardada
])
def test_panel_rechaza_ajustes_invalidos(client, payload):
    assert client.put("/admin/bridge", headers=ADMIN, json=payload).status_code == 422


def test_panel_exige_cabecera_de_administracion(client):
    assert client.put("/admin/bridge", json={"enabled": False}).status_code in (401, 403)


def test_quitar_la_clave_desactiva(client):
    client.put("/admin/bridge", headers=ADMIN, json={"enabled": True, "url": "https://x.com", "key": KEY})
    r = client.delete("/admin/bridge/key", headers=ADMIN).json()
    assert r["has_key"] is False and r["enabled"] is False


def test_vincular_entrega_el_puente_solo_si_esta_activo(client):
    code = client.post("/admin/pair", headers=ADMIN).json()["url"].rsplit("/", 1)[1]
    assert "bridge" not in client.get(f"/api/pair/{code}").json()
    client.put("/admin/bridge", headers=ADMIN, json={"enabled": True, "url": "https://x.com", "key": KEY})
    data = client.get(f"/api/pair/{code}").json()
    assert data["bridge"] == "https://x.com" and data["bk"] == KEY


def test_pair_link_con_puente():
    link = pair_link("10.0.0.2", 8765, "tok", "PC", "ab", "https://x.com", KEY)
    assert link.endswith(f"&bridge=https%3A%2F%2Fx.com&bk={KEY}")
    assert "bridge" not in pair_link("10.0.0.2", 8765, "tok", "PC", "ab")


def test_la_clave_de_la_cuenta_es_el_token_del_pc(client):
    before = client.get("/admin/pairing", headers=ADMIN).json()["token"]
    assert before != KEY
    client.put("/admin/bridge", headers=ADMIN, json={"enabled": True, "url": "https://x.com", "key": KEY})
    assert client.get("/admin/pairing", headers=ADMIN).json()["token"] == KEY
    client.delete("/admin/bridge/key", headers=ADMIN)
    after = client.get("/admin/pairing", headers=ADMIN).json()["token"]
    assert after not in (KEY, before)  # sin cuenta, vuelve a un token local nuevo


class FakeRelay:
    """Relé de pruebas: anota con qué clave se conecta el PC y cuándo se cierra cada conexión de control."""

    def __init__(self) -> None:
        self.keys: list[str] = []
        self.closed: list[str] = []

    async def handler(self, ws) -> None:  # noqa: ANN001
        key = ws.request.headers.get("X-Puente-Key", "")
        self.keys.append(key)
        try:
            await ws.wait_closed()
        finally:
            self.closed.append(key)


async def _until(predicate, timeout: float = 5.0) -> None:
    import asyncio

    loop = asyncio.get_running_loop()
    end = loop.time() + timeout
    while not predicate():
        assert loop.time() < end, "no ocurrió a tiempo"
        await asyncio.sleep(0.02)


async def test_cambiar_la_clave_con_la_conexion_abierta_reconecta_con_la_nueva():
    import asyncio

    import websockets

    relay = FakeRelay()
    async with websockets.serve(relay.handler, "127.0.0.1", 0) as server:
        url = f"http://127.0.0.1:{server.sockets[0].getsockname()[1]}"
        settings = {"value": (True, url, KEY)}
        client = BridgeClient(lambda: settings["value"], lambda: 8765)
        await client.start()
        try:
            await _until(lambda: client.status()["state"] == "online" and relay.keys == [KEY])

            client.poke()  # un aviso sin cambios no reconecta
            await asyncio.sleep(0.4)
            assert relay.keys == [KEY] and relay.closed == []

            new = "n" * 43
            settings["value"] = (True, url, new)
            client.poke()
            await _until(lambda: relay.keys == [KEY, new])  # vuelve a conectar con la clave nueva...
            await _until(lambda: relay.closed == [KEY])  # ...y la conexión antigua se cierra
            await _until(lambda: client.status()["state"] == "online")
        finally:
            await client.stop()


async def test_desactivar_el_puente_con_la_conexion_abierta_la_cierra():
    import websockets

    relay = FakeRelay()
    async with websockets.serve(relay.handler, "127.0.0.1", 0) as server:
        url = f"http://127.0.0.1:{server.sockets[0].getsockname()[1]}"
        settings = {"value": (True, url, KEY)}
        client = BridgeClient(lambda: settings["value"], lambda: 8765)
        await client.start()
        try:
            await _until(lambda: relay.keys == [KEY])
            settings["value"] = (False, url, KEY)
            client.poke()
            await _until(lambda: relay.closed == [KEY])
            await _until(lambda: client.status()["state"] == "off")
        finally:
            await client.stop()
