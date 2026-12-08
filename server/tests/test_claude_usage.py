"""Uso de Claude y de la IA en el widget «Equipo»: sesiones locales, límites del plan y línea de estado."""

import io
import json
import sys
import types
from datetime import datetime, timezone

import pytest
from conftest import ADMIN

from asistente import claude_settings, claude_statusline
from asistente.ai import AIError, AIService
from asistente.claude_usage import ClaudeLimits, ClaudeUsage, TranscriptUsage, fmt_remaining, fmt_tokens
from asistente.plugins.system_stats import SystemStats, ai_children, claude_children
from asistente.secrets_store import MemoryStore

NOW = datetime(2026, 12, 8, 20, 30, tzinfo=timezone.utc).timestamp()


def iso(seconds_ago: float) -> str:
    return datetime.fromtimestamp(NOW - seconds_ago, timezone.utc).isoformat().replace("+00:00", "Z")


def line(seconds_ago, msg="m1", req="r1", output=100, inp=10, create=0, model="claude-sonnet-5-5", kind="assistant"):
    usage = {"input_tokens": inp, "output_tokens": output, "cache_creation_input_tokens": create, "cache_read_input_tokens": 9999}
    entry = {"type": kind, "timestamp": iso(seconds_ago), "requestId": req, "message": {"id": msg, "model": model, "usage": usage}}
    return json.dumps(entry) + "\n"


@pytest.fixture
def transcripts(tmp_path):
    root = tmp_path / "projects"
    (root / "proyecto" / "sesion" / "subagents").mkdir(parents=True)
    return root, TranscriptUsage(root, clock=lambda: NOW)


# --- sesiones de Claude Code ----------------------------------------------------------------------------


def test_cuenta_tokens_sin_la_cache_leida_y_deduplica_respuestas(transcripts):
    root, usage = transcripts
    f = root / "proyecto" / "a.jsonl"
    # La misma respuesta se anota varias veces mientras se escribe: cuenta la última (la más completa).
    f.write_text(line(600, output=50) + line(590, output=400, create=1000) + line(300, msg="m2", req="r2", output=200), encoding="utf-8")
    usage.refresh()
    snap = usage.snapshot()
    assert snap["seven_day"] == {"tokens": (10 + 400 + 1000) + (10 + 200), "messages": 2}
    assert snap["five_hour"]["messages"] == 2 and snap["any"] is True


def test_incluye_subagentes_e_ignora_lo_que_no_es_respuesta(transcripts):
    root, usage = transcripts
    (root / "proyecto" / "sesion" / "subagents" / "agent-1.jsonl").write_text(line(100, msg="s1", req="s1"), encoding="utf-8")
    (root / "proyecto" / "b.jsonl").write_text(
        line(90, msg="u", req="u", kind="user") + line(80, msg="x", req="x", model="<synthetic>") + "no es json\n" + '{"type":"assistant","output_tokens"\n',
        encoding="utf-8",
    )
    usage.refresh()
    assert usage.snapshot()["seven_day"]["messages"] == 1


def test_ventana_de_cinco_horas_empieza_en_la_hora_en_punto(transcripts):
    root, usage = transcripts
    # Mensajes a 6 h y a 1 h (bloques distintos): solo el último está activo; empieza a las 19:00 y reinicia a las 00:00.
    (root / "proyecto" / "a.jsonl").write_text(line(6 * 3600, msg="a", req="a") + line(3600, msg="b", req="b"), encoding="utf-8")
    usage.refresh()
    five = usage.snapshot()["five_hour"]
    assert five["messages"] == 1
    assert five["resets_at"] == datetime(2026, 12, 9, 0, 0, tzinfo=timezone.utc).timestamp()


def test_sin_bloque_activo_si_pasaron_mas_de_cinco_horas(transcripts):
    root, usage = transcripts
    (root / "proyecto" / "a.jsonl").write_text(line(8 * 3600), encoding="utf-8")
    usage.refresh()
    snap = usage.snapshot()
    assert snap["five_hour"] is None and snap["seven_day"]["messages"] == 1


def test_lo_de_hace_mas_de_siete_dias_no_cuenta(transcripts):
    root, usage = transcripts
    (root / "proyecto" / "a.jsonl").write_text(line(8 * 86400, msg="viejo", req="viejo") + line(60, msg="nuevo", req="nuevo"), encoding="utf-8")
    usage.refresh()
    assert usage.snapshot()["seven_day"]["messages"] == 1


