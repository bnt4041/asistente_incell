import json
from pathlib import Path

import pytest

from asistente import claude_settings as cs

HANDLER = cs.hook_handler(Path("C:/data/asistente/config.json"), python="C:/venv/Scripts/python.exe")
OTHER_HOOK = {"matcher": "Bash", "hooks": [{"type": "command", "command": "echo otro"}]}


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def test_handler_usa_forma_exec_con_rutas_posix():
    assert HANDLER == {
        "type": "command",
        "command": "C:/venv/Scripts/python.exe",
        "args": ["-m", "asistente.claude_hook", "--config", "C:/data/asistente/config.json"],
        "timeout": 10,
    }


def test_handler_del_exe_empaquetado_usa_el_flag_del_propio_ejecutable(monkeypatch):
    monkeypatch.setattr(cs.sys, "frozen", True, raising=False)
    monkeypatch.setattr(cs.sys, "executable", "C:\\Apps\\Asistente\\Asistente.exe")
    handler = cs.hook_handler(Path("C:/data/asistente/config.json"))
    assert handler["command"] == "C:/Apps/Asistente/Asistente.exe"
    assert handler["args"] == ["--claude-hook", "--config", "C:/data/asistente/config.json"]


def test_desinstala_tambien_el_manejador_del_exe(tmp_path, monkeypatch):
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"hooks": {"Stop": [OTHER_HOOK]}}), encoding="utf-8")
    monkeypatch.setattr(cs.sys, "frozen", True, raising=False)
    exe_handler = cs.hook_handler(Path("C:/data/config.json"))
    cs.install(path, exe_handler)
    assert cs.status(path, exe_handler)["installed"] is True
    cs.uninstall(path)
    assert read(path) == {"hooks": {"Stop": [OTHER_HOOK]}}


def test_instala_en_fichero_inexistente(tmp_path):
    path = tmp_path / ".claude" / "settings.json"
    cs.install(path, HANDLER)
    data = read(path)
    assert set(data["hooks"]) == {"Stop", "Notification"}
    assert data["hooks"]["Stop"] == [{"hooks": [HANDLER]}]
    assert cs.status(path, HANDLER)["installed"] is True


def test_conserva_ajustes_y_hooks_ajenos(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text(
        json.dumps({"permissions": {"allow": ["Bash(ls)"]}, "hooks": {"Stop": [OTHER_HOOK], "PreToolUse": [OTHER_HOOK]}}),
        encoding="utf-8",
    )
    cs.install(path, HANDLER)
    data = read(path)
    assert data["permissions"] == {"allow": ["Bash(ls)"]}
    assert data["hooks"]["PreToolUse"] == [OTHER_HOOK]
    assert data["hooks"]["Stop"][0] == OTHER_HOOK and len(data["hooks"]["Stop"]) == 2


def test_instalar_dos_veces_no_duplica_ni_hace_copias_extra(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text("{}", encoding="utf-8")
    cs.install(path, HANDLER)
    cs.install(path, HANDLER)
    assert len(read(path)["hooks"]["Stop"]) == 1
    assert len(list(tmp_path.glob("settings.json.bak-*"))) == 1  # solo la del primer cambio


def test_instalacion_con_otra_ruta_se_sustituye(tmp_path):
    path = tmp_path / "settings.json"
    old = cs.hook_handler(Path("C:/old/config.json"), python="C:/old/python.exe")
    cs.install(path, old)
    assert cs.status(path, HANDLER)["events"] == {"Stop": "outdated", "Notification": "outdated"}
    cs.install(path, HANDLER)
    data = read(path)
    assert data["hooks"]["Stop"] == [{"hooks": [HANDLER]}]
    assert cs.status(path, HANDLER)["installed"] is True


def test_desinstala_solo_lo_nuestro_y_poda(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"theme": "dark", "hooks": {"Stop": [OTHER_HOOK]}}), encoding="utf-8")
    cs.install(path, HANDLER)
    cs.uninstall(path)
    assert read(path) == {"theme": "dark", "hooks": {"Stop": [OTHER_HOOK]}}


def test_desinstala_y_elimina_la_clave_hooks_vacia(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"theme": "dark"}), encoding="utf-8")
    cs.install(path, HANDLER)
    cs.uninstall(path)
    assert read(path) == {"theme": "dark"}


def test_desinstalar_sin_fichero_no_crea_nada(tmp_path):
    path = tmp_path / "settings.json"
    cs.uninstall(path)
    assert not path.exists()


def test_json_invalido_no_se_toca(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text("{ esto no es json", encoding="utf-8")
    with pytest.raises(cs.SettingsError):
        cs.install(path, HANDLER)
    assert path.read_text(encoding="utf-8") == "{ esto no es json"
    assert cs.status(path, HANDLER)["error"]


def test_acepta_bom_utf8(tmp_path):
    path = tmp_path / "settings.json"
    path.write_bytes(b"\xef\xbb\xbf" + json.dumps({"a": 1}).encode())
    cs.install(path, HANDLER)
    assert read(path)["a"] == 1


def test_hooks_con_forma_inesperada_se_rechaza(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"hooks": ["no", "es", "un", "objeto"]}), encoding="utf-8")
    with pytest.raises(cs.SettingsError):
        cs.install(path, HANDLER)
