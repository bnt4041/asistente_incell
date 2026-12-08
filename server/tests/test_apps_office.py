"""Office y Teams: lectura de Outlook (simulada), API local de Teams (servidor WebSocket de mentira) y la APP."""

import asyncio
import io
import json
import subprocess
import zipfile
from datetime import datetime, timedelta
from pathlib import Path

import pytest
import websockets

from asistente.ai import AIService
from asistente.appsys import office as office_mod
from asistente.appsys.manager import AppManager
from asistente.appsys.office import (
    JOIN_RE, TEAMS_TOKEN_KEY, OfficeService, TeamsService, parse_teams_message,
)
from asistente.appsys.package import read_zip
from asistente.appsys.winteams import TeamsKeys, TeamsNotices, parse_toast
from asistente.appsys.runtime import Services
from asistente.appsys.stt import SttService
from asistente.hub import Hub
from asistente.secrets_store import MemoryStore

from test_apps_runtime import FakeClient

BUILTIN = Path(__file__).resolve().parents[1] / "asistente" / "builtin_apps"
PERMS = ["office", "teams", "teams.chat", "notify", "idle"]
JOIN = "https://teams.microsoft.com/l/meetup-join/19%3ameeting_abc123%40thread.v2/0?context=%7b%7d"


async def wait_for(predicate, timeout=3.0):
    end = asyncio.get_running_loop().time() + timeout
    while asyncio.get_running_loop().time() < end:
        if predicate():
            return True
        await asyncio.sleep(0.02)
    return False


def iso(minutes=0, hours=0, days=0):
    return (datetime.now().replace(second=0, microsecond=0) + timedelta(minutes=minutes, hours=hours, days=days)).isoformat(timespec="seconds")


def event(subject="Reunión", start=None, end=None, **kw):
    start = start or iso(minutes=30)
    return {"subject": subject, "start": start, "end": end or iso(minutes=90), "location": "", "all_day": False, "busy": 2, "url": "", **kw}


class FakeKeys:
    """Sustituye a los atajos de teclado reales: nunca se debe teclear en el PC de quien prueba."""

    def __init__(self, ok=True):
        self.ok, self.pressed = ok, []

    def press(self, action):
        self.pressed.append(action)
        return self.ok


class FakeNotices:
    def __init__(self):
        self.batches = []  # lo que devolverá cada consulta (el último se repite sin avisos nuevos)
        self.unread = None

    def poll(self):
        new = self.batches.pop(0) if self.batches else []
        return {"available": True, "unread": self.unread, "new": new}


# --- Outlook ---------------------------------------------------------------------------------------------


def test_join_links_are_only_teams_meetings():
    assert JOIN_RE.match(JOIN)
    assert JOIN_RE.match("https://teams.microsoft.com/meet/123456789?p=abc")
    for bad in ("http://teams.microsoft.com/l/meetup-join/abcdefgh", "https://evil.com/l/meetup-join/abcdefgh",
                "https://teams.microsoft.com.evil.com/l/meetup-join/abcdefgh", "file:///c:/windows/system32/calc.exe",
                "https://teams.microsoft.com/l/chat/0/0", "https://teams.microsoft.com/l/meetup-join/ab cd", ""):
        assert not JOIN_RE.match(bad), bad


def test_snapshot_cleans_what_outlook_returns():
    raw = {"running": True, "unread": 5, "events": [
        {"subject": "  Revisión \n semanal ", "start": "2026-12-09T10:00:00", "end": "2026-12-09T11:00:00", "location": "Sala 2",
         "all_day": False, "busy": 2, "url": JOIN},
        {"subject": "Con enlace malo", "start": "2026-12-09T12:00:00", "end": "2026-12-09T12:30:00", "url": "https://evil.com/x"},
        {"subject": "Sin fecha"}, "basura",
    ]}
    snap = OfficeService(run=lambda script: json.dumps(raw)).snapshot()
    assert snap["running"] and snap["unread"] == 5 and len(snap["events"]) == 2
    first, second = snap["events"]
    assert first["subject"] == "Revisión semanal" and first["start"] == "2026-12-09T10:00" and first["url"] == JOIN
    assert second["url"] == "" and second["subject"] == "Con enlace malo"


