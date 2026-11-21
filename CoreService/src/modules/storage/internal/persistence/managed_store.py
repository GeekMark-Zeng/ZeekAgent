"""Drain the native Store batch queue before releasing its SQLite connection."""

import asyncio
from collections.abc import Iterable

from langgraph.store.base import ListNamespacesOp, Op, Result
from langgraph.store.sqlite import AsyncSqliteStore


class ManagedSqliteStore(AsyncSqliteStore):
    _closing = False

    def _ensure_task(self) -> None:
        if self._closing:
            raise RuntimeError("The Store is closing.")
        super()._ensure_task()

    async def abatch(self, ops: Iterable[Op]) -> list[Result]:
        if self._closing and asyncio.current_task() is not self._task:
            raise RuntimeError("The Store is closing.")
        return await super().abatch(ops)

    async def close_worker(self) -> None:
        self._closing = True
        worker = self._task
        await self.stop_ttl_sweeper()
        if worker is None or worker.done():
            return
        try:
            if self.is_setup:
                # The native queue completes all futures after the whole batch settles.
                # A zero-row read orders shutdown after previously admitted writes.
                drained = asyncio.get_running_loop().create_future()
                self._aqueue.put_nowait((drained, ListNamespacesOp(limit=0)))
                await asyncio.wait((drained, worker), return_when=asyncio.FIRST_COMPLETED)
                if drained.done() and not drained.cancelled():
                    # Individual callers receive their own database errors.
                    drained.exception()
                else:
                    drained.cancel()
        finally:
            worker.cancel()
            await asyncio.gather(worker, return_exceptions=True)
