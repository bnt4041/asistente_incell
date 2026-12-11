import pytest

from asistente import keys
from asistente.apps import AppsCache, find_app
from asistente.shortcuts import Runner, ShortcutError, ShortcutStore, catalog, normalize, public_view
from conftest import ADMIN, make_client

APPS = [
    {"name": "Google Chrome", "id": "Chrome"},
    {"name": "Claude", "id": "Claude_x!Claude"},
    {"name": "Outlook (new)", "id": "Outlook.new"},
    {"name": "Outlook (classic)", "id": "Outlook.classic"},
    {"name": "Calculadora", "id": "Calc"},
]


class Recorder:
    """Sustituye las acciones del sistema: nada se lanza ni se pulsa de verdad."""

    def __init__(self):
        self.calls = []

    def runner(self):
        return Runner(
            popen=lambda argv, **kw: self.calls.append(("popen", argv)),
            startfile=lambda v: self.calls.append(("startfile", v)),
            open_url=lambda v: self.calls.append(("open_url", v)),
            send_keys=lambda v: self.calls.append(("keys", v)),
        )


def pc(kind, value, **extra):
    return {"label": "X", "target": "pc", "kind": kind, "value": value, **extra}


# --- teclas ---------------------------------------------------------------------------------


def test_parse_combo_orders_modifiers_first():
    assert keys.parse_combo("T+Ctrl+Shift") == [0x11, 0x10, ord("T")]
    assert keys.parse_combo("win+d") == [0x5B, ord("D")]
    assert keys.parse_combo("playpause") == [0xB3]


@pytest.mark.parametrize("bad", ["", "ctrl+", "ctrl+ctrl+a", "a+b", "ctrl+banana", "ctrl+alt"])
def test_parse_combo_rejects(bad):
    with pytest.raises(keys.KeyComboError):
        keys.parse_combo(bad)


def test_send_combo_presses_then_releases_in_reverse():
    events = []

    class FakeUser32:
        def keybd_event(self, vk, scan, flags, extra):
            events.append((vk, flags & keys.KEYEVENTF_KEYUP != 0))

    keys.send_combo("ctrl+shift+t", user32=FakeUser32())
    assert events == [
        (0x11, False), (0x10, False), (ord("T"), False),
        (ord("T"), True), (0x10, True), (0x11, True),
    ]


# --- validación -----------------------------------------------------------------------------


def test_normalize_cleans_and_lowercases_keys():
    out = normalize(pc("keys", " Ctrl + Shift+T ", icon="⌨️", color="#AABBCC"))
    assert out["value"] == "ctrl+shift+t"
    assert out["color"] == "#aabbcc"


@pytest.mark.parametrize(
    "data",
    [
        {"label": "", "target": "pc", "kind": "keys", "value": "f1"},
        {"label": "x", "target": "tv", "kind": "keys", "value": "f1"},
        {"label": "x", "target": "phone", "kind": "keys", "value": "f1"},
        {"label": "x", "target": "pc", "kind": "keys", "value": "ctrl+nope"},
        {"label": "x", "target": "pc", "kind": "url", "value": "file:///c:/windows/system32/calc.exe"},
        {"label": "x", "target": "pc", "kind": "url", "value": "javascript:alert(1)"},
        {"label": "x", "target": "phone", "kind": "app", "value": "no es un paquete"},
        {"label": "x", "target": "pc", "kind": "app", "value": ""},
        {"label": "x" * 41, "target": "pc", "kind": "app", "value": "a"},
        {"label": "x", "target": "pc", "kind": "app", "value": "a\nb"},
        {"label": "x", "target": "pc", "kind": "app", "value": "a", "color": "rojo"},
    ],
)
def test_normalize_rejects(data):
    with pytest.raises(ShortcutError):
        normalize(data)


def test_public_view_hides_pc_details():
    store = ShortcutStore()
    secret = store.create(pc("command", r"C:\tools\borrar.bat --todo"))
    phone = store.create({"label": "Maps", "target": "phone", "kind": "app", "value": "com.google.android.apps.maps"})
    view = public_view(secret)
    assert "value" not in view and "borrar" not in str(view)
    assert public_view(phone)["value"] == "com.google.android.apps.maps"


# --- almacén --------------------------------------------------------------------------------


