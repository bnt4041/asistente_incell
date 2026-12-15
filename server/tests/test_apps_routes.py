import io
import json
import zipfile

import pytest

from asistente.ai import AIError, AIService
from asistente.appsys import routes
from asistente.appsys.catalog import RemoteCatalog, parse_index
from asistente.appsys.generator import GeneratorError, generate, parse_response
from asistente.appsys.package import PackageError, read_zip
from asistente.secrets_store import MemoryStore

from conftest import ADMIN, make_client

MANIFEST = {"id": "reloj", "name": "Reloj", "version": "1.0.0", "icon": "⏰", "size": "s", "permissions": ["notify"]}
CODE = "from asistente.appkit import AppBase, card, text\n\nclass App(AppBase):\n    async def on_start(self, ctx):\n        await ctx.set_ui(card('Reloj', text('12:00')))\n"


def zip_bytes(manifest=MANIFEST, code=CODE, extra=None):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("app.json", json.dumps(manifest))
        z.writestr("main.py", code)
        for k, v in (extra or {}).items():
            z.writestr(k, v)
    return out.getvalue()


def post_zip(client, data):
    return client.post("/admin/store/inspect-zip", content=data, headers={**ADMIN, "Content-Type": "application/zip"})


@pytest.fixture
def api(cfg, settings_file):
    with make_client(cfg, settings_file) as c:
        yield c


def install_reloj(api, code=CODE, risk=False):
    review = post_zip(api, zip_bytes(code=code)).json()
    return review, api.post("/admin/store/install", json={"token": review["token"], "accept_risk": risk}, headers=ADMIN)


# --- listado -------------------------------------------------------------------------------------------


def test_list_includes_builtin_translator(api):
    data = api.get("/admin/store").json()
    ids = {a["id"]: a for a in data["apps"]}
    assert ids["traductor"]["builtin"] and not ids["traductor"]["enabled"]
    assert {p["id"] for p in ids["traductor"]["permissions"]} == {"audio.pc", "audio.mic", "audio.phone", "stt", "ai"}
    assert data["stt"]["available"] and data["broken"] == []


def test_apps_are_not_listed_among_plain_plugins(api):
    api.post("/admin/store/traductor/enable", json={"granted": ["audio.pc", "audio.mic", "audio.phone", "stt", "ai"]}, headers=ADMIN)
    assert "traductor" not in {p["id"] for p in api.get("/admin/status").json()["plugins"]}
    assert "traductor" in {w["id"] for w in api.get("/admin/layout").json()["widgets"]}


def test_admin_only_local_and_writes_need_header(cfg, settings_file):
    with make_client(cfg, settings_file, remote=True) as c:
        assert c.get("/admin/store").status_code == 403
    with make_client(cfg, settings_file) as c:
        assert c.post("/admin/store/traductor/disable").status_code == 403


# --- instalar desde zip ---------------------------------------------------------------------------------


def test_inspect_zip_then_install_then_enable_pin_export_remove(api):
    review, installed = install_reloj(api)
    assert review["level"] == "safe" and review["manifest"]["name"] == "Reloj"
    assert "class App" in review["sources"]["main.py"] and review["token"]
    assert installed.json() == {"ok": True, "id": "reloj"}

    listed = {a["id"]: a for a in api.get("/admin/store").json()["apps"]}
    assert listed["reloj"]["enabled"] is False and listed["reloj"]["builtin"] is False

    # activar: hay que aceptar todos los permisos
    assert api.post("/admin/store/reloj/enable", json={"granted": []}, headers=ADMIN).status_code == 409
    assert api.post("/admin/store/reloj/enable", json={"granted": ["notify"]}, headers=ADMIN).status_code == 200
    assert {a["id"]: a for a in api.get("/admin/store").json()["apps"]}["reloj"]["enabled"] is True

    # añadir al launcher: casilla de widget nueva, una sola vez
    assert api.post("/admin/store/reloj/pin", json={}, headers=ADMIN).status_code == 200
    api.post("/admin/store/reloj/pin", json={}, headers=ADMIN)
    tiles = [t for p in api.get("/admin/layout").json()["layout"]["pages"] for t in p["tiles"] if t["ref"] == "reloj"]
    assert len(tiles) == 1 and tiles[0]["type"] == "widget" and (tiles[0]["w"], tiles[0]["h"]) == (4, 2)

    # exportar y volver a leer
    exported = api.get("/admin/store/reloj/export")
    assert exported.headers["content-type"] == "application/zip"
    assert read_zip(exported.content).manifest.id == "reloj"
    assert "class App" in api.get("/admin/store/reloj/source").json()["files"]["main.py"]

    assert api.post("/admin/store/reloj/disable", json={}, headers=ADMIN).status_code == 200
    assert api.post("/admin/store/reloj/pin", json={}, headers=ADMIN).status_code == 409  # desactivada
    assert api.delete("/admin/store/reloj", headers=ADMIN).status_code == 200
    assert "reloj" not in {a["id"] for a in api.get("/admin/store").json()["apps"]}


