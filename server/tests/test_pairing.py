from conftest import ADMIN, make_client

from asistente.pairing import (
    FAIL_WINDOW,
    MAX_FAILS,
    PairingStore,
    pair_link,
    pc_name,
    render_pair_page,
    safe_host,
)


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


# --- PairingStore -----------------------------------------------------------


def test_codigo_valido_y_desconocido():
    store = PairingStore()
    code, ttl = store.create()
    assert ttl == 600 and len(code) >= 20
    assert store.validate(code) is True
    assert store.validate("otro") is False


def test_el_codigo_caduca():
    clock = Clock()
    store = PairingStore(ttl=60, clock=clock)
    code, _ = store.create()
    clock.now += 59
    assert store.validate(code) is True
    clock.now += 2
    assert store.validate(code) is False


def test_bloqueo_tras_demasiados_fallos_y_se_libera():
    clock = Clock()
    store = PairingStore(clock=clock)
    for _ in range(MAX_FAILS):
        assert store.locked() is False
        store.validate("mal")
    assert store.locked() is True
    clock.now += FAIL_WINDOW + 1
    assert store.locked() is False


def test_codigos_distintos_cada_vez():
    store = PairingStore()
    assert store.create()[0] != store.create()[0]


# --- Utilidades -------------------------------------------------------------


def test_safe_host():
    assert safe_host("192.168.0.79:8765", "x") == "192.168.0.79"
    assert safe_host("mi-pc.local", "x") == "mi-pc.local"
    assert safe_host('evil"><script>:8765', "fallback") == "fallback"
    assert safe_host("", "fallback") == "fallback"


def test_pair_link_codifica_los_parametros():
    link = pair_link("10.0.0.2", 8765, "a b&c=d")
    assert link == "asistente://pair?host=10.0.0.2&port=8765&token=a+b%26c%3Dd"


def test_pair_link_incluye_nombre_e_id_si_los_hay():
    link = pair_link("10.0.0.2", 8765, "tok", "MI-PC", "ab12cd34")
    assert link == "asistente://pair?host=10.0.0.2&port=8765&token=tok&name=MI-PC&id=ab12cd34"
    assert "name" not in pair_link("10.0.0.2", 8765, "tok")  # los datos nuevos son opcionales


def test_pc_name_es_un_nombre_de_host_valido(monkeypatch):
    import socket

    monkeypatch.setattr(socket, "gethostname", lambda: "MI-PC")
    assert pc_name() == "MI-PC"
    monkeypatch.setattr(socket, "gethostname", lambda: 'raro"><x>')
    assert pc_name() == ""  # nada que no sea un nombre de red normal llega al enlace


def test_la_pagina_escapa_el_enlace():
    page = render_pair_page(link='asistente://pair?x="><script>alert(1)</script>', apk_mb=None)
    assert "<script>alert" not in page
    assert "No hay APK" in page


# --- Rutas ------------------------------------------------------------------


def make_apk(tmp_path, content=b"PK\x03\x04fake-apk"):
    apk = tmp_path / "asistente.apk"
    apk.write_bytes(content)
    return apk


def new_code(client):
    return client.post("/admin/pair", headers=ADMIN).json()


def test_panel_genera_codigo_y_qr(client):
    data = new_code(client)
    assert data["url"].startswith("http://") and "/pair/" in data["url"]
    assert data["qr"].startswith("data:image/svg+xml")
    assert data["expires_in"] == 600


def test_generar_codigo_solo_desde_el_panel(cfg, settings_file):
    with make_client(cfg, settings_file, remote=True) as remote:
        assert remote.post("/admin/pair", headers=ADMIN).status_code == 403


def test_movil_en_la_lan_abre_la_pagina_con_enlace_directo(cfg, settings_file, tmp_path):
    # La petición llega desde otro equipo de la red (el móvil), sin token ni cabeceras del panel.
    with make_client(cfg, settings_file, remote=True, apk_file=make_apk(tmp_path)) as phone:
        code, _ = phone.app.state.pairing.create()
        r = phone.get(f"/pair/{code}")
    assert r.status_code == 200
    assert "asistente://pair?host=127.0.0.1&amp;port=8765&amp;token=tok" in r.text
    assert "/download/asistente.apk" in r.text
    assert r.headers["cache-control"] == "no-store"
    assert r.headers["referrer-policy"] == "no-referrer"
    assert "default-src 'none'" in r.headers["content-security-policy"]


def test_codigo_incorrecto_no_revela_el_token(client):
    r = client.get("/pair/codigo-falso")
    assert r.status_code == 404
    assert "tok" not in r.text.replace("token", "")  # el token configurado es "tok"


def test_demasiados_intentos_bloquean_incluso_un_codigo_valido(client):
    code = new_code(client)["url"].rsplit("/", 1)[1]
    for _ in range(MAX_FAILS):
        client.get("/pair/mal")
    assert client.get(f"/pair/{code}").status_code == 429


# --- APK --------------------------------------------------------------------


def test_apk_no_disponible(client):
    assert client.get("/download/asistente.apk").status_code == 404
    apk = client.get("/admin/status").json()["apk"]
    assert apk["available"] is False and apk["drop_dir"].endswith("apk")


