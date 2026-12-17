"""Internal endpoints called by n8n.

Auth: ``Authorization: Bearer <run_token>`` - a random token created for ONE analysis (only its hash is stored),
so a caller can only ever touch the analysis it was issued for, and once it is terminal, further callbacks change nothing.
The Error Workflow (which has no run token) uses a shared secret and can only mark runs as failed.
"""

from __future__ import annotations

import logging
import uuid

from fastapi import APIRouter, Depends, Header
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..config import get_settings
from ..db import get_session
from ..errors import ApiError, ErrorCode, not_found
from ..models import Analysis, AnalysisStatus, Report
from ..schemas import ExecutionFailed, RunEvent, SynthesizeRequest
from ..security import constant_time_equals, sha256_hex
from ..services import analyses as svc
from ..services.llm.base import LLMError, LLMOutputError
from ..services.llm.registry import get_provider
from ..services.render import render_html, render_markdown
from ..services.synthesis import build_report

log = logging.getLogger(__name__)
router = APIRouter(prefix="/internal", tags=["internal (n8n)"], include_in_schema=True)


async def run_analysis(
    analysis_id: uuid.UUID,
    authorization: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> Analysis:
    token = authorization.removeprefix("Bearer ").strip()
    analysis = await session.get(Analysis, analysis_id)
    if analysis is None or not token or not constant_time_equals(sha256_hex(token), analysis.run_token_hash):
        raise ApiError(401, ErrorCode.UNAUTHORIZED, "Invalid run token")
    return analysis


@router.post("/runs/{analysis_id}/events", summary="n8n status callback")
async def run_event(event: RunEvent, analysis: Analysis = Depends(run_analysis),
                    session: AsyncSession = Depends(get_session)) -> dict:
    if event.execution_id and not analysis.n8n_execution_id:
        analysis.n8n_execution_id = event.execution_id
    applied = False
    if event.status == "running":
        applied = svc.transition(session, analysis, AnalysisStatus.running.value, execution_id=event.execution_id,
                                 step=event.step)
    elif event.status == "completed":
        if await session.get(Report, analysis.id) is None:
            applied = svc.fail(session, analysis, ErrorCode.WORKFLOW_FAILED,
                               "Workflow reported completion but no report was stored", step=event.step)
        else:
            applied = svc.transition(session, analysis, AnalysisStatus.completed.value, stats=event.stats)
    elif event.status == "failed":
        applied = svc.fail(session, analysis, ErrorCode.RESEARCH_FAILED,
                           event.message or "Workflow step failed", step=event.step)
    await session.commit()
    return {"applied": applied, "status": analysis.status}


@router.post("/runs/{analysis_id}/synthesize", summary="n8n hands over evidence; backend runs the LLM")
async def synthesize(req: SynthesizeRequest, analysis: Analysis = Depends(run_analysis),
                     session: AsyncSession = Depends(get_session)) -> dict:
    if analysis.status == AnalysisStatus.queued.value:  # tolerate a lost 'running' callback
        svc.transition(session, analysis, AnalysisStatus.running.value, step="synthesize")
        await session.commit()
    if analysis.status != AnalysisStatus.running.value:
        raise ApiError(409, ErrorCode.CONFLICT, f"Analysis is {analysis.status}")

    usable = [e for e in req.evidence if len(e.text.strip()) >= 80]
    if not usable and not analysis.input["company"].get("description"):
        svc.fail(session, analysis, ErrorCode.RESEARCH_FAILED,
                 "No usable public content could be collected for any company", step="research")
        await session.commit()
        raise ApiError(422, ErrorCode.RESEARCH_FAILED, "No usable evidence")

    try:
        provider = get_provider()
        report = await build_report(analysis_id=str(analysis.id), analysis_input=analysis.input,
                                    evidence=req.evidence, skipped=req.skipped, provider=provider)
    except LLMOutputError as exc:
        code, message = ErrorCode.LLM_INVALID_OUTPUT, str(exc)
    except LLMError as exc:
        code, message = ErrorCode.LLM_UNAVAILABLE, str(exc)
    except Exception as exc:  # unexpected bug: still fail the run visibly
        log.exception("synthesis crashed analysis=%s", analysis.id)
        code, message = ErrorCode.LLM_INVALID_OUTPUT, f"Synthesis error: {type(exc).__name__}"
    else:
        await session.refresh(analysis)
        if analysis.status != AnalysisStatus.running.value:  # e.g. watchdog timed it out meanwhile
            raise ApiError(409, ErrorCode.CONFLICT, f"Analysis is {analysis.status}; report discarded")
        session.add(Report(analysis_id=analysis.id, report_json=report,
                           report_md=render_markdown(report), report_html=render_html(report)))
        await session.commit()
        return {"stored": True, "quality": report["quality"]}

    await session.refresh(analysis)
    svc.fail(session, analysis, code, message, step="synthesize")
    await session.commit()
    raise ApiError(502, code, message)


@router.post("/n8n/execution-failed", summary="n8n Error Workflow callback")
async def execution_failed(body: ExecutionFailed, x_callback_secret: str = Header(default=""),
                           session: AsyncSession = Depends(get_session)) -> dict:
    if not constant_time_equals(x_callback_secret, get_settings().N8N_CALLBACK_SECRET):
        raise ApiError(401, ErrorCode.UNAUTHORIZED, "Invalid callback secret")
    analysis = await session.scalar(select(Analysis).where(Analysis.n8n_execution_id == body.execution_id))
    if analysis is None:
        raise not_found("Analysis for execution")
    applied = svc.fail(session, analysis, ErrorCode.WORKFLOW_FAILED,
                       f"n8n node '{body.last_node or '?'}' failed: {body.message or 'unknown error'}",
                       step=body.last_node)
    await session.commit()
    return {"applied": applied, "status": analysis.status}