def test_pin_adds_a_page_when_launcher_is_full(api):
    layout = api.get("/admin/layout").json()["layout"]
    layout["pages"][0]["tiles"] = [{"id": "t1", "type": "widget", "ref": "system_stats", "x": 0, "y": 0, "w": 4, "h": 6}]
    api.put("/admin/layout", json=layout, headers=ADMIN)
    install_reloj(api)
    api.post("/admin/store/reloj/enable", json={"granted": ["notify"]}, headers=ADMIN)
    api.post("/admin/store/reloj/pin", json={}, headers=ADMIN)
    pages = api.get("/admin/layout").json()["layout"]["pages"]
    assert len(pages) == 2 and pages[1]["tiles"][0]["ref"] == "reloj"


def test_inspect_zip_rejects_bad_packages(api):
    assert post_zip(api, b"nope").status_code == 422
    assert post_zip(api, zip_bytes(extra={"x.exe": "MZ"})).status_code == 422
    assert post_zip(api, zip_bytes(manifest={"id": "x"})).status_code == 422
    assert api.post("/admin/store/inspect-zip", content=b"x", headers={"Content-Length": str(10 * 1024 * 1024), **ADMIN}).status_code in (413, 422)


def test_risky_code_needs_explicit_acceptance(api):
    review, refused = install_reloj(api, code="import os\n" + CODE)
    assert review["level"] == "advanced" and review["lint"]["main.py"]["issues"]
    assert refused.status_code == 409 and "riesgo" in refused.json()["detail"]
    # el mismo token sigue valiendo para reintentar aceptando el riesgo
    again = api.post("/admin/store/install", json={"token": review["token"], "accept_risk": True}, headers=ADMIN)
    assert again.status_code == 200
    assert {a["id"]: a for a in api.get("/admin/store").json()["apps"]}["reloj"]["level"] == "advanced"


def test_install_token_is_single_use_and_unknown_tokens_fail(api):
    review, ok = install_reloj(api)
    assert ok.status_code == 200
    assert api.post("/admin/store/install", json={"token": review["token"]}, headers=ADMIN).status_code == 404
    assert api.post("/admin/store/install", json={"token": "nada"}, headers=ADMIN).status_code == 404


def test_builtin_cannot_be_removed_or_replaced(api):
    assert api.delete("/admin/store/traductor", headers=ADMIN).status_code == 409
    review = post_zip(api, zip_bytes(manifest={**MANIFEST, "id": "traductor"})).json()
    assert api.post("/admin/store/install", json={"token": review["token"]}, headers=ADMIN).status_code == 409


def test_settings_route(api):
    r = api.put("/admin/store/traductor/settings", json={"values": {"target": "fr", "ignored": 1}}, headers=ADMIN)
    assert r.json()["values"]["target"] == "fr" and r.json()["values"]["model"] == "base"
    assert api.put("/admin/store/traductor/settings", json={"values": {"target": "xx"}}, headers=ADMIN).status_code == 422
    assert api.put("/admin/store/nada/settings", json={"values": {}}, headers=ADMIN).status_code == 422


def test_unknown_app_errors(api):
    assert api.get("/admin/store/nada/export").status_code == 404
    assert api.get("/admin/store/nada/source").status_code == 404
    assert api.post("/admin/store/nada/pin", json={}, headers=ADMIN).status_code == 404
    assert api.post("/admin/store/nada/enable", json={"granted": []}, headers=ADMIN).status_code == 409


# --- URL / catálogo ------------------------------------------------------------------------------------


