import struct
import sys

import pytest

from asistente import icons
from asistente.icons import IconService, encode_png, fetch_favicon, ico_to_png, icon_links, logo_version, png_size
from asistente.shortcuts import public_view

from conftest import ADMIN, make_client

PNG = encode_png(2, 2, bytes([255, 0, 0, 255]) * 4)


def pc_app(value="chrome.exe"):
    return {"id": "a1", "label": "X", "target": "pc", "kind": "app", "value": value, "icon": "", "color": ""}


def web(value="https://github.com/bnt4041"):
    return {"id": "w1", "label": "GH", "target": "pc", "kind": "url", "value": value, "icon": "", "color": ""}


# --- PNG e ICO ------------------------------------------------------------------------------------


def test_encode_png_is_valid_and_reports_size():
    assert png_size(PNG) == (2, 2)
    assert PNG.startswith(icons.PNG_MAGIC)


def test_encode_png_rejects_wrong_buffer():
    with pytest.raises(ValueError):
        encode_png(2, 2, b"\x00" * 3)


def test_bgra_to_rgba_swaps_channels_and_makes_opaque_when_no_alpha():
    assert icons.bgra_to_rgba(bytes([1, 2, 3, 0])) == bytes([3, 2, 1, 255])


def test_bgra_to_rgba_unpremultiplies():
    # Premultiplicado: 50% de alfa con color 64 → 128 real.
    assert icons.bgra_to_rgba(bytes([0, 0, 64, 128])) == bytes([128, 0, 0, 128])


def test_bgra_to_rgba_keeps_straight_alpha():
    assert icons.bgra_to_rgba(bytes([0, 0, 255, 128])) == bytes([255, 0, 0, 128])


def ico(entries):
    """`.ico` mínimo con las imágenes dadas: [(ancho, alto, datos)]."""
    head = struct.pack("<HHH", 0, 1, len(entries))
    offset = 6 + 16 * len(entries)
    table, body = b"", b""
    for w, h, data in entries:
        table += struct.pack("<BBBBHHII", w % 256, h % 256, 0, 0, 1, 32, len(data), offset + len(body))
        body += data
    return head + table + body


def test_ico_with_png_frame_picks_the_biggest():
    big = encode_png(4, 4, bytes([0, 255, 0, 255]) * 16)
    assert png_size(ico_to_png(ico([(2, 2, PNG), (4, 4, big)]))) == (4, 4)


