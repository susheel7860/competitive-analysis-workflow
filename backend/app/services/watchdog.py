"""Safety net for the callback design: fail runs that never report back (n8n crash, lost callback)."""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from ..config import get_settings
from ..db import session_factory
from ..errors import ErrorCode
from ..models import Analysis, AnalysisStatus
from . import analyses as svc

log = logging.getLogger(__name__)


async def sweep_once() -> int:
    s = get_settings()
    cutoff = datetime.now(timezone.utc) - timedelta(seconds=s.ANALYSIS_TIMEOUT_SECONDS)
    async with session_factory()() as session:
        stuck = list(await session.scalars(select(Analysis).where(
            Analysis.status.in_([AnalysisStatus.queued.value, AnalysisStatus.running.value]),
            Analysis.created_at < cutoff)))
        for a in stuck:
            svc.fail(session, a, ErrorCode.TIMEOUT,
                     f"No result from the workflow within {s.ANALYSIS_TIMEOUT_SECONDS}s", step=a.status)
        await session.commit()
    if stuck:
        log.warning("watchdog failed %d stuck analyses", len(stuck))
    return len(stuck)


async def run_forever() -> None:
    interval = get_settings().WATCHDOG_INTERVAL_SECONDS
    while True:
        try:
            await sweep_once()
        except Exception:  # never let the watchdog die
            log.exception("watchdog sweep failed")
        await asyncio.sleep(interval)
