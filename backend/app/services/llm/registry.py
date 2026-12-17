"""Provider registry: builds the active provider from config/llm.yaml + LLM_ENGINE."""

from __future__ import annotations

from collections.abc import Callable

from ...config import EngineConfig, get_llm_config, get_settings
from .base import LLMProvider
from .claude import ClaudeProvider
from .gemini import GeminiProvider
from .ollama import OllamaProvider
from .openai import OpenAIProvider

_FACTORIES: dict[str, Callable[[EngineConfig], LLMProvider]] = {
    "anthropic": lambda cfg: ClaudeProvider(cfg, api_key=get_settings().ANTHROPIC_API_KEY),
    "ollama": OllamaProvider,
    "openai": lambda cfg: OpenAIProvider(cfg, api_key=get_settings().OPENAI_API_KEY),
    "gemini": lambda cfg: GeminiProvider(cfg, api_key=get_settings().GEMINI_API_KEY),
}

# Tests can inject a fake provider here.
_override: LLMProvider | None = None


def set_provider_override(provider: LLMProvider | None) -> None:
    global _override
    _override = provider


def get_provider() -> LLMProvider:
    if _override is not None:
        return _override
    cfg = get_llm_config().active(get_settings().LLM_ENGINE)
    factory = _FACTORIES.get(cfg.provider)
    if factory is None:
        raise ValueError(f"Unsupported LLM provider '{cfg.provider}' for engine '{cfg.name}'")
    return factory(cfg)
