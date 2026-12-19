"""Run foreground commands in disposable snapshots and publish exact owned outputs."""

import asyncio
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Any

from pydantic import JsonValue
from sqlalchemy import select
from sqlalchemy.dialects.sqlite import insert

from zeekagent.adapters.engines.langgraph.agent.internal.delivery.command_publication import (
    publish_command_changes,
)
from zeekagent.adapters.engines.langgraph.agent.internal.delivery.command_review import (
    review_scoped_command,
)
from zeekagent.adapters.engines.langgraph.agent.internal.delivery.command_snapshots import (
    stable_main_snapshot,
)
from zeekagent.adapters.engines.langgraph.agent.internal.tasks.task_file_policy import (
    authorize_task_tool,
    candidate_snapshot,
)
from zeekagent.adapters.engines.langgraph.agent.internal.tools.process_tools import process_summary
from zeekagent.adapters.engines.langgraph.agent.internal.tools.shell_tools import (
    saved_command_argv,
    shell_command,
)
from zeekagent.adapters.engines.langgraph.execution.api.file_mutations import FileMutationCall
from zeekagent.adapters.engines.langgraph.execution.api.working_copies import owned_thread
from zeekagent.adapters.engines.langgraph.verification.validation_failures import environment_digest
from zeekagent.adapters.engines.langgraph.verification.validation_tools import ValidationTools
from zeekagent.adapters.engines.runtime.execution.api.task_read_view import TaskReadView
from zeekagent.adapters.filesystem.api.command_capture import capture_command_output
from zeekagent.adapters.filesystem.api.file_reads import ReadOnlyFiles
from zeekagent.adapters.filesystem.api.workspace_git import CaptureControl
from zeekagent.adapters.processes.api.workspace_process import WorkspaceExecutor
from zeekagent.adapters.storage.api.conversation_tables import workspaces
from zeekagent.adapters.storage.api.file_snapshot_records import publish_snapshot
from zeekagent.adapters.storage.api.operation_tables import retention_pins
from zeekagent.adapters.storage.api.working_copy_tables import file_snapshots
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.file_snapshots import SnapshotBlob
from zeekagent.domain.models import Limits
from zeekagent.domain.operation_receipts import process_receipt
from zeekagent.domain.operations import ExecutionContext, Operation
from zeekagent.domain.processes import ScopedShellInput
from zeekagent.domain.serialization import content_digest, new_id
from zeekagent.domain.working_copies import WorkingCopy

if TYPE_CHECKING:
    from zeekagent.adapters.engines.langgraph.agent.internal.tools.file_tools import (
        FileToolMiddleware,
    )


