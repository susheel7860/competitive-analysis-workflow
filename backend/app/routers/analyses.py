"""Customer-facing analysis endpoints. Every lookup is scoped to the authenticated customer."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..db import get_session
from ..deps import current_customer
from ..errors import ApiError, ErrorCode
from ..models import Analysis, Customer, EmailDelivery
from ..schemas import AnalysisCreate, AnalysisOut, AnalysisSummaryOut, DeliveryCreate, DeliveryOut
from ..services import analyses as svc
from ..services import brief as brief_svc
from ..services.email import delivery as delivery_svc
from ..services.email.connections import active_for, same_mailbox
from ..services.url_safety import resolves_to_public
from .presenters import analysis_out, analysis_summary, delivery_out

router = APIRouter(prefix="/v1/analyses", tags=["analyses"])


async def _latest_delivery(session: AsyncSession, analysis: Analysis) -> EmailDelivery | None:
    return await session.scalar(select(EmailDelivery).where(EmailDelivery.analysis_id == analysis.id)
                                .order_by(EmailDelivery.created_at.desc()).limit(1))


@router.post("", status_code=202, response_model=AnalysisOut, summary="Submit a competitive analysis request")
async def create_analysis(req: AnalysisCreate, customer: Customer = Depends(current_customer),
                          session: AsyncSession = Depends(get_session)) -> AnalysisOut:
    conn = await active_for(session, customer.id)
    if conn and same_mailbox(conn.email_address, str(req.recipient_email)):
        raise ApiError(422, ErrorCode.VALIDATION_ERROR,
                       "recipient_email must be different from your connected sender account")
    sites = [str(c.website) for c in (req.company, *req.competitors) if c.website]
    for site in sites:
        if not await resolves_to_public(site):
            raise ApiError(422, ErrorCode.VALIDATION_ERROR, f"{site} does not resolve to a public address")
    analysis = await svc.create_and_trigger(session, customer, req)
    return analysis_out(analysis, report_json=None, latest_delivery=None)


@router.get("", response_model=list[AnalysisSummaryOut], summary="List my analyses")
async def list_analyses(customer: Customer = Depends(current_customer), session: AsyncSession = Depends(get_session),
                        limit: int = Query(50, ge=1, le=200)) -> list[AnalysisSummaryOut]:
    rows = await session.scalars(select(Analysis).where(Analysis.customer_id == customer.id)
                                 .order_by(Analysis.created_at.desc()).limit(limit))
    return [analysis_summary(a) for a in rows]


@router.get("/{analysis_id}", response_model=AnalysisOut, summary="Status, timeline and report (when completed)")
async def get_analysis(analysis_id: uuid.UUID, include_report: bool = True,
                       customer: Customer = Depends(current_customer),
                       session: AsyncSession = Depends(get_session)) -> AnalysisOut:
    analysis = await svc.get_owned(session, customer, analysis_id)
    report = await svc.get_report(session, analysis)
    out = analysis_out(analysis, report_json=report.report_json if report else None,
                       latest_delivery=await _latest_delivery(session, analysis))
    if not include_report:
        out.report = None
    return out


async def _report_or_409(session: AsyncSession, customer: Customer, analysis_id: uuid.UUID):
    analysis = await svc.get_owned(session, customer, analysis_id)
    report = await svc.get_report(session, analysis)
    if report is None:
        raise ApiError(409, ErrorCode.REPORT_NOT_READY, f"Report not ready (status: {analysis.status})")
    return report


@router.get("/{analysis_id}/summary", summary="Short summary: bottom line, where you lead/trail, threats, next steps")
async def report_summary(analysis_id: uuid.UUID, customer: Customer = Depends(current_customer),
                         session: AsyncSession = Depends(get_session)):
    return JSONResponse(brief_svc.build_brief((await _report_or_409(session, customer, analysis_id)).report_json))


@router.get("/{analysis_id}/report.html", response_class=HTMLResponse, summary="Readable HTML report")
async def report_html(analysis_id: uuid.UUID, customer: Customer = Depends(current_customer),
                      session: AsyncSession = Depends(get_session)):
    return HTMLResponse((await _report_or_409(session, customer, analysis_id)).report_html)


@router.get("/{analysis_id}/report.md", response_class=PlainTextResponse, summary="Markdown report")
async def report_md(analysis_id: uuid.UUID, customer: Customer = Depends(current_customer),
                    session: AsyncSession = Depends(get_session)):
    return PlainTextResponse((await _report_or_409(session, customer, analysis_id)).report_md,
                             media_type="text/markdown; charset=utf-8")


@router.get("/{analysis_id}/report.json", summary="Structured JSON report")
async def report_json(analysis_id: uuid.UUID, customer: Customer = Depends(current_customer),
                      session: AsyncSession = Depends(get_session)):
    return JSONResponse((await _report_or_409(session, customer, analysis_id)).report_json)


@router.post("/{analysis_id}/deliveries", status_code=201, response_model=DeliveryOut,
             summary="Email the report FROM my connected account TO the analysis recipient")
async def create_delivery(analysis_id: uuid.UUID, body: DeliveryCreate | None = None,
                          customer: Customer = Depends(current_customer),
                          session: AsyncSession = Depends(get_session)) -> DeliveryOut:
    # Sender = MY connection, recipient = the one stored on MY analysis. The body accepts no fields at all,
    # so `sender_email` / `connection_id` / `customer_id` are rejected with 422.
    # 201 = a delivery record was created; its `status` says `sent` or `failed` (+ error).
    analysis = await svc.get_owned(session, customer, analysis_id)
    return delivery_out(await delivery_svc.deliver(session, customer, analysis))


@router.get("/{analysis_id}/deliveries", response_model=list[DeliveryOut], summary="Delivery history")
async def list_deliveries(analysis_id: uuid.UUID, customer: Customer = Depends(current_customer),
                          session: AsyncSession = Depends(get_session)) -> list[DeliveryOut]:
    analysis = await svc.get_owned(session, customer, analysis_id)
    rows = await session.scalars(select(EmailDelivery).where(EmailDelivery.analysis_id == analysis.id,
                                                             EmailDelivery.customer_id == customer.id)
                                 .order_by(EmailDelivery.created_at.desc()))
    return [delivery_out(d) for d in rows]
