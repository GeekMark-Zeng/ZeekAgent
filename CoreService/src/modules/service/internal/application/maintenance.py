"""Service-owned periodic maintenance independent of read-only HTTP requests."""

import asyncio
import logging
from datetime import timedelta

from zeekagent.config import AppSettings
from zeekagent.domain.serialization import utc_now
from zeekagent.modules.memory.api.memories import MemoryService
from zeekagent.modules.service.internal.application.blob_retention import BlobRetention
from zeekagent.modules.service.internal.application.checkpoint_retention import CheckpointRetention
from zeekagent.modules.service.internal.application.task_cache_retention import TaskCacheRetention
from zeekagent.modules.storage.api.event_log import EventLog

logger = logging.getLogger(__name__)


async def retain_events(
    log: EventLog,
    settings: AppSettings,
    memories: MemoryService | None = None,
    checkpoints: CheckpointRetention | None = None,
    task_caches: TaskCacheRetention | None = None,
    blobs: BlobRetention | None = None,
) -> None:
    while True:
        try:
            await log.prune(utc_now() - timedelta(days=settings.limits.event_retention_days))
        except Exception:
            logger.error("Event retention failed; the next maintenance pass will retry.")
        if memories is not None:
            try:
                await memories.prune_semantic_projections()
            except Exception:
                logger.error("Memory index cleanup failed; the next maintenance pass will retry.")
        if checkpoints is not None:
            try:
                await checkpoints.prune()
            except Exception:
                logger.error("Checkpoint retention failed; the next maintenance pass will retry.")
        if task_caches is not None:
            try:
                await task_caches.prune()
            except Exception:
                logger.error("Task cache reclamation failed; the next maintenance pass will retry.")
        if blobs is not None:
            try:
                await blobs.prune()
            except Exception:
                logger.error(
                    "Unreferenced byte reclamation failed; the next maintenance pass will retry."
                )
        await asyncio.sleep(settings.events.retention_check_seconds)
