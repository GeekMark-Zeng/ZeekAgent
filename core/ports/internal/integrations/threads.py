"""Wait for owned blocking work before propagating cancellation."""

import asyncio
from collections.abc import Callable
from typing import Any


async def joined_thread(function: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
    task = asyncio.create_task(asyncio.to_thread(function, *args, **kwargs))
    try:
        return await asyncio.shield(task)
    except asyncio.CancelledError:
        await task
        raise