def test_lectura_incremental_y_linea_a_medio_escribir(transcripts):
    root, usage = transcripts
    f = root / "proyecto" / "a.jsonl"
    f.write_text(line(300, msg="a", req="a"), encoding="utf-8")
    usage.refresh()
    half = line(200, msg="b", req="b")
    with f.open("a", encoding="utf-8") as out:
        out.write(half[:40])  # sin salto de línea: Claude aún escribe
    usage.refresh()
    assert usage.snapshot()["seven_day"]["messages"] == 1
    with f.open("a", encoding="utf-8") as out:
        out.write(half[40:])
    usage.refresh()
    assert usage.snapshot()["seven_day"]["messages"] == 2
    usage.refresh()  # sin cambios: no duplica
    assert usage.snapshot()["seven_day"]["messages"] == 2


def test_un_fichero_reescrito_se_lee_otra_vez(transcripts):
    root, usage = transcripts
    f = root / "proyecto" / "a.jsonl"
    f.write_text(line(300, msg="a", req="a") + line(250, msg="b", req="b"), encoding="utf-8")
    usage.refresh()
    f.write_text(line(100, msg="c", req="c"), encoding="utf-8")  # más corto que el desplazamiento guardado
    usage.refresh()
    assert usage.snapshot()["seven_day"]["messages"] == 3  # los anteriores se conservan; el nuevo se suma


def test_carpeta_inexistente_no_falla(tmp_path):
    usage = TranscriptUsage(tmp_path / "no-existe", clock=lambda: NOW)
    usage.refresh()
    assert usage.snapshot() == {"five_hour": None, "seven_day": {"tokens": 0, "messages": 0}, "any": False}


# --- límites del plan ---------------------------------------------------------------------------------------


def test_limites_descarta_lo_vencido_y_la_basura(tmp_path):
    path = tmp_path / "claude-limits.json"
    limits = ClaudeLimits(path, clock=lambda: NOW)
    assert limits.read() == {}
    path.write_text("no json", encoding="utf-8")
    assert limits.read() == {}
    path.write_text(json.dumps({
        "five_hour": {"used": 140, "resets_at": NOW + 600},
        "seven_day": {"used": 41.2, "resets_at": NOW - 5},  # ya reinició
        "updated": NOW - 30,
    }), encoding="utf-8")
    assert limits.read() == {"five_hour": {"used": 100.0, "resets_at": NOW + 600}, "updated": NOW - 30}
    path.write_text(json.dumps({"five_hour": {"used": "mucho", "resets_at": NOW + 1}}), encoding="utf-8")
    assert limits.read() == {}


def test_claude_usage_une_las_dos_fuentes(tmp_path, transcripts):
    root, tx = transcripts
    (root / "proyecto" / "a.jsonl").write_text(line(60), encoding="utf-8")
    usage = ClaudeUsage(tmp_path, tx)
    assert usage.cached()["usage"] == {}  # aún no se ha leído nada
    usage.refresh()
    (tmp_path / "claude-limits.json").write_text(json.dumps({"seven_day": {"used": 10, "resets_at": NOW + 9999}}), encoding="utf-8")
    data = usage.cached()
    assert data["usage"]["seven_day"]["messages"] == 1 and data["limits"]["seven_day"]["used"] == 10.0


def test_formatos():
    assert (fmt_tokens(950), fmt_tokens(12345), fmt_tokens(3_400_000)) == ("950", "12 k", "3,4 M")
    assert fmt_remaining(30) == "1 min" and fmt_remaining(3 * 3600 + 5 * 60) == "3 h 05 min" and fmt_remaining(3 * 86400 + 4 * 3600) == "3 d 4 h"


# --- línea de estado ----------------------------------------------------------------------------------------

PAYLOAD = {"rate_limits": {"five_hour": {"used_percentage": 23.5, "resets_at": NOW + 3600}, "seven_day": {"used_percentage": 41, "resets_at": NOW + 86400}}}


def test_extract_solo_toma_ventanas_validas():
    assert claude_statusline.extract(PAYLOAD, NOW) == {
        "five_hour": {"used": 23.5, "resets_at": NOW + 3600}, "seven_day": {"used": 41.0, "resets_at": NOW + 86400},
    }
    assert claude_statusline.extract({"rate_limits": {"five_hour": {"used_percentage": 5, "resets_at": NOW - 1}}}, NOW) == {}
    assert claude_statusline.extract({"rate_limits": "x"}, NOW) == {} and claude_statusline.extract([], NOW) == {}
    assert claude_statusline.extract({"rate_limits": {"five_hour": {"used_percentage": "5", "resets_at": NOW + 5}}}, NOW) == {}