class ScopedCommandTools:
    def __init__(self, tools: "FileToolMiddleware") -> None:
        self.tools = tools
        self.service = tools.processes

    async def authorize(self, arguments: dict[str, Any], *, admitted_effect: bool = False) -> None:
        from zeekagent.adapters.engines.langgraph.agent.internal.tasks.task_scope_guard import (
            guard_effect,
        )

        await guard_effect(self.tools, "run_shell", arguments)
        await self.tools.shell.authorize(scope="workspace", task_snapshot=True)
        await authorize_task_tool(
            self.tools, "run_shell", arguments, admitted_effect=admitted_effect
        )

    async def execute(
        self, args: dict[str, Any], copy: WorkingCopy, files: ReadOnlyFiles, call: FileMutationCall
    ) -> dict[str, JsonValue]:
        request = ScopedShellInput.model_validate(args)
        assert request.write_paths is not None
        write_paths = request.write_paths
        tools = self.tools
        if (
            sys.platform != "win32"
            or tools.configuration.execution_mode != "trusted_local"
            or not tools.configuration.task_scope_required
        ):
            raise ServiceError(
                ErrorCode.DEPENDENCY_UNAVAILABLE,
                "Scoped commands require a build strategy and Windows native isolation. "
                "No command was started; host execution is not a fallback.",
                503,
            )
        if Path(copy.root_path) != files.root:
            raise ServiceError(ErrorCode.PERMISSION_DENIED, "The command copy changed.", 403)
        relative = Path(request.cwd)
        if relative.is_absolute() or relative.drive or ".." in relative.parts:
            raise ServiceError(
                ErrorCode.PERMISSION_DENIED,
                "Scoped command cwd must stay inside its snapshot.",
                403,
            )
        arguments = request.model_dump(mode="json")
        timeout = (
            request.timeout_seconds
            or Limits.model_validate(tools.configuration.limits).tool_timeout_seconds
        )
        # Request identity excludes ephemeral paths and runtime discovery on receipt replay.
        digest = content_digest(
            {"arguments": arguments, "root": copy.root_path, "timeout": timeout}
        )
        operation = await self.service.operations.find_run_operation(tools.run.id, call.logical_key)
        if operation is not None:
            call.operation = operation
            if operation.normalized_action.get("request_digest") != digest or (
                operation.run_id,
                operation.generation,
                operation.invocation_id,
            ) != (tools.run.id, tools.run.generation, tools.observer.invocation_id):
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT, "The scoped command changed.", 409
                )
            if operation.status == "succeeded":
                await self.authorize(arguments, admitted_effect=True)
                return await self.result(operation, call, copy, arguments)
            if operation.status != "not_started":
                raise ServiceError(
                    ErrorCode.OPERATION_RESULT_UNKNOWN,
                    "Reconcile the command before retrying; it will not be replayed.",
                    409,
                    details={"recovery_required": True, "operation_id": operation.id},
                )
            snapshot = await ValidationTools(tools).saved_snapshot(operation)
        else:
            async with tools.file_lock:
                await self.authorize(arguments)
                partial = await stable_main_snapshot(
                    tools, include_paths=write_paths, integrated_when_settled=True
                )
                snapshot = (
                    partial
                    if partial is not None
                    else await candidate_snapshot(tools, include_paths=write_paths, lock_held=True)
                )
        await self.authorize(arguments)
        if operation is None:
            from zeekagent.security.command_inputs import check_command_inputs

            check_command_inputs(snapshot, request)
        control = CaptureControl(tools.settings.working_copies.prepare_timeout_seconds)
        view = await owned_thread(
            lambda: TaskReadView(files, snapshot["store"], snapshot["manifest"], [], control),
            control,
        )
        try:
            cwd = view.files.target(request.cwd)
            if not cwd.is_dir():
                raise ServiceError(ErrorCode.INVALID_REQUEST, "The command cwd must exist.", 422)
            denied = {files.root}
            async with self.service.database.engine.connect() as connection:
                original = await connection.scalar(
                    select(workspaces.c.canonical_root).where(workspaces.c.id == copy.workspace_id)
                )
            if original:
                denied.add(Path(original))
            executor = WorkspaceExecutor(
                view.files.root,
                tools.settings.data_dir,
                read_only=False,
                snapshot=True,
                denied_paths=tuple(denied),
            )
            if operation is not None:
                argv = saved_command_argv(operation, arguments)
            else:
                argv = await asyncio.to_thread(shell_command, request)
            try:
                if operation is None and request.command is not None:
                    argv = await executor.prepare_shell(argv, cwd, timeout_seconds=timeout)
                else:
                    await executor.preflight(argv, cwd, timeout_seconds=timeout)
            except OSError as error:
                raise ServiceError(
                    ErrorCode.DEPENDENCY_UNAVAILABLE,
                    "Scoped command isolation is unavailable. No command was started. "
                    + str(error),
                    503,
                ) from error
            if operation is None:
                operation = await self.service.operations.register(
                    call.logical_key,
                    {
                        "tool": "run_shell",
                        "environment_digest": await asyncio.to_thread(environment_digest, argv),
                        "arguments": arguments,
                        "argv": [str(value) for value in argv],
                        "request_digest": digest,
                        "execution_scope": "command_snapshot",
                        "write_paths": [str(path) for path in write_paths],
                        "before_snapshot_id": snapshot["snapshot_id"],
                        "after_snapshot_id": new_id("snapshot"),
                        "snapshot_digest": snapshot["digest"],
                        "capture_config_digest": snapshot["capture_config_digest"],
                        "integrated_input": snapshot.get("integrated", True),
                        "excluded_task_ids": snapshot.get("excluded_task_ids", []),
                    },
                    {"path": request.cwd, "root_path": copy.root_path},
                    ExecutionContext(mode="trusted_local", working_copy_id=copy.id),
                    run_id=tools.run.id,
                    generation=tools.run.generation,
                    invocation_id=tools.observer.invocation_id,
                )
                call.operation = operation
                async with self.service.database.transaction() as transaction:
                    await transaction.connection.execute(
                        insert(retention_pins)
                        .values(
                            target_kind="snapshot",
                            target_id=snapshot["snapshot_id"],
                            owner_kind="operation",
                            owner_id=operation.id,
                            reason="Scoped command input",
                        )
                        .on_conflict_do_nothing()
                    )

            async def authorize() -> None:
                await self.authorize(arguments, admitted_effect=True)

            async def finalize() -> dict[str, JsonValue]:
                assert operation is not None
                return await self.capture_output(operation, view, snapshot, copy)

            await review_scoped_command(tools, operation)
            await self.authorize(arguments)
            process = await self.service.launch(
                operation,
                tools.run,
                call.attempt_id,
                argv,
                cwd,
                timeout,
                authorize,
                finalize,
                executor=executor,
            )
            await self.service.wait(process.id)
            operation = await self.service.operations.get(operation.id)
            call.operation = operation
            if operation.status != "succeeded":
                raise ServiceError(
                    ErrorCode.OPERATION_RESULT_UNKNOWN,
                    "The command has no confirmed receipt.",
                    409,
                    details={"recovery_required": True, "operation_id": operation.id},
                )
            return await self.result(operation, call, copy, arguments)
        finally:
            # ProcessService.wait drains cancellation before the private workspace is removed.
            await asyncio.to_thread(view.close)

    async def capture_output(
        self,
        operation: Operation,
        view: TaskReadView,
        before: dict[str, Any],
        copy: WorkingCopy,
    ) -> dict[str, JsonValue]:
        control = CaptureControl(self.tools.settings.working_copies.prepare_timeout_seconds)
        tree = await owned_thread(
            lambda: capture_command_output(
                before["store"], self.tools.settings.working_copies, control, view.files
            ),
            control,
        )
        manifest = await asyncio.to_thread(before["store"].verify, tree.manifest)
        async with self.service.database.transaction() as transaction:
            await publish_snapshot(
                transaction,
                identifier=str(operation.normalized_action["after_snapshot_id"]),
                workspace_id=copy.workspace_id,
                session_id=self.tools.run.session_id,
                job_id=None,
                reference=tree.manifest,
                manifest=manifest,
                captured_at=tree.captured_at,
                owner_kind="operation",
                owner_id=operation.id,
                run_id=self.tools.run.id,
            )
        return {
            "before_snapshot_id": operation.normalized_action["before_snapshot_id"],
            "after_snapshot_id": operation.normalized_action["after_snapshot_id"],
        }

    async def result(
        self,
        operation: Operation,
        call: FileMutationCall,
        copy: WorkingCopy,
        arguments: dict[str, Any],
    ) -> dict[str, JsonValue]:
        process = await self.service.for_operation(operation.id)
        receipt = process_receipt(operation.result, process, operation)
        for stage in ("before", "after"):
            if (
                receipt.get(f"{stage}_snapshot_id")
                != operation.normalized_action[f"{stage}_snapshot_id"]
            ):
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT, "The command receipt changed.", 409
                )
        published: dict[str, JsonValue] = {"published_paths": []}
        if (
            arguments["write_paths"]
            and process.exit_code == 0
            and process.termination_reason == "completed"
        ):
            before = await ValidationTools(self.tools).saved_snapshot(operation)
            async with self.service.database.engine.connect() as connection:
                saved = await connection.scalar(
                    select(file_snapshots.c.snapshot_json).where(
                        file_snapshots.c.id == operation.normalized_action["after_snapshot_id"],
                        file_snapshots.c.workspace_id == copy.workspace_id,
                    )
                )
            if saved is None:
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT, "The command output is missing.", 409
                )
            reference = SnapshotBlob.model_validate(saved["manifest"])
            after = {
                "snapshot_id": operation.normalized_action["after_snapshot_id"],
                "digest": reference.digest,
                "store": before["store"],
                "manifest": await asyncio.to_thread(before["store"].verify, reference),
            }
            published = await publish_command_changes(
                self.tools,
                call,
                copy,
                operation,
                before,
                after,
                arguments["write_paths"],
                lambda: self.authorize(arguments, admitted_effect=True),
            )
        return {
            **await process_summary(self.service, process),
            "process_id": process.id,
            "execution_scope": "command_snapshot",
            "input_snapshot_id": operation.normalized_action["before_snapshot_id"],
            "input_snapshot_digest": operation.normalized_action["snapshot_digest"],
            "integrated_input": operation.normalized_action["integrated_input"],
            "excluded_task_ids": operation.normalized_action["excluded_task_ids"],
            **published,
        }