def test_store_persists_and_survives_garbage(tmp_path):
    path = tmp_path / "shortcuts.json"
    store = ShortcutStore(path)
    item = store.create(pc("url", "https://claude.ai"))
    store.update(item["id"], pc("url", "https://example.com", label="Otro"))
    assert [s["label"] for s in ShortcutStore(path).list()] == ["Otro"]

    path.write_text('{"shortcuts": [{"label": "roto"}, {"label": "ok", "target": "pc", "kind": "keys", "value": "f5"}]}')
    assert [s["label"] for s in ShortcutStore(path).list()] == ["ok"]
    path.write_text("no es json")
    assert ShortcutStore(path).list() == []


def test_store_delete_and_unknown():
    store = ShortcutStore()
    item = store.create(pc("keys", "f5"))
    assert store.delete(item["id"]) is True
    assert store.delete(item["id"]) is False
    with pytest.raises(KeyError):
        store.update("nada", pc("keys", "f5"))


# --- ejecución ------------------------------------------------------------------------------


def test_runner_dispatch():
    rec = Recorder()
    run = rec.runner().run
    run({"target": "pc", "kind": "keys", "value": "win+d"})
    run({"target": "pc", "kind": "app", "value": "Chrome"})
    run({"target": "pc", "kind": "app", "value": r"C:\Apps\x.exe"})
    run({"target": "pc", "kind": "command", "value": r'"C:\Program Files\x\x.exe" --flag 1'})
    kinds = [c[0] for c in rec.calls]
    assert kinds[0] == "keys"
    assert rec.calls[1] == ("startfile", "shell:AppsFolder\\Chrome")
    assert rec.calls[2] == ("startfile", r"C:\Apps\x.exe")
    assert rec.calls[3][1] == [r"C:\Program Files\x\x.exe", "--flag", "1"]


def test_runner_refuses_phone_shortcuts():
    with pytest.raises(ShortcutError):
        Recorder().runner().run({"target": "phone", "kind": "app", "value": "com.x.y"})


# --- catálogo y apps ------------------------------------------------------------------------


def test_catalog_resolves_installed_apps_only():
    entries = {c["key"]: c for c in catalog(APPS)}
    assert entries["chrome"]["available"] and entries["chrome"]["value"] == "Chrome"
    assert entries["outlook"]["value"] == "Outlook.new"  # se prefiere la nueva
    assert not entries["firefox"]["available"]
    assert entries["keys-desktop"]["value"] == "win+d"
    assert entries["phone-maps"]["target"] == "phone"


def test_every_catalog_entry_is_valid():
    for entry in catalog(APPS):
        if entry["available"]:
            normalize({k: entry[k] for k in ("label", "icon", "target", "kind", "value")})


def test_find_app_prefers_earlier_pattern():
    assert find_app(APPS, [r"^Outlook \(classic\)$", r"^Outlook"])["id"] == "Outlook.classic"
    assert find_app(APPS, [r"^Nada$"]) is None


def test_apps_cache_loads_once():
    calls = []
    cache = AppsCache(lambda: calls.append(1) or APPS, ttl=60)
    cache.get(); cache.get()
    assert len(calls) == 1
    cache.get(refresh=True)
    assert len(calls) == 2


# --- API del panel y plugin -----------------------------------------------------------------


@pytest.fixture
def rec():
    return Recorder()


@pytest.fixture
def admin_client(cfg, settings_file, rec):
    from asistente.app import create_app
    from asistente.secrets_store import MemoryStore
    from asistente.plugins.claude_events import ClaudeEvents
    from starlette.testclient import TestClient

    app = create_app(
        cfg, plugins=[ClaudeEvents()], claude_settings_file=settings_file,
        apk_file=settings_file.parent / "no.apk", runner=rec.runner(), apps_cache=AppsCache(lambda: APPS),
        secret_store=MemoryStore(),  # nunca las credenciales reales
    )
    with TestClient(app, base_url="http://127.0.0.1:8765", client=("127.0.0.1", 50000)) as c:
        yield c


def body(**kw):
    return {"label": "Chrome", "target": "pc", "kind": "app", "value": "Chrome", "icon": "🌐", **kw}


def test_api_crud(admin_client):
    c = admin_client
    created = c.post("/admin/shortcuts", json=body(), headers=ADMIN)
    assert created.status_code == 200
    sid = created.json()["id"]
    assert c.get("/admin/shortcuts").json()["shortcuts"][0]["id"] == sid
    assert c.put(f"/admin/shortcuts/{sid}", json=body(label="Nuevo"), headers=ADMIN).json()["label"] == "Nuevo"
    assert c.delete(f"/admin/shortcuts/{sid}", headers=ADMIN).status_code == 200
    assert c.delete(f"/admin/shortcuts/{sid}", headers=ADMIN).status_code == 404


