"""OpenAI and Gemini providers against a mocked HTTP transport (no network, no real keys)."""

from __future__ import annotations

import json

import httpx
import pytest

from app.config import EngineConfig
from app.logging_setup import redact
from app.report_schema import CompanyFacts
from app.services.llm.base import LLMError, LLMOutputError
from app.services.llm.gemini import GeminiProvider
from app.services.llm import http_common
from app.services.llm.http_common import inline_refs
from app.services.llm.openai import OpenAIProvider

FACTS = {"overview": "Example overview.", **{k: [] for k in (
    "products_features", "target_customers", "pricing", "positioning", "differentiators", "go_to_market")}}


@pytest.fixture(autouse=True)
def _no_retry_wait(monkeypatch):
    monkeypatch.setattr(http_common, "RETRY_DELAYS_S", (0.0, 0.0))


def _transport(status: int, body: dict, seen: list[httpx.Request]) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(status, json=body)
    return httpx.MockTransport(handler)


def _openai(status: int, body: dict, seen: list) -> OpenAIProvider:
    cfg = EngineConfig(name="gpt", provider="openai", model="test-model")
    return OpenAIProvider(cfg, api_key="test-key", transport=_transport(status, body, seen))


def _gemini(status: int, body: dict, seen: list) -> GeminiProvider:
    cfg = EngineConfig(name="gemini", provider="gemini", model="test-model")
    return GeminiProvider(cfg, api_key="test-key", transport=_transport(status, body, seen))


def test_inline_refs_removes_defs():
    schema = inline_refs(CompanyFacts.model_json_schema())
    assert "$ref" not in json.dumps(schema) and "$defs" not in schema


async def test_openai_success_sends_schema_and_parses():
    seen: list[httpx.Request] = []
    body = {"model": "test-model", "choices": [{"finish_reason": "stop",
                                                "message": {"content": json.dumps(FACTS)}}]}
    out = await _openai(200, body, seen).generate(system="s", user="u", schema=CompanyFacts)
    assert out.overview == "Example overview."
    sent = json.loads(seen[0].content)
    assert sent["response_format"]["type"] == "json_schema"
    assert seen[0].headers["authorization"] == "Bearer test-key"


@pytest.mark.parametrize("body, exc", [
    ({"choices": [{"finish_reason": "length", "message": {"content": "{"}}]}, LLMOutputError),
    ({"choices": [{"finish_reason": "stop", "message": {"content": "{\"oops\": 1}"}}]}, LLMOutputError),
    ({"choices": [{"finish_reason": "stop", "message": {"refusal": "no", "content": None}}]}, LLMError),
])
async def test_openai_bad_outputs(body, exc):
    with pytest.raises(exc):
        await _openai(200, body, []).generate(system="s", user="u", schema=CompanyFacts)


async def test_openai_auth_error_does_not_echo_key():
    with pytest.raises(LLMError) as err:
        await _openai(401, {"error": {"message": "bad key test-key"}}, []).generate(
            system="s", user="u", schema=CompanyFacts)
    assert "test-key" not in str(err.value)


async def test_missing_key_is_reported():
    cfg = EngineConfig(name="gpt", provider="openai", model="m")
    with pytest.raises(LLMError, match="OPENAI_API_KEY"):
        await OpenAIProvider(cfg, api_key="").generate(system="s", user="u", schema=CompanyFacts)


async def test_gemini_success_key_in_header_not_url():
    seen: list[httpx.Request] = []
    body = {"candidates": [{"finishReason": "STOP", "content": {"parts": [
        {"text": "thinking...", "thought": True}, {"text": json.dumps(FACTS)}]}}]}
    out = await _gemini(200, body, seen).generate(system="s", user="u", schema=CompanyFacts)
    assert out.overview == "Example overview."
    assert seen[0].headers["x-goog-api-key"] == "test-key"
    assert "test-key" not in str(seen[0].url)
    assert json.loads(seen[0].content)["generationConfig"]["responseMimeType"] == "application/json"


@pytest.mark.parametrize("status, body, exc", [
    (200, {"candidates": [{"finishReason": "MAX_TOKENS", "content": {"parts": [{"text": "{"}]}}]}, LLMOutputError),
    (200, {"candidates": [{"finishReason": "SAFETY"}]}, LLMError),
    (200, {"promptFeedback": {"blockReason": "SAFETY"}}, LLMError),
    (429, {"error": {"message": "quota"}}, LLMError),
])
async def test_gemini_failures(status, body, exc):
    with pytest.raises(exc):
        await _gemini(status, body, []).generate(system="s", user="u", schema=CompanyFacts)


def test_redaction_covers_new_keys():
    text = "key sk-proj-" + "a" * 30 + " and AIza" + "b" * 35 + " x-goog-api-key: secretvalue"
    out = redact(text)
    assert "aaaaaaaaaa" not in out and "bbbbbbbbbb" not in out and "secretvalue" not in out


async def test_transient_error_is_retried_then_succeeds():
    calls = []
    ok = {"choices": [{"finish_reason": "stop", "message": {"content": json.dumps(FACTS)}}]}

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(503, json={}) if len(calls) == 1 else httpx.Response(200, json=ok)

    cfg = EngineConfig(name="gpt", provider="openai", model="m")
    out = await OpenAIProvider(cfg, api_key="k", transport=httpx.MockTransport(handler)).generate(
        system="s", user="u", schema=CompanyFacts)
    assert out.overview == "Example overview." and len(calls) == 2


async def test_no_credit_is_not_retried():
    seen: list[httpx.Request] = []
    body = {"error": {"code": "credit_balance_exhausted", "message": "no credits"}}
    with pytest.raises(LLMError, match="no credits"):
        await _openai(429, body, seen).generate(system="s", user="u", schema=CompanyFacts)
    assert len(seen) == 1
