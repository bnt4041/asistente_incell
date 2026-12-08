import pytest
from starlette.testclient import TestClient

from asistente.ai import AIService
from asistente.app import create_app
from asistente.config import Config
from asistente.plugins.claude_events import ClaudeEvents
from asistente.secrets_store import MemoryStore

ADMIN = {"X-Asistente-Admin": "1"}


@pytest.fixture
def cfg(tmp_path):
    # `path` en un directorio temporal: ningún test escribe en la configuración real.
    return Config(port=8765, token="tok", hook_secret="sec", path=tmp_path / "config.json")


@pytest.fixture
def settings_file(tmp_path):
    return tmp_path / "claude" / "settings.json"


def make_client(cfg, settings_file, *, remote=False, plugins=None, apk_file=None, ai_service=None):
    """Cliente de pruebas. `remote=True` simula una petición desde otro equipo de la red."""
    app = create_app(
        cfg,
        plugins=plugins if plugins is not None else [ClaudeEvents()],
        claude_settings_file=settings_file,
        # Un APK inexistente por defecto: ningún test depende del APK real del usuario.
        apk_file=apk_file if apk_file is not None else settings_file.parent / "no-apk.apk",
        # Sin tocar las credenciales reales ni la variable de entorno del usuario.
        ai_service=ai_service if ai_service is not None else AIService(MemoryStore(), environ={}),
    )
    ip = "192.168.0.50" if remote else "127.0.0.1"
    return TestClient(app, base_url="http://127.0.0.1:8765", client=(ip, 50000))


@pytest.fixture
def client(cfg, settings_file):
    with make_client(cfg, settings_file) as c:
        yield c