def test_apk_se_descarga_desde_la_lan_sin_token(cfg, settings_file, tmp_path):
    apk = make_apk(tmp_path, b"PK\x03\x04" + b"x" * 2048)
    with make_client(cfg, settings_file, remote=True, apk_file=apk) as phone:
        r = phone.get("/download/asistente.apk")
    assert r.status_code == 200
    assert r.headers["content-type"] == "application/vnd.android.package-archive"
    assert r.content == apk.read_bytes()
    assert "asistente.apk" in r.headers["content-disposition"]


def test_status_informa_del_apk(cfg, settings_file, tmp_path):
    with make_client(cfg, settings_file, apk_file=make_apk(tmp_path)) as c:
        info = c.get("/admin/status").json()["apk"]
    assert info["available"] is True and info["size_mb"] >= 0 and info["modified"] > 0


# --- Actualización de la app y canje del código del QR ------------------------


def write_meta(apk, code=2, name="0.2.0", sha=None):
    import hashlib
    import json

    sha = sha or hashlib.sha256(apk.read_bytes()).hexdigest()
    (apk.parent / "asistente.json").write_text(
        json.dumps({"versionCode": code, "versionName": name, "sha256": sha}), encoding="utf-8"
    )
    return sha


def test_version_del_apk_sin_token_desde_la_lan(cfg, settings_file, tmp_path):
    apk = make_apk(tmp_path)
    sha = write_meta(apk)
    with make_client(cfg, settings_file, remote=True, apk_file=apk) as phone:
        r = phone.get("/api/app/version")
    assert r.status_code == 200
    assert r.json() == {
        "available": True,
        "version_code": 2,
        "version_name": "0.2.0",
        "sha256": sha,
        "size": apk.stat().st_size,
    }
    assert r.headers["cache-control"] == "no-store"


def test_version_desconocida_si_el_apk_no_coincide_con_su_ficha(cfg, settings_file, tmp_path):
    apk = make_apk(tmp_path)
    write_meta(apk, sha="0" * 64)  # el APK se sustituyó a mano
    with make_client(cfg, settings_file, apk_file=apk) as c:
        data = c.get("/api/app/version").json()
    assert data["available"] is True and data["version_code"] is None and len(data["sha256"]) == 64


def test_version_sin_ficha_o_con_ficha_rota(cfg, settings_file, tmp_path):
    apk = make_apk(tmp_path)
    with make_client(cfg, settings_file, apk_file=apk) as c:
        assert c.get("/api/app/version").json()["version_code"] is None
    (tmp_path / "asistente.json").write_text("{no es json", encoding="utf-8")
    with make_client(cfg, settings_file, apk_file=apk) as c:
        assert c.get("/api/app/version").json()["version_code"] is None
    (tmp_path / "asistente.json").write_text('{"versionCode": true, "versionName": "x", "sha256": "y"}')
    with make_client(cfg, settings_file, apk_file=apk) as c:
        assert c.get("/api/app/version").json()["version_code"] is None


def test_version_sin_apk(client):
    assert client.get("/api/app/version").json() == {"available": False}


def test_status_incluye_la_version_del_apk(cfg, settings_file, tmp_path):
    apk = make_apk(tmp_path)
    write_meta(apk, code=7, name="1.2.3")
    with make_client(cfg, settings_file, apk_file=apk) as c:
        info = c.get("/admin/status").json()["apk"]
    assert info["version_code"] == 7 and info["version_name"] == "1.2.3"


def test_canje_del_codigo_entrega_los_datos_de_conexion(cfg, settings_file):
    with make_client(cfg, settings_file, remote=True) as phone:
        code, _ = phone.app.state.pairing.create()
        r = phone.get(f"/api/pair/{code}")
    assert r.status_code == 200
    body = r.json()
    assert (body["host"], body["port"], body["token"]) == ("127.0.0.1", 8765, "tok")
    assert body["id"] == cfg.server_id and len(body["id"]) >= 8  # con el nombre del equipo, para reconectar si cambia la IP
    assert body["name"] == pc_name()
    assert r.headers["cache-control"] == "no-store"


def test_canje_con_codigo_falso_no_revela_el_token(client):
    r = client.get("/api/pair/codigo-falso")
    assert r.status_code == 404
    assert "tok" not in r.text.replace("token", "")


def test_canje_tambien_se_bloquea_tras_muchos_fallos(client):
    code = new_code(client)["url"].rsplit("/", 1)[1]
    for _ in range(MAX_FAILS):
        client.get("/api/pair/mal")
    assert client.get(f"/api/pair/{code}").status_code == 429


# --- Emulador ---------------------------------------------------------------


def test_emulador_solo_local(cfg, settings_file):
    with make_client(cfg, settings_file) as local:
        r = local.get("/emulator")
        assert r.status_code == 200 and "default-src 'self'" in r.headers["content-security-policy"]
    with make_client(cfg, settings_file, remote=True) as remote:
        assert remote.get("/emulator").status_code == 403
