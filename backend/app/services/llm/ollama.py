"""Ollama provider - local model, JSON-schema constrained output (``format=<schema>``)."""

from __future__ import annotations

import logging

import httpx
from pydantic import ValidationError

from ...config import EngineConfig
from .base import LLMError, LLMOutputError, T

log = logging.getLogger(__name__)


class OllamaProvider:
    def __init__(self, cfg: EngineConfig):
        self.name = cfg.name
        self.model = cfg.model
        self._base_url = str(cfg.params.get("base_url", "http://localhost:11434")).rstrip("/")
        self._options = {
            "num_ctx": int(cfg.params.get("num_ctx", 32768)),
            "temperature": float(cfg.params.get("temperature", 0.2)),
            "num_predict": int(cfg.params.get("num_predict", 12288)),  # cap output length
        }
        self._timeout = float(cfg.params.get("timeout_s", 900))

    async def generate(self, *, system: str, user: str, schema: type[T]) -> T:
        payload = {
            "model": self.model,
            "stream": False,
            "format": schema.model_json_schema(),
            "options": self._options,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        }
        try:
            async with httpx.AsyncClient(timeout=self._timeout) as client:
                resp = await client.post(f"{self._base_url}/api/chat", json=payload)
        except httpx.HTTPError as exc:
            raise LLMError(f"Ollama unreachable at {self._base_url}: {type(exc).__name__}", retryable=True) from exc
        if resp.status_code != 200:
            raise LLMError(f"Ollama error HTTP {resp.status_code}: {resp.text[:200]}")
        data = resp.json()
        content = (data.get("message") or {}).get("content", "")
        if data.get("done_reason") == "length":
            raise LLMOutputError("Ollama output was truncated (context/length limit)")
        try:
            result = schema.model_validate_json(content)
        except ValidationError as exc:
            raise LLMOutputError(f"Ollama output did not match schema: {exc.error_count()} errors") from exc
        log.info("ollama call ok model=%s eval_count=%s", self.model, data.get("eval_count"))
        return result
