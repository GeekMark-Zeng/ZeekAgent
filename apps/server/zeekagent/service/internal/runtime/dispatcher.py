"""Own durable run dispatch and worker shutdown for one service process."""

import asyncio
import logging
from contextlib import AsyncExitStack
from typing import Literal

from zeekagent.adapters.engines.langgraph.agent.api.driver import RunDriver
from zeekagent.adapters.engines.langgraph.agent.api.runs import RunService
from zeekagent.adapters.storage.api.run_queue import unattended_runs
from zeekagent.domain.runs import Run
from zeekagent.domain.serialization import new_id
from zeekagent.service.internal.application.hyper_dispatch import WorkspaceDispatch
from zeekagent.service.internal.runtime.startup_reconciliation import StartupReconciliation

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
        self.recovery = StartupReconciliation(runs, driver)

    async def start(self) -> None:
        if self.loop_task is not None:
            raise RuntimeError("Run dispatch is already started.")
        await self.runs.recover_interrupted()
        if self.managed is not None:
            await self.managed.journal.recover()
        await self.recovery.start()
        self.loop_task = asyncio.create_task(self._loop())

    def notify(self) -> None:
        self.wake.set()

    def _retire(self) -> None:
        for run_id, worker in list(self.workers.items()):
            if not worker.done():
                continue
            self.workers.pop(run_id)
            if worker.cancelled() or worker.exception() is not None:
                logger.error("Run worker requires reconciliation.", extra={"run_id": run_id})

    async def _settle_unattended(self) -> None:
        async with self.runs.database.engine.connect() as connection:
            pending = await unattended_runs(connection, self.owner, tuple(self.workers))
        for run in pending:
            try:
                if run.interrupted:
                    self.driver.processes.request_stop_run(run.id)
                    await self.driver.task_scheduler.suspend(run.id, reason="worker_interrupted")
                    await self.driver.processes.stop_run(run.id)
                    await self.runs.recover_worker(run.id, run.generation, self.owner)
                elif self.driver.task_scheduler.has_workers(run.id):
                    await self.driver.task_scheduler.notify(run.id)
                else:
                    await self.runs.finish(run.id, run.generation, "cancelled")
            except Exception:
                # The same durable row is reconsidered next tick. Never block a different run.
                logger.error("Run reconciliation deferred.", extra={"run_id": run.id})

    async def _dispatch_mode(self) -> Literal["any", "foreground", "balanced"] | None:
        if self.managed is None:
            return "any"
        try:
            await self.managed.process_controls()
            return "balanced" if await self.managed.journal.scheduling_enabled() else "any"
        except Exception:
            logger.error("Managed dispatch controls temporarily unavailable.")
            # Only a live admission gate can distinguish ordinary runs from managed runs.
            return "foreground" if self.runs.claim_gate is not None else None

    async def _execute(self, run: Run, admission: AsyncExitStack) -> None:
        async with admission:
            await self.driver.execute(run)

    async def _launch_next(self, mode: Literal["any", "foreground", "balanced"]) -> bool:
        async with AsyncExitStack() as admission:
            if not await admission.enter_async_context(
                self.runs.database.maintenance.try_use(self.wake)
            ):
                return False
            excluded = tuple(self.workers)
            if mode != "balanced":
                run = await self.runs.claim(self.owner, excluded, kind=mode)
            else:
                assert self.managed is not None
                run = None
                for managed_turn in (self.prefer_managed, not self.prefer_managed):
                    run = await self.runs.claim(
                        self.owner, excluded, kind="managed" if managed_turn else "foreground"
                    )
                    if run is not None:
                        self.prefer_managed = not managed_turn
                        break
                    if managed_turn:
                        try:
                            if await self.managed.try_prepare(admission):
                                self.prefer_managed = False
                                return True
                        except Exception:
                            logger.error("Managed preparation deferred.")
                            self.prefer_managed = False
                            # Do not reuse an admission stack that preparation may have consumed.
                            return False
            if run is None:
                return False
            worker = asyncio.create_task(self._execute(run, admission.pop_all()))
            self.workers[run.id] = worker
            worker.add_done_callback(lambda _: self.notify())
            return True

    async def _loop(self) -> None:
        while not self.stopping:
            self.wake.clear()
            self._retire()
            mode = await self._dispatch_mode()
            try:
                await self._settle_unattended()
            except Exception:
                logger.error("Worker reconciliation temporarily unavailable.")
            try:
                while (
                    mode is not None and not self.stopping and len(self.workers) < self.max_workers
                ):
                    if not await self._launch_next(mode):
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
        await self.recovery.close()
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
        self._retire()
        await self._settle_unattended()
