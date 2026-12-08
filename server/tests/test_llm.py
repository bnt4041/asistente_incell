"""Modelos de IA: proveedores, registro, formato OpenAI, motor local (llama.cpp) y rutas del panel."""

import hashlib
import io
import json
import threading
import time
import urllib.error
import zipfile
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from asistente import ai as ai_mod
from asistente.ai import AIError, AIService
from asistente.llm import chat as chat_mod
from asistente.llm import local as local_mod
from asistente.llm.chat import ChatError, openai_complete
from asistente.llm.local import LocalEngine, LocalError
from asistente.llm.providers import ProviderError, clean_base_url
from asistente.llm.registry import Registry
from asistente.secrets_store import MemoryStore

from conftest import ADMIN, make_client


@pytest.fixture(autouse=True)
def _supported(monkeypatch):
    monkeypatch.setattr(local_mod, "runtime_supported", lambda: True)


# --- direcciones y registro ------------------------------------------------------------------------


def test_base_url_validation():
    assert clean_base_url(" https://api.deepseek.com/ ") == "https://api.deepseek.com"
    assert clean_base_url("http://localhost:1234/v1") == "http://localhost:1234/v1"
    assert clean_base_url("http://192.168.0.5:8080/v1") == "http://192.168.0.5:8080/v1"
    for bad in ("http://api.ejemplo.com/v1", "ftp://x.com", "https://user:pw@x.com", "https://x.com/v1?k=1", "javascript:alert(1)", "https://"):
        with pytest.raises(ProviderError):
            clean_base_url(bad)


def test_registry_persists_validates_and_resets_active(tmp_path):
    path = tmp_path / "llm.json"
    reg = Registry(path)
    reg.add("openai", "gpt-4o-mini", "Rápido")
    reg.add("deepseek", "deepseek-chat")
    reg.set_active("openai/gpt-4o-mini")
    reg.set_custom_base_url("http://localhost:1234/v1")
    again = Registry(path)
    assert [m["id"] for m in again.models] == ["openai/gpt-4o-mini", "deepseek/deepseek-chat"]
    assert again.active == "openai/gpt-4o-mini" and again.custom_base_url == "http://localhost:1234/v1"
    assert again.models[0]["label"] == "Rápido" and again.models[1]["label"] == "deepseek-chat"
    again.add("openai", "gpt-4o-mini", "Otro nombre")  # no duplica
    assert len(again.models) == 2 and again.get("openai/gpt-4o-mini")["label"] == "Otro nombre"
    assert again.remove("openai/gpt-4o-mini") and again.active is None
    for provider, model in (("nope", "x"), ("openai", "con espacios"), ("openai", "../x"), ("openai", "")):
        with pytest.raises(ProviderError):
            again.add(provider, model)
    with pytest.raises(ProviderError):
        again.set_active("no/existe")


def test_registry_ignores_corrupt_file(tmp_path):
    (tmp_path / "llm.json").write_text("{no json", encoding="utf-8")
    assert Registry(tmp_path / "llm.json").models == []
    (tmp_path / "llm.json").write_text(json.dumps({"models": [{"provider": "x", "model": "y"}, 5], "active": "x/y"}), encoding="utf-8")
    reg = Registry(tmp_path / "llm.json")
    assert reg.models == [] and reg.active is None


# --- formato OpenAI -------------------------------------------------------------------------------------


class FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def fake_urlopen(reply, seen):
    def opener(request, timeout=None):
        seen.append((request.full_url, dict(request.header_items()), json.loads(request.data)))
        if isinstance(reply, Exception):
            raise reply
        return FakeResponse(json.dumps(reply).encode())

    return opener


def test_openai_complete_request_and_think_stripping(monkeypatch):
    seen = []
    reply = {"choices": [{"message": {"content": "<think>razono</think>Hola"}}]}
    monkeypatch.setattr(chat_mod.urllib.request, "urlopen", fake_urlopen(reply, seen))
    assert openai_complete("https://api.deepseek.com", "sk-k", "deepseek-chat", "sys", "user", max_tokens=50) == "Hola"
    url, headers, body = seen[0]
    assert url == "https://api.deepseek.com/chat/completions"
    assert headers["Authorization"] == "Bearer sk-k"
    assert body["max_tokens"] == 50 and body["messages"][0] == {"role": "system", "content": "sys"}
    openai_complete("https://api.openai.com/v1", "k", "gpt-4o-mini", "s", "u", max_tokens=7)
    assert seen[1][2]["max_completion_tokens"] == 7 and "max_tokens" not in seen[1][2]
    openai_complete("http://localhost:1234/v1", "", "m", "s", "u")
    assert "Authorization" not in seen[2][1]


