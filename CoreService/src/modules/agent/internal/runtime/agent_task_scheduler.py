"""Own child execution beyond a main-graph iteration and wake saved coordinators."""

import asyncio
import logging
from contextvars import Context
from typing import TYPE_CHECKING
from weakref import WeakValueDictionary

from sqlalchemy import select

from zeekagent.domain.agent_tasks import AgentTask
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.models import Diagnostic
from zeekagent.domain.runs import PhaseSummary, Run
from zeekagent.domain.serialization import new_id
from zeekagent.modules.agent.internal.application.async_run_waits import (
    queue_task_wakeup,
    restore_internal_wait,
)
from zeekagent.modules.execution.api.failure_diagnostics import execution_failure_diagnostic
from zeekagent.modules.storage.api.agent_task_leases import TaskLeaseStore
from zeekagent.modules.storage.api.agent_task_tables import agent_tasks
from zeekagent.modules.storage.api.run_tables import runs as run_table

if TYPE_CHECKING:
    from zeekagent.modules.agent.internal.runtime.agent_task_tools import AgentTaskTools
    from zeekagent.modules.agent.internal.runtime.driver import RunDriver

logger = logging.getLogger(__name__)
MAX_COORDINATION_FAILURES = 3
RECONCILE_INTERVAL_SECONDS = 10


