import pytest

from asistente.apps import AppsCache
from asistente.layout import LayoutError, LayoutStore, auto_landscape, default_layout, normalize_layout, prune
from conftest import ADMIN, make_client


def tile(ref="a", x=0, y=0, w=1, h=1, type="shortcut", **kw):
    return {"type": type, "ref": ref, "x": x, "y": y, "w": w, "h": h, **kw}


def layout(*tiles, columns=4, rows=6, pages=None):
    return {"columns": columns, "rows": rows, "pages": pages or [{"title": "P", "tiles": list(tiles)}]}


def test_default_layout_is_valid():
    assert normalize_layout(default_layout()) == default_layout()


def test_normalize_fills_ids_and_titles():
    out = normalize_layout(layout(tile("a"), tile("b", x=1), pages=None))
    ids = [t["id"] for t in out["pages"][0]["tiles"]]
    assert len(set(ids)) == 2 and out["pages"][0]["id"]
    out = normalize_layout({"pages": [{"tiles": []}, {"title": "  ", "tiles": []}]})
    assert [p["title"] for p in out["pages"]] == ["Pantalla 1", "Pantalla 2"]
    assert out["columns"] == 4 and out["rows"] == 6


def test_duplicate_ids_are_regenerated():
    out = normalize_layout(layout(tile("a", id="x"), tile("b", x=1, id="x")))
    t = out["pages"][0]["tiles"]
    assert t[0]["id"] == "x" and t[1]["id"] != "x"


@pytest.mark.parametrize(
    "data",
    [
        "texto",
        {"pages": []},
        {"pages": "x"},
        layout(tile(x=4)),  # fuera de la rejilla
        layout(tile(w=5)),
        layout(tile(y=5, h=2)),
        layout(tile(w=0)),
        layout(tile(x=-1)),
        layout(tile(x=0.5)),
        layout(tile(x=True)),
        layout(tile("a", w=2), tile("b", x=1)),  # solape
        layout(tile(type="otro")),
        layout(tile(ref="")),
        layout(columns=1),
        layout(columns=9),
        layout(rows=2),
        {"pages": [{"tiles": []}] * 9},
        {"pages": [{"tiles": "x"}]},
        {"pages": [{"tiles": [5]}]},
    ],
)
def test_normalize_rejects(data):
    with pytest.raises(LayoutError):
        normalize_layout(data)


def test_same_cells_on_different_pages_is_fine():
    pages = [{"title": "1", "tiles": [tile("a")]}, {"title": "2", "tiles": [tile("b")]}]
    assert len(normalize_layout(layout(pages=pages))["pages"]) == 2


def test_prune_drops_missing_shortcuts_but_keeps_widgets():
    lay = normalize_layout(layout(tile("keep"), tile("gone", x=1), tile("system_stats", x=2, type="widget")))
    out = prune(lay, ["keep"])
    assert [t["ref"] for t in out["pages"][0]["tiles"]] == ["keep", "system_stats"]
    assert len(lay["pages"][0]["tiles"]) == 3  # no modifica el original


def test_store_persists_and_recovers(tmp_path):
    path = tmp_path / "layout.json"
    store = LayoutStore(path)
    assert store.get() == default_layout()
    store.set(layout(tile("a")))
    assert LayoutStore(path).get()["pages"][0]["tiles"][0]["ref"] == "a"
    path.write_text("{roto")
    assert LayoutStore(path).get() == default_layout()
    path.write_text('{"pages": [{"tiles": [{"type": "shortcut", "ref": "a", "x": 9, "y": 0, "w": 1, "h": 1}]}]}')
    assert LayoutStore(path).get() == default_layout()


def test_failed_set_keeps_previous(tmp_path):
    store = LayoutStore(tmp_path / "l.json")
    store.set(layout(tile("a")))
    with pytest.raises(LayoutError):
        store.set(layout(tile(x=9)))
    assert store.get()["pages"][0]["tiles"][0]["ref"] == "a"


# --- API y protocolo ------------------------------------------------------------------------


def hello(ws, features=("layout",)):
    ws.send_json(
        {"t": "hello", "protocol": 1, "token": "tok", "device": {"name": "t"}, "features": list(features)}
    )
    return ws.receive_json()