@pytest.mark.parametrize(
    "code,fragment",
    [(401, "rechazó la clave"), (404, "no conoce el modelo"), (429, "Demasiadas"), (500, "error 500")],
)
def test_openai_complete_http_errors(monkeypatch, code, fragment):
    error = urllib.error.HTTPError("u", code, "x", {}, io.BytesIO(json.dumps({"error": {"message": "detalle"}}).encode()))
    monkeypatch.setattr(chat_mod.urllib.request, "urlopen", fake_urlopen(error, []))
    with pytest.raises(ChatError, match=fragment):
        openai_complete("https://x.com/v1", "k", "m", "s", "u")


def test_openai_complete_network_and_empty(monkeypatch):
    monkeypatch.setattr(chat_mod.urllib.request, "urlopen", fake_urlopen(urllib.error.URLError("sin red"), []))
    with pytest.raises(ChatError, match="No se pudo conectar"):
        openai_complete("https://x.com/v1", "k", "m", "s", "u")
    monkeypatch.setattr(chat_mod.urllib.request, "urlopen", fake_urlopen({"choices": [{"message": {"content": "  "}}]}, []))
    with pytest.raises(ChatError, match="vacía"):
        openai_complete("https://x.com/v1", "k", "m", "s", "u")


# --- AIService: elección de modelo --------------------------------------------------------------------


def test_service_routes_to_the_active_model(monkeypatch):
    calls = []
    monkeypatch.setattr(ai_mod, "openai_complete", lambda base, key, model, s, u, **kw: calls.append(("openai", base, key, model)) or "openai-ok")
    monkeypatch.setattr(ai_mod, "anthropic_complete", lambda key, model, s, u, **kw: calls.append(("anthropic", key, model)) or "claude-ok")
    store = MemoryStore()
    ai = AIService(store, environ={})
    with pytest.raises(AIError, match="clave de la API de Anthropic"):
        ai.complete("s", "u")  # sin modelo activo ni clave
    ai.set_provider_key("anthropic", "sk-ant-" + "a" * 30)
    assert ai.complete("s", "u") == "claude-ok" and calls[-1][2] == ai.model  # automático = Claude por defecto

    ai.registry.add("deepseek", "deepseek-chat")
    ai.registry.set_active("deepseek/deepseek-chat")
    with pytest.raises(AIError, match="clave de DeepSeek"):
        ai.complete("s", "u")
    assert ai.status()["configured"] is False and ai.status()["provider"] == "deepseek"
    ai.set_provider_key("deepseek", "sk-" + "d" * 30)
    assert ai.complete("s", "u") == "openai-ok" and calls[-1] == ("openai", "https://api.deepseek.com", "sk-" + "d" * 30, "deepseek-chat")
    assert ai.status()["configured"] is True and ai.status()["model"] == "deepseek-chat"

    ai.registry.add("custom", "mi-modelo")
    ai.registry.set_active("custom/mi-modelo")
    with pytest.raises(AIError, match="dirección"):
        ai.complete("s", "u")
    ai.registry.set_custom_base_url("http://localhost:1234/v1")
    assert ai.complete("s", "u") == "openai-ok" and calls[-1][1:] == ("http://localhost:1234/v1", "", "mi-modelo")  # sin clave: opcional


def test_service_keys_are_validated_separately_and_env_is_used():
    ai = AIService(MemoryStore(), environ={"OPENAI_API_KEY": "sk-" + "e" * 30})
    assert ai.key_for("openai") == ("sk-" + "e" * 30, "env")
    ai.set_provider_key("openai", "sk-proj-" + "s" * 30)
    assert ai.key_for("openai")[1] == "store"
    ai.clear_provider_key("openai")
    assert ai.key_for("openai")[1] == "env"
    for provider, bad in (("openai", "con espacios dentro"), ("deepseek", "x"), ("local", "sk-" + "a" * 30), ("nope", "sk-" + "a" * 30)):
        with pytest.raises(AIError):
            ai.set_provider_key(provider, bad)


