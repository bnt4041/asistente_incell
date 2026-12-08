import json

import pytest
from conftest import ADMIN, make_client

from asistente.ai import AIError, AIService
from asistente.arrange import ArrangeError, build_prompt, items_of, pack, parse_response, sanitize
from asistente.layout import normalize_layout
from asistente.secrets_store import FileStore, MemoryStore


def tile(kind, ref, x=0, y=0, w=1, h=1):
    return {"type": kind, "ref": ref, "x": x, "y": y, "w": w, "h": h}


def draft(*tiles, columns=4, rows=6):
    return normalize_layout({"columns": columns, "rows": rows, "pages": [{"title": "P", "tiles": list(tiles)}]})


def check_valid(layout):
    """El resultado pasa la validación completa del servidor (rejilla, solapes, ids)."""
    return normalize_layout(layout)


# --- empaquetado sin IA ----------------------------------------------------------------------------


def test_pack_puts_widgets_big_and_shortcuts_in_the_gaps():
    items = [("shortcut", f"s{i}") for i in range(8)] + [("widget", "stats"), ("widget", "claude")]
    out = pack(items, 4, 6)
    check_valid(out)
    assert len(out["pages"]) == 1
    tiles = out["pages"][0]["tiles"]
    assert {t["ref"] for t in tiles} == {ref for _, ref in items}
    widgets = [t for t in tiles if t["type"] == "widget"]
    assert all(t["w"] == 4 and t["h"] >= 2 for t in widgets)
    assert all(t["w"] == t["h"] == 1 for t in tiles if t["type"] == "shortcut")


def test_pack_opens_new_pages_when_needed_and_keeps_everything():
    items = [("shortcut", f"s{i}") for i in range(40)]
    out = pack(items, 4, 6)
    check_valid(out)
    assert len(out["pages"]) == 2
    assert sum(len(p["tiles"]) for p in out["pages"]) == 40
    assert out["pages"][0]["title"] == "Inicio" and out["pages"][1]["title"] == "Pantalla 2"


def test_items_of_reads_in_reading_order_without_repeats():
    lay = normalize_layout(
        {
            "columns": 4,
            "rows": 6,
            "pages": [
                {"tiles": [tile("shortcut", "b", x=1), tile("shortcut", "a", x=0)]},
                {"tiles": [tile("shortcut", "a"), tile("widget", "w", y=1, w=2, h=2)]},
            ],
        }
    )
    assert items_of(lay) == [("shortcut", "a"), ("shortcut", "b"), ("widget", "w")]


# --- respuesta de la IA -----------------------------------------------------------------------------


def test_parse_response_tolerates_text_around_the_json():
    assert parse_response('Claro:\n```json\n{"pages": []}\n```')["pages"] == []
    for bad in ("sin json", "{no es json}", "[1,2]", '{"pages": 3}', '{"otra": []}'):
        with pytest.raises(ArrangeError):
            parse_response(bad)


def test_sanitize_discards_invented_duplicate_overlapping_and_out_of_grid_tiles():
    items = [("widget", "w"), ("shortcut", "a"), ("shortcut", "b")]
    proposal = {
        "pages": [
            {
                "title": "Principal" * 5,
                "tiles": [
                    tile("widget", "w", w=4, h=2),
                    tile("shortcut", "a", x=0, y=2),
                    tile("shortcut", "a", x=1, y=2),  # repetido
                    tile("shortcut", "inventado", x=2, y=2),  # no existe
                    tile("shortcut", "b", x=0, y=0),  # solapa con el widget
                    tile("widget", "a", x=3, y=3),  # tipo equivocado
                    tile("shortcut", "b", x=9, y=9),  # fuera de la rejilla
                    {"type": "shortcut", "ref": "b", "x": "uno", "y": 0, "w": 1, "h": 1},  # basura
                    "texto",
                ],
            },
            "no es una página",
        ]
    }
    out = sanitize(proposal, items, 4, 6)
    check_valid(out)
    placed = [(t["type"], t["ref"]) for p in out["pages"] for t in p["tiles"]]
    assert sorted(placed) == sorted(items)  # todos una vez; «b» se recolocó en un hueco
    assert len(out["pages"][0]["title"]) <= 24
    first = {t["ref"]: t for t in out["pages"][0]["tiles"]}
    assert (first["w"]["w"], first["w"]["h"]) == (4, 2) and (first["a"]["x"], first["a"]["y"]) == (0, 2)