def test_api_rejects_invalid_and_needs_admin_header(admin_client):
    c = admin_client
    r = c.post("/admin/shortcuts", json=body(kind="keys", value="ctrl+nope"), headers=ADMIN)
    assert r.status_code == 422 and "Tecla desconocida" in r.json()["detail"]
    assert c.post("/admin/shortcuts", json=body()).status_code in (400, 403)


def test_api_run_calls_runner(admin_client, rec):
    sid = admin_client.post("/admin/shortcuts", json=body(kind="keys", value="win+d"), headers=ADMIN).json()["id"]
    assert admin_client.post(f"/admin/shortcuts/{sid}/run", headers=ADMIN).status_code == 200
    assert rec.calls == [("keys", "win+d")]
    phone = admin_client.post(
        "/admin/shortcuts", json=body(target="phone", value="com.android.chrome"), headers=ADMIN
    ).json()["id"]
    assert admin_client.post(f"/admin/shortcuts/{phone}/run", headers=ADMIN).status_code == 409


def test_api_presets(admin_client):
    c = admin_client
    cat = c.get("/admin/shortcuts/catalog").json()["catalog"]
    assert any(e["key"] == "chrome" and e["available"] and not e["added"] for e in cat)
    r = c.post("/admin/shortcuts/presets", json={"keys": ["chrome", "firefox", "keys-lock", "nope"]}, headers=ADMIN)
    assert [a["label"] for a in r.json()["added"]] == ["Chrome", "Bloquear PC"]
    assert r.json()["skipped"] == ["firefox", "nope"]
    again = c.post("/admin/shortcuts/presets", json={"keys": ["chrome"]}, headers=ADMIN).json()
    assert again["added"] == [] and again["skipped"] == ["chrome"]
    assert any(e["key"] == "chrome" and e["added"] for e in c.get("/admin/shortcuts/catalog").json()["catalog"])


def test_phone_runs_pc_shortcut_by_id_only(admin_client, rec):
    sid = admin_client.post("/admin/shortcuts", json=body(kind="keys", value="win+d"), headers=ADMIN).json()["id"]
    phone = admin_client.post(
        "/admin/shortcuts", json=body(target="phone", value="com.android.chrome"), headers=ADMIN
    ).json()["id"]
    with admin_client.websocket_connect("/ws") as ws:
        ws.send_json({"t": "hello", "protocol": 1, "token": "tok", "device": {"name": "t"}})
        ws.receive_json()  # welcome
        ws.send_json({"t": "action", "widget": "shortcuts", "action": "run", "payload": {"id": phone}})  # móvil: ignorado
        ws.send_json({"t": "action", "widget": "shortcuts", "action": "run", "payload": {"id": "inventado"}})
        ws.send_json({"t": "action", "widget": "shortcuts", "action": "run",
                      "payload": {"id": sid, "kind": "command", "value": "calc.exe"}})  # el contenido se ignora
        ws.send_json({"t": "ping"})
        while ws.receive_json()["t"] != "pong":
            pass
    assert rec.calls == [("keys", "win+d")]


def test_rate_limit(admin_client, rec):
    sid = admin_client.post("/admin/shortcuts", json=body(kind="keys", value="f5"), headers=ADMIN).json()["id"]
    with admin_client.websocket_connect("/ws") as ws:
        ws.send_json({"t": "hello", "protocol": 1, "token": "tok", "device": {"name": "t"}})
        ws.receive_json()
        for _ in range(25):
            ws.send_json({"t": "action", "widget": "shortcuts", "action": "run", "payload": {"id": sid}})
        ws.send_json({"t": "ping"})
        while ws.receive_json()["t"] != "pong":
            pass
    assert len(rec.calls) == 10


def test_disabling_plugin_blocks_phone_runs(admin_client, rec):
    sid = admin_client.post("/admin/shortcuts", json=body(kind="keys", value="f5"), headers=ADMIN).json()["id"]
    admin_client.post("/admin/plugins/shortcuts", json={"enabled": False}, headers=ADMIN)
    with admin_client.websocket_connect("/ws") as ws:
        ws.send_json({"t": "hello", "protocol": 1, "token": "tok", "device": {"name": "t"}})
        ws.receive_json()
        ws.send_json({"t": "action", "widget": "shortcuts", "action": "run", "payload": {"id": sid}})
        ws.send_json({"t": "ping"})
        while ws.receive_json()["t"] != "pong":
            pass
    assert rec.calls == []
