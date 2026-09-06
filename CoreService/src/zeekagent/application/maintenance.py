"""Service-owned periodic maintenance independent of read-only HTTP requests."""

import asyncio
import logging
from datetime import timedelta

from zeekagent.config import AppSettings
from zeekagent.domain.serialization import utc_now
from zeekagent.persistence.event_log import EventLog

logger = logging.getLogger(__name__)


async def retain_events(log: EventLog, settings: AppSettings) -> None:
    while True:
        try:
            await log.prune(utc_now() - timedelta(days=settings.limits.event_retention_days))
        except Exception:
            logger.error("Event retention failed; the next maintenance pass will retry.")
        await asyncio.sleep(settings.events.retention_check_seconds)