def bmp_frame(width, height, pixel_bgra):
    header = struct.pack("<IiiHHIIiiII", 40, width, height * 2, 1, 32, 0, 0, 0, 0, 0, 0)
    rows = pixel_bgra * width * height
    mask = b"\x00" * (((width + 31) // 32) * 4 * height)
    return header + rows + mask


def test_ico_with_bmp_frame_is_converted():
    png = ico_to_png(ico([(2, 2, bmp_frame(2, 2, bytes([0, 0, 255, 255])))]))
    assert png_size(png) == (2, 2)


def test_ico_garbage_is_none():
    assert ico_to_png(b"nope") is None
    assert ico_to_png(b"\x00\x00\x01\x00\x01\x00" + b"\x00" * 20) is None


# --- favicon --------------------------------------------------------------------------------------


def test_icon_links_prefers_bigger():
    html = """<link rel="icon" href="/a.png" sizes="16x16">
              <link rel='shortcut icon' href='/b.ico'>
              <link rel="apple-touch-icon" href="/c.png">
              <link rel="stylesheet" href="/s.css"><link rel="icon" href="data:image/png;base64,AAAA">"""
    assert icon_links(html) == ["/c.png", "/a.png", "/b.ico"]


def fake_fetch(pages):
    calls = []

    def fetch(url):
        calls.append(url)
        return pages.get(url)

    fetch.calls = calls
    return fetch


def test_fetch_favicon_follows_link_in_same_domain():
    fetch = fake_fetch({
        "https://site.test/": (b'<link rel="icon" href="/img/i.png">', "text/html"),
        "https://site.test/img/i.png": (PNG, "image/png"),
    })
    assert fetch_favicon("https://site.test/dir/page", fetch) == PNG


def test_fetch_favicon_ignores_other_domains_and_falls_back_to_favicon_ico():
    fetch = fake_fetch({
        "https://site.test/": (b'<link rel="icon" href="https://tracker.test/i.png">', "text/html"),
        "https://site.test/favicon.ico": (ico([(2, 2, PNG)]), "image/x-icon"),
    })
    assert png_size(fetch_favicon("https://site.test", fetch)) == (2, 2)
    assert not any("tracker.test" in c for c in fetch.calls)


def test_fetch_favicon_none_when_nothing_usable():
    assert fetch_favicon("https://site.test", fake_fetch({"https://site.test/favicon.ico": (b"<svg/>", "image/svg+xml")})) is None


def test_fetch_favicon_only_http():
    assert fetch_favicon("ms-settings:", fake_fetch({})) is None
    assert fetch_favicon("mailto:a@b.c", fake_fetch({})) is None


# --- logo_version / servicio -----------------------------------------------------------------------


def test_logo_version_only_for_pc_apps_and_http_urls():
    assert logo_version(pc_app())
    assert logo_version(web())
    assert logo_version(web("ms-settings:")) == ""
    assert logo_version({"target": "pc", "kind": "keys", "value": "win+d"}) == ""
    assert logo_version({"target": "pc", "kind": "command", "value": "x"}) == ""
    assert logo_version({"target": "phone", "kind": "app", "value": "com.a.b"}) == ""  # lo resuelve el móvil


def test_logo_version_changes_with_value_and_same_host_shares_it():
    assert logo_version(pc_app("a")) != logo_version(pc_app("b"))
    assert logo_version(web("https://x.test/a")) == logo_version(web("https://x.test/b"))


def test_public_view_carries_logo_without_paths():
    view = public_view({"id": "a1", "label": "X", "target": "pc", "kind": "app", "value": r"C:\secret\app.exe"})
    assert view["logo"] == logo_version(pc_app(r"C:\secret\app.exe"))
    assert "secret" not in str(view)


def test_service_extracts_once_and_caches_on_disk(tmp_path):
    calls = []

    def extractor(name):
        calls.append(name)
        return PNG

    service = IconService(tmp_path, extractor=extractor, fetcher=lambda u: None)
    assert service.get(pc_app("AppX!App")) == PNG
    assert service.get(pc_app("AppX!App")) == PNG
    assert calls == ["shell:AppsFolder\\AppX!App"]
    # Otro servicio (otro arranque) lo lee del disco sin extraer de nuevo.
    again = IconService(tmp_path, extractor=lambda n: pytest.fail("no debe extraer"), fetcher=lambda u: None)
    assert again.get(pc_app("AppX!App")) == PNG


def test_service_absolute_path_is_queried_as_is(tmp_path):
    seen = []
    IconService(tmp_path, extractor=lambda n: seen.append(n), fetcher=lambda u: None).get(pc_app("C:\\x\\a.exe"))
    assert seen == ["C:\\x\\a.exe"] or sys.platform != "win32" and seen  # en Linux «C:\x» no es absoluta


def test_service_failure_is_remembered_and_never_raises(tmp_path):
    calls = []

    def boom(name):
        calls.append(name)
        raise RuntimeError("fallo")

    service = IconService(tmp_path, extractor=boom, fetcher=lambda u: None)
    assert service.get(pc_app()) is None
    assert service.get(pc_app()) is None
    assert len(calls) == 1


def test_service_rejects_non_png_results(tmp_path):
    assert IconService(tmp_path, extractor=lambda n: b"not a png", fetcher=lambda u: None).get(pc_app()) is None


def test_service_uses_favicon_for_web(tmp_path):
    fetch = fake_fetch({"https://site.test/favicon.ico": (PNG, "image/png")})
    assert IconService(tmp_path, extractor=lambda n: None, fetcher=fetch).get(web("https://site.test")) == PNG


def test_service_nothing_for_other_kinds():
    assert IconService(extractor=lambda n: PNG, fetcher=lambda u: (PNG, "image/png")).get(
        {"target": "pc", "kind": "keys", "value": "win+d"}) is None


@pytest.mark.skipif(sys.platform != "win32", reason="usa el Shell de Windows")
def test_windows_icon_of_a_real_executable():
    png = icons.windows_icon(r"C:\Windows\System32\notepad.exe")
    assert png is not None and png_size(png) is not None


def test_windows_icon_of_nonexistent_is_none():
    assert icons.windows_icon(r"C:\no\existe\nada.exe") is None


# --- HTTP -----------------------------------------------------------------------------------------


@pytest.fixture
def icon_client(cfg, settings_file):
    service = IconService(extractor=lambda n: PNG, fetcher=lambda u: (PNG, "image/png"))
    with make_client(cfg, settings_file, icon_service=service) as c:
        c.post("/admin/shortcuts", json={"label": "A", "target": "pc", "kind": "app", "value": "AppX!App"}, headers=ADMIN)
        c.post("/admin/shortcuts", json={"label": "K", "target": "pc", "kind": "keys", "value": "win+d"}, headers=ADMIN)
        yield c


def ids(c):
    return {s["kind"]: s["id"] for s in c.get("/admin/shortcuts").json()["shortcuts"]}


def test_admin_list_reports_logo(icon_client):
    by_kind = {s["kind"]: s for s in icon_client.get("/admin/shortcuts").json()["shortcuts"]}
    assert by_kind["app"]["logo"] and by_kind["keys"]["logo"] == ""


def test_admin_icon_served_as_png(icon_client):
    response = icon_client.get(f"/admin/shortcuts/{ids(icon_client)['app']}/icon")
    assert response.status_code == 200 and response.headers["content-type"] == "image/png"
    assert response.content == PNG


def test_admin_icon_404_when_none_or_unknown(icon_client):
    assert icon_client.get(f"/admin/shortcuts/{ids(icon_client)['keys']}/icon").status_code == 404
    assert icon_client.get("/admin/shortcuts/nope/icon").status_code == 404


def test_admin_icon_only_local(cfg, settings_file):
    with make_client(cfg, settings_file, remote=True) as c:
        assert c.get("/admin/shortcuts/x/icon").status_code == 403


def test_lan_icon_requires_token(icon_client):
    sid = ids(icon_client)["app"]
    assert icon_client.get(f"/api/shortcut-icon/{sid}").status_code == 401
    assert icon_client.get(f"/api/shortcut-icon/{sid}", headers={"Authorization": "Bearer mal"}).status_code == 401
    assert icon_client.get(f"/api/shortcut-icon/{sid}", headers={"Authorization": "Basic tok"}).status_code == 401


def test_lan_icon_with_token(icon_client):
    sid = ids(icon_client)["app"]
    response = icon_client.get(f"/api/shortcut-icon/{sid}", headers={"Authorization": "Bearer tok"})
    assert response.status_code == 200 and response.content == PNG
    assert response.headers["content-type"] == "image/png"


def test_lan_icon_available_from_the_lan(cfg, settings_file):
    service = IconService(extractor=lambda n: PNG, fetcher=lambda u: None)
    with make_client(cfg, settings_file, icon_service=service) as local:
        local.post("/admin/shortcuts", json={"label": "A", "target": "pc", "kind": "app", "value": "x"}, headers=ADMIN)
        sid = local.get("/admin/shortcuts").json()["shortcuts"][0]["id"]
        app = local.app
    from starlette.testclient import TestClient

    remote = TestClient(app, base_url="http://192.168.0.10:8765", client=("192.168.0.50", 50000))
    assert remote.get(f"/api/shortcut-icon/{sid}", headers={"Authorization": "Bearer tok"}).status_code == 200


def test_lan_icon_404_for_unknown_or_without_icon(icon_client):
    auth = {"Authorization": "Bearer tok"}
    assert icon_client.get("/api/shortcut-icon/nope", headers=auth).status_code == 404
    assert icon_client.get(f"/api/shortcut-icon/{ids(icon_client)['keys']}", headers=auth).status_code == 404
