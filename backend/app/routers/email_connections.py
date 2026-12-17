"""Connect / list / disconnect the customer's own sender mailbox (Gmail OAuth)."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query
from fastapi.responses import HTMLResponse
from markupsafe import escape
from sqlalchemy.ext.asyncio import AsyncSession

from ..db import get_session
from ..deps import current_customer
from ..errors import ApiError
from ..models import Customer
from ..schemas import ConnectStartOut, EmailConnectionOut, MeOut
from ..services.email import connections as svc
from .presenters import connection_out

router = APIRouter(tags=["email connections"])


@router.get("/v1/me", response_model=MeOut, summary="Who am I (resolved from the API key)")
async def me(customer: Customer = Depends(current_customer), session: AsyncSession = Depends(get_session)) -> MeOut:
    conns = await svc.list_for(session, customer)
    return MeOut(customer_id=customer.id, name=customer.name, email_connections=[connection_out(c) for c in conns])


@router.post("/v1/email-connections/gmail/start", response_model=ConnectStartOut,
             summary="Start connecting MY Gmail account (returns Google consent URL)")
async def start(customer: Customer = Depends(current_customer),
                session: AsyncSession = Depends(get_session)) -> ConnectStartOut:
    url = await svc.start_gmail_connect(session, customer)
    return ConnectStartOut(
        authorization_url=url, expires_in_seconds=int(svc.STATE_TTL.total_seconds()),
        instructions="Open authorization_url in a browser, sign in with the Gmail account that should SEND "
                     "your reports, and approve the 'send email on your behalf' permission.",
    )


def _page(title: str, body: str, ok: bool) -> HTMLResponse:
    color = "#047857" if ok else "#b91c1c"
    return HTMLResponse(
        f"<!doctype html><meta charset=utf-8><title>{title}</title>"
        f"<body style='font-family:sans-serif;max-width:560px;margin:60px auto'>"
        f"<h2 style='color:{color}'>{title}</h2><p>{body}</p><p>You can close this tab.</p></body>",
        status_code=200 if ok else 400,
    )


@router.get("/v1/email-connections/gmail/callback", include_in_schema=False)
async def callback(state: str = Query(""), code: str = Query(""), error: str = Query(""),
                   session: AsyncSession = Depends(get_session)) -> HTMLResponse:
    # Browser redirect from Google: no API key here. The customer is resolved from the one-time `state`.
    esc = escape
    if error:
        return _page("Connection cancelled", f"Google returned: {esc(error)}", ok=False)
    if not state or not code:
        return _page("Connection failed", "Missing state or code.", ok=False)
    try:
        conn = await svc.finish_gmail_connect(session, state=state, code=code)
    except ApiError as exc:
        return _page("Connection failed", esc(exc.message), ok=False)
    return _page("Gmail connected", f"Reports will be sent from <b>{esc(conn.email_address)}</b>.", ok=True)


@router.get("/v1/email-connections", response_model=list[EmailConnectionOut], summary="List MY connections")
async def list_connections(customer: Customer = Depends(current_customer),
                           session: AsyncSession = Depends(get_session)) -> list[EmailConnectionOut]:
    return [connection_out(c) for c in await svc.list_for(session, customer)]


@router.delete("/v1/email-connections/{connection_id}", status_code=204, summary="Disconnect (and revoke at Google)")
async def delete_connection(connection_id: uuid.UUID, customer: Customer = Depends(current_customer),
                            session: AsyncSession = Depends(get_session)) -> None:
    await svc.disconnect(session, customer, connection_id)
