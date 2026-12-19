"""Reconcile bounded native checkpoint reads independently of HTTP control readiness."""

import asyncio
import logging
from collections import deque

from zeekagent.adapters.engines.langgraph.agent.api.checkpoints import CheckpointService
from zeekagent.adapters.engines.langgraph.agent.api.driver import RunDriver
from zeekagent.adapters.engines.langgraph.agent.api.run_continuations import RunContinuationService
from zeekagent.adapters.engines.langgraph.agent.api.runs import RunService
from zeekagent.adapters.storage.api.restore_guard import pending_restored_runs
from zeekagent.adapters.storage.api.startup_recovery import StartupReviewQueue
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.service.internal.application.execution_recovery import ExecutionRecovery

logger = logging.getLogger(__name__)
MAX_CHECKPOINT_READERS = 4


class StartupReconciliation:
    def __init__(self, runs: RunService, driver: RunDriver):
        self.runs, self.driver = runs, driver
        self.queue = StartupReviewQueue(runs.database)
        self.execution = ExecutionRecovery(runs, driver.connections.saver)
        self.preferred: deque[str] = deque(maxlen=32)
        self.task: asyncio.Task[None] | None = None

    async def start(self) -> None:
        await self.execution.seal_interrupted()
        if self.driver.connections.saver is None:
            return
        await self.queue.begin()
        if self.runs.database.startup_recovery:
            self.task = asyncio.create_task(self._sweep(), name="startup-checkpoints")

    def prioritize(self, identity: str) -> None:
        if self.task and not self.task.done() and identity not in self.preferred:
            self.preferred.append(identity)

    async def close(self) -> None:
        if self.task:
            self.task.cancel()
            await asyncio.gather(self.task, return_exceptions=True)

    async def _sweep(self) -> None:
        active: dict[str, asyncio.Task[None]] = {}
        restored: set[str] | None = None
        try:
            while (status := self.runs.database.startup_recovery) and status.remaining:
                try:
                    finished = [identity for identity, task in active.items() if task.done()]
                    checked = []
                    for identity in finished:
                        work = active.pop(identity)
                        if not work.cancelled() and work.exception() is None:
                            checked.append(identity)
                        else:
                            logger.error("Startup checkpoint verification will retry.")
                    await self.queue.finish(checked)
                    if len(checked) != len(finished):
                        await asyncio.sleep(0.25)
                    slots = MAX_CHECKPOINT_READERS - len(active)
                    preferred = list(self.preferred) if slots else []
                    if slots:
                        self.preferred.clear()
                    page = await self.queue.page(active.keys(), preferred, human_only=not slots)
                    waiting = [identity for identity, human in page if human]
                    await self.queue.finish(waiting, human_wait=True)
                    reads = [identity for identity, human in page if not human][:slots]
                    if reads:
                        if restored is None:
                            async with self.runs.database.engine.connect() as conn:
                                restored = await pending_restored_runs(conn)
                        for identity in reads:
                            active[identity] = asyncio.create_task(self._check(identity, restored))
                    if page:
                        continue
                    if active:
                        await asyncio.wait(active.values(), return_when=asyncio.FIRST_COMPLETED)
                except Exception:
                    # Leave tickets intact when storage is unavailable. A retry must use the
                    # same durable work set and may not disturb an already admitted stop.
                    logger.exception("Startup reconciliation could not advance.")
                    await asyncio.sleep(0.5)
        finally:
            for work in active.values():
                work.cancel()
            await asyncio.gather(*active.values(), return_exceptions=True)

    async def _check(self, identity: str, restored: set[str]) -> None:
        saver = self.driver.connections.saver
        assert saver is not None
        async with self.runs.database.maintenance.use():
            try:
                run = await self.runs.get(identity)
            except ServiceError as error:
                if error.code == ErrorCode.RESOURCE_NOT_FOUND:
                    return
                raise
            try:
                if run.status == "recovery_required":
                    await self.execution.reconcile_run(identity, restored)
                    run = await self.runs.get(identity)
                    if run.status == "recovery_required" and identity not in restored:
                        await self.driver.task_scheduler.recover_run(identity)
                        run = await self.runs.get(identity)
                if run.status not in {
                    "recovery_required",
                    "waiting_approval",
                    "waiting_input",
                    "paused",
                }:
                    return
                queued = await self.queue.queued_checkpoint(run)
                waiting = run.status in {"waiting_input", "waiting_approval"}
                reference = queued or (run.checkpoint_ref if waiting else None)
                if waiting and (reference is None or run.checkpoint_sync != "confirmed"):
                    raise ValueError("Waiting input or approval has no confirmed checkpoint.")
                if reference:
                    if identity in restored:
                        # Only an explicit native resume can release an offline restoration hold.
                        async with self.runs.database.engine.connect() as conn:
                            still_held = identity in await pending_restored_runs(conn)
                        if still_held:
                            await self.queue.hold(
                                identity, run.version, "This restored run needs review."
                            )
                            return
                    saved = await CheckpointService(self.runs.database, saver).owned(run, reference)
                    if (
                        saved.checkpoint["id"] != reference.checkpoint_id
                        or saved.checkpoint["channel_values"].get("generation") != run.generation
                    ):
                        raise ValueError("The retained checkpoint belongs to another execution.")
                if queued is None and waiting and identity not in restored:
                    await RunContinuationService(self.runs, saver).queue_answered(identity)
            except ServiceError as error:
                if error.code == ErrorCode.RESOURCE_NOT_FOUND:
                    return
                if error.code in (ErrorCode.VERSION_CONFLICT, ErrorCode.RUN_GENERATION_CONFLICT):
                    raise
                await self.queue.hold(identity, run.version, error.message)
            except (OSError, ValueError, TypeError, KeyError, RecursionError):
                await self.queue.hold(
                    identity, run.version, "The retained checkpoint could not be verified."
                )
