"""Execute verification against immutable inputs with scratch-only command effects."""

import asyncio
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Annotated, Any

from pydantic import Field, JsonValue
from sqlalchemy import select

from zeekagent.application.file_mutations import FileMutationCall
from zeekagent.application.working_copies import owned_thread
from zeekagent.configuration.session_permissions import current_permissions
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.file_snapshots import SnapshotBlob
from zeekagent.domain.models import Limits
from zeekagent.domain.operation_receipts import process_receipt
from zeekagent.domain.operations import ExecutionContext, Operation
from zeekagent.domain.processes import CommandInput, ShellInput
from zeekagent.domain.serialization import content_digest
from zeekagent.domain.working_copies import WorkingCopy
from zeekagent.integrations.file_reads import ReadOnlyFiles
from zeekagent.integrations.workspace_process import WorkspaceExecutor
from zeekagent.persistence.conversation_tables import workspaces
from zeekagent.persistence.run_repository import run_record, run_row
from zeekagent.persistence.working_copy_tables import file_snapshots
from zeekagent.persistence.workspace_git import CaptureControl
from zeekagent.runtime.pipeline_snapshots import PipelineSnapshots
from zeekagent.runtime.policy import SteeringBoundary
from zeekagent.runtime.process_tools import process_summary
from zeekagent.runtime.shell_tools import saved_command_argv, shell_command
from zeekagent.runtime.task_file_policy import authorize_task_tool, candidate_snapshot
from zeekagent.runtime.task_read_view import TaskReadView
from zeekagent.runtime.validation_failures import blocked_commands, environment_digest, unavailable

if TYPE_CHECKING:
    from zeekagent.runtime.file_tools import FileToolMiddleware

VALIDATION_DESCRIPTION = (
    "Run a verification command on a fixed read-only snapshot with no network or live workspace "
    "access. Only private scratch is writable; use ZEEK_VALIDATION_SCRATCH for caches and outputs. "
    "Commands are foreground and return real process and snapshot receipts. Unsupported isolation "
    "fails without host fallback. Test files must already exist in your assigned input snapshot."
    " Prefer program and argv for direct test runners; shell scripts undergo startup preflight."
)


class ValidationInput(CommandInput):
    timeout_seconds: Annotated[int, Field(strict=True, ge=1, le=600)] | None = None


