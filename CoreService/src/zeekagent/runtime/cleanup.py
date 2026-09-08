"""Join service-owned cleanup even if graph cancellation is delivered repeatedly."""

import asyncio
from collections.abc import Coroutine
from typing import Any


async def complete_cleanup[T](work: Coroutine[Any, Any, T]) -> T:
    task = asyncio.create_task(work)
    interrupted = False
    while True:
        try:
            result = await asyncio.shield(task)
            break
        except asyncio.CancelledError:
            if task.done():
                task.result()
                raise
            interrupted = True
    if interrupted:
        raise asyncio.CancelledError
    return result
