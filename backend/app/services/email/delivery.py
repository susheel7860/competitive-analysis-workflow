"""Report delivery: FROM the customer's own connected mailbox TO the analysis recipient.

Delivery status is independent of analysis status, and is only 'sent' once Gmail returns a message id.
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone

from sqlalchemy.ext.asyncio import AsyncSession

from ...errors import ApiError, ErrorCode
from ...models import Analysis, AnalysisStatus, ConnectionStatus, Customer, DeliveryStatus, EmailDelivery, Report
from ...security import get_cipher
from .. import brief
from . import gmail
from .connections import active_for, same_mailbox

log = logging.getLogger(__name__)


async def deliver(session: AsyncSession, customer: Customer, analysis: Analysis) -> EmailDelivery:
    # `analysis` was loaded with get_owned(customer, id) -> it belongs to `customer`.
    if analysis.status != AnalysisStatus.completed.value:
        raise ApiError(409, ErrorCode.REPORT_NOT_READY,
                       f"Report is not ready (analysis status: {analysis.status})")
    report = await session.get(Report, analysis.id)
    if report is None:
        raise ApiError(409, ErrorCode.REPORT_NOT_READY, "Report is not stored for this analysis")

    conn = await active_for(session, customer.id)
    delivery = EmailDelivery(analysis_id=analysis.id, customer_id=customer.id, to_email=analysis.recipient_email,
                             status=DeliveryStatus.pending.value)
    session.add(delivery)

    def failed(code: str, message: str) -> EmailDelivery:
        delivery.status, delivery.error_code, delivery.error_message = DeliveryStatus.failed.value, code, message
        log.warning("delivery failed analysis=%s error=%s", analysis.id, code)
        return delivery

    if conn is None:
        failed(ErrorCode.NO_EMAIL_CONNECTION, "No connected email account. Connect Gmail first.")
        await session.commit()
        return delivery

    delivery.connection_id, delivery.from_email = conn.id, conn.email_address
    if same_mailbox(conn.email_address, analysis.recipient_email):
        failed(ErrorCode.EMAIL_REJECTED, "Recipient must be different from the connected sender account")
        await session.commit()
        return delivery

    delivery.status = DeliveryStatus.sending.value
    await session.commit()

    names = report.report_json["companies"]
    subject = (f"Competitive analysis: {names['customer']['name']} vs "
               f"{names['competitor_1']['name']} & {names['competitor_2']['name']}")
    # Body = the short brief (what a manager reads); the full report and the data are attached.
    summary = brief.build_brief(report.report_json)
    try:
        refresh_token = get_cipher().decrypt(conn.refresh_token_enc)
        access_token = await gmail.access_token_from_refresh(refresh_token)
        raw = gmail.build_mime(
            sender=conn.email_address, to=analysis.recipient_email, subject=subject,
            html=brief.render_brief_html(summary), text=brief.render_brief_text(summary), attachments=[
                ("competitive-analysis.html", "text/html", report.report_html.encode()),
                ("competitive-analysis.json", "application/json",
                 json.dumps(report.report_json, indent=2).encode()),
            ])
        message_id = await gmail.send_raw(access_token, raw)
    except gmail.GmailAuthError as exc:
        conn.status = ConnectionStatus.needs_reauth.value
        failed(ErrorCode.EMAIL_AUTH_FAILED, str(exc))
        await session.commit()
        return delivery
    except gmail.GmailSendError as exc:
        failed(ErrorCode.EMAIL_PROVIDER_UNAVAILABLE if exc.provider_unavailable else ErrorCode.EMAIL_REJECTED,
               str(exc))
        await session.commit()
        return delivery
    except RuntimeError as exc:  # token could not be decrypted (key rotated/misconfigured)
        failed(ErrorCode.EMAIL_AUTH_FAILED, str(exc))
        await session.commit()
        return delivery

    now = datetime.now(timezone.utc)
    delivery.status, delivery.provider_message_id, delivery.sent_at = DeliveryStatus.sent.value, message_id, now
    conn.last_used_at = now
    await session.commit()
    log.info("delivery sent analysis=%s gmail_id=%s", analysis.id, message_id)
    return delivery
