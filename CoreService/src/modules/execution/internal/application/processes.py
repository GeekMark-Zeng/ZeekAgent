"""Own native tasks independently of clients, with durable output and explicit stop requests."""

import asyncio
import codecs
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pydantic import JsonValue
from sqlalchemy import func, insert, select

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.hyper_joint import HyperBrowserObservation
from zeekagent.domain.operations import Operation
from zeekagent.domain.processes import Process, ProcessPage, ProcessSettings, ProcessStop
from zeekagent.domain.runs import Run
from zeekagent.domain.serialization import new_id, utc_now
from zeekagent.modules.capabilities.browser.api.desktop_executor import DesktopBrowserExecutor
from zeekagent.modules.capabilities.browser.api.desktop_host import DesktopBrowserHost
from zeekagent.modules.capabilities.processes.api.native_process import NativeExecutor, StreamName
from zeekagent.modules.capabilities.processes.api.process_protocol import ProcessExecutor
from zeekagent.modules.execution.internal.application.operations import (
    OperationLease,
    OperationService,
)
from zeekagent.modules.storage.api.artifacts import ArtifactService
from zeekagent.modules.storage.api.pagination import Paginator
from zeekagent.modules.storage.api.process_records import (
    get_process,
    output_artifact,
    process_event,
    save_process,
)
from zeekagent.modules.storage.api.process_recovery import recover_process
from zeekagent.modules.storage.api.process_tables import processes
from zeekagent.modules.storage.api.run_repository import run_record, run_row
from zeekagent.modules.storage.api.transactions import Database, MutationResult, Transaction
from zeekagent.modules.storage.api.validation_boundaries import source_writer_process_ids


@dataclass
class ActiveProcess:
    run_id: str
    stop: asyncio.Event
    task: asyncio.Task[Process]


