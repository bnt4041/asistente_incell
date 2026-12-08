"""Teams sin su API: avisos leídos de Windows y control por atajos de teclado.

Cuando la organización no deja activar la API local de Teams (`office.TeamsService`), esto da lo básico:

- **Avisos** (`TeamsNotices`): Windows guarda los avisos (toasts) que muestra cada aplicación en una base de datos
  SQLite de la persona (`%LOCALAPPDATA%\\Microsoft\\Windows\\Notifications\\wpndatabase.db`). Se lee, **solo
  lectura y solo lo de Teams**, para reenviar al móvil los mensajes y llamadas nuevos (remitente y texto) y el
  contador de no leídos que Teams pone en su icono. Nada sale del PC salvo hacia el móvil vinculado.
- **Control** (`TeamsKeys`): pone en primer plano la ventana de Teams y le manda su atajo (Ctrl+Mayús+M micro,
  +O cámara, +K mano, +H colgar). No sabe en qué estado está la reunión. Si Teams no queda en primer plano,
  **no se envía nada** (las teclas nunca llegan a otra aplicación).
"""

from __future__ import annotations

import contextlib
import os
import sqlite3
import time
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

TEAMS_HANDLERS = ("MSTeams_8wekyb3d8bbwe!", "com.squirrel.Teams.Teams")  # Teams nuevo y clásico
TEAMS_PROCESSES = ("ms-teams.exe", "teams.exe")
MAX_NEW = 5
ACTION_KEYS: dict[str, tuple[str, ...]] = {
    "toggle-mute": ("ctrl", "shift", "m"),
    "toggle-video": ("ctrl", "shift", "o"),
    "toggle-hand": ("ctrl", "shift", "k"),
    "leave-call": ("ctrl", "shift", "h"),
}
MEETING_HINTS = ("reunión", "reunion", "meeting", "llamada", "call")


def default_db() -> Path | None:
    base = os.environ.get("LOCALAPPDATA")
    return Path(base) / "Microsoft" / "Windows" / "Notifications" / "wpndatabase.db" if base else None


def parse_toast(payload: Any) -> dict[str, Any] | None:
    """`{"title", "text", "call"}` de un toast de Windows (XML), o None si no tiene texto."""
    if isinstance(payload, bytes):
        payload = payload.decode("utf-8", errors="replace")
    if not isinstance(payload, str) or "<toast" not in payload:
        return None
    try:
        root = ET.fromstring(payload.lstrip("﻿\x00 \r\n"))
    except ET.ParseError:
        return None
    texts = [" ".join((t.text or "").split()) for t in root.iter("text")]
    texts = [t for t in texts if t]
    if not texts:
        return None
    return {
        "title": texts[0][:100], "text": " ".join(texts[1:])[:300],
        "call": root.get("scenario", "").lower() in ("incomingcall",),
    }


class TeamsNotices:
    """Avisos nuevos de Teams que ha mostrado Windows. `poll()` es bloqueante (hilo)."""

    def __init__(self, db: Path | None = None) -> None:
        self._db = db if db is not None else default_db()
        self._last: int | None = None  # `Order` del último aviso visto (None = aún sin línea base)

    def _connect(self) -> sqlite3.Connection:
        assert self._db is not None
        return sqlite3.connect(f"file:{self._db.as_posix()}?mode=ro", uri=True, timeout=2)

    def poll(self) -> dict[str, Any]:
        """`{"available", "unread", "new": [{"title", "text", "call"}]}`. La primera llamada solo fija la línea base."""
        if self._db is None or not self._db.is_file():
            return {"available": False, "unread": None, "new": []}
        like = [f"{h}%" for h in TEAMS_HANDLERS]
        where = " OR ".join("h.PrimaryId LIKE ?" for _ in TEAMS_HANDLERS)
        try:
            with contextlib.closing(self._connect()) as con:
                top = con.execute('SELECT COALESCE(MAX("Order"), 0) FROM Notification').fetchone()[0]
                badge = None
                row = con.execute(
                    f"SELECT n.Payload FROM Notification n JOIN NotificationHandler h ON n.HandlerId = h.RecordId "
                    f"WHERE n.Type = 'badge' AND ({where}) ORDER BY n.\"Order\" DESC LIMIT 1", like,
                ).fetchone()
                if row:
                    with contextlib.suppress(ET.ParseError, ValueError, TypeError):
                        value = ET.fromstring(row[0].decode("utf-8", "replace") if isinstance(row[0], bytes) else row[0]).get("value", "")
                        badge = int(value) if value.isdigit() else (1 if value and value != "none" else 0)
                new: list[dict[str, Any]] = []
                if self._last is not None and top > self._last:
                    rows = con.execute(
                        f"SELECT n.Payload FROM Notification n JOIN NotificationHandler h ON n.HandlerId = h.RecordId "
                        f"WHERE n.Type = 'toast' AND n.\"Order\" > ? AND ({where}) ORDER BY n.\"Order\" LIMIT {MAX_NEW}",
                        [self._last, *like],
                    ).fetchall()
                    new = [t for t in (parse_toast(r[0]) for r in rows) if t]
                self._last = top
        except (sqlite3.Error, OSError):
            return {"available": False, "unread": None, "new": []}
        return {"available": True, "unread": badge, "new": new}