def test_state_never_contains_keys():
    secret = "sk-ant-" + "z" * 30
    ai = AIService(MemoryStore(), environ={})
    ai.set_key(secret)
    assert secret not in json.dumps(ai.state())
    state = ai.state()
    assert {p["id"] for p in state["providers"]} == {"anthropic", "openai", "deepseek", "custom", "local"}
    assert next(p for p in state["providers"] if p["id"] == "anthropic")["key_configured"] is True


# --- motor local ----------------------------------------------------------------------------------------


class FakeHttp:
    def __init__(self, files=None, headers=None):
        self.files = files or {}  # url -> bytes
        self.headers = headers or {}  # url -> cabeceras de HEAD
        self.opened = []

    def head(self, url, timeout=30):
        return self.headers[url]

    def open(self, url, headers=None, timeout=30):
        self.opened.append((url, headers))
        data = self.files[url]
        start = int((headers or {}).get("Range", "bytes=0-")[6:-1] or 0)
        response = FakeResponse(data[start:])
        response.status = 206 if start else 200
        return response


def make_engine(tmp_path, http, **kw):
    return LocalEngine(tmp_path / "llm", http=http, **kw)


MODEL_URL = "https://huggingface.co/u/r-GGUF/resolve/main/m-Q4.gguf"


def model_http(data=b"x" * 5000, etag=None):
    etag = etag or hashlib.sha256(data).hexdigest()
    return FakeHttp({MODEL_URL: data}, {MODEL_URL: {"x-linked-etag": f'"{etag}"', "x-linked-size": str(len(data))}})


def test_model_download_verifies_hash_and_registers(tmp_path):
    added = []
    engine = make_engine(tmp_path, model_http(), on_model_added=added.append)
    engine.download_model("u/r-GGUF", "m-Q4.gguf")
    engine.wait()
    job = engine.status()["job"]
    assert job["state"] == "done" and job["done"] == job["total"] == 5000
    assert (tmp_path / "llm" / "models" / "m-Q4.gguf").read_bytes() == b"x" * 5000
    assert not list((tmp_path / "llm" / "models").glob("*.part")) and added == ["m-Q4.gguf"]
    assert engine.models() == [{"file": "m-Q4.gguf", "size": 5000}]


def test_model_with_wrong_hash_is_discarded(tmp_path):
    engine = make_engine(tmp_path, model_http(etag="0" * 64))
    engine.download_model("u/r-GGUF", "m-Q4.gguf")
    engine.wait()
    job = engine.status()["job"]
    assert job["state"] == "error" and "huella" in job["error"]
    assert engine.models() == [] and not list((tmp_path / "llm" / "models").glob("*"))


def test_model_without_published_hash_is_refused(tmp_path):
    http = FakeHttp({MODEL_URL: b"x"}, {MODEL_URL: {}})
    engine = make_engine(tmp_path, http)
    engine.download_model("u/r-GGUF", "m-Q4.gguf")
    engine.wait()
    assert engine.status()["job"]["state"] == "error" and engine.models() == []


def test_download_resumes_a_partial_file(tmp_path):
    data = bytes(range(256)) * 20
    http = model_http(data)
    models = tmp_path / "llm" / "models"
    models.mkdir(parents=True)
    (models / "m-Q4.gguf.part").write_bytes(data[:1000])
    engine = make_engine(tmp_path, http)
    engine.download_model("u/r-GGUF", "m-Q4.gguf")
    engine.wait()
    assert engine.status()["job"]["state"] == "done" and http.opened[0][1] == {"Range": "bytes=1000-"}
    assert (models / "m-Q4.gguf").read_bytes() == data


