"""Service-owned asynchronous children leave the parent as the sole coordination decision line."""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from contextvars import Context
from dataclasses import dataclass
from functools import partial
from typing import Any, Literal

from sqlalchemy.ext.asyncio import AsyncConnection

from zeekagent.domain.agent_task_actions import task_actions
from zeekagent.domain.agent_tasks import AgentTask, AgentTaskContract, needs_task_acceptance
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.models import Diagnostic
from zeekagent.domain.steering import TaskContractUpdate
from zeekagent.modules.agent.internal.runtime.agent_task_priority import ReadyTaskOrder
from zeekagent.modules.storage.api.agent_task_leases import TaskLease, TaskLeaseStore
from zeekagent.modules.storage.api.agent_task_repository import AgentTaskRepository, TaskMutation

TaskExecution = Callable[[AgentTask], Awaitable[dict[str, Any]]]
logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class TaskDispatch:
    """Resources and callbacks authorized for one parent execution boundary."""

    generation: int
    execute: TaskExecution
    admit: TaskMutation | None
    accept_main: TaskMutation | None
    recover: Callable[[AgentTask], Awaitable[AgentTask]] | None
    on_changed: Callable[[str], Awaitable[None]] | None
    on_external_failure: Callable[[Diagnostic], Awaitable[None]] | None
    settle_result: TaskMutation | None
    ready: Callable[[AgentTask], Awaitable[bool]] | None


