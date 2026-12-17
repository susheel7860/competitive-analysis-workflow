"""OpenAI (GPT) provider - Chat Completions with ``response_format=json_schema`` over plain HTTP."""

from __future__ import annotations

import logging
from typing import Any

import httpx

from ...config import EngineConfig
from .base import LLMError, LLMOutputError, T
from .http_common import inline_refs, parse_output, post_json

log = logging.getLogger(__name__)


class OpenAIProvider:
    def __init__(self, cfg: EngineConfig, api_key: str = "", transport: httpx.AsyncBaseTransport | None = None):
        self.name = cfg.name
        self.model = cfg.model
        self._api_key = api_key
        self._base_url = str(cfg.params.get("base_url", "https://api.openai.com/v1")).rstrip("/")
        self._max_tokens = int(cfg.params.get("max_completion_tokens", 16000))
        self._timeout = float(cfg.params.get("timeout_s", 300))
        self._transport = transport  # tests inject httpx.MockTransport

    async def generate(self, *, system: str, user: str, schema: type[T]) -> T:
        if not self._api_key:
            raise LLMError("No OpenAI credentials configured (set OPENAI_API_KEY)")
        payload: dict[str, Any] = {
            "model": self.model,
            "max_completion_tokens": self._max_tokens,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "response_format": {
                "type": "json_schema",
                # strict=False: Pydantic schemas have optional fields, which strict mode rejects;
                # the result is still validated against the Pydantic model below.
                "json_schema": {"name": schema.__name__, "schema": inline_refs(schema.model_json_schema()),
                                "strict": False},
            },
        }
        data = await post_json("OpenAI", f"{self._base_url}/chat/completions", payload=payload,
                               headers={"Authorization": f"Bearer {self._api_key}"}, key_name="OPENAI_API_KEY",
                               timeout=self._timeout, transport=self._transport)
        choice = (data.get("choices") or [{}])[0]
        message = choice.get("message") or {}
        if message.get("refusal"):
            raise LLMError("OpenAI declined the request (refusal)")
        if choice.get("finish_reason") == "length":
            raise LLMOutputError("OpenAI output was truncated (max_completion_tokens)")
        result = parse_output("OpenAI", message.get("content") or "", schema)
        usage = data.get("usage") or {}
        log.info("openai call ok model=%s in=%s out=%s", data.get("model", self.model),
                 usage.get("prompt_tokens"), usage.get("completion_tokens"))
        return result
