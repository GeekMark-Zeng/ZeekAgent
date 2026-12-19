"""Share the next lifecycle check across active graph monitors on this driver."""

import asyncio
from contextvars import Context

from zeekagent.domain.errors import ServiceError
from zeekagent.modules.agent.api.runs import RunService
from zeekagent.modules.storage.api.run_repository import RunControlState


class RunControlPoll:
    def __init__(self, runs: RunService) -> None:
        self.runs = runs
        self.waiters: dict[object, str] = {}
        self.pending: asyncio.Task[dict[str, RunControlState]] | None = None

    async def wait(self, run_id: str) -> RunControlState | None:
        while True:
            try:
                return await self._next(run_id)
            except ServiceError as error:
                if not error.retryable:
                    raise
                # Rejoin the next regular poll when the database pool is temporarily busy.

    async def _next(self, run_id: str) -> RunControlState | None:
        # A waiter owns only its registration, never another run's in-flight read.
        waiter = object()
        group = self.waiters
        group[waiter] = run_id
        if self.pending is None:
            self.pending = asyncio.create_task(
                self._poll(), name="poll-run-controls", context=Context()
            )
        poll = self.pending
        try:
            return (await asyncio.shield(poll)).get(run_id)
        finally:
            del group[waiter]
            if not group and not poll.done():
                if self.pending is poll:
                    self.pending = None
                poll.cancel()
                await asyncio.gather(poll, return_exceptions=True)

    async def _poll(self) -> dict[str, RunControlState]:
        await asyncio.sleep(0.1)
        # A monitor joining during the database read belongs to the next batch.
        identifiers = tuple(set(self.waiters.values()))
        self.waiters = {}
        self.pending = None
        return await self.runs.control_states(identifiers)
