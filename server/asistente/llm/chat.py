"""Una llamada de chat a un modelo con el formato de OpenAI (OpenAI, DeepSeek, llama.cpp…)."""

from __future__ import annotations

import json
import re
import urllib.error
import urllib.request
from typing import Any

THINK_RE = re.compile(r"<think>.*?</think>", re.DOTALL)


class ChatError(Exception):
    def __init__(self, message: str, status: int = 502) -> None:
        super().__init__(message)
        self.status = status


def openai_complete(
    base_url: str,
    api_key: str,
    model: str,
    system: str,
    user: str,
    *,
    max_tokens: int = 4096,
    timeout: float = 60,
    who: str = "la API",
) -> str:
    """Bloqueante. `who` aparece en los mensajes de error («la API de OpenAI», «el motor local»…)."""
    # Los modelos nuevos de OpenAI exigen `max_completion_tokens`; el resto de servidores, `max_tokens`.
    limit_key = "max_completion_tokens" if base_url.startswith("https://api.openai.com") else "max_tokens"
    body = json.dumps(
        {
            "model": model,
            limit_key: max_tokens,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "stream": False,
        }
    ).encode()
    headers = {"content-type": "application/json", "user-agent": "asistente"}
    if api_key:
        headers["authorization"] = f"Bearer {api_key}"
    request = urllib.request.Request(f"{base_url}/chat/completions", data=body, method="POST", headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310 (http solo local; ver providers)
            data = json.loads(response.read())
    except urllib.error.HTTPError as exc:
        detail = ""
        try:
            error = json.loads(exc.read()).get("error", {})
            detail = str(error.get("message", "") if isinstance(error, dict) else error)[:200]
        except (ValueError, AttributeError):
            pass
        if exc.code in (401, 403):
            raise ChatError(f"{who} rechazó la clave. Revísala en Ajustes → IA.") from exc
        if exc.code == 404:
            raise ChatError(f"{who} no conoce el modelo «{model}» o la dirección. {detail}".strip()) from exc
        if exc.code == 429:
            raise ChatError(f"Demasiadas peticiones a {who} (o sin saldo): espera un momento.") from exc
        raise ChatError(f"{who} respondió con el error {exc.code}. {detail}".strip()) from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise ChatError(f"No se pudo conectar con {who}.") from exc
    except ValueError as exc:
        raise ChatError(f"{who} devolvió una respuesta que no se entiende.") from exc
    text = _text_of(data)
    if not text.strip():
        raise ChatError("La IA devolvió una respuesta vacía.")
    return text


def _text_of(data: Any) -> str:
    try:
        content = data["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError):
        return ""
    if isinstance(content, list):
        content = "".join(p.get("text", "") for p in content if isinstance(p, dict))
    return THINK_RE.sub("", content).strip() if isinstance(content, str) else ""
