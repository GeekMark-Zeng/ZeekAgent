"""Own durable run dispatch and worker shutdown for one service process."""

import asyncio
import logging
from contextlib import AsyncExitStack

from sqlalchemy import select

from zeekagent.domain.errors import ServiceError
from zeekagent.domain.runs import Run
from zeekagent.domain.serialization import new_id
from zeekagent.modules.agent.api.driver import RunDriver
from zeekagent.modules.agent.api.run_continuations import RunContinuationService
from zeekagent.modules.agent.api.runs import RunService
from zeekagent.modules.service.internal.application.execution_recovery import ExecutionRecovery
from zeekagent.modules.service.internal.application.hyper_dispatch import WorkspaceDispatch
from zeekagent.modules.storage.api import run_tables as run_tables

logger = logging.getLogger(__name__)


class RunDispatcher:
    def __init__(
        self,
        runs: RunService,
        driver: RunDriver,
        *,
        max_workers: int,
        managed: WorkspaceDispatch | None = None,
    ) -> None:
        if max_workers < 1:
            raise ValueError("At least one run worker is required.")
        self.runs = runs
        self.driver = driver
        self.max_workers = max_workers
        self.managed = managed
        self.prefer_managed = False
        self.owner = new_id("worker")
        self.wake = runs.database.run_queue_changed
        self.stopping = False
        self.loop_task: asyncio.Task[None] | None = None
        self.workers: dict[str, asyncio.Task[None]] = {}

    async def start(self) -> None:
        if self.loop_task is not None:
            raise RuntimeError("Run dispatch is already started.")
        await self.runs.recover_interrupted()
        if self.managed is not None:
            await self.managed.journal.recover()
        await ExecutionRecovery(self.runs, self.driver.connections.saver).reconcile()
        await self.driver.task_scheduler.recover()
        if self.driver.connections.saver is not None:
            async with self.runs.database.engine.connect() as connection:
                waiting = list(
                    (
                        await connection.execute(
                            select(run_tables.runs.c.id).where(
                                run_tables.runs.c.status.in_(["waiting_input", "waiting_approval"])
                            )
                        )
                    ).scalars()
                )
            continuation = RunContinuationService(self.runs, self.driver.connections.saver)
            for run_id in waiting:
                try:
                    await continuation.queue_answered(run_id)
                except ServiceError as error:
                    run = await self.runs.get(run_id)
                    await self.runs.finish(
                        run_id, run.generation, "recovery_required", error.message
                    )
        self.loop_task = asyncio.create_task(self._loop())

    def notify(self) -> None:
        self.wake.set()

    async def _cancel_without_worker(self) -> None:
        async with self.runs.database.engine.connect() as connection:
            values = (
                (
                    await connection.execute(
                        select(run_tables.runs.c.snapshot_json).where(
                            run_tables.runs.c.status == "cancelling",
                            run_tables.runs.c.id.not_in(list(self.workers)),
                        )
                    )
                )
                .scalars()
                .all()
            )
        for value in values:
            run = Run.model_validate(value)
            if self.driver.task_scheduler.has_workers(run.id):
                await self.driver.task_scheduler.notify(run.id)
                continue
            await self.runs.finish(run.id, run.generation, "cancelled")

    async def _execute(self, run: Run, admission: AsyncExitStack) -> None:
        async with admission:
            await self.driver.execute(run)

    async def _launch_next(self) -> bool:
        async with AsyncExitStack() as admission:
            if not await admission.enter_async_context(
                self.runs.database.maintenance.try_use(self.wake)
            ):
                return False
            excluded = tuple(self.workers)
            if self.managed is None or not await self.managed.journal.scheduling_enabled():
                run = await self.runs.claim(self.owner, excluded)
            else:
                run = None
                for managed_turn in (self.prefer_managed, not self.prefer_managed):
                    run = await self.runs.claim(
                        self.owner, excluded, kind="managed" if managed_turn else "foreground"
                    )
                    if run is not None:
                        self.prefer_managed = not managed_turn
                        break
                    if managed_turn and await self.managed.try_prepare(admission):
                        self.prefer_managed = False
                        return True
            if run is None:
                return False
            worker = asyncio.create_task(self._execute(run, admission.pop_all()))
            self.workers[run.id] = worker
            worker.add_done_callback(lambda _: self.notify())
            return True

    async def _loop(self) -> None:
        while not self.stopping:
            self.wake.clear()
            try:
                for run_id, worker in list(self.workers.items()):
                    if worker.done():
                        self.workers.pop(run_id)
                        if not worker.cancelled() and worker.exception() is not None:
                            logger.error(
                                "Run worker requires reconciliation.", extra={"run_id": run_id}
                            )
                if self.managed is not None:
                    await self.managed.process_controls()
                await self._cancel_without_worker()
                while not self.stopping and len(self.workers) < self.max_workers:
                    if not await self._launch_next():
                        break
            except Exception:
                logger.error("Run scheduling temporarily failed.")
            try:
                await asyncio.wait_for(self.wake.wait(), timeout=1)
            except TimeoutError:
                pass

    async def stop(self) -> None:
        self.stopping = True
        self.driver.stopping = True
        self.notify()
        if self.loop_task is not None:
            await self.loop_task
        if self.managed is not None:
            await self.managed.close()
        controlled = dict(self.driver.controls)
        for control in controlled.values():
            await control.stop("shutdown")
        tasks = list(self.workers.values())
        # Workers without a graph control are preparing or finalizing business state.
        # Let that boundary settle; a newly registered control observes driver.stopping.
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        await self.driver.task_scheduler.close()
        self.workers.clear()