def test_snapshot_never_raises():
    def failing(exc):
        def run(script):
            raise exc
        return run

    assert OfficeService(run=lambda s: '{"running": false}').snapshot()["running"] is False  # Outlook cerrado
    assert OfficeService(run=lambda s: "").snapshot()["running"] is False
    assert OfficeService(run=lambda s: "no es json").snapshot()["error"]
    assert "tarda" in OfficeService(run=failing(subprocess.TimeoutExpired("x", 1))).snapshot()["error"]
    assert OfficeService(run=failing(OSError("sin powershell"))).snapshot()["running"] is False
    snap = OfficeService(run=lambda s: json.dumps({"running": True, "error": "boom"})).snapshot()
    assert snap["running"] and snap["error"] == "boom" and snap["events"] == []


def test_the_outlook_script_does_not_launch_outlook_or_write_anything():
    script = office_mod.OUTLOOK_SCRIPT
    assert "GetActiveObject" in script and "New-Object" not in script and "CreateObject" not in script
    for forbidden in (".Send(", ".Delete(", ".Move(", ".Save(", "MarkAsRead", ".Display("):
        assert forbidden not in script


def test_join_opens_only_teams_links():
    opened = []
    service = OfficeService(run=lambda s: "{}", opener=opened.append)
    assert service.join(JOIN) is True and opened == [JOIN]
    assert service.join("https://evil.com/l/meetup-join/abcdefgh") is False
    assert service.join("calc.exe") is False and service.join(None) is False
    assert opened == [JOIN]


# --- Teams -----------------------------------------------------------------------------------------------


def test_parse_teams_messages():
    empty = TeamsService().state
    state, token = parse_teams_message({"tokenRefresh": "abcdef123456"}, empty)
    assert token == "abcdef123456" and state["paired"] is True
    update = {"meetingUpdate": {
        "meetingState": {"isInMeeting": True, "isMuted": True, "isCameraOn": False, "isHandRaised": True, "isRecordingOn": True,
                         "hasUnreadMessages": True, "futuro": 1},
        "meetingPermissions": {"canToggleMute": True, "canLeave": True}}}
    state, token = parse_teams_message(update, state)
    assert token is None and state["in_meeting"] and state["muted"] and state["hand"] and state["recording"] and state["unread"]
    assert state["camera"] is False and state["can"]["mute"] and state["can"]["leave"] and not state["can"]["camera"]
    state, _ = parse_teams_message({"meetingUpdate": {"meetingState": {"isInMeeting": False}}}, state)
    assert not state["in_meeting"] and not state["muted"] and not state["hand"] and state["paired"]  # al salir se limpia
    for junk in ("texto", 5, None, {"meetingUpdate": "x"}, {"tokenRefresh": "x"}, {"meetingUpdate": {"meetingState": {"isMuted": "sí"}}}):
        assert parse_teams_message(junk, state)[0] == state  # lo que no entiende se ignora


class FakeTeams:
    """Un Teams de mentira: acepta, entrega un token y manda el estado de la reunión."""

    def __init__(self):
        self.addresses, self.received, self.sockets = [], [], []
        self.server = None
        self.port = 0

    async def handler(self, ws):
        self.addresses.append(ws.request.path)
        self.sockets.append(ws)
        await ws.send(json.dumps({"tokenRefresh": "token-del-teams-123"}))
        await ws.send(json.dumps({"meetingUpdate": {"meetingState": {"isInMeeting": True, "isMuted": False, "isCameraOn": True}}}))
        async for raw in ws:
            self.received.append(json.loads(raw))

    async def start(self):
        self.server = await websockets.serve(self.handler, "127.0.0.1", 0)
        self.port = self.server.sockets[0].getsockname()[1]
        return self

    async def stop(self):
        self.server.close()
        await self.server.wait_closed()


