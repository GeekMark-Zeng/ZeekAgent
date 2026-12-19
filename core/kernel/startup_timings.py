"""Measure invocation-local preparation without per-token telemetry or additive overlap errors."""

import asyncio
from collections.abc import AsyncIterator, Callable, Iterator
from contextlib import (
    AbstractAsyncContextManager,
    AsyncExitStack,
    asynccontextmanager,
    contextmanager,
)
from datetime import UTC, datetime
from time import monotonic
from typing import TypeVar

from pydantic import JsonValue

from zeekagent.domain.runs import Run

T = TypeVar("T")


class StartupTimings:
    def __init__(
        self,
        run: Run,
        *,
        clock: Callable[[], float] = monotonic,
        utc_now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self.clock, self.started = clock, clock()
        started_at = utc_now()
        self.started_at = started_at.isoformat()
        self.steps: list[dict[str, JsonValue]] = []
        self.windows: list[tuple[float, float]] = []
        self.finished: float | None = None
        self.created_to_iteration_ms = (
            max(0.0, (started_at - run.created_at).total_seconds() * 1000)
            if run.generation == 1 and not run.phases
            else None
        )

    def record(self, name: str, started: float, status: str = "completed") -> None:
        end = self.clock()
        self.windows.append((started, end))
        self.steps.append(
            {
                "name": name,
                "offset_ms": max(0.0, (started - self.started) * 1000),
                "duration_ms": max(0.0, (end - started) * 1000),
                "status": status,
            }
        )

    @contextmanager
    def step(self, name: str) -> Iterator[None]:
        started, status = self.clock(), "failed"
        try:
            yield
        except asyncio.CancelledError:
            status = "cancelled"
            raise
        else:
            status = "completed"
        finally:
            self.record(name, started, status)

    def finish(self) -> dict[str, JsonValue]:
        self.finished = self.clock()
        return self.snapshot()

    def request_ready(self) -> dict[str, JsonValue]:
        boundary = (
            self.finished
            if self.finished is not None
            else max((right for _, right in self.windows), default=self.started)
        )
        self.record("first_model_input", boundary)
        return self.finish()

    @asynccontextmanager
    async def opening(self, name: str, context: AbstractAsyncContextManager[T]) -> AsyncIterator[T]:
        async with AsyncExitStack() as stack:
            with self.step(name):
                value = await stack.enter_async_context(context)
            yield value

    def snapshot(self) -> dict[str, JsonValue]:
        covered, end = 0.0, self.started
        for left, right in sorted(self.windows):
            covered += max(0.0, right - max(left, end))
            end = max(end, right)
        total = sum(right - left for left, right in self.windows)
        wall = max(
            0.0, (self.finished if self.finished is not None else self.clock()) - self.started
        )
        return {
            "format": "zeek.startup-timing/1",
            "started_at": self.started_at,
            "wall_ms": wall * 1000,
            "measured_ms": covered * 1000,
            "overlap_ms": max(0.0, total - covered) * 1000,
            "unattributed_ms": max(0.0, wall - covered) * 1000,
            "created_to_iteration_ms": self.created_to_iteration_ms,
            "steps": list(self.steps),
        }
