"""Provider registry. Tests can install overrides with `set_override`."""

from __future__ import annotations

from ..config import get_settings
from .anthropic import AnthropicProvider
from .base import Completion, CompletionRequest, ModelInfo, Provider, ProviderError
from .openai_compat import OpenAICompatibleProvider

__all__ = [
    "Completion",
    "CompletionRequest",
    "ModelInfo",
    "Provider",
    "ProviderError",
    "get_provider",
    "lmstudio",
    "PROVIDER_CATALOG",
    "set_override",
]

# Providers Yardstick knows about. Gemini goes through Google's OpenAI-compatible
# endpoint, so it shares the OpenAI-compatible adapter.
PROVIDER_CATALOG = [
    {"key": "lmstudio", "name": "LM Studio", "kind": "openai_compatible", "is_local": True},
    {"key": "anthropic", "name": "Anthropic", "kind": "anthropic", "is_local": False},
    {"key": "openai", "name": "OpenAI", "kind": "openai_compatible", "is_local": False},
    {"key": "gemini", "name": "Google Gemini", "kind": "openai_compatible", "is_local": False},
    {"key": "custom", "name": "Custom OpenAI-compatible endpoint", "kind": "openai_compatible", "is_local": True},
]

_overrides: dict[str, object] = {}
_custom_base_url: str | None = None


def set_override(key: str, provider: object | None) -> None:
    if provider is None:
        _overrides.pop(key, None)
    else:
        _overrides[key] = provider


def set_custom_base_url(url: str | None) -> None:
    global _custom_base_url
    _custom_base_url = url


def lmstudio() -> OpenAICompatibleProvider:
    return OpenAICompatibleProvider("lmstudio", get_settings().lmstudio_base_url, is_local=True)


def get_provider(key: str):
    if key in _overrides:
        return _overrides[key]
    s = get_settings()
    if key == "lmstudio":
        return lmstudio()
    if key == "anthropic":
        return AnthropicProvider(s.anthropic_api_key)
    if key == "openai":
        return OpenAICompatibleProvider("openai", "https://api.openai.com/v1", api_key=s.openai_api_key)
    if key == "gemini":
        import os

        return OpenAICompatibleProvider(
            "gemini",
            "https://generativelanguage.googleapis.com/v1beta/openai",
            api_key=os.environ.get("GEMINI_API_KEY"),
        )
    if key == "custom":
        if not _custom_base_url:
            raise ProviderError("api_error", "No custom endpoint configured")
        return OpenAICompatibleProvider("custom", _custom_base_url, is_local=True)
    raise ProviderError("api_error", f"Unknown provider {key}")
