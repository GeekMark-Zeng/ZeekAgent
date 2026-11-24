"""Connection-local SQLite settings for a single large, atomic business write."""

import logging
import sqlite3
from dataclasses import dataclass

from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncConnection

logger = logging.getLogger(__name__)
_CACHE_KIB = 8192


@dataclass
class BulkWriteSettings:
    previous_cache: int | None = None
    checkpoint_pages: int | None = None

    async def prepare(self, connection: AsyncConnection) -> None:
        if (await connection.exec_driver_sql("PRAGMA main.journal_mode")).scalar_one() != "wal":
            return
        cache = int((await connection.exec_driver_sql("PRAGMA main.cache_size")).scalar_one())
        if cache > 0:
            page_size = int(
                (await connection.exec_driver_sql("PRAGMA main.page_size")).scalar_one()
            )
            cache_kib = cache * page_size // 1024
        else:
            cache_kib = -cache
        if cache_kib < _CACHE_KIB:
            self.previous_cache = cache
            await connection.exec_driver_sql(f"PRAGMA main.cache_size={-_CACHE_KIB}")
        # Older SQLite versions cannot read the frame count without performing a checkpoint.
        if sqlite3.sqlite_version_info >= (3, 51, 0):
            threshold = int(
                (await connection.exec_driver_sql("PRAGMA wal_autocheckpoint")).scalar_one()
            )
            if threshold > 0:
                self.checkpoint_pages = threshold
                await connection.exec_driver_sql("PRAGMA wal_autocheckpoint=0")

    async def finish(self, connection: AsyncConnection, *, committed: bool) -> None:
        if connection.invalidated:
            return
        try:
            if self.checkpoint_pages is not None:
                await connection.exec_driver_sql(
                    f"PRAGMA wal_autocheckpoint={self.checkpoint_pages}"
                )
                if committed:
                    await self._checkpoint_if_due(connection, self.checkpoint_pages)
            if self.previous_cache is not None:
                await connection.exec_driver_sql(f"PRAGMA main.cache_size={self.previous_cache}")
        except SQLAlchemyError:
            # A pooled connection with an unknown policy must never serve another request.
            logger.warning(
                "Discarding a bulk writer whose SQLite settings could not be restored.",
                exc_info=True,
            )
            await connection.invalidate()

    @staticmethod
    async def _checkpoint_if_due(connection: AsyncConnection, threshold: int) -> None:
        try:
            busy, frames, copied = (
                await connection.exec_driver_sql("PRAGMA main.wal_checkpoint(NOOP)")
            ).one()
            if not busy and frames >= threshold and copied < frames:
                await connection.exec_driver_sql("PRAGMA main.wal_checkpoint(PASSIVE)")
        except SQLAlchemyError:
            # COMMIT succeeded and the original automatic checkpoint policy is already active.
            logger.warning(
                "SQLite could not checkpoint the committed WAL on this pass.", exc_info=True
            )
