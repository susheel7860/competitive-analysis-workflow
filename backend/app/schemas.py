"""Public API request/response models.

Request models use ``extra="forbid"``: a caller cannot smuggle ``customer_id``, ``sender_email`` or
``connection_id`` - whose data and which sender to use come only from the authenticated customer.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import AnyHttpUrl, BaseModel, ConfigDict, EmailStr, Field, field_validator, model_validator

from .services.url_safety import check_public_url

Priority = Literal["pricing", "features", "positioning", "target_customers", "go_to_market", "strengths_weaknesses"]


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


def _public_site(v: AnyHttpUrl | None) -> AnyHttpUrl | None:
    if v is not None:
        check_public_url(str(v))   # SSRF guard: no internal hosts, IPs or ports
    return v


class CompanyInput(StrictModel):
    name: str = Field(min_length=1, max_length=120)
    website: AnyHttpUrl | None = None
    description: str | None = Field(default=None, max_length=1000)

    _site = field_validator("website")(_public_site)

    @model_validator(mode="after")
    def _website_or_description(self) -> CompanyInput:
        if not self.website and not self.description:
            raise ValueError("Provide a website or a short description")
        return self


class CompetitorInput(StrictModel):
    name: str = Field(min_length=1, max_length=120)
    website: AnyHttpUrl

    _site = field_validator("website")(_public_site)


class AnalysisCreate(StrictModel):
    model_config = ConfigDict(extra="forbid", json_schema_extra={"examples": [{
        "company": {"name": "Plausible Analytics", "website": "https://plausible.io"},
        "competitors": [{"name": "Fathom Analytics", "website": "https://usefathom.com"},
                        {"name": "Simple Analytics", "website": "https://www.simpleanalytics.com"}],
        "priorities": ["pricing", "positioning"],
        "recipient_email": "manager@example.com",
    }]})

    company: CompanyInput
    competitors: list[CompetitorInput] = Field(min_length=2, max_length=2)
    priorities: list[Priority] = Field(default_factory=list, max_length=6)
    recipient_email: EmailStr

    @field_validator("competitors")
    @classmethod
    def _distinct_competitors(cls, v: list[CompetitorInput]) -> list[CompetitorInput]:
        if v[0].name.lower() == v[1].name.lower():
            raise ValueError("The two competitors must be different")
        return v


class DeliveryCreate(StrictModel):
    """Intentionally empty: the caller cannot choose sender, connection or customer."""


class AnalysisEventOut(BaseModel):
    from_status: str | None
    to_status: str
    detail: dict[str, Any]
    created_at: datetime


class ErrorInfo(BaseModel):
    code: str | None
    message: str | None
    failed_step: str | None = None


class DeliveryOut(BaseModel):
    id: uuid.UUID
    analysis_id: uuid.UUID
    status: str
    from_email: str | None
    to_email: str
    provider_message_id: str | None
    error: ErrorInfo | None
    created_at: datetime
    sent_at: datetime | None


class AnalysisOut(BaseModel):
    id: uuid.UUID
    status: str
    input: dict[str, Any]
    recipient_email: str
    llm_engine: str | None
    n8n_execution_id: str | None
    error: ErrorInfo | None
    created_at: datetime
    started_at: datetime | None
    completed_at: datetime | None
    timeline: list[AnalysisEventOut]
    report_available: bool
    report_links: dict[str, str] | None = None
    report: dict[str, Any] | None = None
    latest_delivery: DeliveryOut | None = None


class AnalysisSummaryOut(BaseModel):
    id: uuid.UUID
    status: str
    company: str
    competitors: list[str]
    recipient_email: str
    created_at: datetime
    completed_at: datetime | None
    error_code: str | None


class EmailConnectionOut(BaseModel):
    id: uuid.UUID
    provider: str
    email_address: str
    status: str
    scopes: list[str]
    created_at: datetime
    last_used_at: datetime | None


class ConnectStartOut(BaseModel):
    authorization_url: str
    expires_in_seconds: int
    instructions: str


class MeOut(BaseModel):
    customer_id: uuid.UUID
    name: str
    email_connections: list[EmailConnectionOut]


# ---------------------------- internal (n8n -> backend) ----------------------------


class RunEvent(BaseModel):
    model_config = ConfigDict(extra="ignore")
    status: Literal["running", "completed", "failed"]
    execution_id: str | None = None
    step: str | None = None
    message: str | None = None
    stats: dict[str, Any] | None = None


class EvidenceItem(BaseModel):
    model_config = ConfigDict(extra="ignore")
    company_key: Literal["customer", "competitor_1", "competitor_2"]
    url: str
    title: str | None = None
    fetched_at: str | None = None
    http_status: int | None = None
    text: str = Field(default="", max_length=20000)


class SkippedSource(BaseModel):
    model_config = ConfigDict(extra="ignore")
    company_key: str | None = None
    url: str
    reason: str


class SynthesizeRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    execution_id: str | None = None
    evidence: list[EvidenceItem] = Field(max_length=60)
    skipped: list[SkippedSource] = Field(default_factory=list, max_length=200)


class ExecutionFailed(BaseModel):
    model_config = ConfigDict(extra="ignore")
    execution_id: str
    workflow_id: str | None = None
    last_node: str | None = None
    message: str | None = None
