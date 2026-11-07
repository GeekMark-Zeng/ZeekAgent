"""Coordinate storage reclamation with in-flight requests and execution workers."""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager


class MaintenanceGate:
    def __init__(self) -> None:
        self.condition = asyncio.Condition()
        self.readers = 0
        self.writer = False
        self.waiters = 0

    @asynccontextmanager
    async def use(self, *, control: bool = False) -> AsyncIterator[None]:
        async with self.condition:
            await self.condition.wait_for(lambda: not self.writer and (control or not self.waiters))
            self.readers += 1
        try:
            yield
        finally:
            async with self.condition:
                self.readers -= 1
                self.condition.notify_all()

    @asynccontextmanager
    async def try_reclaim(self) -> AsyncIterator[bool]:
        """Skip optional reclamation rather than queue behind active execution."""
        async with self.condition:
            acquired = not (self.writer or self.readers or self.waiters)
            if acquired:
                self.writer = True
        try:
            yield acquired
        finally:
            if acquired:
                async with self.condition:
                    self.writer = False
                    self.condition.notify_all()

    @asynccontextmanager
    async def reclaim_when_idle(self) -> AsyncIterator[None]:
        """Wait for idle without placing background cleanup ahead of new user work."""
        async with self.condition:
            await self.condition.wait_for(
                lambda: not self.writer and not self.readers and not self.waiters
            )
            self.writer = True
        try:
            yield
        finally:
            async with self.condition:
                self.writer = False
                self.condition.notify_all()

    @asynccontextmanager
    async def reclaim(self) -> AsyncIterator[None]:
        async with self.condition:
            self.waiters += 1
            try:
                await self.condition.wait_for(lambda: not self.writer and not self.readers)
                self.writer = True
            finally:
                self.waiters -= 1
                self.condition.notify_all()
        try:
            yield
        finally:
            async with self.condition:
                self.writer = False
                self.condition.notify_all()
