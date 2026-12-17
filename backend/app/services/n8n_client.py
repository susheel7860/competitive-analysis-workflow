"""Triggers the single reusable n8n workflow via its production webhook."""

from __future__ import annotations

import logging
from typing import Any

import httpx

from ..config import get_settings

log = logging.getLogger(__name__)


class WorkflowTriggerError(Exception):
    pass


async def trigger_workflow(payload: dict[str, Any]) -> str | None:
    """POST the run payload to n8n. Returns n8n's execution id (from 'Respond to Webhook')."""
    s = get_settings()
    try:
        async with httpx.AsyncClient(timeout=s.N8N_TRIGGER_TIMEOUT_SECONDS) as client:
            resp = await client.post(s.N8N_WEBHOOK_URL, json=payload,
                                     headers={"X-Webhook-Secret": s.N8N_WEBHOOK_SECRET})
    except httpx.HTTPError as exc:
        raise WorkflowTriggerError(f"n8n webhook unreachable ({type(exc).__name__})") from exc
    if resp.status_code == 404:
        raise WorkflowTriggerError("n8n webhook not found - is the workflow imported and published/active?")
    if resp.status_code in (401, 403):
        raise WorkflowTriggerError("n8n rejected the webhook credentials")
    if resp.status_code >= 300:
        raise WorkflowTriggerError(f"n8n webhook returned HTTP {resp.status_code}")
    try:
        body = resp.json()
    except ValueError:
        body = {}
    execution_id = body.get("execution_id") if isinstance(body, dict) else None
    log.info("n8n workflow triggered analysis=%s execution=%s", payload.get("analysis_id"), execution_id)
    return str(execution_id) if execution_id else None
