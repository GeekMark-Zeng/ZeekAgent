"""Own bounded background job handlers and persist their interruption boundaries."""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from contextlib import AsyncExitStack
from dataclasses import dataclass
from datetime import timedelta
from typing import Literal

from langsmith import tracing_context

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.jobs import JobKind, JobResult
from zeekagent.domain.models import Diagnostic
from zeekagent.domain.serialization import utc_now
from zeekagent.modules.capabilities.models.api.provider_failures import provider_failure_diagnostic
from zeekagent.modules.execution.api.job_approvals import JobSuspended
from zeekagent.modules.execution.api.job_failure_diagnostics import storage_failure_diagnostic
from zeekagent.modules.storage.api.jobs import JobLease, JobLeaseLost, JobPublisher, JobService

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class JobHandler:
    execute: Callable[[JobLease], Awaitable[JobResult]]
    timeout_seconds: float = 120
    publish: JobPublisher | None = None
    max_attempts: int = 1
    deadline_result: Callable[[JobLease, float], JobResult] | None = None

    def __post_init__(self) -> None:
        if self.timeout_seconds <= 0 or self.max_attempts < 1:
            raise ValueError("A job handler timeout must be positive.")

    async def run(self, lease: JobLease) -> JobResult:
        if self.deadline_result is None:
            async with asyncio.timeout(self.timeout_seconds):
                return await self.execute(lease)
        remaining = self.timeout_seconds - max(
            0, (utc_now() - lease.job.created_at).total_seconds()
        )
        if remaining > 0:
            loop = asyncio.get_running_loop()
            expires = loop.time() + remaining
            deadline = asyncio.timeout_at(expires)
            try:
                async with deadline:
                    result = await self.execute(lease)
                if not deadline.expired() and loop.time() < expires:
                    return result
            except TimeoutError:
                if not deadline.expired():
                    raise
        return self.deadline_result(lease, self.timeout_seconds)


