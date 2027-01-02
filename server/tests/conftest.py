import pytest
from starlette.testclient import TestClient

from asistente.ai import AIService
from asistente.app import create_app
from asistente.config import Config
from asistente.appsys.catalog import RemoteCatalog
from asistente.appsys.package import PackageError
from asistente.appsys.stt import SttService
from asistente.claude_usage import ClaudeUsage, TranscriptUsage
from asistente.icons import IconService
from asistente.plugins.claude_events import ClaudeEvents
from asistente.bridge import BridgeClient
from asistente.secrets_store import MemoryStore

def _no_network(url, limit=0):
    raise PackageError("sin red en los tests")


ADMIN = {"X-Asistente-Admin": "1"}


@pytest.fixture
def cfg(tmp_path):
    # `path` en un directorio temporal: ningún test escribe en la configuración real.
    return Config(port=8765, token="tok", hook_secret="sec", path=tmp_path / "config.json")


@pytest.fixture
def settings_file(tmp_path):
    return tmp_path / "claude" / "settings.json"


def make_client(cfg, settings_file, *, claude_usage=None, remote=False, plugins=None, apk_file=None, ai_service=None, icon_service=None, remote_catalog=None, stt_service=None):
    """Cliente de pruebas. `remote=True` simula una petición desde otro equipo de la red."""
    app = create_app(
        cfg,
        plugins=plugins if plugins is not None else [ClaudeEvents()],
        claude_settings_file=settings_file,
        # Un APK inexistente por defecto: ningún test depende del APK real del usuario.
        apk_file=apk_file if apk_file is not None else settings_file.parent / "no-apk.apk",
        # Sin tocar las credenciales reales ni la variable de entorno del usuario.
        ai_service=ai_service if ai_service is not None else AIService(MemoryStore(), environ={}),
        # Sin consultar el Shell de Windows ni la red.
        icon_service=icon_service if icon_service is not None else IconService(
            extractor=lambda name: None, fetcher=lambda url: None
        ),
        # Sin red: el catálogo remoto falla de forma controlada; sin descargar modelos de voz.
        remote_catalog=remote_catalog if remote_catalog is not None else RemoteCatalog("https://catalogo.test/index.json", fetch=_no_network),
        stt_service=stt_service if stt_service is not None else SttService(None),
        # Sin tocar la clave real del puente (Administrador de credenciales) ni conectar con ningún relé.
        secret_store=MemoryStore(),
        bridge=BridgeClient(lambda: (False, "", ""), lambda: 8765),
        # Sin leer las sesiones reales de Claude Code del usuario.
        claude_usage=claude_usage if claude_usage is not None else ClaudeUsage(None, TranscriptUsage(root=settings_file.parent / "sin-sesiones")),
    )
    ip = "192.168.0.50" if remote else "127.0.0.1"
    return TestClient(app, base_url="http://127.0.0.1:8765", client=(ip, 50000))


@pytest.fixture
def client(cfg, settings_file):
    with make_client(cfg, settings_file) as c:
        yield c
