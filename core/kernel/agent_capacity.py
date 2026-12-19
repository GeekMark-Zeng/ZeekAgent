"""Share active Agent slots while suspended parents wait for their delegated children."""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Any


@dataclass
class AgentLease:
    capacity: asyncio.Semaphore
    owner: asyncio.Task[Any] | None
    held: bool = True
    suspended: int = 0
    closed: bool = False

    @asynccontextmanager
    async def pause(self) -> AsyncIterator[None]:
        self.suspended += 1
        if self.held:
            self.capacity.release()
            self.held = False
        try:
            yield
        finally:
            self.suspended -= 1
            if (
                not self.suspended
                and not self.closed
                and not (self.owner and self.owner.cancelling())
            ):
                await self.capacity.acquire()
                if self.suspended or self.closed or (self.owner and self.owner.cancelling()):
                    self.capacity.release()
                else:
                    self.held = True


_current: ContextVar[AgentLease | None] = ContextVar("zeek_agent_capacity", default=None)


@asynccontextmanager
async def agent_capacity(capacity: asyncio.Semaphore) -> AsyncIterator[None]:
    parent = _current.get()
    if parent is not None and parent.capacity is capacity:
        async with parent.pause(), _own(capacity):
            yield
    else:
        async with _own(capacity):
            yield


@asynccontextmanager
async def _own(capacity: asyncio.Semaphore) -> AsyncIterator[None]:
    await capacity.acquire()
    lease = AgentLease(capacity, asyncio.current_task())
    token = _current.set(lease)
    try:
        yield
    finally:
        _current.reset(token)
        lease.closed = True
        if lease.held:
            capacity.release()
            lease.held = False
