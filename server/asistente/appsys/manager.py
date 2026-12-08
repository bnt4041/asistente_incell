"""Gestor de APPs: descubre las incluidas y las instaladas, las activa y guarda sus ajustes.

Estado persistente (`apps.json` en la carpeta de datos): qué APPs están activas, qué permisos se
aceptaron y los ajustes de cada una. Las APPs instaladas viven en `<datos>/apps/<id>/`; las incluidas
con el asistente, en `asistente/builtin_apps/<id>/`.
"""

from __future__ import annotations

import json
import os
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

from ..appkit import AppError
from .lint import lint_source
from .manifest import Manifest, ManifestError, parse_manifest
from .package import ALLOWED_EXT, AppPackage, PackageError, export_zip
from .runtime import AppContext, AppPlugin, Services, load_app_class, unload_modules

if TYPE_CHECKING:
    from ..hub import Hub


class ManagerError(Exception):
    """Operación sobre APPs no válida; el mensaje se muestra tal cual en el panel."""


@dataclass
class Entry:
    manifest: Manifest
    directory: Path
    builtin: bool


class AppManager:
    def __init__(self, hub: Hub, services: Services, data_dir: Path | None, builtin_dir: Path) -> None:
        self.hub = hub
        self.services = services
        self.data_dir = data_dir
        self.builtin_dir = builtin_dir
        self.apps_dir = data_dir / "apps" if data_dir else None
        self.state_file = data_dir / "apps.json" if data_dir else None
        self._state: dict[str, dict[str, Any]] = {}
        self._plugins: dict[str, AppPlugin] = {}
        self._modules: dict[str, list[str]] = {}
        self._errors: dict[str, str] = {}
        self._load_state()

    # --- estado ------------------------------------------------------------------------------

    def _load_state(self) -> None:
        if self.state_file is None or not self.state_file.is_file():
            return
        try:
            raw = json.loads(self.state_file.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            return
        apps = raw.get("apps") if isinstance(raw, dict) else None
        if isinstance(apps, dict):
            self._state = {k: v for k, v in apps.items() if isinstance(k, str) and isinstance(v, dict)}

    def _save_state(self) -> None:
        if self.state_file is None:
            return
        self.state_file.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.state_file.with_suffix(".tmp")
        tmp.write_text(json.dumps({"version": 1, "apps": self._state}, indent=2, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, self.state_file)

    # --- descubrimiento ----------------------------------------------------------------------

    def discover(self) -> tuple[dict[str, Entry], dict[str, str]]:
        """`(APPs válidas por id, carpetas con errores)`."""
        found: dict[str, Entry] = {}
        broken: dict[str, str] = {}
        roots = [(self.builtin_dir, True)]
        if self.apps_dir is not None:
            roots.append((self.apps_dir, False))
        for root, builtin in roots:
            if not root.is_dir():
                continue
            for directory in sorted(p for p in root.iterdir() if p.is_dir() and not p.name.startswith((".", "_"))):
                try:
                    manifest = parse_manifest(json.loads((directory / "app.json").read_text(encoding="utf-8-sig")))
                except (OSError, ValueError) as exc:
                    broken[directory.name] = str(exc) if isinstance(exc, ManifestError) else "app.json ilegible"
                    continue
                if manifest.id in found:
                    broken[directory.name] = f"El id «{manifest.id}» ya existe"
                    continue
                found[manifest.id] = Entry(manifest, directory, builtin)
        return found, broken

    def entry(self, app_id: str) -> Entry:
        found, _ = self.discover()
        if app_id not in found:
            raise ManagerError("APP desconocida")
        return found[app_id]

    # --- activación --------------------------------------------------------------------------

    def _settings_of(self, entry: Entry) -> dict[str, Any]:
        stored = self._state.get(entry.manifest.id, {}).get("settings", {})
        try:
            clean = entry.manifest.clean_settings(stored if isinstance(stored, dict) else {})
        except ManifestError:
            clean = {}
        return {**entry.manifest.defaults(), **clean}

    def _build(self, entry: Entry, granted: frozenset[str]) -> AppPlugin:
        app_id = entry.manifest.id
        try:
            app_class, modules = load_app_class(entry.directory, entry.manifest)
            instance = app_class()
        except AppError as exc:
            raise ManagerError(str(exc)) from exc
        except Exception as exc:  # noqa: BLE001 - el constructor de la APP también es código ajeno
            raise ManagerError(f"La APP no se pudo iniciar: {type(exc).__name__}: {exc}") from exc
        state_file = self.data_dir / "app-data" / f"{app_id}.json" if self.data_dir else None
        ctx = AppContext(entry.manifest, self.hub, self.services, granted, lambda e=entry: self._settings_of(e), state_file)
        self._modules[app_id] = modules
        return AppPlugin(entry.manifest, instance, ctx)

    def load_enabled(self) -> None:
        """Registra en el hub las APPs activas (antes de arrancar el hub). Un fallo no impide arrancar."""
        found, _ = self.discover()
        for app_id, state in self._state.items():
            entry = found.get(app_id)
            if entry is None or not state.get("enabled"):
                continue
            granted = frozenset(g for g in state.get("granted", []) if isinstance(g, str))
            if not set(entry.manifest.permissions) <= granted:
                self._errors[app_id] = "Faltan permisos por aceptar: actívala de nuevo en el panel."
                continue
            try:
                plugin = self._build(entry, granted)
            except ManagerError as exc:
                self._errors[app_id] = str(exc)
                continue
            self._plugins[app_id] = plugin
            self.hub.register(plugin)

    async def enable(self, app_id: str, granted: list[str]) -> None:
        entry = self.entry(app_id)
        needed = set(entry.manifest.permissions)
        if not needed <= set(granted):
            raise ManagerError("Hay que aceptar todos los permisos que pide la APP")
        if app_id in self._plugins:
            return
        plugin = self._build(entry, frozenset(needed))
        self._errors.pop(app_id, None)
        self._plugins[app_id] = plugin
        self.hub.register(plugin)
        slot = self._state.setdefault(app_id, {})
        slot.update({"enabled": True, "granted": sorted(needed)})
        self._save_state()
        await self.hub.enable_plugin(app_id)

    async def disable(self, app_id: str) -> None:
        plugin = self._plugins.pop(app_id, None)
        if plugin is not None:
            await self.hub.disable_plugin(app_id)
            self.hub.plugins.pop(app_id, None)
            unload_modules(self._modules.pop(app_id, []))
        if app_id in self._state:
            self._state[app_id]["enabled"] = False
            self._save_state()

    async def shutdown(self) -> None:
        for plugin in list(self._plugins.values()):
            await plugin.ctx.shutdown()
        await self.services.teams.shutdown()

    # --- ajustes -----------------------------------------------------------------------------

    async def set_settings(self, app_id: str, values: dict[str, Any]) -> dict[str, Any]:
        entry = self.entry(app_id)
        try:
            clean = entry.manifest.clean_settings(values)
        except ManifestError as exc:
            raise ManagerError(str(exc)) from exc
        slot = self._state.setdefault(app_id, {})
        slot["settings"] = {**(slot.get("settings") if isinstance(slot.get("settings"), dict) else {}), **clean}
        self._save_state()
        plugin = self._plugins.get(app_id)
        if plugin is not None:
            await plugin.settings_changed()
        return self._settings_of(entry)

    # --- instalación -------------------------------------------------------------------------

    async def install(self, pkg: AppPackage, *, accept_risk: bool = False) -> Entry:
        if self.apps_dir is None:
            raise ManagerError("Este asistente no tiene carpeta de datos: no se pueden instalar APPs")
        found, _ = self.discover()
        existing = found.get(pkg.manifest.id)
        if existing is not None and existing.builtin:
            raise ManagerError(f"«{pkg.manifest.id}» es una APP incluida con el asistente y no se puede sustituir")
        if pkg.level != "safe" and not accept_risk:
            raise ManagerError("El código de esta APP usa cosas avanzadas: hay que aceptar el riesgo para instalarla")
        target = self.apps_dir / pkg.manifest.id
        staging = self.apps_dir / f".staging-{pkg.manifest.id}"
        shutil.rmtree(staging, ignore_errors=True)
        try:
            for name, data in pkg.files.items():
                destination = (staging / name).resolve()
                if staging.resolve() not in destination.parents:
                    raise ManagerError("Ruta no permitida en el paquete")
                destination.parent.mkdir(parents=True, exist_ok=True)
                destination.write_bytes(data)
            if existing is not None:
                await self.disable(pkg.manifest.id)  # al actualizar hay que volver a aceptar los permisos
                shutil.rmtree(target, ignore_errors=True)
            os.replace(staging, target)
        finally:
            shutil.rmtree(staging, ignore_errors=True)
        slot = self._state.setdefault(pkg.manifest.id, {})
        slot.update({"enabled": False, "granted": [], "source": pkg.source, "sha256": pkg.sha256, "risk": pkg.level})
        self._save_state()
        return Entry(pkg.manifest, target, False)

    async def remove(self, app_id: str) -> None:
        entry = self.entry(app_id)
        if entry.builtin:
            raise ManagerError("Las APPs incluidas no se pueden quitar (solo desactivar)")
        await self.disable(app_id)
        shutil.rmtree(entry.directory, ignore_errors=True)
        self._state.pop(app_id, None)
        self._save_state()
        if self.data_dir:
            (self.data_dir / "app-data" / f"{app_id}.json").unlink(missing_ok=True)

    # --- lectura -----------------------------------------------------------------------------

    def files(self, entry: Entry) -> dict[str, bytes]:
        out: dict[str, bytes] = {}
        for path in sorted(entry.directory.rglob("*")):
            if not path.is_file() or "__pycache__" in path.parts or path.suffix.lower() not in ALLOWED_EXT:
                continue
            out[path.relative_to(entry.directory).as_posix()] = path.read_bytes()
        return out

    def export(self, app_id: str) -> bytes:
        try:
            return export_zip(self.files(self.entry(app_id)))
        except PackageError as exc:
            raise ManagerError(str(exc)) from exc

    def source(self, app_id: str) -> dict[str, str]:
        """Código y manifiesto legibles (para revisarlos en el panel)."""
        return {n: d.decode("utf-8", errors="replace") for n, d in self.files(self.entry(app_id)).items() if n.endswith((".py", ".json"))}

    def _lint_level(self, entry: Entry) -> str:
        if entry.builtin:
            return "builtin"
        modules = frozenset(p.stem for p in entry.directory.glob("*.py"))
        for path in entry.directory.rglob("*.py"):
            report = lint_source(path.read_text(encoding="utf-8", errors="replace"), filename=path.name, local_modules=modules)
            if report.level != "safe":
                return "advanced"
        return "safe"

    def _with_ai_options(self, setting: dict[str, Any]) -> dict[str, Any]:
        """Los ajustes `ai_model` ofrecen los modelos que la persona ha añadido en la pestaña IA."""
        if setting["type"] != "ai_model":
            return setting
        ai = self.services.ai
        options = [{"value": "", "label": "El modelo activo (pestaña IA)"}]
        for m in ai.registry.models:
            ok, why = ai._usable(m)
            options.append({"value": m["id"], "label": m["label"] + ("" if ok else f" ({why.lower()})")})
        return {**setting, "options": options}

    def list(self) -> dict[str, Any]:
        found, broken = self.discover()
        apps = []
        for app_id, entry in found.items():
            state = self._state.get(app_id, {})
            plugin = self._plugins.get(app_id)
            public = entry.manifest.public()
            public["settings"] = [self._with_ai_options(s) for s in public["settings"]]
            apps.append({
                **public,
                "builtin": entry.builtin,
                "enabled": plugin is not None,
                "level": self._lint_level(entry),
                "source": state.get("source", ""),
                "settings_values": self._settings_of(entry),
                "error": (plugin.ctx.error if plugin else "") or self._errors.get(app_id, ""),
                "log": list(plugin.ctx.logs)[-20:] if plugin else [],
            })
        return {"apps": apps, "broken": [{"folder": k, "error": v} for k, v in broken.items()]}
