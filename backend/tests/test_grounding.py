"""Grounding guardrails: unsupported claims are removed by code, not trusted to the model."""

from __future__ import annotations

import pytest

from app.logging_setup import redact
from app.report_schema import UNAVAILABLE
from app.schemas import EvidenceItem
from app.services.synthesis import build_report, keep_supported_sentences, numbers_supported

from .conftest import FakeProvider, analysis_body



def _evidence():
    page = "Acme project board for small teams. Pro plan: $10 per user per month. " * 3
    return [EvidenceItem(company_key=k, url=f"https://{k}.example/", title=k, text=page)
            for k in ("customer", "competitor_1", "competitor_2")]


async def test_report_drops_unsupported_claims():
    inp = analysis_body()
    inp.pop("recipient_email")
    r = await build_report(analysis_id="t", analysis_input=inp, evidence=_evidence(), skipped=[],
                           provider=FakeProvider())
    statements = [f["statement"] for f in r["facts"]]
    assert "Invented feature" not in statements                       # cites a non-existent source
    assert "Enterprise costs $999" not in statements                  # price not in source text
    assert any("$10" in s for s in statements)                        # real price kept
    row = r["comparison_table"][0]["cells"]
    assert row["customer"]["status"] == "verified" and row["customer"]["source_urls"]
    assert row["competitor_1"]["summary"] == UNAVAILABLE              # cited another company's fact
    assert row["competitor_2"]["summary"] == UNAVAILABLE              # cited a non-existent fact
    assert len(r["comparison_table"]) == 6                            # every dimension present
    assert [i["statement"] for i in r["key_differentiators"]] == ["Real"]
    assert r["recommendations"][0]["priority"] == 1
    assert all(i["type"] == "ai_interpretation" for i in r["key_differentiators"])
    assert r["quality"]["facts_dropped"] >= 6


def test_numbers_supported():
    assert numbers_supported("Pro is $1,200 per year", ["Pro plan $1200/year"])
    assert not numbers_supported("Pro is $15", ["Pro plan $10"])
    assert not numbers_supported("Pro is $15", ["Founded in 2015"])    # whole numbers only, not inside 2015
    assert numbers_supported("Works with GA4", ["Imports data from GA4"])


def test_unverified_numbers_removed_from_ai_text():
    text, removed = keep_supported_sentences(
        "You lead on features. Rival charges $49 per month. Pro costs $10.", ["Pro plan costs $10 per user"])
    assert text == "You lead on features. Pro costs $10." and removed == 1


async def test_summary_and_insights_cannot_invent_numbers():
    class Inventing(FakeProvider):
        async def generate(self, *, system, user, schema):
            out = await super().generate(system=system, user=user, schema=schema)
            if hasattr(out, "executive_summary"):
                out.executive_summary = "Acme is well placed. Rival One has 5,000 customers. Pro costs $10."
                out.key_differentiators[0].statement = "Real, and 90% cheaper"
            return out

    inp = analysis_body()
    inp.pop("recipient_email")
    r = await build_report(analysis_id="t", analysis_input=inp, evidence=_evidence(), skipped=[],
                           provider=Inventing())
    assert r["executive_summary"]["text"] == "Acme is well placed. Pro costs $10."
    assert r["key_differentiators"] == []                                # invented "90%" -> insight dropped
    assert r["quality"]["numbers_removed"] == 1


def test_log_redaction():
    line = "key=ca_abcdefghijklmnopqrstuvwxyz123 Authorization: Bearer abc.def refresh_token=1//0gSECRETSECRETSECRETSECRET"
    out = redact(line)
    assert "abcdefghijkl" not in out and "abc.def" not in out and "SECRETSECRET" not in out
