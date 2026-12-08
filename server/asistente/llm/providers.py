"""Proveedores de modelos de lenguaje que el asistente sabe usar.

Hay tres «formatos»: la API de mensajes de Anthropic, la API de chat compatible con OpenAI (que hablan
OpenAI, DeepSeek, OpenRouter, Groq, LM Studio, Ollama…) y el motor local (llama.cpp, que también habla
el formato de OpenAI pero lo gestiona el propio asistente).
"""

from __future__ import annotations

import ipaddress
import re
from dataclasses import dataclass
from urllib.parse import urlsplit


@dataclass(frozen=True)
class Provider:
    id: str
    name: str
    kind: str  # anthropic | openai | local
    base_url: str = ""
    custom_url: bool = False  # la persona escribe la dirección base
    needs_key: bool = True
    env: str = ""  # variable de entorno que se usa si no hay clave guardada
    secret: str = ""  # nombre en el almacén de secretos
    key_hint: str = ""
    docs: str = ""
    suggested: tuple[tuple[str, str], ...] = ()  # (modelo, etiqueta)


PROVIDERS: dict[str, Provider] = {
    p.id: p
    for p in (
        Provider(
            "anthropic", "Anthropic (Claude)", "anthropic", "https://api.anthropic.com",
            env="ANTHROPIC_API_KEY", secret="anthropic-api-key", key_hint="sk-ant-…",
            docs="https://console.anthropic.com/settings/keys",
            suggested=(
                ("claude-haiku-5-5", "Claude Haiku 5.5 (rápido y barato)"),
                ("claude-sonnet-5-5", "Claude Sonnet 5.5"),
                ("claude-opus-5-5", "Claude Opus 5.5 (el más capaz)"),
            ),
        ),
        Provider(
            "openai", "OpenAI", "openai", "https://api.openai.com/v1",
            env="OPENAI_API_KEY", secret="llm-key-openai", key_hint="sk-…",
            docs="https://platform.openai.com/api-keys",
            suggested=(("gpt-4o-mini", "GPT-4o mini"), ("gpt-4.1-mini", "GPT-4.1 mini"), ("gpt-4.1", "GPT-4.1")),
        ),
        Provider(
            "deepseek", "DeepSeek", "openai", "https://api.deepseek.com",
            env="DEEPSEEK_API_KEY", secret="llm-key-deepseek", key_hint="sk-…",
            docs="https://platform.deepseek.com/api_keys",
            suggested=(("deepseek-chat", "DeepSeek Chat (V3)"), ("deepseek-reasoner", "DeepSeek Reasoner (R1)")),
        ),
        Provider(
            "custom", "Otro compatible con OpenAI", "openai", "", custom_url=True, needs_key=False,
            secret="llm-key-custom", key_hint="clave (si la pide)",
            docs="",
        ),
        Provider("local", "En este PC (llama.cpp)", "local", needs_key=False),
    )
}

KEY_RE = re.compile(r"^[A-Za-z0-9._\-]{8,400}$")
MODEL_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/@+\-]{0,99}$")
LOCAL_FILE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._\-]{0,150}\.gguf$")


class ProviderError(ValueError):
    pass


def clean_base_url(value: str) -> str:
    """Dirección base de una API compatible: https, o http solo hacia este equipo o la red local."""
    value = value.strip().rstrip("/")
    parts = urlsplit(value)
    if parts.scheme not in ("http", "https") or not parts.hostname or parts.username or parts.password or parts.query or parts.fragment:
        raise ProviderError("La dirección debe ser como https://api.ejemplo.com/v1")
    if parts.scheme == "http" and not _is_local_host(parts.hostname):
        raise ProviderError("Sin https solo se admiten direcciones de este equipo o de la red local")
    return value


def _is_local_host(host: str) -> bool:
    if host == "localhost" or host.endswith(".localhost"):
        return True
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return False
    return address.is_loopback or address.is_private
