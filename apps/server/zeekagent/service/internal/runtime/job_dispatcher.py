"""Own bounded background job handlers and persist their interruption boundaries."""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from contextlib import AsyncExitStack
from dataclasses import dataclass
from datetime import timedelta
from typing import Literal

from langsmith import tracing_context

from zeekagent.adapters.engines.langgraph.execution.api.job_approvals import JobSuspended
from zeekagent.adapters.engines.runtime.execution.api.job_failure_diagnostics import (
    storage_failure_diagnostic,
)
from zeekagent.adapters.models.api.provider_failures import provider_failure_diagnostic
from zeekagent.adapters.storage.api.jobs import JobLease, JobLeaseLost, JobPublisher, JobService
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.jobs import JobKind, JobResult
from zeekagent.domain.models import Diagnostic
from zeekagent.domain.serialization import utc_now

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


@dataclass(frozen=True, slots=True)
class JobOwnership:
    token: str
    kind: JobKind
    max_attempts: int


@dataclass(frozen=True, slots=True)
class JobWorker:
    ownership: JobOwnership
    task: asyncio.Task[None]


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
        self.workers: dict[str, JobWorker] = {}
        self.unsettled: dict[str, JobOwnership] = {}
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

    def _retire(self) -> None:
        for identifier, worker in tuple(self.workers.items()):
            if not worker.task.done():
                continue
            self.workers.pop(identifier)
            if worker.task.cancelled() or worker.task.exception() is not None:
                self.unsettled[identifier] = worker.ownership

    async def _reconcile(self) -> None:
        # Keep only ownership metadata. A lost publication can hold a large private payload.
        for identifier, ownership in tuple(self.unsettled.items()):
            try:
                await self.jobs.recover_worker(
                    identifier, ownership.token, max_attempts=ownership.max_attempts
                )
            except Exception:
                logger.error("Job reconciliation deferred.", extra={"job_id": identifier})
            else:
                self.unsettled.pop(identifier)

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
                try:
                    await self.jobs.finish(
                        lease,
                        "succeeded",
                        result=handler.deadline_result(lease, handler.timeout_seconds),
                    )
                except JobLeaseLost:
                    continue
                except Exception:
                    self.unsettled[lease.job.id] = JobOwnership(
                        lease.token, kind, handler.max_attempts
                    )
                    self.notify()
                    logger.error("Expired job completion deferred.", extra={"job_id": lease.job.id})
                    break

    def _available_kinds(self) -> set[JobKind]:
        active = [worker.ownership.kind for worker in self.workers.values()]
        foreground = sum(kind != "session_delete" for kind in active)
        kinds = set(self.handlers) - {"session_delete"} if foreground < self.max_workers else set()
        # Reserve a slot for interactive or prerequisite work when there is a choice.
        background = {"session_title", "hyper_experience"}
        if self.max_workers > 1 and kinds - background:
            if sum(kind in background for kind in active) >= self.max_workers - 1:
                kinds.difference_update(background)
        # A single reclamation slot cannot consume foreground capacity needed to reach idle.
        if "session_delete" in self.handlers and "session_delete" not in active:
            kinds.add("session_delete")
        return kinds

    async def _dispatch(self) -> None:
        active = {
            identifier
            for identifier in self.interruptible
            if not self.workers[identifier].task.cancelling()
        }
        for identifier in await self.jobs.cancelling_ids(active):
            if identifier in self.interruptible:
                self.workers[identifier].task.cancel()
        while not self.stopping and (kinds := self._available_kinds()):
            lease = await self.jobs.claim_next(kinds, exclude_ids=set(self.workers))
            if lease is None:
                break
            kind = lease.job.kind
            ownership = JobOwnership(lease.token, kind, self.handlers[kind].max_attempts)
            worker = asyncio.create_task(self._execute(lease), name=f"job-{kind}")
            self.workers[lease.job.id] = JobWorker(ownership, worker)
            worker.add_done_callback(lambda _: self.notify())
        foreground = sum(w.ownership.kind != "session_delete" for w in self.workers.values())
        if foreground >= self.max_workers:
            await self._expire_queued()

    async def _loop(self) -> None:
        while not self.stopping:
            self.wake.clear()
            self._retire()
            await self._reconcile()
            try:
                await self._dispatch()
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
            self.workers[job_id].task.cancel()
        if self.workers:
            await asyncio.gather(*(w.task for w in self.workers.values()), return_exceptions=True)
        self._retire()
        await self._reconcile()
        await self.jobs.recover_interrupted()
        self.unsettled.clear()

    async def cancel_index(self, identifier: str) -> None:
        job = await self.jobs.get(identifier)
        if job.kind != "index_rebuild" or job.status != "cancelled":
            raise ValueError("Only a durably cancelled index rebuild can stop its worker.")
        worker = self.workers.get(identifier)
        if worker is not None:
            if identifier in self.interruptible:
                worker.task.cancel()
            await asyncio.shield(asyncio.gather(worker.task, return_exceptions=True))
