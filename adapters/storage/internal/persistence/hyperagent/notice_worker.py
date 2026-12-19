"""Wake for the next persisted notification deadline independently of model and Run capacity."""

import asyncio
import logging

from zeekagent.adapters.storage.internal.persistence.hyperagent.notice_batches import publish_due
from zeekagent.adapters.storage.internal.persistence.hyperagent.notice_recovery import (
    recover_notice_page,
)
from zeekagent.adapters.storage.internal.persistence.transactions import Database

logger = logging.getLogger(__name__)


async def publish_notifications(database: Database) -> None:
    wake = database.notification_queue_changed
    recover = True
    while True:
        wake.clear()
        delay = 1.0
        try:
            async with database.maintenance.try_use(wake) as admitted:
                if admitted:
                    deadline = await publish_due(database)
                    if recover:
                        recover = await recover_notice_page(database)
                    if recover:
                        delay = 0
                    elif deadline is not None:
                        delay = min(deadline, delay)
        except Exception:
            logger.exception("Could not publish the next coordination notification")
        if delay <= 0:
            await asyncio.sleep(0)
            continue
        try:
            await asyncio.wait_for(wake.wait(), delay)
        except TimeoutError:
            pass