async def test_teams_connects_pairs_stores_the_token_and_sends_actions():
    teams_server = await FakeTeams().start()
    store = MemoryStore()
    service = TeamsService(store, url=f"ws://127.0.0.1:{teams_server.port}", retry_seconds=0.1, keys=FakeKeys(ok=False), notices=FakeNotices())
    queue = service.subscribe()
    assert await wait_for(lambda: service.state["in_meeting"])
    assert service.state["connected"] and service.state["camera"] and not service.state["muted"]
    assert store.get(TEAMS_TOKEN_KEY) == "token-del-teams-123"
    path = teams_server.addresses[0]
    assert "protocol-version=2.0.0" in path and "manufacturer=Asistente" in path and "token=" not in path  # primera vez: sin token
    assert teams_server.received[0]["action"] == "query-state"

    assert await service.act("toggle-mute") is True
    assert await wait_for(lambda: any(m["action"] == "toggle-mute" for m in teams_server.received))
    assert await service.act("rm -rf") is False and await service.act("") is False  # solo las acciones conocidas
    assert not any(m["action"] == "rm -rf" for m in teams_server.received)
    assert queue.get_nowait()["in_meeting"] in (True, False)  # los suscriptores reciben el estado

    # Reconexión: Teams se cierra y vuelve; ahora ya se manda el token guardado.
    await teams_server.stop()
    assert await wait_for(lambda: not service.state["connected"])
    assert await service.act("toggle-mute") is False  # sin conexión no se manda nada
    again = FakeTeams()
    again.server = await websockets.serve(again.handler, "127.0.0.1", teams_server.port)
    assert await wait_for(lambda: service.state["connected"], timeout=5)
    assert "token=token-del-teams-123" in again.addresses[0]
    service.unsubscribe(queue)
    assert service.state["connected"] is False
    await again.stop()


async def test_teams_closed_or_api_off_is_just_not_connected():
    service = TeamsService(MemoryStore(), url="ws://127.0.0.1:1", retry_seconds=0.1, keys=FakeKeys(ok=False), notices=FakeNotices())  # nadie escucha
    queue = service.subscribe()
    await asyncio.sleep(0.4)
    assert service.state["connected"] is False and service.state["in_meeting"] is False
    service.unsubscribe(queue)
    await service.shutdown()


# --- la APP ----------------------------------------------------------------------------------------------


def test_builtin_office_is_a_valid_safe_package():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for p in (BUILTIN / "office").iterdir():
            if p.suffix in (".json", ".py"):
                z.writestr(p.name, p.read_bytes())
    pkg = read_zip(buf.getvalue())
    assert pkg.manifest.id == "office" and pkg.level == "safe"  # no necesita nada «avanzado»: los servicios van por ctx
    assert set(pkg.manifest.permissions) == set(PERMS)
    assert all(pkg.manifest.public()["permissions"])


class FakeOffice(OfficeService):
    def __init__(self):
        super().__init__(run=lambda s: "{}", opener=lambda url: self.opened.append(url))
        self.opened = []
        self.data = {"running": True, "unread": 3, "events": [], "error": ""}

    def snapshot(self):
        return self.data


@pytest.fixture
def setup(tmp_path):
    hub = Hub()
    office = FakeOffice()
    services = Services(ai=AIService(MemoryStore(), complete=lambda s, u: "x", environ={}), stt=SttService(None, loader=lambda *a, **k: None),
                        office=office, teams=TeamsService(MemoryStore(), url="ws://127.0.0.1:1", retry_seconds=60, keys=FakeKeys(), notices=FakeNotices()))
    return hub, AppManager(hub, services, tmp_path, BUILTIN), office


def ui(hub):
    return json.dumps(hub._widgets["office"]["ui"], ensure_ascii=False)


def notices(phone):
    return [m for m in phone.sent if m.get("t") == "notify"]


async def test_office_shows_mail_agenda_idle_and_joins_meetings(setup):
    hub, manager, office = setup
    office.data["events"] = [
        event("Daily con el equipo", start=iso(minutes=8), end=iso(minutes=38), url=JOIN),
        event("Revisión de presupuesto", start=iso(hours=3), end=iso(hours=4), location="Sala 2"),
        event("Comida con cliente", start=iso(days=1), end=iso(days=1, hours=1)),
        event("Ya terminó", start=iso(minutes=-120), end=iso(minutes=-60)),
    ]
    phone = FakeClient()
    await hub.connect(phone, {"features": ["screen"]})
    await hub.start()
    await manager.enable("office", PERMS)
    assert await wait_for(lambda: "office" in hub._widgets and "Daily con el equipo" in ui(hub)), "no se pintó"
    text = ui(hub)
    assert "Correos sin leer" in text and '"3"' in text
    assert "Revisión de presupuesto" in text and "Sala 2" in text and "Mañana" in text and "Ya terminó" not in text
    assert "Unirse: Daily" in text and "Revisión de presupuesto" in text.split("Unirse")[0]  # el botón es por la reunión con enlace cercana
    items = hub.idle_items()
    assert {"mail", "calendar"} <= {i["icon"] for i in items} and any(i["text"] == "3" for i in items)

    await hub.plugins["office"].on_action(hub, "join", {"i": 0})
    assert office.opened == [JOIN]
    await hub.plugins["office"].on_action(hub, "join", {"i": 1})  # sin enlace
    await hub.plugins["office"].on_action(hub, "join", {"i": 99})
    await hub.plugins["office"].on_action(hub, "join", {"i": "x"})
    assert office.opened == [JOIN]
    await hub.shutdown()


