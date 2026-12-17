"""Helpers shared by the plain-HTTP providers (OpenAI, Gemini)."""

from __future__ import annotations

import asyncio
import copy
import logging
from typing import Any

import httpx
from pydantic import ValidationError

from .base import LLMError, LLMOutputError, T

log = logging.getLogger(__name__)

RETRY_DELAYS_S = (2.0, 6.0)   # transient errors (5xx, rate limit, network) are retried twice
_NO_CREDIT_CODES = {"insufficient_quota", "credit_balance_exhausted", "billing_hard_limit_reached"}


def inline_refs(schema: dict[str, Any]) -> dict[str, Any]:
    """Return a JSON schema with every local ``$ref`` expanded and ``$defs`` removed.

    Pydantic emits ``$defs`` + ``$ref`` for nested models; inlining keeps the schema portable across
    providers whose structured-output support for references differs.
    """
    defs = schema.get("$defs", {})

    def expand(node: Any) -> Any:
        if isinstance(node, dict):
            ref = node.get("$ref")
            if isinstance(ref, str) and ref.startswith("#/$defs/"):
                target = copy.deepcopy(defs[ref.split("/")[-1]])
                extra = {k: v for k, v in node.items() if k != "$ref"}
                return expand({**target, **extra})
            return {k: expand(v) for k, v in node.items() if k != "$defs"}
        if isinstance(node, list):
            return [expand(v) for v in node]
        return node

    return expand(schema)


def raise_for_http(provider: str, resp: httpx.Response, key_name: str) -> None:
    """Map provider HTTP errors to LLMError without echoing request data or keys."""
    if resp.status_code == 200:
        return
    if resp.status_code in (401, 403):
        raise LLMError(f"{provider} authentication failed (check {key_name})")
    if resp.status_code == 429:
        code = _error_field(resp, "code") or _error_field(resp, "status")
        if code in _NO_CREDIT_CODES:
            raise LLMError(f"{provider} account has no credits/quota left ({code})")
        raise LLMError(f"{provider} rate limit or quota reached", retryable=True)
    if resp.status_code >= 500:
        raise LLMError(f"{provider} API error (HTTP {resp.status_code})", retryable=True)
    raise LLMError(f"{provider} rejected the request (HTTP {resp.status_code}): {_error_field(resp, 'message')[:200]}")


def _error_field(resp: httpx.Response, field: str) -> str:
    try:
        return str((resp.json().get("error") or {}).get(field) or "")
    except (ValueError, AttributeError):
        return ""


async def post_json(provider: str, url: str, *, payload: dict[str, Any], headers: dict[str, str], key_name: str,
                    timeout: float, transport: httpx.AsyncBaseTransport | None = None) -> dict[str, Any]:
    """POST with retries for transient failures; returns the decoded JSON body of a 200 response."""
    attempts = len(RETRY_DELAYS_S) + 1
    for attempt in range(1, attempts + 1):
        try:
            try:
                async with httpx.AsyncClient(timeout=timeout, transport=transport) as client:
                    resp = await client.post(url, json=payload, headers=headers)
            except httpx.HTTPError as exc:
                raise LLMError(f"{provider} API unreachable: {type(exc).__name__}", retryable=True) from exc
            raise_for_http(provider, resp, key_name)
            return resp.json()
        except LLMError as exc:
            if not exc.retryable or attempt == attempts:
                raise
            log.warning("%s transient error (%s); retry %d/%d", provider, exc, attempt, attempts - 1)
            await asyncio.sleep(RETRY_DELAYS_S[attempt - 1])
    raise AssertionError("unreachable")


def parse_output(provider: str, content: str, schema: type[T]) -> T:
    if not content:
        raise LLMOutputError(f"{provider} returned no content")
    try:
        return schema.model_validate_json(content)
    except ValidationError as exc:
        raise LLMOutputError(f"{provider} output did not match schema: {exc.error_count()} errors") from exc
