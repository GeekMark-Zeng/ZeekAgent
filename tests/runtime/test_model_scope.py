"""Concurrent stop requests must join nested cleanup instead of cancelling it again."""

import asyncio

import pytest

from zeekagent.adapters.engines.langgraph.execution.internal.runtime.model_scope import (
    ModelCallScope,
)


async def test_repeated_stop_requests_preserve_nested_handler_cleanup():
    scope = ModelCallScope()
    started, cleaning, release, completed = (asyncio.Event() for _ in range(4))

    async def child():
        started.set()
        try:
            await asyncio.Event().wait()
        finally:
            cleaning.set()
            await release.wait()
            completed.set()

    async def parent():
        await scope.invoke(child)

    invocation = asyncio.create_task(scope.invoke(parent))
    await asyncio.wait_for(started.wait(), 2)
    first = asyncio.create_task(scope.cancel())
    await asyncio.wait_for(cleaning.wait(), 2)
    second = asyncio.create_task(scope.cancel())
    await asyncio.sleep(0)
    release.set()
    await asyncio.wait_for(asyncio.gather(first, second), 2)
    with pytest.raises(asyncio.CancelledError):
        await invocation
    assert completed.is_set()


async def test_guidance_does_not_cancel_an_active_tool_or_its_nested_model():
    scope = ModelCallScope()
    entered, released = asyncio.Event(), asyncio.Event()

    async def model():
        entered.set()
        await released.wait()
        return "settled"

    async def tool():
        return await scope.invoke(model, model=True)

    task = asyncio.create_task(scope.invoke(tool))
    await entered.wait()
    assert scope.steer_generation() is False
    released.set()
    assert await task == "settled"