def recv(ws, kind):
    """Siguiente mensaje del tipo pedido (se saltan los estados de widgets)."""
    while True:
        msg = ws.receive_json()
        if msg["t"] == kind:
            return msg


def test_clients_without_layout_feature_do_not_get_it(client):
    with client.websocket_connect("/ws") as old:
        assert hello(old, features=())["t"] == "welcome"
        with client.websocket_connect("/ws") as new:
            assert hello(new)["t"] == "welcome"
            recv(new, "layout")
            client.put("/admin/layout", json=layout(tile("a")), headers=ADMIN)
            recv(new, "layout")
        old.send_json({"t": "ping"})
        seen = []
        while (msg := old.receive_json())["t"] != "pong":
            seen.append(msg["t"])
        assert "layout" not in seen


def test_layout_api_roundtrip(client):
    data = client.get("/admin/layout").json()
    assert data["layout"] == default_layout()
    assert [w["id"] for w in data["widgets"]] == ["claude_events"]  # el plugin sin tarjeta no se ofrece
    r = client.put("/admin/layout", json=layout(tile("a")), headers=ADMIN)
    assert r.status_code == 200
    assert client.get("/admin/layout").json()["layout"]["pages"][0]["tiles"][0]["ref"] == "a"
    bad = client.put("/admin/layout", json=layout(tile(x=9)), headers=ADMIN)
    assert bad.status_code == 422 and "rejilla" in bad.json()["detail"]
    assert client.put("/admin/layout", json=layout(tile("a"))).status_code in (400, 403)
    assert client.post("/admin/layout/reset", headers=ADMIN).json()["layout"] == default_layout()


def test_layout_api_is_loopback_only(cfg, settings_file):
    with make_client(cfg, settings_file, remote=True) as remote:
        assert remote.get("/admin/layout").status_code == 403
        assert remote.put("/admin/layout", json=layout(tile("a")), headers=ADMIN).status_code == 403


def test_layout_sent_on_connect_and_on_change(client):
    sid = client.post(
        "/admin/shortcuts",
        json={"label": "Maps", "target": "phone", "kind": "app", "value": "com.google.android.apps.maps"},
        headers=ADMIN,
    ).json()["id"]
    pc = client.post(
        "/admin/shortcuts",
        json={"label": "Sec", "target": "pc", "kind": "command", "value": "secreto.exe"},
        headers=ADMIN,
    ).json()["id"]
    unused = client.post(
        "/admin/shortcuts", json={"label": "U", "target": "pc", "kind": "keys", "value": "f5"}, headers=ADMIN
    ).json()["id"]
    client.put("/admin/layout", json=layout(tile(sid), tile(pc, x=1)), headers=ADMIN)

    with client.websocket_connect("/ws") as ws:
        assert hello(ws)["t"] == "welcome"
        msg = recv(ws, "layout")
        assert [s["id"] for s in msg["shortcuts"]] == [sid, pc]  # solo los usados
        assert "secreto" not in str(msg)  # nada del PC sale hacia el móvil
        assert msg["shortcuts"][0]["value"] == "com.google.android.apps.maps"

        client.put("/admin/layout", json=layout(tile(sid), tile(unused, x=1)), headers=ADMIN)
        update = recv(ws, "layout")
        assert [s["id"] for s in update["shortcuts"]] == [sid, unused]

        client.delete(f"/admin/shortcuts/{sid}", headers=ADMIN)
        after = recv(ws, "layout")
        assert [t["ref"] for t in after["layout"]["pages"][0]["tiles"]] == [unused]
        assert [s["id"] for s in after["shortcuts"]] == [unused]


# --- horizontal automático ---------------------------------------------------------------------


def stored_layout(*tiles_, pages=None):
    return normalize_layout(layout(*tiles_, pages=pages))


def test_landscape_input_is_ignored_when_saving():
    wide = {**layout(tile("a")), "landscape": {"columns": 8, "rows": 4, "pages": [{"tiles": [tile("zzz")]}]}}
    assert "landscape" not in normalize_layout(wide)
    assert "landscape" not in default_layout()