class AgentTaskCoordinator:
    def __init__(
        self,
        repository: AgentTaskRepository,
        execute: TaskExecution,
        *,
        run_id: str,
        generation: int,
        capacity: int = 2,
        admit: TaskMutation | None = None,
        accept_main: TaskMutation | None = None,
        leases: TaskLeaseStore | None = None,
        recover: Callable[[AgentTask], Awaitable[AgentTask]] | None = None,
        on_changed: Callable[[str], Awaitable[None]] | None = None,
        on_external_failure: Callable[[Diagnostic], Awaitable[None]] | None = None,
        settle_result: TaskMutation | None = None,
        ready: Callable[[AgentTask], Awaitable[bool]] | None = None,
    ) -> None:
        self.repository, self.run_id, self.leases = repository, run_id, leases
        self.dispatch = TaskDispatch(
            generation=generation,
            execute=execute,
            admit=admit,
            accept_main=accept_main,
            recover=recover,
            on_changed=on_changed,
            on_external_failure=on_external_failure,
            settle_result=settle_result,
            ready=ready,
        )
        self.held_leases: dict[str, TaskLease] = {}
        self.capacity = asyncio.Semaphore(capacity)
        self.ready_order = ReadyTaskOrder()
        self.dispatcher: asyncio.Task[None] | None = None
        self.lease_waiting: set[str] = set()
        self.workers: dict[str, asyncio.Task[None]] = {}
        self.changed = asyncio.Event()
        self.lock = asyncio.Lock()
        self.decision_lock = asyncio.Lock()
        self.closed = False
        self.scheduling_enabled = True
        self.allow_verification = False

    def rebind(self, current: "AgentTaskCoordinator") -> None:
        """Change future dispatch without replacing live workers, shared capacity or leases."""
        if (
            self.closed
            or current.run_id != self.run_id
            or current.repository.database is not self.repository.database
            or current.repository.development_id != self.repository.development_id
            or current.repository.parent_id != self.repository.parent_id
            or current.dispatch.generation < self.dispatch.generation
        ):
            raise ServiceError(
                ErrorCode.RUN_GENERATION_CONFLICT,
                "The coordinator belongs to a different execution boundary.",
                409,
                details={"recovery_required": True},
            )
        self.dispatch = current.dispatch
        self.scheduling_enabled = current.scheduling_enabled
        self.allow_verification = current.allow_verification

    def can_dispatch(self, task: AgentTask) -> bool:
        return not self.closed and (
            self.scheduling_enabled
            or (self.allow_verification and not task.contract.writable_paths)
        )

    async def start(
        self,
        logical_key: str,
        contract: AgentTaskContract,
        baseline_snapshot_id: str | None = None,
        managed_by: Literal["coordinator", "verification"] = "coordinator",
        execution_binding: dict[str, Any] | None = None,
        command_check: dict[str, Any] | None = None,
    ) -> AgentTask:
        async with self.lock:
            if self.closed:
                raise ServiceError(ErrorCode.DEPENDENCY_CONFLICT, "Task dispatch is closed.", 409)
            task = await self.repository.create(
                logical_key,
                contract,
                self.run_id,
                self.dispatch.generation,
                admit=self.dispatch.admit,
                baseline_snapshot_id=baseline_snapshot_id,
                managed_by=managed_by,
                execution_binding=execution_binding,
                command_check=command_check,
            )
            await self._schedule()
            await self.signal(task.id)
            return task

    async def _schedule(self, *, retry_leases: bool = True) -> None:
        if self.closed or not (self.scheduling_enabled or self.allow_verification):
            return
        if retry_leases:
            self.lease_waiting.clear()
        if self.capacity.locked():
            return
        plan = await self.repository.schedule()
        accepted = {item.id for item in plan if item.status == "accepted"}
        queued = [
            item.id
            for item in plan
            if item.status == "queued"
            and item.id not in self.lease_waiting
            and (item.id not in self.workers or self.workers[item.id].done())
            and set(item.dependencies) <= accepted
        ]
        if not queued:
            return
        ready = [
            task
            for task in await self.repository.selected(queued)
            if task.status == "queued"
            and self.can_dispatch(task)
            and (self.dispatch.ready is None or await self.dispatch.ready(task))
        ]
        if not ready:
            return
        priorities = self.ready_order.priorities(plan) if len(ready) > 1 else {}
        while ready and not self.capacity.locked():
            task = ready[0] if len(ready) == 1 else self.ready_order.next_ready(priorities, ready)
            capacity = self.capacity
            # No await can intervene between the availability check and immediate acquisition.
            # Synchronous specialists and durable children still share this one semaphore.
            await capacity.acquire()
            try:
                worker = asyncio.create_task(
                    self._run(task.id), name="agent-task:" + task.id, context=Context()
                )
            except BaseException:
                capacity.release()
                raise
            self.workers[task.id] = worker
            worker.add_done_callback(
                partial(self._worker_finished, capacity),
                context=Context(),
            )
            self.ready_order.admitted(task.id, ready)
            ready = [candidate for candidate in ready if candidate.id != task.id]

    def _worker_finished(self, capacity: asyncio.Semaphore, worker: asyncio.Task[None]) -> None:
        # A callback also releases a reservation cancelled before the coroutine first executes.
        capacity.release()
        if not self.closed and (self.dispatcher is None or self.dispatcher.done()):
            self.dispatcher = asyncio.create_task(
                self._refill(), name="agent-task-dispatch", context=Context()
            )

    async def _refill(self) -> None:
        try:
            async with self.lock:
                await self._schedule(retry_leases=False)
        except Exception:
            logger.exception("Ready task dispatch will retry from its persisted queue.")

    async def _run(self, identifier: str) -> None:
        if self.leases is not None:
            async with self.repository.database.maintenance.use(control=True):
                await self._run_owned(identifier)
        else:
            await self._run_owned(identifier)

    @staticmethod
    def _owns_result(task: AgentTask, admitted: AgentTask | None) -> bool:
        if admitted is None:
            return task.status in {"queued", "cancelling"}
        return task.status in {"running", "cancelling"} and (
            task.run_id,
            task.generation,
            task.execution_epoch,
        ) == (admitted.run_id, admitted.generation, admitted.execution_epoch)

    async def _run_owned(self, identifier: str) -> None:
        dispatch = self.dispatch
        admitted: AgentTask | None = None
        heartbeat: asyncio.Task[None] | None = None
        lease: TaskLease | None = None
        changed = True
        try:
            async with self.lock:
                task = await self.repository.get(identifier)
                if (
                    task.status != "queued"
                    or not self.can_dispatch(task)
                    or self.dispatch is not dispatch
                ):
                    return
                if dispatch.ready is not None and not await dispatch.ready(task):
                    return
                if self.leases is not None:
                    lease = await self.leases.acquire(
                        identifier,
                        reconciled=bool(task.result.get("restart_reconciled")),
                    )
                    if lease is None:
                        # Retry only on a scheduler tick or new coordination action, not in a
                        # completion/refill loop while another owner holds the execution lease.
                        self.lease_waiting.add(identifier)
                        changed = False
                        return
                    self.held_leases[identifier] = lease
                admitted = await self.repository.begin_execution(
                    task,
                    self.run_id,
                    dispatch.generation,
                    dispatch.settle_result if lease is not None else None,
                    permitted=lambda: self.dispatch is dispatch and self.can_dispatch(task),
                )
                if admitted is None:
                    return
            if lease is not None:
                heartbeat = asyncio.create_task(self._heartbeat(lease, asyncio.current_task()))
            result = await dispatch.execute(admitted)
            if (
                lease is not None
                and self.leases is not None
                and not await self.leases.valid(identifier, lease.token, live=False)
            ):
                return
            status = result.get("status", "failed")
            outcome = (
                "succeeded"
                if status == "succeeded"
                else (
                    "blocked"
                    if status in {"blocked", "waiting_input", "waiting_approval"}
                    else "unknown"
                    if status == "unknown"
                    else "failed"
                )
            )
            task = await self.repository.get(identifier)
            if not self._owns_result(task, admitted):
                return
            if task.status == "cancelling" and outcome != "unknown":
                outcome = "cancelled"
            await self.repository.change(
                identifier,
                task.revision,
                status=outcome,
                result=result,
                mutation=dispatch.settle_result,
            )
            failure = result.get("error")
            if outcome == "failed" and isinstance(failure, dict):
                diagnostic = Diagnostic.model_validate(failure)
                if diagnostic.details.get("external_request_exhausted") is True:
                    self.scheduling_enabled = False
                    self.allow_verification = False
                    if dispatch.on_external_failure is not None:
                        await dispatch.on_external_failure(diagnostic)
        except asyncio.CancelledError:
            if (
                lease is not None
                and self.leases is not None
                and not await self.leases.valid(identifier, lease.token, live=False)
            ):
                raise
            task = await self.repository.get(identifier)
            if self._owns_result(task, admitted):
                await self.repository.change(
                    identifier,
                    task.revision,
                    status="cancelled",
                    mutation=dispatch.settle_result if lease is not None else None,
                )
            raise
        except Exception as error:
            from zeekagent.modules.execution.api.failure_diagnostics import (
                execution_failure_diagnostic,
            )

            if (
                lease is not None
                and self.leases is not None
                and not await self.leases.valid(identifier, lease.token, live=False)
            ):
                return
            task = await self.repository.get(identifier)
            if not self._owns_result(task, admitted):
                return
            diagnostic = execution_failure_diagnostic(error)
            if isinstance(error, ServiceError) and error.details.get("external_request_exhausted"):
                self.scheduling_enabled = False
                self.allow_verification = False
            if isinstance(error, ServiceError):
                diagnostic = diagnostic.model_copy(
                    update={
                        "details": {
                            key: value
                            for key, value in diagnostic.details.items()
                            if key
                            in {
                                "reason",
                                "stage",
                                "operation_id",
                                "recovery_required",
                                "resume_required",
                                "external_request_exhausted",
                                "retry_count",
                                "max_retries",
                                "cause",
                            }
                        }
                    }
                )
            await self.repository.change(
                identifier,
                task.revision,
                status="unknown"
                if isinstance(error, ServiceError)
                and error.code == ErrorCode.OPERATION_RESULT_UNKNOWN
                else "cancelled"
                if task.status == "cancelling"
                else "failed",
                result={
                    **task.result,
                    "summary": diagnostic.message[:2000],
                    "error": diagnostic.model_dump(mode="json"),
                },
                mutation=dispatch.settle_result if lease is not None else None,
            )
            if (
                isinstance(error, ServiceError)
                and error.details.get("external_request_exhausted")
                and dispatch.on_external_failure is not None
            ):
                await dispatch.on_external_failure(diagnostic)
        finally:
            publish = changed
            if heartbeat is not None:
                heartbeat.cancel()
                await asyncio.gather(heartbeat, return_exceptions=True)
            if lease is not None and self.leases is not None:
                publish = await self.leases.valid(identifier, lease.token, live=False)
                await self.leases.release(identifier, lease.token)
                self.held_leases.pop(identifier, None)
            if publish:
                await self.signal(identifier)

    async def signal(self, identifier: str) -> None:
        self.changed.set()
        if self.dispatch.on_changed is not None:
            await self.dispatch.on_changed(identifier)

    async def _heartbeat(self, lease: TaskLease, worker: asyncio.Task[Any] | None) -> None:
        assert self.leases is not None
        while True:
            await asyncio.sleep(max(1, self.leases.seconds / 3))
            try:
                renewed = await self.leases.renew(lease.task_id, lease.token)
            except Exception:
                renewed = False
            if not renewed:
                if worker is not None:
                    worker.cancel()
                return

    async def restore(self) -> None:
        """Never turn an interrupted process into an implicit second writer."""
        async with self.lock:
            for task in await self.repository.list(statuses=("running", "cancelling", "blocked")):
                if (
                    task.status in {"running", "cancelling"}
                    or task.status == "blocked"
                    and (task.result.get("service_shutdown") or task.result.get("parent_waiting"))
                ) and task.id not in self.workers:
                    if self.dispatch.recover is not None:
                        await self.dispatch.recover(task)
                        continue
                    await self.repository.change(
                        task.id,
                        task.revision,
                        status="unknown",
                        result={
                            "summary": "Execution interrupted; reconcile effects before takeover."
                        },
                    )
            await self._schedule()

    async def reply(
        self,
        identifier: str,
        revision: int,
        action: Literal["accept", "resume"],
        message: str,
        *,
        writable_paths: list[str] | None = None,
        baseline_snapshot_id: str | None = None,
        mutation: TaskMutation | None = None,
        contract_update: TaskContractUpdate | None = None,
        guidance_revision: int = 0,
    ) -> AgentTask:
        async with self.lock:
            task = await self.repository.get(identifier)
            if task.status == "unknown":
                raise ServiceError(
                    ErrorCode.OPERATION_RESULT_UNKNOWN,
                    "Uncertain effects must be reconciled before any continuation.",
                    409,
                )
            if (
                action == "resume"
                and task.result.get("reason") == "contract_conflict"
                and not message.strip()
            ):
                raise ServiceError(
                    ErrorCode.INVALID_REQUEST,
                    "A contract conflict requires an explicit clarification before resuming "
                    "the same task. Preserve required coverage and original file ownership.",
                    422,
                    details={
                        "reason": "contract_clarification_required",
                        "task_id": task.id,
                        "allowed_actions": ["reply_agent_task"],
                    },
                )
            main_acceptance = action == "accept" and bool(task.result.get("main_takeover"))
            allowed = (
                {"cancelled", "accepted", "blocked"}
                if main_acceptance
                else {"succeeded"}
                if action == "accept"
                else {"succeeded", "accepted", "blocked", "failed", "cancelled"}
            )
            if (task.result.get("main_takeover")) and action == "resume":
                raise ServiceError(
                    ErrorCode.PERMISSION_DENIED,
                    "Main has permanently taken over this task's files.",
                    403,
                )
            if (
                main_acceptance
                and task.contract.writable_paths
                and self.dispatch.accept_main is None
            ):
                raise ServiceError(
                    ErrorCode.DEPENDENCY_UNAVAILABLE,
                    "Main-owned file acceptance requires a version-pinning callback.",
                    409,
                )
            if task.status not in allowed:
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT,
                    "This action is unavailable at the task's current boundary. Inspect its "
                    "report and follow allowed_actions; blocked work cannot be accepted before "
                    "its missing evidence is resolved.",
                    409,
                    details={
                        "task_id": task.id,
                        "task_status": task.status,
                        "revision": task.revision,
                        "allowed_actions": [action for action in task_actions(task)],
                    },
                )
            if writable_paths and action != "resume":
                raise ServiceError(
                    ErrorCode.INVALID_REQUEST,
                    "File scope can only be extended while resuming a settled task.",
                )
            contract = AgentTaskContract.model_validate(
                {
                    **task.contract.model_dump(),
                    **(contract_update.model_dump(exclude_unset=True) if contract_update else {}),
                    "writable_paths": list(
                        dict.fromkeys(
                            [
                                *task.contract.writable_paths,
                                *(writable_paths or []),
                            ]
                        )
                    ),
                }
            )
            tasks = await self.repository.schedule()
            if action == "accept" and not set(task.contract.depends_on) <= {
                value.id for value in tasks if value.status == "accepted"
            }:
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT,
                    "Accept this task's required inputs before its output.",
                    409,
                )
            dependents = set()
            if action == "resume" or main_acceptance:
                children: dict[str, set[str]] = {}
                for node in tasks:
                    for upstream in node.dependencies:
                        children.setdefault(upstream, set()).add(node.id)
                pending = [identifier]
                while pending:
                    upstream = pending.pop()
                    for child in children.get(upstream, ()):
                        if child != identifier and child not in dependents:
                            dependents.add(child)
                            pending.append(child)
            if (action == "resume" or main_acceptance) and any(
                other.id in dependents and other.status in {"running", "cancelling"}
                for other in tasks
            ):
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT,
                    "Settle dependent tasks before revising their accepted input.",
                    409,
                )

            async def invalidate(connection: AsyncConnection, task: AgentTask) -> None:
                if mutation is not None:
                    await mutation(connection, task)
                if writable_paths and self.dispatch.admit is not None:
                    await self.dispatch.admit(connection, task)
                if main_acceptance and self.dispatch.accept_main is not None:
                    await self.dispatch.accept_main(connection, task)
                if action == "resume" or main_acceptance:
                    await self.repository.invalidate_dependencies(
                        connection, sorted(dependents), identifier
                    )

            task = await self.repository.change(
                identifier,
                revision,
                status="accepted" if action == "accept" else "queued",
                message=message,
                contract=contract,
                guidance_revision=max(task.guidance_revision, guidance_revision),
                baseline_snapshot_id=baseline_snapshot_id or task.baseline_snapshot_id,
                mutation=invalidate,
            )
            worker = self.workers.get(identifier)
            if worker is not None and not worker.done():
                await asyncio.gather(worker, return_exceptions=True)
            await self._schedule()
            await self.signal(identifier)
            return task

    async def cancel(self, identifier: str, revision: int) -> AgentTask:
        async with self.lock:
            task = await self.repository.get(identifier)
            if task.revision != revision:
                raise ServiceError(ErrorCode.VERSION_CONFLICT, "The task revision changed.", 409)
            if task.status == "unknown":
                raise ServiceError(
                    ErrorCode.OPERATION_RESULT_UNKNOWN,
                    "Reconcile unknown effects before taking over the task.",
                    409,
                )
            if task.status != "cancelled":
                task = await self.repository.change(identifier, task.revision, status="cancelling")
            worker = self.workers.get(identifier)
            if worker is not None and not worker.done():
                worker.cancel()
        if worker is not None and not worker.done():
            await asyncio.gather(worker, return_exceptions=True)
        async with self.lock:
            task = await self.repository.get(identifier)
            if task.status != "unknown" and task.status != "cancelled":
                task = await self.repository.change(identifier, task.revision, status="cancelled")
            await self.signal(identifier)
            return task

    async def wait(self, after_cursor: int, timeout_seconds: float) -> dict[str, Any]:
        self.changed.clear()
        result = await self.repository.events(after_cursor, actionable=True)
        if not result["events"] and timeout_seconds > 0:
            try:
                await asyncio.wait_for(self.changed.wait(), min(timeout_seconds, 30))
            except TimeoutError:
                pass
            result = await self.repository.events(after_cursor, actionable=True)
        return result

    async def pending(self) -> list[AgentTask]:
        return [task for task in await self.repository.list() if needs_task_acceptance(task)]

    async def barrier(self, *, include_verification: bool = True) -> None:
        pending = await self.pending()
        unknown = [task.id for task in pending if task.status == "unknown"]
        if unknown:
            raise ServiceError(
                ErrorCode.OPERATION_RESULT_UNKNOWN,
                "Reconcile uncertain task effects before continuing verification.",
                409,
                details={
                    "task_ids": [identifier for identifier in unknown],
                    "recovery_required": True,
                },
            )
        if not include_verification:
            # Verification replay must reach its own saved waits and reports.
            # Immutable pipeline readers are not implementation assignments.
            pending = [
                task
                for task in pending
                if task.managed_by != "verification" or task.contract.writable_paths
            ]
        if pending:
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT,
                "Explicitly accept all tasks, including main-owned work, before verification.",
                409,
                details={"task_ids": [task.id for task in pending]},
            )

    async def close(self, *, cancelled: bool = True) -> None:
        self.closed = True
        self.scheduling_enabled = False
        self.allow_verification = False
        if self.dispatcher is not None:
            await self.dispatcher
        workers = list(self.workers.values())
        if cancelled:
            for worker in workers:
                if not worker.done():
                    worker.cancel()
        if workers:
            await asyncio.gather(*workers, return_exceptions=True)
        if cancelled:
            for task in await self.repository.list(statuses=("queued",)):
                if task.status == "queued":
                    await self.repository.change(task.id, task.revision, status="cancelled")
                    await self.signal(task.id)
