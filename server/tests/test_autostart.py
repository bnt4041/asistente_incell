import uuid

import pytest

from asistente import autostart

pytestmark = pytest.mark.skipif(not autostart.supported(), reason="solo Windows")


@pytest.fixture
def scratch_key():
    """Clave de registro desechable: los tests nunca tocan la clave `Run` real del usuario."""
    import winreg

    key = rf"Software\AsistenteTest-{uuid.uuid4().hex}"
    yield key
    try:
        winreg.DeleteKey(winreg.HKEY_CURRENT_USER, key)
    except FileNotFoundError:
        pass


def test_activar_y_desactivar(scratch_key):
    assert autostart.is_enabled(scratch_key) is False
    autostart.set_enabled(True, scratch_key, command='"C:\\x\\Asistente.exe" --background')
    assert autostart.is_enabled(scratch_key) is True
    autostart.set_enabled(False, scratch_key)
    assert autostart.is_enabled(scratch_key) is False


def test_desactivar_sin_haberlo_activado_no_falla(scratch_key):
    autostart.set_enabled(False, scratch_key)
    assert autostart.is_enabled(scratch_key) is False


def test_el_valor_guardado_es_el_comando(scratch_key):
    import winreg

    autostart.set_enabled(True, scratch_key, command="cmd-de-prueba")
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, scratch_key) as handle:
        assert winreg.QueryValueEx(handle, autostart.VALUE_NAME)[0] == "cmd-de-prueba"


def test_comando_por_defecto_en_desarrollo_no_abre_consola():
    command = autostart.default_command()
    assert "--background" in command and command.startswith('"')