# --- teclas ----------------------------------------------------------------------------------------------


class WinDriver:
    """Lo mínimo de Windows (ctypes) que hace falta para poner Teams en primer plano y mandarle teclas."""

    VK = {"ctrl": 0x11, "shift": 0x10, "alt": 0x12}

    def __init__(self) -> None:
        import ctypes
        from ctypes import wintypes

        self.ct, self.wt = ctypes, wintypes
        self.user32 = ctypes.WinDLL("user32", use_last_error=True)
        self.kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        self.user32.GetForegroundWindow.restype = wintypes.HWND
        self.kernel32.OpenProcess.restype = wintypes.HANDLE
        self.kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]

    def _process_name(self, hwnd: int) -> str:
        pid = self.wt.DWORD()
        self.user32.GetWindowThreadProcessId(self.wt.HWND(hwnd), self.ct.byref(pid))
        handle = self.kernel32.OpenProcess(0x1000, False, pid.value)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return ""
        try:
            size = self.wt.DWORD(520)
            buf = self.ct.create_unicode_buffer(520)
            if self.kernel32.QueryFullProcessImageNameW(handle, 0, buf, self.ct.byref(size)):
                return Path(buf.value).name.lower()
            return ""
        finally:
            self.kernel32.CloseHandle(handle)

    def windows(self) -> list[tuple[int, str, str]]:
        """Ventanas visibles con título: `(hwnd, título, proceso)`."""
        found: list[tuple[int, str, str]] = []
        proto = self.ct.WINFUNCTYPE(self.wt.BOOL, self.wt.HWND, self.wt.LPARAM)

        def each(hwnd: int, _lparam: int) -> bool:
            if self.user32.IsWindowVisible(hwnd):
                n = self.user32.GetWindowTextLengthW(hwnd)
                if n:
                    buf = self.ct.create_unicode_buffer(n + 1)
                    self.user32.GetWindowTextW(hwnd, buf, n + 1)
                    found.append((int(hwnd), buf.value, self._process_name(hwnd)))
            return True

        self.user32.EnumWindows(proto(each), 0)
        return found

    def foreground(self) -> int:
        return int(self.user32.GetForegroundWindow() or 0)

    def process_of(self, hwnd: int) -> str:
        return self._process_name(hwnd) if hwnd else ""

    def focus(self, hwnd: int) -> bool:
        if self.user32.IsIconic(self.wt.HWND(hwnd)):
            self.user32.ShowWindow(self.wt.HWND(hwnd), 9)  # SW_RESTORE
        # Pulsar y soltar Alt permite a SetForegroundWindow robar el primer plano (restricción de Windows).
        self.user32.keybd_event(0x12, 0, 0, 0)
        self.user32.keybd_event(0x12, 0, 2, 0)
        self.user32.SetForegroundWindow(self.wt.HWND(hwnd))
        end = time.monotonic() + 1.0
        while time.monotonic() < end:
            if self.foreground() == hwnd:
                return True
            time.sleep(0.05)
        return False

    def chord(self, keys: tuple[str, ...]) -> None:
        codes = [self.VK[k] if k in self.VK else ord(k.upper()) for k in keys]
        for code in codes:
            self.user32.keybd_event(code, 0, 0, 0)
        for code in reversed(codes):
            self.user32.keybd_event(code, 0, 2, 0)  # KEYEVENTF_KEYUP


class TeamsKeys:
    """Manda a Teams sus atajos de reunión. Nunca teclea en otra aplicación."""

    def __init__(self, driver: Any | None = None, *, settle: float = 0.25) -> None:
        self._driver = driver
        self._settle = settle
        self.available = driver is not None or os.name == "nt"

    def _drv(self) -> Any:
        if self._driver is None:
            self._driver = WinDriver()
        return self._driver

    @staticmethod
    def pick(windows: list[tuple[int, str, str]]) -> int | None:
        """La ventana de Teams a la que mandar las teclas: la de la reunión si se distingue, si no la primera."""
        teams = [w for w in windows if w[2] in TEAMS_PROCESSES]
        if not teams:
            return None
        for hwnd, title, _ in teams:
            if any(hint in title.lower() for hint in MEETING_HINTS):
                return hwnd
        return teams[0][0]

    def press(self, action: str) -> bool:
        """True si se mandó el atajo. False si Teams no está abierto, no se pudo poner delante o no hay atajo."""
        keys = ACTION_KEYS.get(action)
        if keys is None or not self.available:
            return False
        try:
            drv = self._drv()
            target = self.pick(drv.windows())
            if target is None:
                return False
            previous = drv.foreground()
            if previous != target and not drv.focus(target):
                return False
            if drv.process_of(drv.foreground()) not in TEAMS_PROCESSES:  # última comprobación antes de teclear
                return False
            drv.chord(keys)
            if previous and previous != target:
                time.sleep(self._settle)
                with contextlib.suppress(Exception):
                    drv.focus(previous)
            return True
        except Exception:  # noqa: BLE001 - nunca romper la APP por esto
            return False
