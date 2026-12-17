"""Google Gemini provider - ``generateContent`` with a JSON response schema over plain HTTP."""

from __future__ import annotations

import logging
from typing import Any

import httpx

from ...config import EngineConfig
from .base import LLMError, LLMOutputError, T
from .http_common import inline_refs, parse_output, post_json

log = logging.getLogger(__name__)


class GeminiProvider:
    def __init__(self, cfg: EngineConfig, api_key: str = "", transport: httpx.AsyncBaseTransport | None = None):
        self.name = cfg.name
        self.model = cfg.model
        self._api_key = api_key
        self._base_url = str(cfg.params.get("base_url", "https://generativelanguage.googleapis.com/v1beta")).rstrip("/")
        self._max_tokens = int(cfg.params.get("max_output_tokens", 16000))
        self._temperature = float(cfg.params.get("temperature", 0.2))
        self._timeout = float(cfg.params.get("timeout_s", 300))
        self._transport = transport  # tests inject httpx.MockTransport

    async def generate(self, *, system: str, user: str, schema: type[T]) -> T:
        if not self._api_key:
            raise LLMError("No Gemini credentials configured (set GEMINI_API_KEY)")
        payload: dict[str, Any] = {
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user", "parts": [{"text": user}]}],
            "generationConfig": {
                "responseMimeType": "application/json",
                "responseJsonSchema": inline_refs(schema.model_json_schema()),
                "maxOutputTokens": self._max_tokens,
                "temperature": self._temperature,
            },
        }
        # Key goes in a header, not the URL, so it never appears in access/httpx logs.
        data = await post_json("Gemini", f"{self._base_url}/models/{self.model}:generateContent", payload=payload,
                               headers={"x-goog-api-key": self._api_key}, key_name="GEMINI_API_KEY",
                               timeout=self._timeout, transport=self._transport)
        if (data.get("promptFeedback") or {}).get("blockReason"):
            raise LLMError(f"Gemini blocked the prompt ({data['promptFeedback']['blockReason']})")
        candidate = (data.get("candidates") or [{}])[0]
        finish = candidate.get("finishReason")
        if finish == "MAX_TOKENS":
            raise LLMOutputError("Gemini output was truncated (maxOutputTokens)")
        if finish in ("SAFETY", "RECITATION", "PROHIBITED_CONTENT", "BLOCKLIST", "SPII"):
            raise LLMError(f"Gemini declined the request ({finish})")
        parts = (candidate.get("content") or {}).get("parts") or []
        text = "".join(p.get("text", "") for p in parts if not p.get("thought"))
        result = parse_output("Gemini", text, schema)
        usage = data.get("usageMetadata") or {}
        log.info("gemini call ok model=%s in=%s out=%s", self.model,
                 usage.get("promptTokenCount"), usage.get("candidatesTokenCount"))
        return result