def test_inspect_from_url_uses_fetcher(api, monkeypatch):
    seen = []

    def fake_fetch(url, subdir=""):
        seen.append((url, subdir))
        return read_zip(zip_bytes(), source=url)

    monkeypatch.setattr(routes, "fetch_package", fake_fetch)
    review = api.post("/admin/store/inspect", json={"url": "https://github.com/u/r", "subdir": "apps/reloj"}, headers=ADMIN).json()
    assert seen == [("https://github.com/u/r", "apps/reloj")] and review["manifest"]["id"] == "reloj"

    def broken(url, subdir=""):
        raise PackageError("sin internet")

    monkeypatch.setattr(routes, "fetch_package", broken)
    r = api.post("/admin/store/inspect", json={"url": "https://github.com/u/r"}, headers=ADMIN)
    assert r.status_code == 422 and "sin internet" in r.json()["detail"]


def test_parse_index_filters_garbage():
    raw = json.dumps({"apps": [
        {"id": "bueno", "name": "Bueno", "repo": "https://github.com/u/r", "subdir": "apps/bueno", "icon": "🙂"},
        {"id": "Mal Id", "name": "X", "repo": "https://github.com/u/r"},
        {"id": "http-no", "name": "X", "repo": "http://github.com/u/r"},
        {"id": "sub-malo", "name": "X", "repo": "https://github.com/u/r", "subdir": "../x"},
        {"id": "sin-nombre", "repo": "https://github.com/u/r"},
        "texto",
    ]}).encode()
    assert [e["id"] for e in parse_index(raw)] == ["bueno"]
    for bad in (b"no json", b'{"apps": 3}', b"[]"):
        with pytest.raises(PackageError):
            parse_index(bad)


def test_remote_catalog_endpoint_and_cache(cfg, settings_file):
    calls = []

    def fetch(url, limit=0):
        calls.append(url)
        return json.dumps({"apps": [{"id": "reloj", "name": "Reloj", "repo": "https://github.com/u/r"}]}).encode()

    with make_client(cfg, settings_file, remote_catalog=RemoteCatalog("https://c.test/i.json", fetch=fetch)) as c:
        first = c.get("/admin/store/catalog").json()
        assert first["error"] == "" and first["entries"][0]["id"] == "reloj" and first["entries"][0]["installed"] is False
        c.get("/admin/store/catalog")
        assert len(calls) == 1  # en caché
        c.get("/admin/store/catalog?refresh=true")
        assert len(calls) == 2


def test_remote_catalog_failure_is_not_an_error_status(api):
    data = api.get("/admin/store/catalog").json()
    assert data["entries"] == [] and "sin red" in data["error"]


def test_devices_route_never_fails(api):
    data = api.get("/admin/store/devices").json()
    assert set(data) == {"mic", "pc", "error"}


# --- generador con IA ----------------------------------------------------------------------------------

GOOD_REPLY = f"""Aquí tienes:
```json
{json.dumps(MANIFEST)}
```
```python
{CODE}```
"""


def fake_complete(replies):
    queue = list(replies)
    calls = []

    def complete(system, user, max_tokens=0):
        calls.append((system, user, max_tokens))
        return queue.pop(0)

    complete.calls = calls
    return complete


def test_parse_response_extracts_both_blocks():
    files = parse_response(GOOD_REPLY)
    assert json.loads(files["app.json"])["id"] == "reloj" and b"class App" in files["main.py"]


@pytest.mark.parametrize("reply", ["sin bloques", "```json\n{}\n```", "```python\nx=1\n```", "```json\n{no\n```\n```python\nx\n```"])
def test_parse_response_rejects_incomplete(reply):
    with pytest.raises(GeneratorError):
        parse_response(reply)


def test_generate_ok_and_prompt_contains_sdk_reference():
    complete = fake_complete([GOOD_REPLY])
    pkg = generate("un reloj", complete)
    assert pkg.manifest.id == "reloj" and pkg.level == "safe" and pkg.source == "Generada con IA"
    system, user, tokens = complete.calls[0]
    assert "ctx.ai.complete" in system and "PROHIBIDO" in system and "un reloj" in user and tokens >= 4096


def test_generate_retries_once_when_code_breaks_rules():
    risky = GOOD_REPLY.replace("from asistente.appkit", "import os\nfrom asistente.appkit")
    complete = fake_complete([risky, GOOD_REPLY])
    pkg = generate("x", complete)
    assert pkg.level == "safe" and len(complete.calls) == 2 and "Importa «os»" in complete.calls[1][1]


def test_generate_gives_up_after_second_failure():
    risky = GOOD_REPLY.replace("from asistente.appkit", "import os\nfrom asistente.appkit")
    with pytest.raises(GeneratorError, match="válida"):
        generate("x", fake_complete([risky, risky]))