def test_merge_conserva_lo_vigente_de_antes():
    previous = {"five_hour": {"used": 1, "resets_at": NOW + 10}, "seven_day": {"used": 2, "resets_at": NOW - 10}}
    merged = claude_statusline.merge(previous, {"seven_day": {"used": 9, "resets_at": NOW + 5}}, NOW)
    assert merged == {"five_hour": {"used": 1, "resets_at": NOW + 10}, "seven_day": {"used": 9, "resets_at": NOW + 5}}
    assert claude_statusline.summary(merged) == "5 h 1 % · 7 d 9 %"


def run_statusline(monkeypatch, tmp_path, payload, out=None):
    out = out or tmp_path / "limits.json"
    monkeypatch.setattr(sys, "stdout", io.TextIOWrapper(io.BytesIO(), encoding="cp1252"))
    raw = payload if isinstance(payload, bytes) else json.dumps(payload).encode("utf-8")
    monkeypatch.setattr(sys, "stdin", types.SimpleNamespace(buffer=io.BytesIO(raw)))
    monkeypatch.setattr(sys, "argv", ["statusline", "--out", str(out)])
    return claude_statusline.main(), out


def test_statusline_guarda_los_limites_e_imprime_un_resumen_en_utf8(monkeypatch, tmp_path):
    payload = {"rate_limits": {"five_hour": {"used_percentage": 30, "resets_at": 4102444800}, "seven_day": {"used_percentage": 4, "resets_at": 4102444800}}}
    code, out = run_statusline(monkeypatch, tmp_path, payload)
    assert code == 0 and sys.stdout.buffer.getvalue().decode("utf-8") == "5 h 30 % · 7 d 4 %\n"  # la consola sería cp1252
    saved = json.loads(out.read_text(encoding="utf-8"))
    assert saved["five_hour"] == {"used": 30.0, "resets_at": 4102444800.0} and "updated" in saved


def test_statusline_sin_datos_no_toca_el_fichero_ni_falla(monkeypatch, tmp_path):
    out = tmp_path / "limits.json"
    code, _ = run_statusline(monkeypatch, tmp_path, {"model": {"display_name": "Opus"}}, out)
    assert code == 0 and not out.exists() and sys.stdout.buffer.getvalue() == b""
    code, _ = run_statusline(monkeypatch, tmp_path, b"\xff basura", out)  # nunca rompe a Claude
    assert code == 0 and not out.exists()


# --- instalar la línea de estado --------------------------------------------------------------------------


def test_comando_de_la_linea_de_estado(tmp_path):
    out = tmp_path / "datos" / "claude-limits.json"
    command = claude_settings.statusline_command(out, python="C:/Python/python.exe")
    assert command == f"C:/Python/python.exe -m asistente.claude_statusline --out {out.as_posix()}"
    spaced = claude_settings.statusline_command(tmp_path / "mi carpeta" / "l.json", python="C:/Program Files/py/python.exe")
    assert spaced.startswith('"C:/Program Files/py/python.exe" -m') and '--out "' in spaced


def test_instalar_quitar_y_no_pisar_la_linea_propia(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"theme": "dark", "hooks": {}}), encoding="utf-8")
    command = claude_settings.statusline_command(tmp_path / "l.json", python="py")
    assert claude_settings.statusline_status(path, command)["state"] == "missing"
    claude_settings.install_statusline(path, command)
    assert json.loads(path.read_text(encoding="utf-8"))["statusLine"] == {"type": "command", "command": command}
    assert json.loads(path.read_text(encoding="utf-8"))["theme"] == "dark"
    assert claude_settings.statusline_status(path, command) == {"state": "ok", "installed": True, "error": None}
    assert list(tmp_path.glob("settings.json.bak-*"))  # copia de seguridad antes de escribir
    assert claude_settings.statusline_status(path, "otra ruta -m asistente.claude_statusline")["state"] == "outdated"
    claude_settings.uninstall_statusline(path)
    assert "statusLine" not in json.loads(path.read_text(encoding="utf-8"))

    path.write_text(json.dumps({"statusLine": {"type": "command", "command": "~/mi-linea.sh"}}), encoding="utf-8")
    assert claude_settings.statusline_status(path, command)["state"] == "other"
    with pytest.raises(claude_settings.SettingsError, match="propia"):
        claude_settings.install_statusline(path, command)
    claude_settings.uninstall_statusline(path)  # no es nuestra: no se toca
    assert json.loads(path.read_text(encoding="utf-8"))["statusLine"]["command"] == "~/mi-linea.sh"


