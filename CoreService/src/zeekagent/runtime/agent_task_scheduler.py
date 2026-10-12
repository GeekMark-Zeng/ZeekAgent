"""Own child execution beyond a main-graph iteration and wake saved coordinators."""

import asyncio
import logging
from contextvars import Context
from typing import TYPE_CHECKING

from sqlalchemy import select

from zeekagent.application.async_run_waits import queue_task_wakeup, restore_internal_wait
from zeekagent.domain.agent_tasks import AgentTask
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.models import Limits
from zeekagent.domain.serialization import new_id
from zeekagent.persistence.agent_task_leases import TaskLeaseStore
from zeekagent.persistence.run_tables import runs as run_table
from zeekagent.runtime.mode_handoff_guard import pending_handoff

if TYPE_CHECKING:
    from zeekagent.runtime.agent_task_tools import AgentTaskTools
    from zeekagent.runtime.driver import RunDriver

logger = logging.getLogger(__name__)


class AgentTaskScheduler:
    def __init__(self, driver: "RunDriver") -> None:
        self.driver = driver
        self.owner = new_id("task-worker")
        self.leases = TaskLeaseStore(driver.runs.database, self.owner)
        self.entries: dict[str, AgentTaskTools] = {}
        self.wake = asyncio.Event()
        self.worker: asyncio.Task[None] | None = None
        self.stopping = False
        self.locks: dict[str, asyncio.Lock] = {}
        self.controllers: dict[str, asyncio.Task[None]] = {}
        self.last_accounted: dict[str, float] = {}
        self.active_origins: dict[str, int] = {}

    def attach(self, tools: "AgentTaskTools") -> None:
        control = self.driver.controls.get(tools.parent.run.id)
        if control is not None:
            self.active_origins[tools.parent.run.id] = control.active_origin_ms
        existing = self.entries.get(tools.parent.run.id)
        if existing is not None:
            tools.coordinator = existing.coordinator
            tools.child_scope = existing.child_scope
            tools.parent.file_lock = existing.parent.file_lock
            tools.delegation.capacity = existing.delegation.capacity
        else:
            tools.coordinator.leases = self.leases
            self.entries[tools.parent.run.id] = tools
        if self.worker is None or self.worker.done():
            self.worker = asyncio.create_task(
                self._loop(), name="agent-task-scheduler", context=Context()
            )
        self.wake.set()

    def has_workers(self, run_id: str) -> bool:
        entry = self.entries.get(run_id)
        return entry is not None and any(
            not worker.done() for worker in entry.coordinator.workers.values()
        )

    async def notify(self, run_id: str) -> None:
        self.wake.set()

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
        async with self.locks.setdefault(run_id, asyncio.Lock()):
            entry = self.entries.get(run_id)
            if entry is None:
                return
            await entry.coordinator.close(cancelled=cancelled)
            await entry.child_scope.cancel()
            self.entries.pop(run_id, None)
            self.last_accounted.pop(run_id, None)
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
            try:
                if await restore_internal_wait(self.driver.runs, saver, identifier):
                    await queue_task_wakeup(self.driver.runs, saver, identifier, recovering=True)
            except ServiceError:
                logger.info("An interrupted coordinator needs effect reconciliation.")

    async def tick(self) -> None:
        for run_id, controller in list(self.controllers.items()):
            if controller.done() and run_id not in self.entries:
                self.controllers.pop(run_id)
                self.locks.pop(run_id, None)
                self.active_origins.pop(run_id, None)
        for run_id, entry in list(self.entries.items()):
            previous = self.controllers.get(run_id)
            if previous is not None and not previous.done():
                current = await self.driver.runs.get(run_id)
                if current.status == "cancelling":
                    previous.cancel()
            if previous is None or previous.done():
                self.controllers[run_id] = asyncio.create_task(
                    self._control(run_id, entry), name="task-control:" + run_id, context=Context()
                )

    async def _control(self, run_id: str, entry: "AgentTaskTools") -> None:
        try:
            await self._tick_run(run_id, entry)
        except ServiceError as error:
            if error.code == ErrorCode.OPERATION_RESULT_UNKNOWN:
                await self.release(run_id, cancelled=True)
                await self.driver.processes.stop_run(run_id)
                run = await self.driver.runs.get(run_id)
                if run.status == "running":
                    await self.driver.runs.finish(
                        run_id, run.generation, "recovery_required", error.message
                    )
            else:
                logger.exception("Background task coordination will retry its saved boundary.")
        except Exception:
            logger.exception("Background task coordination will retry its saved boundary.")

    async def _tick_run(self, run_id: str, entry: "AgentTaskTools") -> None:
        run = await self.driver.runs.get(run_id)
        if run.status == "cancelling":
            await self.release(run_id, cancelled=True)
            await self.driver.processes.stop_run(run_id)
            if run_id not in self.driver.controls:
                await self.driver.runs.finish(run_id, run.generation, "cancelled")
            return
        if await pending_handoff(self.driver.runs.database, run_id):
            entry.coordinator.scheduling_enabled = False
            if run_id not in self.driver.controls:
                await self.release(run_id, cancelled=False)
                current = await self.driver.runs.get(run_id)
                if current.status == "running":
                    await self.driver.runs.set_waiting(
                        run_id,
                        run.generation,
                        "paused",
                        "Background tasks reached a safe strategy handoff boundary.",
                    )
            return
        if run.status != "running":
            await self.release(run_id, cancelled=True)
            return
        from zeekagent.application.task_message_delivery import confirm_pending_messages

        if self.driver.connections.saver is not None:
            await confirm_pending_messages(entry.repository, self.driver.connections.saver)
        for task in await entry.repository.list():
            if task.status == "cancelling":
                await entry.coordinator.cancel(task.id, task.revision)
        async with entry.coordinator.lock:
            await entry.coordinator._schedule()
        if not run.awaiting_children or run_id in self.driver.controls:
            return
        now = asyncio.get_running_loop().time()
        if now - self.last_accounted.get(run_id, 0) >= 5:
            current = await self.driver.runs.account_active_time(run.id, run.generation)
            self.last_accounted[run_id] = now
        else:
            current = run
        configuration = entry.parent.configuration
        limit = Limits.model_validate(configuration.limits).run_active_seconds * 1000
        if (
            current.elapsed_ms + configuration.prior_active_ms - self.active_origins.get(run_id, 0)
            >= limit
        ):
            await self.suspend(run_id, reason="parent_waiting")
            await self.driver.processes.stop_run(run_id)
            await self.driver.runs.set_waiting(
                run_id, run.generation, "paused", "The active runtime limit was reached."
            )
            return
        assert self.driver.connections.saver is not None
        await queue_task_wakeup(self.driver.runs, self.driver.connections.saver, run_id)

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
                    result={**task.result, reason: True},
                )