async def test_office_warns_before_a_meeting_once_and_about_new_mail(setup):
    hub, manager, office = setup
    office.data["events"] = [event("Daily", start=iso(minutes=4), end=iso(minutes=34)), event("Lejana", start=iso(hours=5), end=iso(hours=6))]
    phone = FakeClient()
    await hub.connect(phone, {"features": ["screen"]})
    await hub.start()
    await manager.enable("office", PERMS)
    assert await wait_for(lambda: any("Daily" in n.get("body", "") for n in notices(phone)))
    first = [n for n in notices(phone) if "Daily" in n["body"]]
    assert len(first) == 1 and first[0]["title"].startswith("Reunión") and first[0]["level"] == "attention"
    assert not any("Lejana" in n.get("body", "") for n in notices(phone))
    assert not any("orreo" in n["title"] for n in notices(phone))  # el primer recuento no avisa

    office.data["unread"] = 5
    await hub.plugins["office"].on_action(hub, "refresh", {})
    # «refresh» solo está en el estado «Outlook cerrado» pero repite la consulta igualmente
    assert await wait_for(lambda: any(n["title"] == "2 correos nuevos" for n in notices(phone)))
    await hub.plugins["office"].on_action(hub, "refresh", {})
    assert len([n for n in notices(phone) if "Daily" in n.get("body", "")]) == 1  # no se repite el aviso de la reunión
    await hub.shutdown()


async def test_office_warnings_can_be_turned_off(setup):
    hub, manager, office = setup
    office.data["events"] = [event("Daily", start=iso(minutes=3), end=iso(minutes=33))]
    phone = FakeClient()
    await hub.connect(phone, {"features": ["screen"]})
    await hub.start()
    await manager.enable("office", PERMS)
    await manager.set_settings("office", {"avisar_reuniones": False})
    await asyncio.sleep(0.1)
    await manager.set_settings("office", {"avisar_reuniones": False, "avisar_correo": False})
    office.data["unread"] = 9
    await hub.plugins["office"].on_action(hub, "refresh", {})
    await asyncio.sleep(0.2)
    assert not any("orreo" in n["title"] for n in notices(phone))
    await hub.shutdown()


async def test_office_when_outlook_is_closed(setup):
    hub, manager, office = setup
    office.data = {"running": False, "unread": 0, "events": [], "error": ""}
    await hub.start()
    await manager.enable("office", PERMS)
    assert await wait_for(lambda: "office" in hub._widgets and "Outlook está cerrado" in ui(hub))
    assert hub.idle_items() == []
    office.data = {"running": True, "unread": 0, "events": [], "error": ""}
    await hub.plugins["office"].on_action(hub, "refresh", {})
    assert "Sin reuniones pendientes" in ui(hub) and "Outlook está cerrado" not in ui(hub)
    await hub.shutdown()