def test_download_input_validation_and_single_job(tmp_path):
    engine = make_engine(tmp_path, model_http())
    for repo, file in (("../x", "a.gguf"), ("u/r", "a.exe"), ("u/r", "../a.gguf"), ("sinbarra", "a.gguf"), ("u/r", "a b.gguf")):
        with pytest.raises(LocalError):
            engine.download_model(repo, file)
    gate = threading.Event()

    class Slow(FakeHttp):
        def open(self, url, headers=None, timeout=30):
            gate.wait(5)
            return super().open(url, headers, timeout)

    data = b"y" * 100
    slow = Slow({MODEL_URL: data}, {MODEL_URL: {"x-linked-etag": hashlib.sha256(data).hexdigest(), "x-linked-size": "100"}})
    engine = make_engine(tmp_path, slow)
    engine.download_model("u/r-GGUF", "m-Q4.gguf")
    with pytest.raises(LocalError, match="descarga en curso"):
        engine.download_model("u/r-GGUF", "m-Q4.gguf")
    gate.set()
    engine.wait()


def test_cancel_keeps_part_file_and_reports_canceled(tmp_path):
    started, release = threading.Event(), threading.Event()
    data = b"z" * (3 * local_mod.CHUNK)

    class Blocking(FakeHttp):
        def open(self, url, headers=None, timeout=30):
            response = super().open(url, headers, timeout)
            real_read = response.read

            def read(n):
                started.set()
                release.wait(5)
                return real_read(n)

            response.read = read
            return response

    http = Blocking({MODEL_URL: data}, {MODEL_URL: {"x-linked-etag": hashlib.sha256(data).hexdigest(), "x-linked-size": str(len(data))}})
    engine = make_engine(tmp_path, http)
    engine.download_model("u/r-GGUF", "m-Q4.gguf")
    assert started.wait(5)
    assert engine.cancel() is True
    release.set()
    engine.wait()
    assert engine.status()["job"]["state"] == "canceled" and engine.models() == []


def runtime_zip(extra=None, with_server=True):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        if with_server:
            zf.writestr("llama-server.exe", b"MZ fake")
        zf.writestr("ggml.dll", b"dll")
        for name, content in (extra or {}).items():
            zf.writestr(name, content)
    return buf.getvalue()


def runtime_engine(tmp_path, monkeypatch, blob, sha=None):
    spec = dict(local_mod.RUNTIMES["cpu"], sha256=sha or hashlib.sha256(blob).hexdigest(), size=len(blob))
    monkeypatch.setitem(local_mod.RUNTIMES, "cpu", spec)
    url = local_mod.RUNTIME_URL.format(tag=local_mod.RUNTIME_TAG, file=spec["file"])
    return make_engine(tmp_path, FakeHttp({url: blob}))


def test_runtime_install_verifies_and_extracts(tmp_path, monkeypatch):
    engine = runtime_engine(tmp_path, monkeypatch, runtime_zip())
    assert engine.runtime_variant() is None
    engine.install_runtime("cpu")
    engine.wait()
    assert engine.status()["job"]["state"] == "done" and engine.runtime_variant() == "cpu"
    assert (tmp_path / "llm" / "runtime" / f"{local_mod.RUNTIME_TAG}-cpu" / "ggml.dll").is_file()


def test_runtime_with_wrong_hash_or_bad_content_is_rejected(tmp_path, monkeypatch):
    engine = runtime_engine(tmp_path, monkeypatch, runtime_zip(), sha="1" * 64)
    engine.install_runtime("cpu")
    engine.wait()
    assert engine.status()["job"]["state"] == "error" and engine.runtime_variant() is None

    engine = runtime_engine(tmp_path / "b", monkeypatch, runtime_zip(with_server=False))
    engine.install_runtime("cpu")
    engine.wait()
    assert "llama-server.exe" in engine.status()["job"]["error"] and engine.runtime_variant() is None

    engine = runtime_engine(tmp_path / "c", monkeypatch, runtime_zip({"../evil.dll": b"x"}))
    engine.install_runtime("cpu")
    engine.wait()
    assert engine.status()["job"]["state"] == "error" and not (tmp_path / "c" / "llm" / "evil.dll").exists()


def test_unknown_runtime_variant_and_unsupported_platform(tmp_path, monkeypatch):
    engine = make_engine(tmp_path, FakeHttp())
    with pytest.raises(LocalError):
        engine.install_runtime("cuda")
    monkeypatch.setattr(local_mod, "runtime_supported", lambda: False)
    assert engine.status()["available"] is False
    with pytest.raises(LocalError, match="no está disponible"):
        engine.install_runtime("cpu")
    assert LocalEngine(None).status()["available"] is False  # sin carpeta de datos (pruebas)