def test_el_panel_activa_y_quita_la_linea_de_estado(client, settings_file):
    status = client.get("/admin/status").json()["claude"]
    assert status["statusline"]["state"] == "missing" and status["limits"] == {}
    r = client.post("/admin/claude/statusline", json={"action": "install"}, headers=ADMIN)
    assert r.status_code == 200 and r.json()["statusline"]["state"] == "ok"
    assert "claude_statusline" in json.loads(settings_file.read_text(encoding="utf-8"))["statusLine"]["command"]
    assert client.post("/admin/claude/statusline", json={"action": "uninstall"}, headers=ADMIN).json()["statusline"]["state"] == "missing"
    assert client.post("/admin/claude/statusline", json={"action": "install"}).status_code == 403  # sin cabecera de administración


def test_el_panel_no_pisa_una_linea_de_estado_propia(client, settings_file):
    settings_file.parent.mkdir(parents=True, exist_ok=True)
    settings_file.write_text(json.dumps({"statusLine": {"type": "command", "command": "mia.sh"}}), encoding="utf-8")
    r = client.post("/admin/claude/statusline", json={"action": "install"}, headers=ADMIN)
    assert r.status_code == 409 and "propia" in r.json()["detail"]
    assert client.get("/admin/status").json()["claude"]["statusline"]["state"] == "other"


# --- widget «Equipo» -------------------------------------------------------------------------------------------


def texts(children):
    return json.dumps(children, ensure_ascii=False)


def test_ai_children():
    assert ai_children(None, None) == []
    cloud = ai_children({"label": "Claude Haiku", "kind": "cloud", "calls": 0, "errors": 0}, None)
    assert [c["label"] for c in cloud] == ["IA activa"]
    local = ai_children({"label": "Qwen3 4B", "kind": "local", "calls": 12, "errors": 1}, {"ram": 3.1e9, "cpu": 35.4})
    assert [c["label"] for c in local] == ["IA activa", "IA local", "Llamadas a la IA hoy"]
    assert "3,1 GB · CPU 35 %" in texts(local) and "12 (1 con error)" in texts(local)
    assert "apagada" in texts(ai_children({"label": "Qwen3", "kind": "local", "calls": 0, "errors": 0}, None))


def test_claude_children_con_y_sin_limites():
    assert claude_children(None, NOW) == [] and claude_children({"usage": {}, "limits": {}}, NOW) == []
    usage = {"five_hour": {"tokens": 182_000, "messages": 41, "resets_at": NOW + 7800}, "seven_day": {"tokens": 3_400_000, "messages": 900}}
    only_tokens = claude_children({"usage": usage, "limits": {}}, NOW)
    assert [c["type"] for c in only_tokens] == ["stat", "stat"]
    assert "182 k tokens · 2 h 10 min" in texts(only_tokens) and "3,4 M tokens" in texts(only_tokens)
    limits = {"five_hour": {"used": 23.5, "resets_at": NOW + 7800}, "seven_day": {"used": 41.0, "resets_at": NOW + 3 * 86400}}
    both = claude_children({"usage": usage, "limits": limits}, NOW)
    assert [c["type"] for c in both] == ["progress", "progress", "stat", "stat"]
    assert both[0]["value"] == 23.5 and "reinicia en 2 h 10 min" in both[0]["label"] and "3 d" in both[1]["label"]
    assert "min" not in both[2]["value"]  # el reinicio ya lo dicen los límites reales


def test_el_widget_suma_ia_y_claude_sin_romper(tmp_path):
    stats = SystemStats()
    ui, _ = stats.snapshot(None, [{"type": "stat", "label": "IA activa", "value": "X", "unit": ""}])
    assert ui["children"][-1]["label"] == "IA activa" and ui["children"][0]["label"] == "CPU"
    ui, _ = stats.snapshot(None)  # sin IA ni Claude queda como siempre
    assert not any(c.get("label") in ("IA activa", "Claude 5 h") for c in ui["children"])


# --- IA: contador de llamadas ---------------------------------------------------------------------------------


def test_la_ia_cuenta_llamadas_y_errores():
    calls = []

    def fake(system, user):
        calls.append(user)
        return "ok"

    ai = AIService(MemoryStore(), environ={})
    assert ai.usage()["calls"] == 0
    ai.registry.add("custom", "modelo", "Mi modelo")
    entry = ai.registry.models[0]
    ai._complete_entry = lambda *a, **k: "texto"  # type: ignore[method-assign]
    assert ai.complete_with(entry, "s", "u") == "texto"
    ai._complete_entry = lambda *a, **k: (_ for _ in ()).throw(AIError("falló"))  # type: ignore[method-assign]
    with pytest.raises(AIError):
        ai.complete_with(entry, "s", "u")
    use = ai.usage()
    assert (use["calls"], use["errors"]) == (1, 1) and use["last"] > 0
    assert AIService(MemoryStore(), complete=fake, environ={}).complete("s", "u") == "ok"  # con función de pruebas no cuenta