async def test_office_controls_a_teams_meeting(tmp_path):
    teams_server = await FakeTeams().start()
    hub = Hub()
    office = FakeOffice()
    teams = TeamsService(MemoryStore(), url=f"ws://127.0.0.1:{teams_server.port}", retry_seconds=0.1, keys=FakeKeys(), notices=FakeNotices())
    services = Services(ai=AIService(MemoryStore(), complete=lambda s, u: "x", environ={}), stt=SttService(None, loader=lambda *a, **k: None),
                        office=office, teams=teams)
    manager = AppManager(hub, services, tmp_path, BUILTIN)
    phone = FakeClient()
    await hub.connect(phone, {"features": ["screen"]})
    await hub.start()
    await manager.enable("office", PERMS)
    assert await wait_for(lambda: "office" in hub._widgets and "Teams · en reunión" in ui(hub)), ui(hub) if "office" in hub._widgets else "sin widget"
    text = ui(hub)
    assert all(label in text for label in ("Micro", "Cámara", "Mano", "Colgar"))
    assert any(i["icon"] == "mic" and i["text"] == "Teams" for i in hub.idle_items())

    for action, wire in (("mute", "toggle-mute"), ("video", "toggle-video"), ("hand", "toggle-hand"), ("leave", "leave-call")):
        await hub.plugins["office"].on_action(hub, action, {})
        assert await wait_for(lambda wire=wire: any(m["action"] == wire for m in teams_server.received)), wire

    # Teams avisa de que ahora estás silenciado, con mensajes sin leer: se refleja y se avisa una sola vez.
    for ws in teams_server.sockets:
        await ws.send(json.dumps({"meetingUpdate": {"meetingState": {"isInMeeting": True, "isMuted": True, "hasUnreadMessages": True}}}))
    assert await wait_for(lambda: "Silenciado" in ui(hub) and "mensajes sin leer" in ui(hub))
    assert any(i["icon"] == "mic-off" for i in hub.idle_items())
    assert teams_server.received and manager.services.teams.keys.pressed == []  # con la API conectada no se usan las teclas

    for ws in teams_server.sockets:
        await ws.send(json.dumps({"meetingUpdate": {"meetingState": {"isInMeeting": False}}}))
    assert await wait_for(lambda: "sin reunión" in ui(hub))
    assert "Colgar" not in ui(hub)
    await manager.disable("office")
    assert await wait_for(lambda: teams.state["connected"] is False)  # al desactivar la APP se cierra la conexión
    await hub.shutdown()
    await teams_server.stop()


async def test_office_can_work_without_teams(setup):
    hub, manager, office = setup
    await hub.start()
    await manager.enable("office", PERMS)
    await manager.set_settings("office", {"usar_teams": False})
    assert await wait_for(lambda: "office" in hub._widgets)
    await hub.plugins["office"].on_action(hub, "mute", {})  # sin conexión: no pasa nada
    await hub.shutdown()


# --- Teams sin API: avisos de Windows y atajos de teclado ---------------------------------------------------------


TOAST = '<toast launch="x"><visual><binding template="ToastGeneric"><text>Ana Pérez</text><text>¿Comemos a las 2?</text></binding></visual></toast>'
CALL = '<toast scenario="incomingCall"><visual><binding template="ToastGeneric"><text>Luis Gómez</text><text>Llamada entrante</text></binding></visual></toast>'


def test_parse_toast():
    assert parse_toast(TOAST) == {"title": "Ana Pérez", "text": "¿Comemos a las 2?", "call": False}
    assert parse_toast(CALL.encode("utf-8"))["call"] is True
    assert parse_toast('﻿<toast><visual><binding><text> Solo  título </text></binding></visual></toast>')["title"] == "Solo título"
    for bad in (None, 5, "", "<badge value='3'/>", "<toast><visual/></toast>", "<toast><text>sin cerrar", b"\xff\xfe"):
        assert parse_toast(bad) is None


def fake_wpn(path, rows):
    """Una base de avisos de Windows de mentira con las columnas que se leen."""
    import sqlite3

    con = sqlite3.connect(path)
    con.executescript(
        'CREATE TABLE NotificationHandler (RecordId INTEGER PRIMARY KEY, PrimaryId TEXT);'
        'CREATE TABLE Notification ("Order" INTEGER PRIMARY KEY, Id INTEGER, HandlerId INTEGER, Type TEXT, Payload BLOB);'
        "INSERT INTO NotificationHandler VALUES (1, 'MSTeams_8wekyb3d8bbwe!MSTeams'), (2, 'Otra_cosa!App');"
    )
    for handler, kind, payload in rows:
        con.execute('INSERT INTO Notification (HandlerId, Type, Payload) VALUES (?, ?, ?)', (handler, kind, payload))
    con.commit()
    return con


