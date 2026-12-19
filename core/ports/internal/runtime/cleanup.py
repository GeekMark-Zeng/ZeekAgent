"""Join service-owned cleanup even if graph cancellation is delivered repeatedly."""

import asyncio
from collections.abc import Coroutine
from typing import Any


async def complete_cleanup[T](work: Coroutine[Any, Any, T]) -> T:
    task = asyncio.create_task(work)
    try:
        return await asyncio.shield(task)
    except asyncio.CancelledError as interrupted:
        # Join without forwarding repeated cancellations or letting a concurrent
        # storage failure replace the original cancellation of the owner.
        while not task.done():
            try:
                await asyncio.wait({task})
            except asyncio.CancelledError:
                continue
        if task.cancelled():
            raise
        raise interrupted from task.exception()
