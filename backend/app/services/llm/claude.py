"""Anthropic Claude provider - schema-constrained structured output via ``messages.parse``."""

from __future__ import annotations

import logging
from typing import Any

import anthropic

from ...config import EngineConfig
from .base import LLMError, LLMOutputError, T

log = logging.getLogger(__name__)

FALLBACK_BETA = "server-side-fallback-2026-07-01"


class ClaudeProvider:
    def __init__(self, cfg: EngineConfig, api_key: str = ""):
        self.name = cfg.name
        self.model = cfg.model
        self._max_tokens = int(cfg.params.get("max_tokens", 16000))
        self._effort = cfg.params.get("effort", "medium")
        self._fallbacks = cfg.params.get("fallbacks") or None
        # api_key="" -> SDK resolves credentials from the environment (ANTHROPIC_API_KEY / ant auth login)
        kwargs: dict[str, Any] = {"timeout": float(cfg.params.get("timeout_s", 300)), "max_retries": 2}
        if api_key:
            kwargs["api_key"] = api_key
        self._client = anthropic.AsyncAnthropic(**kwargs)

    async def generate(self, *, system: str, user: str, schema: type[T]) -> T:
        request: dict[str, Any] = dict(
            model=self.model,
            max_tokens=self._max_tokens,
            system=system,
            messages=[{"role": "user", "content": user}],
            output_config={"effort": self._effort},
            output_format=schema,
        )
        try:
            if self._fallbacks:
                response = await self._client.beta.messages.parse(
                    **request, betas=[FALLBACK_BETA], fallbacks=self._fallbacks
                )
            else:
                response = await self._client.messages.parse(**request)
        except anthropic.AuthenticationError as exc:
            raise LLMError("Claude authentication failed (check ANTHROPIC_API_KEY)") from exc
        except anthropic.RateLimitError as exc:
            raise LLMError("Claude rate limit reached", retryable=True) from exc
        except anthropic.BadRequestError as exc:
            raise LLMError(f"Claude rejected the request: {exc.message}") from exc
        except anthropic.APIStatusError as exc:
            raise LLMError(f"Claude API error (HTTP {exc.status_code})", retryable=exc.status_code >= 500) from exc
        except anthropic.APIConnectionError as exc:
            raise LLMError("Claude API unreachable", retryable=True) from exc
        except anthropic.CredentialsError as exc:
            raise LLMError("No Claude credentials configured (set ANTHROPIC_API_KEY)") from exc
        except Exception as exc:  # SDK-side parse/validation failure
            raise LLMOutputError(f"Claude output could not be parsed: {type(exc).__name__}") from exc

        if response.stop_reason == "refusal":
            raise LLMError("Claude declined the request (refusal)")
        if response.stop_reason == "max_tokens":
            raise LLMOutputError("Claude output was truncated (max_tokens)")
        parsed = response.parsed_output
        if parsed is None:
            raise LLMOutputError("Claude returned no structured output")
        usage = response.usage
        log.info("claude call ok model=%s in=%s out=%s", response.model, usage.input_tokens, usage.output_tokens)
        return parsed