class ProcessService:
    def __init__(
        self,
        database: Database,
        artifacts: ArtifactService,
        settings: ProcessSettings,
        *,
        browser_host: DesktopBrowserHost | None = None,
    ) -> None:
        self.database, self.artifacts, self.settings = database, artifacts, settings
        self.browser_host = browser_host or DesktopBrowserHost()
        self.operations = OperationService(database, artifacts)
        self.paginator = Paginator(database)
        self.active: dict[str, ActiveProcess] = {}
        self.launch_lock = asyncio.Lock()

    async def get(self, identifier: str, *, reviewed_failures_only: bool = False) -> Process:
        async with self.database.transaction() as transaction:
            current = await get_process(transaction, identifier)
            if current.status == "recovery_required" and current.id not in self.active:
                current = await recover_process(
                    transaction, current, reviewed_failures_only=reviewed_failures_only
                )
            return current

    async def for_operation(self, operation_id: str) -> Process:
        async with self.database.engine.connect() as connection:
            identifier = await connection.scalar(
                select(processes.c.id).where(processes.c.operation_id == operation_id)
            )
        if identifier is None:
            raise ServiceError(
                ErrorCode.RESOURCE_NOT_FOUND, "The operation's process is unavailable.", 404
            )
        return await self.get(identifier)

    async def list_run(
        self,
        run_id: str,
        *,
        limit: int,
        cursor: str | None,
        snapshot_cursor: str | None,
    ) -> ProcessPage:
        async def read(transaction: Transaction) -> list[dict[str, JsonValue]]:
            await run_row(transaction.connection, run_id)
            values = list(
                (
                    await transaction.connection.scalars(
                        select(processes.c.snapshot_json)
                        .where(processes.c.run_id == run_id)
                        .order_by(processes.c.created_at, processes.c.id)
                    )
                ).all()
            )
            result = []
            for value in values:
                current = Process.model_validate(value)
                if current.status == "recovery_required" and current.id not in self.active:
                    current = await recover_process(transaction, current)
                result.append(current.model_dump(mode="json"))
            return result

        page = await self.paginator.page(
            {"resource": "processes", "run_id": run_id},
            read,
            limit=limit,
            cursor=cursor,
            snapshot_cursor=snapshot_cursor,
        )
        return ProcessPage.model_validate(page.model_dump())

    async def stop(
        self,
        identifier: str,
        body: ProcessStop,
        version: int,
        key: str,
    ) -> MutationResult:
        if body.expected_version != version:
            raise ServiceError(ErrorCode.INVALID_REQUEST, "If-Match and version must agree.", 422)

        async def stop(transaction: Transaction) -> MutationResult:
            current = await get_process(transaction, identifier)
            if current.version != version:
                raise ServiceError(ErrorCode.VERSION_CONFLICT, "The process version changed.", 412)
            if current.generation != body.expected_generation:
                raise ServiceError(
                    ErrorCode.RUN_GENERATION_CONFLICT, "The generation changed.", 409
                )
            if current.status in {"starting", "running"}:
                current = await save_process(transaction, current, status="stopping")
                assert current.run_id is not None
                owner = run_record(await run_row(transaction.connection, current.run_id))
                await process_event(transaction, current, owner, None)
            return MutationResult(
                status_code=202,
                body=current.model_dump(mode="json"),
                headers={
                    "Location": f"/api/v1/processes/{identifier}",
                    "ETag": f'"{current.version}"',
                },
            )

        result = await self.database.mutate(
            "POST",
            f"/api/v1/processes/{identifier}/stop",
            key,
            body.model_dump(mode="json"),
            stop,
            semantic_headers={"If-Match": f'"{version}"'},
        )
        if identifier in self.active:
            self.active[identifier].stop.set()
        return result

    async def launch(
        self,
        operation: Operation,
        run: Run,
        attempt_id: str,
        argv: list[str],
        cwd: Path,
        timeout_seconds: float,
        authorize: Callable[[], Awaitable[None]],
        finalize: Callable[[], Awaitable[dict[str, JsonValue]]] | None = None,
        executor: ProcessExecutor | None = None,
    ) -> Process:
        async with self.launch_lock:
            return await self._launch(
                operation,
                run,
                attempt_id,
                argv,
                cwd,
                timeout_seconds,
                authorize,
                finalize,
                executor,
            )

    async def _launch(
        self,
        operation: Operation,
        run: Run,
        attempt_id: str,
        argv: list[str],
        cwd: Path,
        timeout_seconds: float,
        authorize: Callable[[], Awaitable[None]],
        finalize: Callable[[], Awaitable[dict[str, JsonValue]]] | None,
        executor: ProcessExecutor | None,
    ) -> Process:
        operation = await self.operations.get(operation.id)
        if operation.execution_context.mode == "isolated" and executor is None:
            raise ServiceError(
                ErrorCode.DEPENDENCY_UNAVAILABLE,
                "An isolated operation requires a container executor.",
                503,
            )
        now = utc_now()
        resource = Process(
            id=new_id("process"),
            created_at=now,
            updated_at=now,
            run_id=run.id,
            job_id=None,
            operation_id=operation.id,
            invocation_id=operation.invocation_id,
            generation=run.generation,
            execution_context=operation.execution_context,
            command_digest=operation.action_digest,
        )
        async with self.database.transaction() as transaction:
            existing = await transaction.connection.scalar(
                select(processes.c.snapshot_json).where(processes.c.operation_id == operation.id)
            )
            if existing is not None:
                previous = Process.model_validate(existing)
                if previous.id in self.active:
                    return previous
                if operation.status in {"succeeded", "failed"}:
                    return await recover_process(transaction, previous)
                if operation.status != "not_started" or previous.status not in {
                    "failed",
                    "recovery_required",
                }:
                    raise ServiceError(
                        ErrorCode.OPERATION_RESULT_UNKNOWN,
                        "Reconcile the previous process.",
                        409,
                        details={"recovery_required": True},
                    )
                if (
                    previous.run_id != run.id
                    or previous.generation != run.generation
                    or previous.command_digest != operation.action_digest
                ):
                    raise ServiceError(
                        ErrorCode.RUN_GENERATION_CONFLICT, "The process owner changed.", 409
                    )
                resource = previous
            count = await transaction.connection.scalar(
                select(func.count())
                .select_from(processes)
                .where(processes.c.status.in_(["starting", "running", "stopping"]))
            )
            if count is not None and count >= self.settings.max_processes:
                raise ServiceError(
                    ErrorCode.CAPACITY_EXCEEDED, "The process limit was reached.", 409
                )
            if existing is None:
                await transaction.connection.execute(
                    insert(processes).values(
                        id=resource.id,
                        version=1,
                        created_at=now.isoformat(),
                        updated_at=now.isoformat(),
                        run_id=run.id,
                        operation_id=operation.id,
                        status=resource.status,
                        snapshot_json=resource.model_dump(mode="json"),
                    )
                )
            else:
                resource = await save_process(
                    transaction,
                    resource,
                    status="starting",
                    started_at=None,
                    finished_at=None,
                    exit_code=None,
                    termination_reason=None,
                    stdout_artifact_id=None,
                    stderr_artifact_id=None,
                    output_cursor=None,
                )
            await process_event(transaction, resource, run, attempt_id)
        stop = asyncio.Event()
        task = asyncio.create_task(
            self._execute(
                resource,
                operation,
                run,
                attempt_id,
                argv,
                cwd,
                timeout_seconds,
                stop,
                authorize,
                finalize,
                executor or NativeExecutor(),
            )
        )
        self.active[resource.id] = ActiveProcess(run.id, stop, task)
        task.add_done_callback(lambda done: self._released(resource.id, done))
        return resource

    def _released(self, identifier: str, task: asyncio.Task[Process]) -> None:
        self.active.pop(identifier, None)
        if not task.cancelled():
            task.exception()

    async def wait(self, identifier: str) -> Process:
        active = self.active.get(identifier)
        if active is not None:
            try:
                return await asyncio.shield(active.task)
            except asyncio.CancelledError:
                active.stop.set()
                while not active.task.done():
                    try:
                        await asyncio.shield(active.task)
                    except asyncio.CancelledError:
                        if active.task.cancelled():
                            raise
                raise
        return await self.get(identifier)

    async def wait_run(self, run_id: str) -> None:
        targets = [entry.task for entry in self.active.values() if entry.run_id == run_id]
        if targets:
            group = asyncio.gather(*targets)
            try:
                await asyncio.shield(group)
            except asyncio.CancelledError:
                await self.stop_run(run_id)
                await asyncio.gather(group, return_exceptions=True)
                raise

    async def source_writer_ids(self, copy_id: str) -> list[str]:
        async with self.database.engine.connect() as connection:
            # An ordinary SQLite SELECT does not pin the following eligibility read.
            await connection.exec_driver_sql("BEGIN")
            return await source_writer_process_ids(connection, copy_id)

    async def wait_writers(self, copy_id: str) -> None:
        """Wait only for source effects; final run completion still joins all processes."""
        while identifiers := await self.source_writer_ids(copy_id):
            unowned = [identifier for identifier in identifiers if identifier not in self.active]
            if unowned and self.launch_lock.locked():
                # A committed starting row can precede registration by one event-loop
                # turn. Join only that handoff, never hold the lock while waiting for I/O.
                async with self.launch_lock:
                    unowned = [key for key in unowned if key not in self.active]
            for identifier in unowned:
                process = await self.get(identifier, reviewed_failures_only=True)
                if process.status in {"exited", "failed"}:
                    continue
                raise ServiceError(
                    ErrorCode.OPERATION_RESULT_UNKNOWN,
                    "Reconcile the copy's unsettled process before capturing source files.",
                    409,
                    details={"recovery_required": True},
                )
            if not unowned:
                await asyncio.gather(*(self.wait(identifier) for identifier in identifiers))

    async def wait_invocation(self, invocation_id: str) -> None:
        async with self.database.engine.connect() as connection:
            identifiers = list(
                (
                    await connection.scalars(
                        select(processes.c.id).where(
                            processes.c.snapshot_json["invocation_id"].as_string() == invocation_id
                        )
                    )
                ).all()
            )
        await asyncio.gather(
            *(self.wait(identifier) for identifier in identifiers if identifier in self.active)
        )

    def request_stop_run(self, run_id: str | None = None) -> None:
        for entry in self.active.values():
            if run_id is None or entry.run_id == run_id:
                entry.stop.set()

    async def stop_run(self, run_id: str | None = None) -> None:
        self.request_stop_run(run_id)
        targets = [
            entry for entry in self.active.values() if run_id is None or entry.run_id == run_id
        ]
        group = asyncio.gather(*(entry.task for entry in targets), return_exceptions=True)
        cancelled = False
        while not group.done():
            try:
                await asyncio.shield(group)
            except asyncio.CancelledError:
                cancelled = True
        if cancelled:
            raise asyncio.CancelledError

    async def recover(self) -> None:
        async with self.database.transaction() as transaction:
            values = (
                await transaction.connection.scalars(
                    select(processes.c.snapshot_json).where(
                        processes.c.status.in_(
                            ["starting", "running", "stopping", "recovery_required"]
                        )
                    )
                )
            ).all()
            for value in values:
                current = Process.model_validate(value)
                if current.id not in self.active:
                    await recover_process(transaction, current)

    async def _execute(
        self,
        process: Process,
        operation: Operation,
        run: Run,
        attempt_id: str,
        argv: list[str],
        cwd: Path,
        timeout_seconds: float,
        stop: asyncio.Event,
        authorize: Callable[[], Awaitable[None]],
        finalize: Callable[[], Awaitable[dict[str, JsonValue]]] | None,
        executor: ProcessExecutor,
    ) -> Process:
        lease: OperationLease | None = None
        offsets = {"stdout": 0, "stderr": 0}
        decoders = {name: codecs.getincrementaldecoder("utf-8")("replace") for name in offsets}
        from zeekagent.modules.storage.api.task_constraints import scope_id
        from zeekagent.modules.storage.api.task_scope_admission import scope_lock

        admission = scope_lock(self.database, scope_id(run))
        admitting = False

        async def output(stream: StreamName, data: bytes, *, final: bool = False) -> None:
            text = decoders[stream].decode(data, final=final)
            if not data and not text:
                return
            async with self.database.transaction() as transaction:
                artifact_id = await output_artifact(
                    self.artifacts, data, process, stream, transaction
                )
                await process_event(
                    transaction,
                    process,
                    run,
                    attempt_id,
                    output={
                        "process_id": process.id,
                        "stream": stream,
                        "output_offset": offsets[stream],
                        "text": text,
                        "artifact_id": artifact_id,
                    },
                )
            offsets[stream] += len(data)

        async def started(pid: int) -> None:
            nonlocal admitting
            if admitting:
                admitting = False
                admission.release()
            async with self.database.transaction() as transaction:
                current = await get_process(transaction, process.id)
                current = await save_process(
                    transaction,
                    current,
                    status="stopping" if stop.is_set() else "running",
                    started_at=utc_now(),
                )
                await process_event(transaction, current, run, attempt_id)

        async def monitor() -> None:
            while not stop.is_set():
                await asyncio.sleep(0.1)
                try:
                    await authorize()
                except Exception:
                    stop.set()

        watcher: asyncio.Task[None] | None = None
        try:
            await admission.acquire()
            admitting = True
            await authorize()
            if stop.is_set():
                return await self._finish(
                    process.id,
                    run,
                    attempt_id,
                    {
                        "status": "failed",
                        "termination_reason": "cancelled",
                    },
                )
            lease = await self.operations.record_start(operation.id, operation.version)
            watcher = asyncio.create_task(monitor())
            result = await executor.run(
                argv,
                cwd,
                output,
                timeout_seconds=timeout_seconds,
                max_output_bytes=self.settings.max_output_bytes,
                stop=stop,
                started=started,
            )
            await output("stdout", b"", final=True)
            await output("stderr", b"", final=True)
            extra = await finalize() if finalize is not None else {}
            async with self.database.transaction() as transaction:
                stdout = await output_artifact(
                    self.artifacts, result.stdout, process, "stdout", transaction, complete=True
                )
                stderr = await output_artifact(
                    self.artifacts,
                    result.stderr,
                    process,
                    "stderr",
                    transaction,
                    complete=True,
                    launches=result.launches
                    if operation.normalized_action.get("tool") == "run_validation"
                    and operation.normalized_action.get("execution_scope") == "readonly_snapshot"
                    and result.exit_code == 0
                    and result.reason == "completed"
                    else (),
                )
            receipt: dict[str, JsonValue] = {
                "process_id": process.id,
                "exit_code": result.exit_code,
                "termination_reason": result.reason,
                "stdout_artifact_id": stdout,
                "stderr_artifact_id": stderr,
                **extra,
            }
            await self.operations.record_result(lease, "succeeded", receipt)
            observation = None
            if (
                isinstance(executor, DesktopBrowserExecutor)
                and executor.application
                and executor.application.entry_digest is not None
                and run.execution_limit
            ):
                observation = HyperBrowserObservation.model_validate(executor.application.receipt())
            return await self._finish(
                process.id,
                run,
                attempt_id,
                {
                    "status": "exited",
                    "exit_code": result.exit_code,
                    "termination_reason": result.reason,
                    "stdout_artifact_id": stdout,
                    "stderr_artifact_id": stderr,
                    **({"joint_browser": observation} if observation else {}),
                },
            )
        except BaseException:
            current_operation = await self.operations.get(operation.id)
            dispatched = lease is not None or current_operation.status in {"running", "unknown"}
            if dispatched:
                await self.operations.quarantine(operation.id)
            await self._finish(
                process.id,
                run,
                attempt_id,
                {
                    "status": "recovery_required" if dispatched else "failed",
                    "termination_reason": "unknown" if dispatched else "error",
                },
            )
            raise
        finally:
            if admitting:
                admission.release()
            if watcher is not None:
                watcher.cancel()
                await asyncio.gather(watcher, return_exceptions=True)

    async def _finish(
        self, identifier: str, run: Run, attempt_id: str, values: dict[str, Any]
    ) -> Process:
        async with self.database.transaction() as transaction:
            current = await get_process(transaction, identifier)
            if values.get("status") == "recovery_required":
                projected = await recover_process(
                    transaction, current, attempt_id=attempt_id, reviewed_failures_only=True
                )
                if projected.finished_at is not None and projected.status in {
                    "recovery_required",
                    "exited",
                    "failed",
                }:
                    return projected
            updated = await save_process(transaction, current, finished_at=utc_now(), **values)
            await process_event(transaction, updated, run, attempt_id)
            return updated