class ValidationTools:
    def __init__(self, tools: "FileToolMiddleware") -> None:
        self.tools = tools
        self.service = tools.processes

    async def authorize(self, arguments: dict[str, Any]) -> None:
        tools = self.tools
        if tools.configuration.collaboration_mode == "none":
            raise ServiceError(
                ErrorCode.PERMISSION_DENIED, "Validation requires a supported build strategy.", 403
            )
        live = await current_permissions(
            tools.resolver,
            tools.run.session_id,
        )
        live.agent = await tools.agent_policy.current_limit("run_validation")
        for limit in (*tools.frozen.limits("frozen"), *live.limits("live")):
            if limit.allowed_tools is not None and "run_validation" not in limit.allowed_tools:
                raise ServiceError(
                    ErrorCode.PERMISSION_DENIED,
                    f"Read-only validation is excluded by {limit.source}.",
                    403,
                )
        await authorize_task_tool(tools, "run_validation", arguments)
        async with self.service.database.engine.connect() as connection:
            current = run_record(await run_row(connection, tools.run.id))
        if current.status != "running" or current.generation != tools.run.generation:
            raise ServiceError(
                ErrorCode.RUN_GENERATION_CONFLICT, "The validation owner is no longer active.", 409
            )
        if current.pending_input_ids:
            raise SteeringBoundary()

    async def execute(
        self, args: dict[str, Any], copy: WorkingCopy, files: ReadOnlyFiles, call: FileMutationCall
    ) -> dict[str, JsonValue]:
        request = ValidationInput.model_validate(args)
        tools = self.tools
        if sys.platform != "win32" or tools.configuration.execution_mode != "trusted_local":
            raise ServiceError(
                ErrorCode.DEPENDENCY_UNAVAILABLE,
                "Read-only validation currently requires the Windows native isolation backend. "
                "No command was started; host execution is not a fallback.",
                503,
            )
        if Path(copy.root_path) != files.root:
            raise ServiceError(ErrorCode.PERMISSION_DENIED, "The validation copy changed.", 403)
        relative_cwd = Path(request.cwd)
        if relative_cwd.is_absolute() or relative_cwd.drive or ".." in relative_cwd.parts:
            raise ServiceError(
                ErrorCode.PERMISSION_DENIED, "Validation cwd must stay inside its snapshot.", 403
            )
        arguments = request.model_dump(mode="json")
        await self.authorize(arguments)
        timeout = (
            request.timeout_seconds
            or Limits.model_validate(tools.configuration.limits).tool_timeout_seconds
        )
        previous = await self.service.operations.find_run_operation(tools.run.id, call.logical_key)
        argv = (
            saved_command_argv(previous, arguments)
            if previous is not None
            else await asyncio.to_thread(shell_command, ShellInput.model_validate(arguments))
        )

        def digest() -> str:
            return content_digest(
                {
                    "arguments": arguments,
                    "argv": [str(item) for item in argv],
                    "root": copy.root_path,
                    "timeout_seconds": timeout,
                    "scope": "readonly_snapshot",
                }
            )

        if previous is not None:
            call.operation = previous
            if previous.normalized_action.get("request_digest") != digest():
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT, "The saved validation command changed.", 409
                )
            if previous.status == "succeeded":
                return await self.result(previous)
            if previous.status != "not_started":
                raise ServiceError(
                    ErrorCode.OPERATION_RESULT_UNKNOWN,
                    "Reconcile validation before retrying; the command will not be replayed.",
                    409,
                    details={"recovery_required": True, "operation_id": previous.id},
                )
            snapshot = await self.saved_snapshot(previous)
        else:
            snapshot = await candidate_snapshot(tools)
        environment = await asyncio.to_thread(environment_digest, argv)
        for blocker in await blocked_commands(tools, None):
            if (
                blocker["arguments"] == arguments
                and blocker["snapshot_digest"] == snapshot["digest"]
                and blocker["environment_digest"] == environment
            ):
                raise unavailable(
                    arguments,
                    {**snapshot, "capture_config_digest": blocker["capture_config_digest"]},
                    blocker["reason"],
                    environment,
                )
        control = CaptureControl(tools.settings.working_copies.prepare_timeout_seconds)
        view = await owned_thread(
            lambda: TaskReadView(files, snapshot["store"], snapshot["manifest"], [], control),
            control,
        )
        try:
            cwd = view.files.target(request.cwd)
            if not cwd.is_dir():
                raise ServiceError(
                    ErrorCode.INVALID_REQUEST, "The validation working directory must exist.", 422
                )
            denied_paths = {files.root}
            async with self.service.database.engine.connect() as connection:
                original_root = await connection.scalar(
                    select(workspaces.c.canonical_root).where(workspaces.c.id == copy.workspace_id)
                )
            if original_root:
                denied_paths.add(Path(original_root))
            executor = WorkspaceExecutor(
                view.files.root,
                tools.settings.data_dir,
                read_only=True,
                denied_paths=tuple(denied_paths),
            )
            try:
                if previous is None and request.command is not None:
                    argv = await executor.prepare_shell(argv, cwd, timeout_seconds=timeout)
                else:
                    await executor.preflight(argv, cwd, timeout_seconds=timeout)
            except OSError as error:
                _, policy_digest = await PipelineSnapshots(tools).capture_configuration(
                    copy.workspace_id
                )
                raise unavailable(
                    arguments,
                    {**snapshot, "capture_config_digest": policy_digest},
                    str(error),
                    environment,
                ) from error
            if previous is None:
                verification_capture_digest = snapshot["capture_config_digest"]
                if tools.configuration.delegation_task_id is not None:
                    _, verification_capture_digest = await PipelineSnapshots(
                        tools
                    ).capture_configuration(copy.workspace_id)
                previous = await self.service.operations.register(
                    call.logical_key,
                    {
                        "tool": "run_validation",
                        "arguments": arguments,
                        "argv": [str(item) for item in argv],
                        "request_digest": digest(),
                        "execution_scope": "readonly_snapshot",
                        "before_snapshot_id": snapshot["snapshot_id"],
                        "after_snapshot_id": snapshot["snapshot_id"],
                        "snapshot_digest": snapshot["digest"],
                        "capture_config_digest": snapshot["capture_config_digest"],
                        "verification_capture_config_digest": verification_capture_digest,
                        **(
                            {
                                "delegation_task_id": tools.configuration.delegation_task_id,
                                "delegation_epoch": tools.configuration.delegation_epoch,
                            }
                            if tools.configuration.delegation_task_id is not None
                            else {}
                        ),
                    },
                    {"path": request.cwd, "root_path": copy.root_path},
                    ExecutionContext(mode="trusted_local", working_copy_id=copy.id),
                    run_id=tools.run.id,
                    generation=tools.run.generation,
                    invocation_id=tools.observer.invocation_id,
                )
                call.operation = previous

            async def authorize() -> None:
                await self.authorize(arguments)

            async def finalize() -> dict[str, JsonValue]:
                return {
                    "before_snapshot_id": snapshot["snapshot_id"],
                    "after_snapshot_id": snapshot["snapshot_id"],
                }

            process = await self.service.launch(
                previous,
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
            previous = await self.service.operations.get(previous.id)
            call.operation = previous
            if previous.status != "succeeded":
                raise ServiceError(
                    ErrorCode.OPERATION_RESULT_UNKNOWN,
                    "Validation has no confirmed receipt.",
                    409,
                    details={"recovery_required": True, "operation_id": previous.id},
                )
            return await self.result(previous)
        finally:
            # ProcessService.wait drains cancellation before releasing immutable input files.
            await asyncio.to_thread(view.close)

    async def saved_snapshot(self, operation: Operation) -> dict[str, Any]:
        tools = self.tools
        async with self.service.database.engine.connect() as connection:
            saved = await connection.scalar(
                select(file_snapshots.c.snapshot_json).where(
                    file_snapshots.c.id == operation.normalized_action["before_snapshot_id"],
                    file_snapshots.c.workspace_id == tools.configuration.workspace_id,
                )
            )
        if saved is None or saved["manifest"]["digest"] != operation.normalized_action.get(
            "snapshot_digest"
        ):
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT, "The fixed validation snapshot is unavailable.", 409
            )
        if tools.mutations is None:
            raise ServiceError(ErrorCode.DEPENDENCY_CONFLICT, "The copy is not prepared.", 409)
        store = tools.mutations.writes.store
        manifest = await asyncio.to_thread(
            store.verify, SnapshotBlob.model_validate(saved["manifest"])
        )
        return {
            "snapshot_id": operation.normalized_action["before_snapshot_id"],
            "digest": operation.normalized_action["snapshot_digest"],
            "capture_config_digest": operation.normalized_action["capture_config_digest"],
            "store": store,
            "manifest": manifest,
        }

    async def result(self, operation: Operation) -> dict[str, JsonValue]:
        process = await self.service.for_operation(operation.id)
        receipt = process_receipt(operation.result, process, operation)
        snapshot_id = operation.normalized_action["before_snapshot_id"]
        if (
            receipt.get("before_snapshot_id") != snapshot_id
            or receipt.get("after_snapshot_id") != snapshot_id
        ):
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT,
                "The validation receipt does not identify its fixed input snapshot.",
                409,
            )
        return {
            **await process_summary(self.service, process),
            "process_id": process.id,
            "validation_snapshot_id": snapshot_id,
            "validation_snapshot_digest": operation.normalized_action["snapshot_digest"],
            "execution_scope": "readonly_snapshot",
        }
