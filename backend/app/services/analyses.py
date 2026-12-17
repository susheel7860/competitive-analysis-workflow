"""Analysis lifecycle: create -> trigger n8n -> status transitions -> report storage.

State machine (anything else is rejected and logged, which makes callbacks idempotent):
    queued  -> running | failed
    running -> completed | failed
    completed, failed: terminal
"""

from __future__ import annotations

import logging
import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..config import get_llm_config, get_settings
from ..errors import ErrorCode, not_found
from ..models import Analysis, AnalysisEvent, AnalysisStatus, Customer, Report
from ..schemas import AnalysisCreate
from ..security import new_run_token, sha256_hex
from . import n8n_client

log = logging.getLogger(__name__)

ALLOWED: dict[str, set[str]] = {
    AnalysisStatus.queued.value: {AnalysisStatus.running.value, AnalysisStatus.failed.value},
    AnalysisStatus.running.value: {AnalysisStatus.completed.value, AnalysisStatus.failed.value},
    AnalysisStatus.completed.value: set(),
    AnalysisStatus.failed.value: set(),
}
TERMINAL = {AnalysisStatus.completed.value, AnalysisStatus.failed.value}


def now() -> datetime:
    return datetime.now(timezone.utc)


def transition(session: AsyncSession, analysis: Analysis, to: str, **detail: Any) -> bool:
    """Apply a status change if allowed. Returns False (no-op) for illegal/duplicate transitions."""
    current = analysis.status
    if to not in ALLOWED[current]:
        log.info("ignored transition analysis=%s %s -> %s", analysis.id, current, to)
        return False
    analysis.status = to
    if to == AnalysisStatus.running.value:
        analysis.started_at = now()
    if to in TERMINAL:
        analysis.completed_at = now()
    clean = {k: v for k, v in detail.items() if v is not None}
    session.add(AnalysisEvent(analysis_id=analysis.id, from_status=current, to_status=to, detail=clean))
    return True


def fail(session: AsyncSession, analysis: Analysis, code: str, message: str, step: str | None = None) -> bool:
    if not transition(session, analysis, AnalysisStatus.failed.value, error_code=code, step=step):
        return False
    analysis.error_code, analysis.error_message, analysis.failed_step = code, message[:2000], step
    return True


async def get_owned(session: AsyncSession, customer: Customer, analysis_id: uuid.UUID) -> Analysis:
    """The ONLY way public endpoints load an analysis: by id AND owner. Foreign ids -> 404."""
    analysis = await session.scalar(
        select(Analysis).where(Analysis.id == analysis_id, Analysis.customer_id == customer.id)
    )
    if analysis is None:
        raise not_found("Analysis")
    return analysis


async def get_report(session: AsyncSession, analysis: Analysis) -> Report | None:
    return await session.get(Report, analysis.id)


async def create_and_trigger(session: AsyncSession, customer: Customer, req: AnalysisCreate) -> Analysis:
    settings = get_settings()
    run_token = new_run_token()
    engine = get_llm_config().active(settings.LLM_ENGINE)
    analysis = Analysis(
        customer_id=customer.id,
        status=AnalysisStatus.queued.value,
        input=req.model_dump(mode="json", exclude={"recipient_email"}),
        recipient_email=str(req.recipient_email),
        llm_engine=f"{engine.name}:{engine.model}",
        run_token_hash=sha256_hex(run_token),
    )
    session.add(analysis)
    await session.flush()
    session.add(AnalysisEvent(analysis_id=analysis.id, from_status=None, to_status=AnalysisStatus.queued.value,
                              detail={}))
    await session.commit()

    # Payload deliberately has NO customer id, sender/recipient email or OAuth tokens.
    payload = {
        "analysis_id": str(analysis.id),
        "run_token": run_token,
        "callback_base_url": settings.N8N_CALLBACK_BASE_URL.rstrip("/"),
        "company": analysis.input["company"],
        "competitors": analysis.input["competitors"],
        "priorities": analysis.input.get("priorities", []),
        "options": {"max_pages_per_company": settings.MAX_PAGES_PER_COMPANY},
    }
    try:
        execution_id = await n8n_client.trigger_workflow(payload)
    except n8n_client.WorkflowTriggerError as exc:
        await session.refresh(analysis)
        fail(session, analysis, ErrorCode.WORKFLOW_TRIGGER_FAILED, str(exc), step="trigger")
        await session.commit()
        return analysis

    await session.refresh(analysis)
    if execution_id and not analysis.n8n_execution_id:
        analysis.n8n_execution_id = execution_id
        await session.commit()
    return analysis
