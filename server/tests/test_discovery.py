"""Anuncio mDNS del servidor: IP cambiante, datos publicados y fallos tolerados."""

import asyncio
import socket

from asistente import discovery
from asistente.config import Config, load_config, save_config
from asistente.discovery import SERVICE_TYPE, Advertiser, service_name


class FakeZeroconf:
    def __init__(self):
        self.registered, self.updated, self.unregistered, self.closed = [], [], [], False

    async def async_register_service(self, info):
        self.registered.append(info)

    async def async_update_service(self, info):
        self.updated.append(info)

    async def async_unregister_service(self, info):
        self.unregistered.append(info)

    async def async_close(self):
        self.closed = True


def test_service_name_es_unico_por_servidor_y_valido():
    assert service_name("ab12cd34ef56") == f"Asistente-ab12cd34.{SERVICE_TYPE}"
    assert service_name("../raro!") == f"Asistente-raro.{SERVICE_TYPE}"
    assert service_name("") == f"Asistente-pc.{SERVICE_TYPE}"


async def test_publica_el_puerto_la_ip_y_el_id_sin_el_token():
    zc = FakeZeroconf()
    ad = Advertiser(8765, "ab12cd34ef56", "MI-PC", address=lambda: "192.168.0.79", zeroconf_factory=lambda: zc)
    assert await ad.start() is True
    (info,) = zc.registered
    assert info.port == 8765 and info.type == SERVICE_TYPE and info.name == service_name("ab12cd34ef56")
    assert info.addresses == [socket.inet_aton("192.168.0.79")]
    assert info.decoded_properties == {"id": "ab12cd34ef56", "name": "MI-PC", "v": "1"}
    assert "tok" not in str(info.properties).replace("token", "")  # el anuncio es público: nada de secretos
    await ad.stop()
    assert zc.unregistered == [info] and zc.closed


async def test_si_cambia_la_ip_se_actualiza_el_anuncio():
    zc = FakeZeroconf()
    current = ["192.168.0.79"]
    ad = Advertiser(8765, "ab12cd34", "MI-PC", address=lambda: current[0], zeroconf_factory=lambda: zc, refresh=0.02)
    await ad.start()
    await asyncio.sleep(0.1)
    assert zc.updated == []  # misma IP: no se toca
    current[0] = "192.168.0.123"
    for _ in range(100):
        if zc.updated:
            break
        await asyncio.sleep(0.02)
    assert zc.updated and zc.updated[-1].addresses == [socket.inet_aton("192.168.0.123")]
    current[0] = None  # sin red un momento: se conserva el anuncio anterior
    await asyncio.sleep(0.1)
    assert len(zc.updated) == 1
    await ad.stop()


async def test_sin_red_o_con_fallos_no_lanza_nada():
    zc = FakeZeroconf()
    ad = Advertiser(8765, "ab12cd34", "MI-PC", address=lambda: None, zeroconf_factory=lambda: zc)
    assert await ad.start() is True and zc.registered == []  # sin IP aún: espera a tenerla
    await ad.stop()

    def boom():
        raise OSError("sin multicast")

    broken = Advertiser(8765, "ab12cd34", "MI-PC", address=lambda: "10.0.0.2", zeroconf_factory=boom)
    assert await broken.start() is False
    await broken.stop()  # parar algo que no arrancó tampoco falla


def test_lan_address_ignora_la_red_local_de_la_propia_maquina(monkeypatch):
    class Sock:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def connect(self, addr):
            pass

        def getsockname(self):
            return ("127.0.0.1", 0)

    monkeypatch.setattr(discovery.socket, "socket", lambda *a, **k: Sock())
    assert discovery.lan_address() is None


def test_el_id_del_servidor_se_crea_una_vez_y_se_conserva(tmp_path):
    path = tmp_path / "config.json"
    first = load_config(path)
    assert len(first.server_id) == 16
    assert load_config(path).server_id == first.server_id  # estable entre arranques
    old = tmp_path / "vieja.json"
    save_config(Config(path=old), old)
    import json

    data = json.loads(old.read_text())
    del data["server_id"]  # una configuración anterior a esta versión
    old.write_text(json.dumps(data))
    migrated = load_config(old)
    assert len(migrated.server_id) == 16
