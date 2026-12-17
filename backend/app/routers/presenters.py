"""ORM -> response model conversion (never exposes token hashes or ciphertext)."""

from __future__ import annotations

from ..models import Analysis, EmailConnection, EmailDelivery
from ..schemas import AnalysisEventOut, AnalysisOut, AnalysisSummaryOut, DeliveryOut, EmailConnectionOut, ErrorInfo


def delivery_out(d: EmailDelivery) -> DeliveryOut:
    return DeliveryOut(
        id=d.id, analysis_id=d.analysis_id, status=d.status, from_email=d.from_email, to_email=d.to_email,
        provider_message_id=d.provider_message_id,
        error=ErrorInfo(code=d.error_code, message=d.error_message) if d.error_code else None,
        created_at=d.created_at, sent_at=d.sent_at,
    )


def analysis_out(a: Analysis, *, report_json: dict | None, latest_delivery: EmailDelivery | None) -> AnalysisOut:
    base = f"/v1/analyses/{a.id}"
    return AnalysisOut(
        id=a.id, status=a.status, input=a.input, recipient_email=a.recipient_email, llm_engine=a.llm_engine,
        n8n_execution_id=a.n8n_execution_id,
        error=ErrorInfo(code=a.error_code, message=a.error_message, failed_step=a.failed_step) if a.error_code else None,
        created_at=a.created_at, started_at=a.started_at, completed_at=a.completed_at,
        timeline=[AnalysisEventOut(from_status=e.from_status, to_status=e.to_status, detail=e.detail,
                                   created_at=e.created_at) for e in a.events],
        report_available=report_json is not None,
        report_links={"html": f"{base}/report.html", "markdown": f"{base}/report.md", "json": f"{base}/report.json"}
        if report_json is not None else None,
        report=report_json,
        latest_delivery=delivery_out(latest_delivery) if latest_delivery else None,
    )


def analysis_summary(a: Analysis) -> AnalysisSummaryOut:
    return AnalysisSummaryOut(
        id=a.id, status=a.status, company=a.input["company"]["name"],
        competitors=[c["name"] for c in a.input["competitors"]], recipient_email=a.recipient_email,
        created_at=a.created_at, completed_at=a.completed_at, error_code=a.error_code,
    )


def connection_out(c: EmailConnection) -> EmailConnectionOut:
    return EmailConnectionOut(id=c.id, provider=c.provider, email_address=c.email_address, status=c.status,
                              scopes=c.scopes.split() if c.scopes else [], created_at=c.created_at,
                              last_used_at=c.last_used_at)