class AgentTaskScheduler:
    def __init__(self, driver: "RunDriver") -> None:
        self.driver = driver
        self.owner = new_id("task-worker")
        self.leases = TaskLeaseStore(driver.runs.database, self.owner)
        self.entries: dict[str, AgentTaskTools] = {}
        self.wake = asyncio.Event()
        self.worker: asyncio.Task[None] | None = None
        self.stopping = False
        # Holders and waiters keep the same release lock alive until they finish.
        self.locks: WeakValueDictionary[str, asyncio.Lock] = WeakValueDictionary()
        self.controllers: dict[str, asyncio.Task[None]] = {}
        self.last_accounted: dict[str, float] = {}
        self.coordination_failures: dict[str, int] = {}
        self.dirty: set[str] = set()
        self.next_reconcile: dict[str, float] = {}
        self.external_failures: dict[str, Diagnostic] = {}

    def attach(self, tools: "AgentTaskTools") -> None:
        existing = self.entries.get(tools.parent.run.id)
        if existing is not None:
            current = tools.coordinator
            tools.coordinator = existing.coordinator
            # Keep live workers and leases, but bind future dispatch to this execution boundary.
            tools.coordinator.generation = tools.parent.run.generation
            tools.coordinator.execute = current.execute
            tools.coordinator.admit = current.admit
            tools.coordinator.accept_main = current.accept_main
            tools.coordinator.recover = current.recover
            tools.coordinator.on_changed = current.on_changed
            tools.coordinator.on_external_failure = current.on_external_failure
            tools.coordinator.settle_result = current.settle_result
            tools.coordinator.ready = current.ready
            tools.coordinator.scheduling_enabled = current.scheduling_enabled
            tools.coordinator.allow_verification = current.allow_verification
            tools.child_scope = existing.child_scope
            tools.parent.file_lock = existing.parent.file_lock
            tools.delegation.capacity = existing.delegation.capacity
            tools.module_pipeline.lock = existing.module_pipeline.lock
            self.entries[tools.parent.run.id] = tools
        else:
            tools.coordinator.leases = self.leases
            self.entries[tools.parent.run.id] = tools
        if self.worker is None or self.worker.done():
            self.worker = asyncio.create_task(
                self._loop(), name="agent-task-scheduler", context=Context()
            )
        self.dirty.add(tools.parent.run.id)
        self.wake.set()

    def has_workers(self, run_id: str) -> bool:
        entry = self.entries.get(run_id)
        return entry is not None and any(
            not worker.done() for worker in entry.coordinator.workers.values()
        )

    async def notify(self, run_id: str) -> None:
        # An attachment always requests its own reconciliation.
        if run_id in self.entries:
            self.dirty.add(run_id)
            self.wake.set()

    async def external_failure(self, run_id: str, diagnostic: Diagnostic) -> None:
        # Only a new failure notifies this boundary; historical failed reports cannot retrigger it.
        if run_id in self.entries:
            self.external_failures.setdefault(run_id, diagnostic)
            await self.notify(run_id)

    async def notify_task(self, task_id: str) -> None:
        async with self.driver.runs.database.engine.connect() as connection:
            run_id = await connection.scalar(
                select(agent_tasks.c.run_id).where(agent_tasks.c.id == task_id)
            )
        if run_id is not None:
            await self.notify(run_id)

    async def cancel(self, task_id: str, revision: int) -> AgentTask:
        for entry in self.entries.values():
            try:
                await entry.repository.get(task_id)
            except ServiceError as error:
                if error.code == ErrorCode.RESOURCE_NOT_FOUND:
                    continue
                raise
            return await entry.coordinator.cancel(task_id, revision)
        raise ServiceError(
            ErrorCode.DEPENDENCY_CONFLICT,
            "The task has no live scheduler; its persisted cancellation will be reconciled.",
            409,
        )

    async def release(self, run_id: str, *, cancelled: bool) -> None:
        if run_id not in self.entries:
            return
        async with self.locks.setdefault(run_id, asyncio.Lock()):
            entry = self.entries.get(run_id)
            if entry is None:
                return
            entry.coordinator.scheduling_enabled = False
            entry.coordinator.allow_verification = False
            await entry.coordinator.close(cancelled=cancelled)
            await entry.child_scope.cancel()
            self.entries.pop(run_id, None)
            self.last_accounted.pop(run_id, None)
            self.coordination_failures.pop(run_id, None)
            self.dirty.discard(run_id)
            self.next_reconcile.pop(run_id, None)
            self.external_failures.pop(run_id, None)
            self.wake.set()

    async def recover(self) -> None:
        saver = self.driver.connections.saver
        if saver is None:
            return
        async with self.driver.runs.database.engine.connect() as connection:
            identifiers = list(
                await connection.scalars(
                    select(run_table.c.id).where(
                        run_table.c.status == "recovery_required",
                    )
                )
            )
        for identifier in identifiers:
            await self.recover_run(identifier)

    async def recover_run(self, identifier: str) -> None:
        saver = self.driver.connections.saver
        if saver is None:
            return
        try:
            if await restore_internal_wait(self.driver.runs, saver, identifier):
                await queue_task_wakeup(self.driver.runs, saver, identifier, recovering=True)
        except ServiceError:
            logger.info("An interrupted coordinator needs effect reconciliation.")

    async def tick(self) -> None:
        for run_id, controller in list(self.controllers.items()):
            if controller.done() and run_id not in self.entries:
                self.controllers.pop(run_id)
        entries = self.entries.copy()
        now = asyncio.get_running_loop().time()
        # Busy controllers still need cancellation checks. Quiet runs need only a
        # status probe until their next full reconciliation or an explicit wake.
        probes = [
            run_id
            for run_id in entries
            if (run_id in self.controllers and not self.controllers[run_id].done())
            or (run_id not in self.dirty and now < self.next_reconcile.get(run_id, 0))
        ]
        states = await self.driver.runs.control_states(probes) if probes else {}
        for run_id, entry in entries.items():
            # The worker may have finished or been rebound while the query was in flight.
            if self.stopping or self.entries.get(run_id) is not entry:
                continue
            previous = self.controllers.get(run_id)
            state = states.get(run_id)
            if previous is not None and not previous.done():
                if state is not None and state.status == "cancelling" and not previous.cancelling():
                    previous.add_done_callback(lambda _: self.wake.set())
                    previous.cancel()
                continue
            if (
                run_id not in self.dirty
                and now < self.next_reconcile.get(run_id, 0)
                and state is not None
                and state.status == "running"
            ):
                continue
            self.dirty.discard(run_id)
            self.next_reconcile[run_id] = now + RECONCILE_INTERVAL_SECONDS
            self.controllers[run_id] = asyncio.create_task(
                self._control(run_id, entry), name="task-control:" + run_id, context=Context()
            )

    async def _control(self, run_id: str, entry: "AgentTaskTools") -> None:
        try:
            await self._tick_run(run_id, entry)
        except ServiceError as error:
            await self._failed_coordination(run_id, error)
        except Exception as error:
            await self._failed_coordination(run_id, error)
        else:
            self.coordination_failures.pop(run_id, None)

    async def _failed_coordination(self, run_id: str, error: Exception) -> None:
        failures = self.coordination_failures.get(run_id, 0) + 1
        self.coordination_failures[run_id] = failures
        unknown = (
            isinstance(error, ServiceError) and error.code == ErrorCode.OPERATION_RESULT_UNKNOWN
        )
        if not unknown and failures < MAX_COORDINATION_FAILURES:
            logger.exception("Background task coordination will retry its saved boundary.")
            await self.notify(run_id)
            return
        await self.suspend(run_id, reason="coordination_recovery_required")
        await self.driver.processes.stop_run(run_id)
        run = await self.driver.runs.get(run_id)
        if run.status != "running":
            return
        reason = (
            error.message
            if unknown and isinstance(error, ServiceError)
            else "Background task coordination could not advance. Progress is retained; "
            "inspect the failure details before continuing."
        )
        cause = execution_failure_diagnostic(error)
        diagnostic = Diagnostic(
            code="task_coordination_failed",
            message=reason,
            severity="error",
            details={"attempts": failures, "cause": cause.model_dump(mode="json")},
        )
        phase = next(
            (item for item in reversed(run.phases) if item.generation in {None, run.generation}),
            None,
        )
        await self.driver.journal.phase(
            run.id,
            run.generation,
            PhaseSummary(
                phase=phase.phase if phase is not None else "execute",
                iteration=phase.iteration if phase is not None else 0,
                status="failed",
                reason=reason,
                details={"diagnostic": diagnostic.model_dump(mode="json")},
            ),
        )
        await self.driver.runs.finish(run.id, run.generation, "recovery_required", reason)

    async def _tick_run(self, run_id: str, entry: "AgentTaskTools") -> None:
        run = await self.driver.runs.get(run_id)
        if run.status == "cancelling":
            await self.release(run_id, cancelled=True)
            await self.driver.processes.stop_run(run_id)
            if run_id not in self.driver.controls:
                await self.driver.runs.finish(run_id, run.generation, "cancelled")
            return
        if run.status != "running":
            await self.release(run_id, cancelled=True)
            return
        failure = self.external_failures.get(run_id)
        if failure is not None:
            await self._stop_external_request(run, failure)
            return
        from zeekagent.modules.agent.internal.application.task_message_delivery import (
            confirm_pending_messages,
        )

        if self.driver.connections.saver is not None:
            await confirm_pending_messages(entry.repository, self.driver.connections.saver)
        for task in await entry.repository.list():
            if task.status == "cancelling":
                await entry.coordinator.cancel(task.id, task.revision)
        from zeekagent.modules.agent.internal.runtime.task_scope_guard import resume_scope_tasks

        await resume_scope_tasks(entry)
        await entry.module_pipeline.reconcile()
        async with entry.coordinator.lock:
            await entry.coordinator._schedule()
        if not run.awaiting_children or run_id in self.driver.controls:
            return
        now = asyncio.get_running_loop().time()
        if now - self.last_accounted.get(run_id, 0) >= 5:
            await self.driver.runs.account_active_time(run.id, run.generation)
            self.last_accounted[run_id] = now
        assert self.driver.connections.saver is not None
        await queue_task_wakeup(self.driver.runs, self.driver.connections.saver, run_id)

    async def _stop_external_request(self, run: Run, diagnostic: Diagnostic) -> None:
        control = self.driver.controls.get(run.id)
        if control is not None:
            control.failure = ServiceError(
                ErrorCode.DEPENDENCY_UNAVAILABLE,
                diagnostic.message,
                503,
                details=diagnostic.details,
            )
            self.driver.processes.request_stop_run(run.id)
            await control.stop("shutdown")
        await self.suspend(run.id, reason="external_request_exhausted")
        await self.driver.processes.stop_run(run.id)
        current = await self.driver.runs.get(run.id)
        if current.status == "running":
            phase = next(
                (item for item in reversed(current.phases) if item.status == "started"), None
            )
            await self.driver.journal.phase(
                run.id,
                run.generation,
                PhaseSummary(
                    phase=phase.phase if phase is not None else "execute",
                    iteration=phase.iteration if phase is not None else 0,
                    status="failed",
                    reason=diagnostic.message,
                    details={"diagnostic": diagnostic.model_dump(mode="json")},
                ),
            )
            await self.driver.runs.set_waiting(run.id, run.generation, "paused", diagnostic.message)

    async def _loop(self) -> None:
        while not self.stopping and self.entries:
            self.wake.clear()
            try:
                await self.tick()
            except Exception:
                logger.exception("Background task scheduling needs reconciliation.")
            try:
                await asyncio.wait_for(self.wake.wait(), 1)
            except TimeoutError:
                pass

    async def close(self) -> None:
        self.stopping = True
        self.wake.set()
        for entry in self.entries.values():
            entry.coordinator.scheduling_enabled = False
            entry.coordinator.allow_verification = False
        for controller in self.controllers.values():
            if not controller.done():
                controller.cancel()
        if self.controllers:
            await asyncio.gather(*self.controllers.values(), return_exceptions=True)
        for run_id in list(self.entries):
            await self.suspend(run_id, reason="service_shutdown")
            await self.driver.processes.stop_run(run_id)
            current = await self.driver.runs.get(run_id)
            if current.status == "running" and run_id not in self.driver.controls:
                await self.driver.runs.finish(
                    run_id,
                    current.generation,
                    "recovery_required",
                    "The service stopped while background tasks were active.",
                )
        if self.worker is not None:
            await self.worker
        if self.controllers:
            await asyncio.gather(*self.controllers.values(), return_exceptions=True)

    async def suspend(self, run_id: str, *, reason: str) -> None:
        entry = self.entries.get(run_id)
        if entry is None:
            return
        entry.coordinator.scheduling_enabled = False
        entry.coordinator.allow_verification = False
        from zeekagent.modules.agent.internal.runtime.task_scope_guard import current_scope

        scope = await current_scope(entry.parent)
        scoped_pause = scope is not None and (
            scope.pending
            or scope.restrictions
            or any(
                task.result.get("constraint_suspended") for task in await entry.repository.list()
            )
        )
        active = [
            task.id
            for task in await entry.repository.list()
            if task.status in {"queued", "running"}
        ]
        await self.release(run_id, cancelled=True)
        for identifier in active:
            task = await entry.repository.get(identifier)
            if task.status in {"queued", "cancelled"}:
                await entry.repository.change(
                    task.id,
                    task.revision,
                    status="blocked",
                    result={
                        **task.result,
                        reason: True,
                        **(
                            {
                                "constraint_suspended": True,
                                "constraint_blocker": {"revision": scope.revision},
                            }
                            if scoped_pause and scope is not None
                            else {}
                        ),
                    },
                )