class FakeLlamaServer:
    """Un `llama-server` de mentira: escucha donde le piden y responde como el de verdad."""

    def __init__(self, args):
        self.args = args
        port = int(args[args.index("--port") + 1])
        self.key = args[args.index("--api-key") + 1]
        outer = self
        self.requests = []

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _auth(self):
                return self.headers.get("authorization") == f"Bearer {outer.key}"

            def do_GET(self):
                self.send_response(200 if self._auth() else 401)
                self.end_headers()
                self.wfile.write(b"{}")

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["content-length"])))
                outer.requests.append(body)
                payload = json.dumps({"choices": [{"message": {"content": "Hola, mundo"}}]}).encode()
                self.send_response(200 if self._auth() else 401)
                self.send_header("content-length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

        self.httpd = HTTPServer(("127.0.0.1", port), Handler)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.alive = True

    def poll(self):
        return None if self.alive else 0

    def terminate(self):
        self.alive = False
        self.httpd.shutdown()
        self.httpd.server_close()

    def wait(self, timeout=None):
        return 0

    def kill(self):
        self.terminate()


def installed_engine(tmp_path, procs):
    engine = make_engine(tmp_path, FakeHttp(), popen=lambda args, **kw: procs.append(FakeLlamaServer(args)) or procs[-1])
    runtime = tmp_path / "llm" / "runtime" / f"{local_mod.RUNTIME_TAG}-cpu"
    runtime.mkdir(parents=True)
    (runtime / "llama-server.exe").write_bytes(b"MZ")
    models = tmp_path / "llm" / "models"
    models.mkdir(parents=True)
    for name in ("a.gguf", "b.gguf"):
        (models / name).write_bytes(b"gguf")
    return engine


def test_engine_starts_lazily_reuses_and_switches_models(tmp_path):
    procs = []
    engine = installed_engine(tmp_path, procs)
    assert procs == [] and engine.status()["running"] == ""
    assert engine.complete("a.gguf", "sys", "hola") == "Hola, mundo"
    args = procs[0].args
    assert args[args.index("--host") + 1] == "127.0.0.1" and "--api-key" in args and "--jinja" in args
    assert procs[0].requests[0]["model"] == "a.gguf"
    engine.complete("a.gguf", "sys", "otra")
    assert len(procs) == 1  # reutiliza el servidor
    assert engine.status()["running"] == "a.gguf"
    engine.complete("b.gguf", "sys", "cambio")
    assert len(procs) == 2 and procs[0].alive is False and engine.status()["running"] == "b.gguf"
    engine.stop()
    assert procs[1].alive is False and engine.status()["running"] == ""


def test_engine_errors_are_clear(tmp_path):
    engine = make_engine(tmp_path, FakeHttp())
    with pytest.raises(LocalError, match="instalar el motor"):
        engine.complete("a.gguf", "s", "u")
    procs = []
    engine = installed_engine(tmp_path / "x", procs)
    with pytest.raises(LocalError, match="no está descargado"):
        engine.complete("nada.gguf", "s", "u")
    with pytest.raises(LocalError):
        engine.complete("../a.gguf", "s", "u")

    class Dies:
        def poll(self):
            return 1

    broken = installed_engine(tmp_path / "y", [])
    broken._popen = lambda args, **kw: Dies()
    with pytest.raises(LocalError, match="se cerró al arrancar"):
        broken.complete("a.gguf", "s", "u")


def test_delete_model_stops_it_and_unregisters(tmp_path):
    procs, removed = [], []
    engine = installed_engine(tmp_path, procs)
    engine._on_removed = removed.append
    engine.complete("a.gguf", "s", "u")
    assert engine.delete_model("a.gguf") is True
    assert procs[0].alive is False and removed == ["a.gguf"] and [m["file"] for m in engine.models()] == ["b.gguf"]


def test_service_runs_local_models_end_to_end(tmp_path):
    procs = []
    ai = AIService(MemoryStore(), environ={}, data_dir=tmp_path, popen=lambda args, **kw: procs.append(FakeLlamaServer(args)) or procs[-1])
    runtime = tmp_path / "llm" / "runtime" / f"{local_mod.RUNTIME_TAG}-cpu"
    runtime.mkdir(parents=True)
    (runtime / "llama-server.exe").write_bytes(b"MZ")
    (tmp_path / "llm" / "models").mkdir(parents=True)
    (tmp_path / "llm" / "models" / "Qwen3-4B-Instruct-2507-Q4_K_M.gguf").write_bytes(b"gguf")
    ai.local._on_added("Qwen3-4B-Instruct-2507-Q4_K_M.gguf")  # lo que hace la descarga al terminar
    entry = ai.registry.get("local/Qwen3-4B-Instruct-2507-Q4_K_M.gguf")
    assert entry["label"] == "Qwen3 4B Instruct"
    ai.registry.set_active(entry["id"])
    assert ai.status()["configured"] is True and ai.complete("s", "u") == "Hola, mundo"
    ai.shutdown()
    assert procs[0].alive is False
    # el registro sobrevive a un reinicio
    assert AIService(MemoryStore(), environ={}, data_dir=tmp_path).registry.active == entry["id"]


# --- precarga («IA local lista») -----------------------------------------------------------------------------


def wait_for(cond, timeout=5.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.02)
    return False


def test_preload_loads_in_background_and_is_reused_by_the_first_prompt(tmp_path):
    procs = []
    engine = installed_engine(tmp_path, procs)
    assert engine.preload("a.gguf") is True
    assert wait_for(lambda: engine.status()["running"] == "a.gguf" and not engine.status()["loading"])
    assert engine.preload("a.gguf") is False  # ya está cargado
    assert engine.complete("a.gguf", "s", "hola") == "Hola, mundo"
    assert len(procs) == 1  # la primera pregunta no arranca otro servidor
    assert engine.preload("nada.gguf") is False and engine.preload("../a.gguf") is False
    engine.stop()


def test_preload_shows_loading_and_status_does_not_block(tmp_path):
    release, started = threading.Event(), threading.Event()
    procs = []

    def slow_popen(args, **kw):
        started.set()
        release.wait(5)
        procs.append(FakeLlamaServer(args))
        return procs[-1]

    engine = installed_engine(tmp_path, [])
    engine._popen = slow_popen
    assert engine.preload("a.gguf") is True
    assert started.wait(5)
    assert engine.status()["loading"] == "a.gguf" and engine.status()["running"] == ""  # no se cuelga esperando la carga
    assert engine.preload("a.gguf") is False and engine.process_id() is None
    release.set()
    assert wait_for(lambda: engine.status()["running"] == "a.gguf")
    assert engine.status()["loading"] == ""
    engine.stop()


def test_preload_failure_is_reported_not_raised(tmp_path):
    class Dies:
        def poll(self):
            return 1

    engine = installed_engine(tmp_path, [])
    engine._popen = lambda args, **kw: Dies()
    assert engine.preload("a.gguf") is True
    assert wait_for(lambda: not engine.status()["loading"])
    assert engine.status()["running"] == "" and "se cerró al arrancar" in engine.status()["error"]


def test_keep_ready_disables_the_idle_unload(tmp_path):
    procs = []
    engine = installed_engine(tmp_path, procs)
    engine._idle_seconds = 0.2
    engine.keep_ready = True
    engine.complete("a.gguf", "s", "u")
    time.sleep(0.5)
    assert engine.status()["running"] == "a.gguf" and procs[0].alive  # sigue ahí pasado el tiempo de inactividad
    engine.set_keep_ready(False)  # al quitarlo vuelve a valer la inactividad
    assert wait_for(lambda: engine.status()["running"] == "")
    assert procs[0].alive is False
    engine.complete("a.gguf", "s", "u")
    engine.set_keep_ready(True)  # y al ponerlo cancela el temporizador pendiente
    time.sleep(0.5)
    assert engine.status()["running"] == "a.gguf"
    engine.stop()


def service_with_local(tmp_path, procs):
    ai = AIService(MemoryStore(), environ={}, data_dir=tmp_path, popen=lambda args, **kw: procs.append(FakeLlamaServer(args)) or procs[-1])
    runtime = tmp_path / "llm" / "runtime" / f"{local_mod.RUNTIME_TAG}-cpu"
    runtime.mkdir(parents=True)
    (runtime / "llama-server.exe").write_bytes(b"MZ")
    (tmp_path / "llm" / "models").mkdir(parents=True)
    (tmp_path / "llm" / "models" / "a.gguf").write_bytes(b"gguf")
    ai.local._on_added("a.gguf")
    return ai


def test_service_warm_only_for_a_ready_local_model(tmp_path):
    procs = []
    ai = service_with_local(tmp_path, procs)
    assert ai.warm() is False  # sin modelo activo
    ai.registry.add("openai", "gpt-4o-mini")
    ai.registry.set_active("openai/gpt-4o-mini")
    assert ai.warm() is False and procs == []  # la nube no se «calienta»
    assert ai.warm("local/a.gguf") is True  # un modelo concreto, aunque no sea el activo
    assert wait_for(lambda: ai.local.status()["running"] == "a.gguf")
    assert ai.warm("local/a.gguf") is False
    ai.shutdown()


def test_keep_ready_setting_persists_preloads_on_start_and_can_be_turned_off(tmp_path):
    procs = []
    ai = service_with_local(tmp_path, procs)
    assert ai.registry.keep_ready is True and ai.local.keep_ready is True and ai.state()["keep_ready"] is True  # por defecto
    ai.registry.set_active("local/a.gguf")
    assert ai.warm_on_start() is True
    assert wait_for(lambda: ai.local.status()["running"] == "a.gguf")
    ai.shutdown()

    ai.set_keep_ready(False)
    assert ai.local.keep_ready is False and ai.warm_on_start() is False and ai.local.status()["running"] == ""
    again = AIService(MemoryStore(), environ={}, data_dir=tmp_path)  # sobrevive a un reinicio
    assert again.registry.keep_ready is False and again.local.keep_ready is False
    ai.set_keep_ready(True)  # al activarlo carga el activo en segundo plano
    assert wait_for(lambda: ai.local.status()["running"] == "a.gguf")
    ai.shutdown()


def test_routes_preload_keep_ready_and_activation(cfg, settings_file, tmp_path):
    procs = []
    ai = service_with_local(tmp_path, procs)
    ai.registry.set_keep_ready(False)
    with make_client(cfg, settings_file, ai_service=ai) as client:
        assert client.post("/admin/llm/local/preload", json={"id": "no/existe"}, headers=ADMIN).status_code == 404
        r = client.post("/admin/llm/local/preload", json={"id": "local/a.gguf"}, headers=ADMIN)
        assert r.status_code == 200 and r.json()["local"]["loading"] in ("a.gguf", "")
        assert wait_for(lambda: client.get("/admin/llm").json()["local"]["running"] == "a.gguf")
        r = client.put("/admin/llm/local/keep-ready", json={"enabled": True}, headers=ADMIN)
        assert r.json()["keep_ready"] is True and r.json()["local"]["keep_ready"] is True
        r = client.post("/admin/llm/local/stop", json={}, headers=ADMIN)
        assert r.json()["local"]["running"] == ""
        client.put("/admin/llm/active", json={"id": "local/a.gguf"}, headers=ADMIN)  # elegirlo lo carga ya
        assert wait_for(lambda: client.get("/admin/llm").json()["local"]["running"] == "a.gguf")
        assert client.put("/admin/llm/local/keep-ready", json={"enabled": "quizá"}, headers=ADMIN).status_code == 422
        assert client.post("/admin/llm/local/preload", json={}).status_code in (400, 403)  # sin cabecera
    ai.shutdown()


# --- rutas del panel -------------------------------------------------------------------------------------


@pytest.fixture
def api(cfg, settings_file):
    ai = AIService(MemoryStore(), environ={})
    with make_client(cfg, settings_file, ai_service=ai) as client:
        client.ai = ai
        yield client


def test_routes_full_flow_without_leaking_keys(api):
    state = api.get("/admin/llm").json()
    assert state["active"] is None and state["status"]["configured"] is False
    secret = "sk-" + "q" * 30
    r = api.put("/admin/llm/providers/openai/key", json={"api_key": secret}, headers=ADMIN)
    assert r.status_code == 200 and secret not in r.text and secret not in api.get("/admin/llm").text
    assert next(p for p in r.json()["providers"] if p["id"] == "openai")["key_configured"] is True

    r = api.post("/admin/llm/models", json={"provider": "openai", "model": "gpt-4o-mini", "label": "Mini"}, headers=ADMIN)
    assert r.json()["models"][0]["ready"] is True
    r = api.put("/admin/llm/active", json={"id": "openai/gpt-4o-mini"}, headers=ADMIN)
    assert r.json()["active"] == "openai/gpt-4o-mini" and r.json()["status"]["label"] == "Mini"
    assert api.get("/admin/ai").json()["active"] == "openai/gpt-4o-mini"  # la ruta antigua refleja el modelo activo

    assert api.delete("/admin/llm/models/openai/gpt-4o-mini", headers=ADMIN).json()["models"] == []
    assert api.delete("/admin/llm/models/openai/gpt-4o-mini", headers=ADMIN).status_code == 404
    assert api.delete("/admin/llm/providers/openai/key", headers=ADMIN).json()["providers"][1]["key_configured"] is False


def test_routes_reject_bad_input(api):
    assert api.put("/admin/llm/providers/nope/key", json={"api_key": "x" * 30}, headers=ADMIN).status_code == 404
    assert api.put("/admin/llm/providers/openai/key", json={"api_key": "mal formato!"}, headers=ADMIN).status_code == 422
    assert api.put("/admin/llm/providers/local/key", json={"api_key": "x" * 30}, headers=ADMIN).status_code == 422
    assert api.post("/admin/llm/models", json={"provider": "openai", "model": "../x"}, headers=ADMIN).status_code == 422
    assert api.post("/admin/llm/models", json={"provider": "local", "model": "a.gguf"}, headers=ADMIN).status_code == 422
    assert api.put("/admin/llm/active", json={"id": "no/existe"}, headers=ADMIN).status_code == 422
    assert api.put("/admin/llm/providers/custom/url", json={"base_url": "http://evil.com/v1"}, headers=ADMIN).status_code == 422
    assert api.put("/admin/llm/providers/custom/url", json={"base_url": "http://localhost:1234/v1"}, headers=ADMIN).status_code == 200
    assert api.post("/admin/llm/local/models", json={"catalog_id": "no-existe"}, headers=ADMIN).status_code == 404
    assert api.post("/admin/llm/local/models", json={"repo": "../x", "file": "a.gguf"}, headers=ADMIN).status_code == 422
    assert api.post("/admin/llm/local/runtime", json={"variant": "cuda"}, headers=ADMIN).status_code == 422
    assert api.delete("/admin/llm/local/models/..%2Fa.gguf", headers=ADMIN).status_code in (404, 405, 422)


def test_routes_test_endpoint(api, monkeypatch):
    api.ai.registry.add("deepseek", "deepseek-chat")
    r = api.post("/admin/llm/test", json={"id": "deepseek/deepseek-chat"}, headers=ADMIN).json()
    assert r["ok"] is False and "clave de DeepSeek" in r["error"]
    monkeypatch.setattr(ai_mod, "openai_complete", lambda *a, **k: "OK")
    api.ai.set_provider_key("deepseek", "sk-" + "d" * 30)
    r = api.post("/admin/llm/test", json={"id": "deepseek/deepseek-chat"}, headers=ADMIN).json()
    assert r["ok"] is True and r["reply"] == "OK"
    assert api.post("/admin/llm/test", json={"id": "no/existe"}, headers=ADMIN).status_code == 404


def test_routes_are_local_only_and_need_the_admin_header(cfg, settings_file, api):
    assert api.put("/admin/llm/active", json={"id": None}).status_code in (400, 403)  # sin cabecera
    with make_client(cfg, settings_file, remote=True) as remote:
        assert remote.get("/admin/llm").status_code == 403
        assert remote.put("/admin/llm/providers/openai/key", json={"api_key": "x" * 30}, headers=ADMIN).status_code == 403
        assert remote.post("/admin/llm/local/runtime", json={"variant": "cpu"}, headers=ADMIN).status_code == 403
