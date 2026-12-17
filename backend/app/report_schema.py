"""Structured report schema.

Two LLM stages produce two models:

* ``CompanyFacts`` (stage 1, one call per company) - sourced FACTS only, each citing evidence source IDs.
* ``SynthesisOutput`` (stage 2) - comparison + AI INTERPRETATION, each item referencing the fact IDs it is based on.

The final ``CompetitiveReport`` is assembled and validated in code (see services/synthesis.py).
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

UNAVAILABLE = "Not publicly available"

DIMENSIONS: list[tuple[str, str]] = [
    ("products_features", "Products / services & key features"),
    ("target_customers", "Target customers & industries"),
    ("pricing", "Pricing & packaging"),
    ("positioning", "Market positioning & value proposition"),
    ("differentiators", "Differentiators / USPs"),
    ("go_to_market", "Marketing & go-to-market approach"),
]

# ----------------------------------------------------------------- stage 1: facts


class ExtractedFact(BaseModel):
    statement: str = Field(description="One short factual statement taken from the sources. No opinions.")
    source_ids: list[str] = Field(description="IDs of the sources (e.g. 'S3') that state this fact.")


class CompanyFacts(BaseModel):
    overview: str = Field(description="1-2 sentence neutral description of what the company offers, from sources.")
    products_features: list[ExtractedFact]
    target_customers: list[ExtractedFact]
    pricing: list[ExtractedFact] = Field(description="Only prices/plans literally stated in sources; else empty.")
    positioning: list[ExtractedFact]
    differentiators: list[ExtractedFact]
    go_to_market: list[ExtractedFact]


# ----------------------------------------------------------------- stage 2: synthesis


class ComparisonCell(BaseModel):
    summary: str = Field(description=f"Short comparison text, or '{UNAVAILABLE}' when no fact supports it.")
    fact_ids: list[str] = Field(description="Fact IDs (e.g. 'F12') supporting this cell. Empty if unavailable.")


class ComparisonRow(BaseModel):
    dimension: str = Field(description="One of the dimension keys given in the prompt.")
    customer: ComparisonCell
    competitor_1: ComparisonCell
    competitor_2: ComparisonCell


class Insight(BaseModel):
    statement: str = Field(description="AI interpretation: what this means for the customer.")
    based_on_fact_ids: list[str]
    confidence: Literal["high", "medium", "low"]


class CompanyAssessment(BaseModel):
    company_key: Literal["customer", "competitor_1", "competitor_2"]
    strengths: list[Insight]
    weaknesses: list[Insight]


class Recommendation(BaseModel):
    priority: int = Field(description="1 = do first.")
    title: str
    rationale: str
    expected_impact: Literal["high", "medium", "low"]
    effort: Literal["high", "medium", "low"]
    based_on_fact_ids: list[str]


class SynthesisOutput(BaseModel):
    executive_summary: str = Field(description="4-6 sentences for an executive, from the customer's point of view.")
    comparison_table: list[ComparisonRow]
    key_differentiators: list[Insight]
    similarities: list[Insight]
    assessments: list[CompanyAssessment]
    market_gaps: list[Insight] = Field(description="Underserved needs no company addresses well.")
    opportunities: list[Insight]
    threats: list[Insight]
    recommendations: list[Recommendation]
