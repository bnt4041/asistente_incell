"""Anuncio del servidor en la red local (mDNS / DNS-SD) para que el móvil lo encuentre aunque cambie su IP.

Se publica el servicio `_asistente._tcp` con el puerto, la IP actual y el identificador estable del servidor
(`id`) y el nombre del equipo (`name`). La app, si no logra conectar con la última dirección que conocía, lo
busca por la red y se vuelve a vincular sola con la IP nueva (sigue necesitando el token: el anuncio no lo
contiene). Todo ocurre en la red local; si el sistema no permite mDNS, simplemente no se anuncia.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import re
import socket
from collections.abc import Callable
from typing import Any

log = logging.getLogger("asistente.discovery")

SERVICE_TYPE = "_asistente._tcp.local."
REFRESH_SECONDS = 20.0
_LABEL_RE = re.compile(r"[^A-Za-z0-9-]+")


def lan_address() -> str | None:
    """IP local con la que se sale a la red (la misma que se pone en el QR); `None` si no hay red."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("10.255.255.255", 1))
            ip = s.getsockname()[0]
    except OSError:
        return None
    return None if ip.startswith("127.") or ip == "0.0.0.0" else ip


def service_name(server_id: str) -> str:
    """Nombre único del servicio (varios servidores en la misma red no se pisan)."""
    return f"Asistente-{_LABEL_RE.sub('', server_id)[:8] or 'pc'}.{SERVICE_TYPE}"


class Advertiser:
    """Publica el servidor con mDNS y renueva la IP si cambia. `start()`/`stop()` nunca lanzan."""

    def __init__(
        self,
        port: int,
        server_id: str,
        name: str = "",
        *,
        address: Callable[[], str | None] = lan_address,
        zeroconf_factory: Callable[[], Any] | None = None,
        refresh: float = REFRESH_SECONDS,
    ) -> None:
        self.port, self.server_id, self.name = port, server_id, name
        self._address = address
        self._factory = zeroconf_factory
        self._refresh = refresh
        self._zc: Any = None
        self._info: Any = None
        self._ip: str | None = None
        self._task: asyncio.Task[None] | None = None

    def _build(self, ip: str) -> Any:
        from zeroconf import ServiceInfo

        props = {"id": self.server_id, "name": self.name, "v": "1"}
        return ServiceInfo(
            SERVICE_TYPE, service_name(self.server_id), addresses=[socket.inet_aton(ip)], port=self.port,
            properties=props, server=f"{_LABEL_RE.sub('', self.name) or 'asistente'}.local.",
        )

    async def start(self) -> bool:
        try:
            if self._factory is None:
                from zeroconf import IPVersion
                from zeroconf.asyncio import AsyncZeroconf

                self._zc = AsyncZeroconf(ip_version=IPVersion.V4Only)
            else:
                self._zc = self._factory()
            await self._sync()
            self._task = asyncio.get_running_loop().create_task(self._watch(), name="mdns-advertiser")
            return True
        except Exception as exc:  # noqa: BLE001 - sin mDNS el resto funciona igual
            log.warning("No se pudo anunciar el servidor en la red (mDNS): %s", exc)
            self._zc = None
            return False

    async def _sync(self) -> None:
        """Registra el servicio, o lo actualiza si la IP cambió desde la última vez."""
        ip = self._address()
        if ip is None or ip == self._ip or self._zc is None:
            return
        info = self._build(ip)
        if self._info is None:
            await self._zc.async_register_service(info)
        else:
            await self._zc.async_update_service(info)
        self._info, self._ip = info, ip

    async def _watch(self) -> None:
        while True:
            await asyncio.sleep(self._refresh)
            try:
                await self._sync()
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001
                log.warning("No se pudo renovar el anuncio mDNS: %s", exc)

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await self._task
            self._task = None
        if self._zc is not None:
            with contextlib.suppress(Exception):
                if self._info is not None:
                    await self._zc.async_unregister_service(self._info)
                await self._zc.async_close()
            self._zc = self._info = self._ip = None