def test_landscape_keeps_the_same_pages_and_tiles():
    lay = stored_layout(
        tile("w", type="widget", w=4, h=2),
        tile("s", x=0, y=2),
        pages=[
            {"id": "a", "title": "Uno", "tiles": [tile("w", type="widget", w=4, h=2), tile("s", y=2)]},
            {"id": "b", "title": "Dos", "tiles": [tile("t")]},
        ],
    )
    wide = auto_landscape(lay)
    assert [(p["id"], p["title"]) for p in wide["pages"]] == [("a", "Uno"), ("b", "Dos")]
    for src, dst in zip(lay["pages"], wide["pages"], strict=True):
        assert sorted((t["id"], t["ref"]) for t in src["tiles"]) == sorted((t["id"], t["ref"]) for t in dst["tiles"])
    # la rejilla resultante es válida (sin solapes ni salidas)
    normalize_layout({"columns": wide["columns"], "rows": wide["rows"], "pages": wide["pages"]})
    assert (wide["columns"], wide["rows"]) == (8, 4)


def test_landscape_puts_stacked_widgets_side_by_side():
    lay = stored_layout(
        tile("a", type="widget", w=4, h=3),
        tile("b", type="widget", y=3, w=4, h=3),
    )
    tiles = {t["ref"]: t for t in auto_landscape(lay)["pages"][0]["tiles"]}
    assert (tiles["a"]["x"], tiles["a"]["w"]) == (0, 4)
    assert (tiles["b"]["x"], tiles["b"]["w"]) == (4, 4)
    assert tiles["a"]["h"] == tiles["b"]["h"] == 4


def test_landscape_fits_a_page_full_of_shortcuts():
    lay = stored_layout(*[tile(f"k{i}", x=i % 4, y=i // 4) for i in range(24)])
    tiles = auto_landscape(lay)["pages"][0]["tiles"]
    assert len(tiles) == 24
    assert all((t["w"], t["h"]) == (1, 1) for t in tiles)


def test_landscape_for_other_grid_sizes_is_always_valid():
    for columns, rows in [(2, 3), (3, 5), (5, 8), (8, 12)]:
        cells = [tile(f"k{i}", x=i % columns, y=i // columns) for i in range(min(columns * rows, 60))]
        big = tile("w", type="widget", w=columns, h=min(rows, 3))
        lay = normalize_layout(layout(big, columns=columns, rows=rows))
        lay_full = normalize_layout(layout(*cells, columns=columns, rows=rows))
        for source in (lay, lay_full):
            wide = auto_landscape(source)
            normalize_layout({"columns": wide["columns"], "rows": wide["rows"], "pages": wide["pages"]})
            assert len(wide["pages"][0]["tiles"]) == len(source["pages"][0]["tiles"])


def test_prune_cleans_the_vertical_layout():
    lay = normalize_layout(layout(tile("gone"), tile("keep", x=1)))
    out = prune(lay, ["keep"])
    assert [t["ref"] for t in out["pages"][0]["tiles"]] == ["keep"]


def test_el_movil_recibe_el_horizontal_derivado_con_los_mismos_atajos(client):
    sid = client.post(
        "/admin/shortcuts", json={"label": "Calc", "target": "pc", "kind": "keys", "value": "f5"}, headers=ADMIN
    ).json()["id"]
    assert client.put("/admin/layout", json=layout(tile(sid, x=3, y=5)), headers=ADMIN).status_code == 200
    with client.websocket_connect("/ws") as ws:
        assert hello(ws)["t"] == "welcome"
        msg = recv(ws, "layout")
    assert [s["id"] for s in msg["shortcuts"]] == [sid]
    wide = msg["layout"]["landscape"]
    assert len(wide["pages"]) == len(msg["layout"]["pages"])
    assert wide["pages"][0]["tiles"][0]["ref"] == sid


def test_la_api_devuelve_el_horizontal_para_previsualizar(client):
    data = client.get("/admin/layout").json()
    assert "landscape" not in data["layout"] and data["landscape"]["columns"] == 8
    draft = layout(tile("a", type="widget", w=4, h=2), tile("b", y=2))
    preview = client.post("/admin/layout/preview", json=draft, headers=ADMIN).json()
    assert [t["ref"] for t in preview["landscape"]["pages"][0]["tiles"]] == ["a", "b"]
    assert client.post("/admin/layout/preview", json=layout(tile(x=9)), headers=ADMIN).status_code == 422
