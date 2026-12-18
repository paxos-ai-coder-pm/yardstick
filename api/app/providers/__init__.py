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
    "default_live",
]

# Providers Yardstick knows about. Gemini goes through Google's OpenAI-compatible
# endpoint, so it shares the OpenAI-compatible adapter.
PROVIDER_CATALOG = [
    {"key": "lmstudio", "name": "LM Studio", "kind": "openai_compatible", "is_local": True},
    {"key": "deepseek", "name": "DeepSeek", "kind": "openai_compatible", "is_local": False},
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


def default_live() -> dict:
    """Which provider live runs use by default: DeepSeek, then Anthropic, then LM Studio."""
    s = get_settings()
    if s.deepseek_api_key:
        return {"provider_key": "deepseek", "model_id": s.default_deepseek_model,
                "judge": {"provider_key": "deepseek", "model_id": s.default_deepseek_judge}}
    if s.anthropic_api_key:
        return {"provider_key": "anthropic", "model_id": None, "judge": None}
    return {"provider_key": "lmstudio", "model_id": s.default_local_model,
            "judge": {"provider_key": "lmstudio", "model_id": s.default_local_judge}}


def get_provider(key: str):
    if key in _overrides:
        return _overrides[key]
    s = get_settings()
    if key == "lmstudio":
        return lmstudio()
    if key == "anthropic":
        return AnthropicProvider(s.anthropic_api_key)
    if key == "deepseek":
        return OpenAICompatibleProvider("deepseek", s.deepseek_base_url, api_key=s.deepseek_api_key)
    if key == "openai":
        return OpenAICompatibleProvider("openai", "https://api.openai.com/v1", api_key=s.openai_api_key)
    if key == "gemini":
        # Through settings, so a key in .env works the same as one in the environment.
        return OpenAICompatibleProvider(
            "gemini",
            "https://generativelanguage.googleapis.com/v1beta/openai",
            api_key=s.gemini_api_key,
        )
    if key == "custom":
        if not _custom_base_url:
            raise ProviderError("api_error", "No custom endpoint configured")
        return OpenAICompatibleProvider("custom", _custom_base_url, is_local=True)
    raise ProviderError("api_error", f"Unknown provider {key}")
