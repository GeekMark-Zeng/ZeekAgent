"""Cancellation, active time and input steering for a single run generation."""

import asyncio
from collections.abc import Callable
from dataclasses import dataclass, field
from time import monotonic
from typing import Any, Literal

from zeekagent.domain.errors import ServiceError
from zeekagent.domain.runs import Run, RunConfiguration
from zeekagent.modules.agent.api.runs import RunService
from zeekagent.modules.agent.internal.kernel.run_control_poll import RunControlPoll
from zeekagent.modules.execution.api.model_scope import ModelCallScope

StopReason = Literal["cancelled", "shutdown", "user_finished"]


@dataclass
class ExecutionControl:
    scope: ModelCallScope = field(default_factory=ModelCallScope)
    stream: asyncio.Task[Any] | None = None
    reason: StopReason | None = None
    failure: ServiceError | None = None
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)

    async def stop(self, reason: StopReason) -> None:
        async with self.lock:
            self.reason = self.reason or reason
            try:
                await self.scope.cancel()
            finally:
                if self.stream is not None:
                    self.stream.cancel()


type Waiting = Literal["waiting_input", "waiting_approval"]
type IterationExit = StopReason | Waiting | Literal["guided", "awaiting_children", "paused"] | None


async def monitor(
    runs: RunService,
    poll: RunControlPoll,
    stop_processes: Callable[[str], None],
    run: Run,
    configuration: RunConfiguration,
    control: ExecutionControl,
) -> None:
    await runs.account_active_time(run.id, run.generation)
    anchor = monotonic()
    while True:
        state = await poll.wait(run.id)
        if control.reason is not None:
            return
        if state is None or state.generation != run.generation:
            await control.stop("shutdown")
            return
        if state.status == "cancelling":
            stop_processes(run.id)
            await control.stop("cancelled")
            return
        if state.status != "running":
            stop_processes(run.id)
            await control.stop("shutdown")
            return
        if state.has_pending_input and configuration.workflow is None:
            from zeekagent.modules.execution.api.user_decisions import latest_completion

            current = await runs.get(run.id)
            if (
                current.generation != run.generation
                or current.status != "running"
                or not current.pending_input_ids
            ):
                continue
            if await latest_completion(runs.database, current, pending=True):
                stop_processes(run.id)
                await control.stop("user_finished")
                return
            control.scope.steer_generation()
        if monotonic() - anchor >= 5:
            await runs.account_active_time(run.id, run.generation)
            anchor = monotonic()