def test_teams_notices_reads_only_new_teams_toasts_and_the_badge(tmp_path):
    db = tmp_path / "wpndatabase.db"
    con = fake_wpn(db, [(1, "toast", "<toast><text>Viejo</text></toast>"), (1, "badge", '<badge value="2"/>')])
    notices = TeamsNotices(db)
    first = notices.poll()
    assert first == {"available": True, "unread": 2, "new": []}  # lo anterior es la línea base: no se reenvía
    con.execute("INSERT INTO Notification (HandlerId, Type, Payload) VALUES (1, 'toast', ?)", (TOAST,))
    con.execute("INSERT INTO Notification (HandlerId, Type, Payload) VALUES (2, 'toast', ?)", ("<toast><text>Secreto de otra app</text></toast>",))
    con.execute("INSERT INTO Notification (HandlerId, Type, Payload) VALUES (1, 'toast', ?)", ("basura",))
    con.execute("INSERT INTO Notification (HandlerId, Type, Payload) VALUES (1, 'toast', ?)", (CALL,))
    con.execute("INSERT INTO Notification (HandlerId, Type, Payload) VALUES (1, 'badge', ?)", ('<badge value="3"/>',))
    con.commit()
    second = notices.poll()
    assert second["unread"] == 3 and [n["title"] for n in second["new"]] == ["Ana Pérez", "Luis Gómez"] and second["new"][1]["call"]
    assert "Secreto" not in json.dumps(second)  # nunca se lee lo de otras aplicaciones
    assert notices.poll()["new"] == []  # y no se repite
    con.close()


def test_teams_notices_without_database_or_with_a_broken_one(tmp_path):
    assert TeamsNotices(tmp_path / "no-existe.db").poll() == {"available": False, "unread": None, "new": []}
    bad = tmp_path / "roto.db"
    bad.write_bytes(b"esto no es sqlite" * 100)
    assert TeamsNotices(bad).poll()["available"] is False
    empty = tmp_path / "vacia.db"
    import sqlite3

    sqlite3.connect(empty).close()
    assert TeamsNotices(empty).poll()["available"] is False  # sin las tablas de Windows


class FakeDriver:
    def __init__(self, windows, foreground=1, can_focus=True):
        self._windows, self.fg, self.can_focus = windows, foreground, can_focus
        self.chords, self.focused = [], []

    def windows(self):
        return self._windows

    def foreground(self):
        return self.fg

    def process_of(self, hwnd):
        return next((p for h, _, p in self._windows if h == hwnd), "")

    def focus(self, hwnd):
        self.focused.append(hwnd)
        if self.can_focus:
            self.fg = hwnd
        return self.can_focus

    def chord(self, keys):
        self.chords.append((self.fg, keys))


WINDOWS = [(1, "Documento - Word", "winword.exe"), (7, "Chat | Equipo | Microsoft Teams", "ms-teams.exe"),
           (8, "Reunión semanal | Microsoft Teams", "ms-teams.exe")]


def test_keys_go_to_the_teams_meeting_window_and_focus_returns():
    driver = FakeDriver(WINDOWS, foreground=1)
    keys = TeamsKeys(driver, settle=0)
    assert TeamsKeys.pick(WINDOWS) == 8  # la de la reunión, no la del chat
    for action, expected in (("toggle-mute", ("ctrl", "shift", "m")), ("toggle-video", ("ctrl", "shift", "o")),
                             ("toggle-hand", ("ctrl", "shift", "k")), ("leave-call", ("ctrl", "shift", "h"))):
        driver.fg = 1
        assert keys.press(action) is True
        assert driver.chords[-1] == (8, expected)  # tecleado con Teams delante, nunca en Word
        assert driver.fg == 1  # y el primer plano de antes se restaura
    assert driver.focused[:2] == [8, 1]


def test_keys_never_type_into_another_app():
    keys = TeamsKeys(FakeDriver(WINDOWS, can_focus=False), settle=0)
    assert keys.press("toggle-mute") is False and keys.press("toggle-mute") is False  # no se pudo poner Teams delante
    d = FakeDriver(WINDOWS)
    d.process_of = lambda hwnd: "winword.exe"  # el primer plano resulta no ser Teams en la última comprobación
    assert TeamsKeys(d, settle=0).press("toggle-mute") is False and d.chords == []
    closed = FakeDriver([(1, "Documento - Word", "winword.exe")])
    assert TeamsKeys(closed, settle=0).press("toggle-mute") is False and closed.chords == []  # Teams cerrado
    ok = FakeDriver(WINDOWS)
    for action in ("toggle-blur", "rm -rf", "", "TOGGLE-MUTE"):
        assert TeamsKeys(ok, settle=0).press(action) is False
    assert ok.chords == []

    def boom(*a):
        raise OSError("sin permisos")

    broken = FakeDriver(WINDOWS)
    broken.windows = boom
    assert TeamsKeys(broken, settle=0).press("toggle-mute") is False  # un fallo del sistema no rompe nada


