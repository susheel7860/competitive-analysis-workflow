"""Test setup: SQLite in-memory DB, fake n8n trigger, fake LLM, fake Gmail. No network, no secrets."""

from __future__ import annotations

import os

os.environ.update({
    "DATABASE_URL": "sqlite+aiosqlite:///file:testdb?mode=memory&cache=shared&uri=true",
    "N8N_WEBHOOK_SECRET": "test-webhook-secret-123456",
    "N8N_CALLBACK_SECRET": "test-callback-secret-123456",
    "TOKEN_ENCRYPTION_KEY": "x3Pq2GQUPjNEXo0wYl0f7Bsy4yXlA7l9w2eKSrNm1fM=",
    "GOOGLE_CLIENT_ID": "test-client-id",
    "GOOGLE_CLIENT_SECRET": "test-client-secret",
    "LLM_ENGINE": "claude",
})

import pytest  # noqa: E402
import pytest_asyncio  # noqa: E402
from httpx import ASGITransport, AsyncClient  # noqa: E402

from app.config import get_settings  # noqa: E402
from app.db import Base, create_all, get_engine, init_engine, session_factory  # noqa: E402
from app.main import create_app  # noqa: E402
from app.models import Customer, EmailConnection  # noqa: E402
from app.report_schema import CompanyFacts, ComparisonCell, ComparisonRow, ExtractedFact, Insight, \
    Recommendation, SynthesisOutput  # noqa: E402
from app.security import get_cipher, new_api_key, sha256_hex  # noqa: E402
from app.services import n8n_client  # noqa: E402
from app.services.llm.registry import set_provider_override  # noqa: E402

get_settings.cache_clear()


class FakeProvider:
    """Returns facts citing real + fake sources, and a synthesis citing real + fake facts."""

    name, model = "fake", "fake-model"

    def __init__(self) -> None:
        self.calls = 0

    async def generate(self, *, system, user, schema):
        self.calls += 1
        if schema is CompanyFacts:
            sid = user.split('<source id="')[1].split('"')[0]  # first source id in the prompt
            return CompanyFacts(
                overview="Test company.",
                products_features=[ExtractedFact(statement="Offers a project board", source_ids=[sid]),
                                   ExtractedFact(statement="Invented feature", source_ids=["S999"])],
                target_customers=[ExtractedFact(statement="Serves small teams", source_ids=[sid])],
                pricing=[ExtractedFact(statement="Pro plan costs $10 per user per month", source_ids=[sid]),
                         ExtractedFact(statement="Enterprise costs $999", source_ids=[sid])],
                positioning=[], differentiators=[], go_to_market=[],
            )
        assert schema is SynthesisOutput
        cell = ComparisonCell(summary="Has a board", fact_ids=["F1"])
        return SynthesisOutput(
            executive_summary="Summary.",
            comparison_table=[ComparisonRow(dimension="products_features", customer=cell,
                                            competitor_1=ComparisonCell(summary="x", fact_ids=["F1"]),  # wrong owner
                                            competitor_2=ComparisonCell(summary="y", fact_ids=["F404"]))],
            key_differentiators=[Insight(statement="Real", based_on_fact_ids=["F1"], confidence="high"),
                                 Insight(statement="Ungrounded", based_on_fact_ids=["F404"], confidence="low")],
            similarities=[], assessments=[], market_gaps=[], opportunities=[], threats=[],
            recommendations=[Recommendation(priority=2, title="Do X", rationale="Because", expected_impact="high",
                                            effort="low", based_on_fact_ids=["F2"])],
        )


@pytest.fixture(autouse=True)
def fake_n8n(monkeypatch):
    calls: list[dict] = []

    async def _trigger(payload):
        calls.append(payload)
        return f"exec-{len(calls)}"

    monkeypatch.setattr(n8n_client, "trigger_workflow", _trigger)
    return calls


@pytest.fixture(autouse=True)
def fake_llm():
    provider = FakeProvider()
    set_provider_override(provider)
    yield provider
    set_provider_override(None)


@pytest_asyncio.fixture
async def app():
    application = create_app(run_watchdog=False)
    async with application.router.lifespan_context(application):
        yield application
    init_engine(get_settings().DATABASE_URL)
    async with get_engine().begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)


@pytest_asyncio.fixture
async def client(app):
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c


async def _make_customer(name: str, sender: str | None) -> tuple[Customer, str]:
    key = new_api_key()
    async with session_factory()() as s:
        c = Customer(name=name, api_key_hash=sha256_hex(key), api_key_prefix=key[:8])
        s.add(c)
        await s.flush()
        if sender:
            s.add(EmailConnection(customer_id=c.id, provider="gmail", email_address=sender,
                                  refresh_token_enc=get_cipher().encrypt(f"refresh-{name}"),
                                  scopes="https://www.googleapis.com/auth/gmail.send"))
        await s.commit()
        return c, key


@pytest_asyncio.fixture
async def customers(app):
    await create_all()
    a = await _make_customer("Customer A", "sender.a@example.com")
    b = await _make_customer("Customer B", "sender.b@example.com")
    return {"A": a, "B": b}


def analysis_body(company="Acme", recipient="manager.a@example.com"):
    return {
        "company": {"name": company, "website": "https://acme.example", "description": "Acme makes boards."},
        "competitors": [{"name": "Rival One", "website": "https://one.example"},
                        {"name": "Rival Two", "website": "https://two.example"}],
        "priorities": ["pricing", "features"],
        "recipient_email": recipient,
    }


def evidence():
    page = "Acme project board for small teams. Pro plan: $10 per user per month. " * 3
    return {"execution_id": "exec-1", "evidence": [
        {"company_key": "customer", "url": "https://acme.example/pricing", "title": "Pricing", "text": page},
        {"company_key": "competitor_1", "url": "https://one.example/", "title": "One", "text": page},
        {"company_key": "competitor_2", "url": "https://two.example/", "title": "Two", "text": page},
    ], "skipped": [{"url": "https://two.example/private", "reason": "robots"}]}