class JobDispatcher:
    def __init__(
        self, jobs: JobService, handlers: dict[JobKind, JobHandler], *, max_workers: int = 2
    ) -> None:
        if max_workers < 1:
            raise ValueError("At least one background job worker is required.")
        self.jobs = jobs
        self.handlers = dict(handlers)
        self.max_workers = max_workers
        self.wake = jobs.database.job_queue_changed
        self.stopping = False
        self.loop_task: asyncio.Task[None] | None = None
        self.workers: dict[str, asyncio.Task[None]] = {}
        self.worker_kinds: dict[str, JobKind] = {}
        self.interruptible: set[str] = set()

    async def start(self) -> None:
        if self.loop_task is not None:
            raise RuntimeError("Background job dispatch is already started.")
        await self.jobs.recover_interrupted()
        self.loop_task = asyncio.create_task(self._loop())

    def notify(self) -> None:
        self.wake.set()

    async def _execute(self, lease: JobLease) -> None:
        async with AsyncExitStack() as lifetime:
            try:
                await self._execute_guarded(lease, lifetime)
            except JobLeaseLost:
                # A user control can revoke ownership while a provider or a failure handler returns.
                return

    async def _execute_guarded(self, lease: JobLease, lifetime: AsyncExitStack) -> None:
        handler = self.handlers[lease.job.kind]
        try:
            self.interruptible.add(lease.job.id)
            try:
                if self.stopping:
                    raise asyncio.CancelledError
                if lease.job.kind != "session_delete":
                    await lifetime.enter_async_context(self.jobs.database.maintenance.use())
                status = await self.jobs.lease_status(lease)
                if status == "cancelling":
                    raise asyncio.CancelledError
                if status != "running":
                    return
                with tracing_context(enabled=False):
                    result = await handler.run(lease)
            finally:
                # Once the handler returns, finish owns the durable cancellation or publication.
                self.interruptible.discard(lease.job.id)
            await self.jobs.finish(lease, "succeeded", result=result, publish=handler.publish)
        except (JobSuspended, JobLeaseLost):
            return
        except asyncio.CancelledError:
            status = await self.jobs.lease_status(lease)
            if status not in {"running", "cancelling"}:
                return
            await self.jobs.finish(
                lease,
                "cancelled"
                if status == "cancelling"
                else "queued"
                if lease.recovery_policy == "restart"
                else "recovery_required",
                diagnostics=[
                    Diagnostic(
                        code="job_cancelled" if status == "cancelling" else "job_interrupted",
                        message="The user stopped this job."
                        if status == "cancelling"
                        else "The service stopped during the job.",
                        severity="warning",
                    )
                ],
            )
            raise
        except Exception as error:
            provider_diagnostic = (
                provider_failure_diagnostic(error)
                if lease.job.kind
                in {
                    "provider_test",
                    "model_discovery",
                    "session_title",
                    "memory_extraction",
                    "hyper_experience",
                }
                else None
            )
            diagnostic = (
                storage_failure_diagnostic(error)
                or provider_diagnostic
                or Diagnostic(
                    code=error.code.value
                    if isinstance(error, ServiceError)
                    else ("job_timeout" if isinstance(error, TimeoutError) else "job_failed"),
                    message=error.message
                    if isinstance(error, ServiceError)
                    else (
                        "The job exceeded its execution timeout."
                        if isinstance(error, TimeoutError)
                        else "The background operation failed."
                    ),
                    severity="error",
                    details=error.details if isinstance(error, ServiceError) else {},
                )
            )
            failure_status: Literal["recovery_required", "failed"] = (
                "recovery_required"
                if isinstance(error, ServiceError)
                and error.code == ErrorCode.OPERATION_RESULT_UNKNOWN
                else "failed"
            )
            if (
                failure_status == "failed"
                and lease.job.attempts < handler.max_attempts
                and not (isinstance(error, ServiceError) and error.status_code < 500)
            ):
                await self.jobs.finish(lease, "queued", diagnostics=[diagnostic])
            else:
                if handler.max_attempts > 1 and lease.job.attempts >= handler.max_attempts:
                    diagnostic = Diagnostic(
                        code="background_retry_exhausted",
                        severity="error",
                        message="The background task reached its configured failure limit.",
                        details={"attempts": lease.job.attempts, "cause": diagnostic.code},
                    )
                await self.jobs.finish(lease, failure_status, diagnostics=[diagnostic])

    async def _expire_queued(self) -> None:
        # A busy worker pool must not leave an interactive probe pending past its deadline.
        for kind, handler in self.handlers.items():
            if handler.deadline_result is None:
                continue
            cutoff = utc_now() - timedelta(seconds=handler.timeout_seconds)
            while not self.stopping:
                lease = await self.jobs.claim_next({kind}, created_before=cutoff)
                if lease is None:
                    break
                await self.jobs.finish(
                    lease,
                    "succeeded",
                    result=handler.deadline_result(lease, handler.timeout_seconds),
                )

    async def _loop(self) -> None:
        while not self.stopping:
            self.wake.clear()
            try:
                for job_id, task in list(self.workers.items()):
                    if task.done():
                        self.workers.pop(job_id)
                        self.worker_kinds.pop(job_id, None)
                        if not task.cancelled() and task.exception() is not None:
                            logger.error(
                                "A job worker requires reconciliation.", extra={"job_id": job_id}
                            )
                active = {
                    job_id for job_id in self.interruptible if not self.workers[job_id].cancelling()
                }
                for job_id in await self.jobs.cancelling_ids(active):
                    if job_id in self.interruptible:
                        self.workers[job_id].cancel()
                while not self.stopping:
                    cleanup_active = "session_delete" in self.worker_kinds.values()
                    foreground = sum(
                        kind != "session_delete" for kind in self.worker_kinds.values()
                    )
                    kinds = (
                        set(self.handlers) - {"session_delete"}
                        if foreground < self.max_workers
                        else set()
                    )
                    # Leave a worker for interactive and prerequisite jobs.
                    background = {"session_title", "hyper_experience"}
                    if self.max_workers > 1 and kinds - background:
                        active_background = sum(
                            kind in background for kind in self.worker_kinds.values()
                        )
                        if active_background >= self.max_workers - 1:
                            kinds = {kind for kind in kinds if kind not in background}
                    # Reclamation has one bounded background slot. Waiting for idle must not
                    # consume every slot needed by the foreground work it is waiting on.
                    if "session_delete" in self.handlers and not cleanup_active:
                        kinds.add("session_delete")
                    if not kinds:
                        break
                    lease = await self.jobs.claim_next(kinds, exclude_ids=set(self.workers))
                    if lease is None:
                        break
                    worker = asyncio.create_task(self._execute(lease))
                    self.workers[lease.job.id] = worker
                    self.worker_kinds[lease.job.id] = lease.job.kind
                    worker.add_done_callback(lambda _: self.notify())
                if (
                    sum(kind != "session_delete" for kind in self.worker_kinds.values())
                    >= self.max_workers
                ):
                    await self._expire_queued()
            except Exception:
                logger.error("Background job scheduling temporarily failed.")
            try:
                await asyncio.wait_for(self.wake.wait(), timeout=1)
            except TimeoutError:
                pass

    async def stop(self) -> None:
        self.stopping = True
        self.notify()
        if self.loop_task is not None:
            await self.loop_task
        for job_id in self.interruptible:
            self.workers[job_id].cancel()
        if self.workers:
            await asyncio.gather(*self.workers.values(), return_exceptions=True)
        self.workers.clear()
        self.worker_kinds.clear()
        await self.jobs.recover_interrupted()

    async def cancel_index(self, identifier: str) -> None:
        job = await self.jobs.get(identifier)
        if job.kind != "index_rebuild" or job.status != "cancelled":
            raise ValueError("Only a durably cancelled index rebuild can stop its worker.")
        task = self.workers.get(identifier)
        if task is not None:
            if identifier in self.interruptible:
                task.cancel()
            await asyncio.shield(asyncio.gather(task, return_exceptions=True))