async def test_act_falls_back_to_keys_when_the_api_is_not_connected():
    keys = FakeKeys()
    service = TeamsService(MemoryStore(), keys=keys, notices=FakeNotices())  # sin suscribirse: no hay API
    assert await service.act("toggle-mute") is True and keys.pressed == ["toggle-mute"]
    assert await service.act("toggle-blur") is True  # la lista de acciones es la de la API; las teclas deciden si existe
    assert await service.act("otra") is False and keys.pressed == ["toggle-mute", "toggle-blur"]


async def test_office_basic_teams_mode_buttons_notices_and_badge(setup):
    hub, manager, office = setup
    teams = manager.services.teams
    teams.notices.unread = 4
    teams.notices.batches = [[], [{"title": "Ana Pérez", "text": "¿Comemos a las 2?", "call": False}], [{"title": "Luis Gómez", "text": "", "call": True}]]
    phone = FakeClient()
    await hub.connect(phone, {"features": ["screen"]})
    await hub.start()
    await manager.enable("office", PERMS)
    assert await wait_for(lambda: "office" in hub._widgets and "control básico" in ui(hub)), ui(hub)
    assert all(label in ui(hub) for label in ("Micro", "Cámara", "Mano", "Colgar")) and "4 sin leer" in ui(hub)
    assert any(i["icon"] == "message-square" and i["text"] == "4" for i in hub.idle_items())

    assert await wait_for(lambda: any(n["title"] == "Teams · Ana Pérez" for n in notices(phone)), timeout=10)
    msg = next(n for n in notices(phone) if n["title"] == "Teams · Ana Pérez")
    assert msg["body"] == "¿Comemos a las 2?" and msg["level"] == "info"
    assert await wait_for(lambda: any(n["title"] == "Llamada de Teams" for n in notices(phone)), timeout=10)
    call = next(n for n in notices(phone) if n["title"] == "Llamada de Teams")
    assert call["body"] == "Luis Gómez" and call["level"] == "attention"

    for action, wire in (("mute", "toggle-mute"), ("video", "toggle-video"), ("hand", "toggle-hand"), ("leave", "leave-call")):
        await hub.plugins["office"].on_action(hub, action, {})
        assert teams.keys.pressed[-1] == wire
    teams.keys.ok = False  # Teams no está abierto
    await hub.plugins["office"].on_action(hub, "mute", {})
    assert "¿está Teams abierto?" in ui(hub)
    await hub.shutdown()


async def test_office_teams_notices_can_be_turned_off(setup):
    hub, manager, office = setup
    teams = manager.services.teams
    teams.notices.batches = [[], [], [{"title": "Ana", "text": "hola", "call": False}]]
    phone = FakeClient()
    await hub.connect(phone, {"features": ["screen"]})
    await hub.start()
    await manager.enable("office", PERMS)
    await manager.set_settings("office", {"avisar_teams": False})
    await asyncio.sleep(7)
    assert not any("Ana" in n["title"] for n in notices(phone))
    await hub.shutdown()


async def test_permissions_are_required(tmp_path):
    from asistente.appkit import PermissionDenied

    hub = Hub()
    services = Services(ai=AIService(MemoryStore(), complete=lambda s, u: "x", environ={}), stt=SttService(None, loader=lambda *a, **k: None),
                        teams=TeamsService(MemoryStore(), url="ws://127.0.0.1:1", retry_seconds=60, keys=FakeKeys(), notices=FakeNotices()))
    manager = AppManager(hub, services, tmp_path, BUILTIN)
    await hub.start()
    with pytest.raises(Exception, match="aceptar todos los permisos"):
        await manager.enable("office", ["notify"])  # hay que aceptarlos todos
    await manager.enable("office", PERMS)
    ctx = hub.plugins["office"].ctx
    ctx._granted = frozenset(["notify"])  # y, aun así, cada servicio comprueba el suyo
    with pytest.raises(PermissionDenied):
        await ctx.office.snapshot()
    with pytest.raises(PermissionDenied):
        await ctx.office.join(JOIN)
    with pytest.raises(PermissionDenied):
        ctx.teams.state()
    with pytest.raises(PermissionDenied):
        await ctx.teams.act("toggle-mute")
    await hub.shutdown()