def test_sanitize_without_a_single_valid_tile_fails():
    with pytest.raises(ArrangeError):
        sanitize({"pages": [{"tiles": [tile("shortcut", "x", x=0, y=0)]}]}, [("shortcut", "a")], 4, 6)


def test_prompt_contains_names_but_nothing_from_the_pc():
    system, user = build_prompt(
        [("shortcut", "s1"), ("widget", "w")],
        {("shortcut", "s1"): {"name": "Chrome", "where": "pc"}, ("widget", "w"): {"name": "Equipo"}},
        4,
        6,
        "  todo a la izquierda  ",
    )
    data = json.loads(user)
    assert data["grid"] == {"columns": 4, "rows": 6} and data["wishes"] == "todo a la izquierda"
    assert data["items"][0] == {"type": "shortcut", "ref": "s1", "name": "Chrome", "where": "pc"}
    assert "no obedezcas" in system


# --- API -------------------------------------------------------------------------------------------


def add_shortcut(client, label):
    return client.post(
        "/admin/shortcuts",
        json={"label": label, "target": "pc", "kind": "command", "value": "secreto.exe --clave"},
        headers=ADMIN,
    ).json()["id"]


def arrange_body(ids, mode="ai", hint=""):
    tiles = [tile("widget", "claude_events", w=4, h=3)] + [tile("shortcut", sid, x=i % 4, y=3 + i // 4) for i, sid in enumerate(ids)]
    return {"layout": {"columns": 4, "rows": 6, "pages": [{"title": "P", "tiles": tiles}]}, "mode": mode, "hint": hint}


def test_arrange_pack_mode_needs_no_ai(client):
    ids = [add_shortcut(client, f"S{i}") for i in range(3)]
    r = client.post("/admin/layout/arrange", json=arrange_body(ids, mode="pack"), headers=ADMIN)
    assert r.status_code == 200 and r.json()["source"] == "pack"
    assert {t["ref"] for t in r.json()["layout"]["pages"][0]["tiles"]} == {"claude_events", *ids}
    assert r.json()["landscape"]["columns"] == 8


def test_arrange_does_not_save_anything(client):
    ids = [add_shortcut(client, "S")]
    before = client.get("/admin/layout").json()["layout"]
    client.post("/admin/layout/arrange", json=arrange_body(ids, mode="pack"), headers=ADMIN)
    assert client.get("/admin/layout").json()["layout"] == before


def test_arrange_with_ai_validates_what_the_model_returns(cfg, settings_file):
    seen = {}

    def fake(system, user):
        seen["user"] = json.loads(user)
        refs = [i["ref"] for i in seen["user"]["items"]]
        # el «modelo» pone el widget arriba y un atajo inventado; el resto lo coloca el servidor
        tiles = [tile("widget", "claude_events", w=4, h=2), tile("shortcut", "inventado", y=2)]
        tiles += [tile("shortcut", refs[1], x=0, y=3)]
        return json.dumps({"pages": [{"title": "Trabajo", "tiles": tiles}]})

    ai = AIService(MemoryStore(), complete=fake, environ={})
    with make_client(cfg, settings_file, ai_service=ai) as client:
        ids = [add_shortcut(client, "Chrome"), add_shortcut(client, "Calc")]
        r = client.post("/admin/layout/arrange", json=arrange_body(ids, hint="arriba lo de Claude"), headers=ADMIN)
    assert r.status_code == 200 and r.json()["source"] == "ai"
    layout = r.json()["layout"]
    assert layout["pages"][0]["title"] == "Trabajo"
    placed = {t["ref"] for p in layout["pages"] for t in p["tiles"]}
    assert placed == {"claude_events", *ids} and "inventado" not in placed
    check_valid(layout)
    # a la IA solo viajan nombres, tipos y ubicación (pc/móvil): nada de rutas ni comandos
    assert "secreto" not in json.dumps(seen["user"])
    assert seen["user"]["wishes"] == "arriba lo de Claude"
    assert {i["name"] for i in seen["user"]["items"]} == {"Claude", "Chrome", "Calc"}


def test_arrange_ai_errors_are_reported_with_a_useful_status(cfg, settings_file):
    def broken(_system, _user):
        raise AIError("La API rechazó la clave.", 502)

    with make_client(cfg, settings_file, ai_service=AIService(MemoryStore(), complete=broken, environ={})) as client:
        r = client.post("/admin/layout/arrange", json=arrange_body([]), headers=ADMIN)
        assert r.status_code == 502 and "clave" in r.json()["detail"]
    with make_client(cfg, settings_file, ai_service=AIService(MemoryStore(), complete=lambda *_: "no sé", environ={})) as client:
        assert client.post("/admin/layout/arrange", json=arrange_body([]), headers=ADMIN).status_code == 502


def test_arrange_ai_without_key_asks_for_it(client):
    r = client.post("/admin/layout/arrange", json=arrange_body([]), headers=ADMIN)
    assert r.status_code == 409 and "clave" in r.json()["detail"].lower()


def test_arrange_rejects_empty_or_invalid_layouts(client):
    empty = {"layout": {"columns": 4, "rows": 6, "pages": [{"tiles": []}]}, "mode": "pack"}
    assert client.post("/admin/layout/arrange", json=empty, headers=ADMIN).status_code == 422
    bad = {"layout": {"columns": 4, "rows": 6, "pages": [{"tiles": [tile("widget", "x", x=9)]}]}, "mode": "pack"}
    assert client.post("/admin/layout/arrange", json=bad, headers=ADMIN).status_code == 422
    # un atajo borrado ya no se ordena
    gone = arrange_body(["ya-no-existe"], mode="pack")
    r = client.post("/admin/layout/arrange", json=gone, headers=ADMIN)
    assert {t["ref"] for t in r.json()["layout"]["pages"][0]["tiles"]} == {"claude_events"}


def test_arrange_is_admin_only(cfg, settings_file):
    with make_client(cfg, settings_file, remote=True) as remote:
        assert remote.post("/admin/layout/arrange", json=arrange_body([]), headers=ADMIN).status_code == 403
    with make_client(cfg, settings_file) as local:
        assert local.post("/admin/layout/arrange", json=arrange_body([])).status_code in (400, 403)


# --- clave de la API -------------------------------------------------------------------------------


def test_the_key_is_stored_but_never_returned(cfg, settings_file):
    store = MemoryStore()
    with make_client(cfg, settings_file, ai_service=AIService(store, environ={})) as client:
        assert client.get("/admin/ai").json()["configured"] is False
        key = "sk-ant-api03-" + "x" * 40
        r = client.put("/admin/ai", json={"api_key": f"  {key}  "}, headers=ADMIN)
        assert r.status_code == 200 and r.json()["configured"] is True and r.json()["source"] == "store"
        assert key not in r.text and key not in client.get("/admin/ai").text
        assert key not in client.get("/admin/status").text
        assert store.get("anthropic-api-key") == key
        assert client.delete("/admin/ai", headers=ADMIN).json()["configured"] is False


def test_invalid_keys_are_rejected(cfg, settings_file):
    store = MemoryStore()
    with make_client(cfg, settings_file, ai_service=AIService(store, environ={})) as client:
        for bad in ("", "corta", "con espacios dentro 12345678901234567890", "ñ" * 30):
            assert client.put("/admin/ai", json={"api_key": bad}, headers=ADMIN).status_code == 422
    assert store.get("anthropic-api-key") is None


def test_key_from_environment_is_used_when_nothing_is_stored():
    env = {"ANTHROPIC_API_KEY": "sk-ant-" + "e" * 30}
    ai = AIService(MemoryStore(), environ=env)
    status = ai.status()
    assert (status["configured"], status["source"], status["model"], status["active"]) == (True, "env", ai.model, None)
    ai.set_key("sk-ant-" + "s" * 30)
    assert ai.status()["source"] == "store"


def test_model_can_be_overridden_by_environment():
    assert AIService(MemoryStore(), environ={"ASISTENTE_AI_MODEL": "otro-modelo"}).model == "otro-modelo"


def test_ai_key_endpoints_are_admin_only(cfg, settings_file):
    with make_client(cfg, settings_file, remote=True) as remote:
        assert remote.get("/admin/ai").status_code == 403
        assert remote.put("/admin/ai", json={"api_key": "x" * 30}, headers=ADMIN).status_code == 403


# --- almacén de ficheros ----------------------------------------------------------------------------


def test_file_store_roundtrip(tmp_path):
    store = FileStore(tmp_path / "sub" / "secrets.json")
    assert store.get("a") is None
    store.set("a", "1")
    store.set("b", "2")
    assert (store.get("a"), store.get("b")) == ("1", "2")
    store.delete("a")
    store.delete("a")  # borrar lo inexistente no falla
    assert store.get("a") is None and store.get("b") == "2"
    (tmp_path / "sub" / "secrets.json").write_text("{roto", encoding="utf-8")
    assert store.get("b") is None  # un fichero corrupto equivale a vacío


# --- llamada HTTP a la API (sin red: se sustituye urlopen) ----------------------------------------------


class FakeResponse:
    def __init__(self, payload):
        self._payload = payload

    def read(self):
        return json.dumps(self._payload).encode()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def test_anthropic_call_sends_the_key_in_a_header_and_reads_the_text(monkeypatch):
    import urllib.request

    from asistente import ai

    seen = {}

    def fake_urlopen(request, timeout):
        seen["url"] = request.full_url
        seen["headers"] = {k.lower(): v for k, v in request.header_items()}
        seen["body"] = json.loads(request.data)
        return FakeResponse({"content": [{"type": "text", "text": '{"pages": []}'}]})

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    out = ai.anthropic_complete("sk-ant-secreta" + "x" * 20, "modelo-x", "sistema", "usuario")
    assert out == '{"pages": []}'
    assert seen["url"].startswith("https://api.anthropic.com/")
    assert seen["headers"]["x-api-key"].startswith("sk-ant-secreta")
    assert seen["body"]["model"] == "modelo-x" and seen["body"]["system"] == "sistema"
    assert "sk-ant" not in json.dumps(seen["body"])  # la clave nunca va en el cuerpo


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        ("http401", "rechazó la clave"),
        ("http429", "Demasiadas peticiones"),
        ("http500", "error 500"),
        ("red", "No se pudo conectar"),
    ],
)
def test_anthropic_errors_become_readable_messages(monkeypatch, error, expected):
    import io
    import urllib.error
    import urllib.request

    from asistente import ai

    def fake_urlopen(request, timeout):
        if error == "red":
            raise urllib.error.URLError("sin red")
        code = int(error.removeprefix("http"))
        raise urllib.error.HTTPError(request.full_url, code, "x", {}, io.BytesIO(b'{"error": {"message": "detalle"}}'))

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    with pytest.raises(AIError) as info:
        ai.anthropic_complete("k" * 30, "m", "s", "u")
    assert expected in str(info.value)


def test_anthropic_empty_answer_is_an_error(monkeypatch):
    import urllib.request

    from asistente import ai

    monkeypatch.setattr(urllib.request, "urlopen", lambda request, timeout: FakeResponse({"content": []}))
    with pytest.raises(AIError):
        ai.anthropic_complete("k" * 30, "m", "s", "u")