def test_generate_validates_request():
    with pytest.raises(GeneratorError):
        generate("   ", fake_complete([]))
    with pytest.raises(GeneratorError):
        generate("x" * 2000, fake_complete([]))


def test_generate_route_end_to_end(cfg, settings_file):
    ai = AIService(MemoryStore(), complete=lambda s, u: GOOD_REPLY, environ={})
    with make_client(cfg, settings_file, ai_service=ai) as c:
        review = c.post("/admin/store/generate", json={"prompt": "un reloj"}, headers=ADMIN).json()
        assert review["manifest"]["name"] == "Reloj" and review["source"] == "Generada con IA" and review["level"] == "safe"
        assert c.post("/admin/store/install", json={"token": review["token"]}, headers=ADMIN).status_code == 200
        assert "reloj" in {a["id"] for a in c.get("/admin/store").json()["apps"]}


def test_generate_route_errors(cfg, settings_file):
    def no_key(s, u):
        raise AIError("Falta la clave de la API", 409)

    with make_client(cfg, settings_file, ai_service=AIService(MemoryStore(), complete=no_key, environ={})) as c:
        r = c.post("/admin/store/generate", json={"prompt": "x"}, headers=ADMIN)
        assert r.status_code == 409 and "clave" in r.json()["detail"]
    ai = AIService(MemoryStore(), complete=lambda s, u: "no sé", environ={})
    with make_client(cfg, settings_file, ai_service=ai) as c:
        assert c.post("/admin/store/generate", json={"prompt": "x"}, headers=ADMIN).status_code == 422


# --- catálogo de la comunidad (Dash) ---------------------------------------------------------------------

def test_catalog_merges_sources_and_survives_one_failing():
    good = json.dumps({"apps": [
        {"id": "reloj", "name": "Reloj", "repo": "https://d.test/store/zip/reloj/1.0.0.zip", "community": True, "sha256": "A" * 64, "permissions": ["notify"]},
        {"id": "dup", "name": "Dash", "repo": "https://d.test/store/zip/dup/1.0.0.zip", "community": True}]}).encode()
    repo = json.dumps({"apps": [{"id": "dup", "name": "Repo", "repo": "https://github.com/u/r"},
                                 {"id": "cronometro", "name": "Cronómetro", "repo": "https://github.com/u/r"}]}).encode()

    def fetch(url, limit=0):
        if "caido" in url:
            raise PackageError("sin red")
        return good if "dash" in url else repo

    cat = RemoteCatalog("https://caido.test/i.json, https://dash.test/i.json,https://repo.test/i.json", fetch=fetch)
    entries = cat.get()
    assert [e["id"] for e in entries] == ["dup", "reloj", "cronometro"]       # comunidad primero; el primer origen gana
    assert entries[0]["name"] == "Dash" and entries[1]["sha256"] == "a" * 64 and entries[1]["permissions"] == ["notify"]
    assert entries[2]["community"] is False and entries[2]["sha256"] == ""
    with pytest.raises(PackageError):
        RemoteCatalog("https://caido.test/i.json", fetch=fetch).get()


def test_inspect_passes_catalog_sha256_and_rejects_a_tampered_zip(api):
    from asistente.appsys.package import export_zip
    blob = export_zip({"app.json": json.dumps({"id": "reloj", "name": "Reloj", "version": "1.0.0"}).encode(), "main.py": b"x = 1\n"})
    import hashlib
    from asistente.appsys import package as pkg_mod
    ok = hashlib.sha256(blob).hexdigest()
    real = pkg_mod.fetch_package

    def via_fetch(url, subdir="", sha256=""):
        return real(url, subdir, fetch=lambda u: blob, sha256=sha256)

    import asistente.appsys.routes as routes
    original = routes.fetch_package
    routes.fetch_package = via_fetch
    try:
        good = api.post("/admin/store/inspect", json={"url": "https://d.test/a.zip", "sha256": ok}, headers=ADMIN)
        assert good.status_code == 200
        bad = api.post("/admin/store/inspect", json={"url": "https://d.test/a.zip", "sha256": "0" * 64}, headers=ADMIN)
        assert bad.status_code == 422 and "huella" in bad.json()["detail"]
        assert api.post("/admin/store/inspect", json={"url": "https://d.test/a.zip", "sha256": "zz"}, headers=ADMIN).status_code == 422
    finally:
        routes.fetch_package = original
