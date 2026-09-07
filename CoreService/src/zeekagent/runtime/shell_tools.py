"""Prepare and review a concrete native command before admitting a managed process."""

import asyncio
import os
import shutil
from pathlib import Path
from typing import Any

from pydantic import JsonValue
from sqlalchemy import select

from zeekagent.application.approvals import ApprovalService
from zeekagent.application.file_mutations import FileMutationCall, mutated_paths
from zeekagent.application.file_snapshot_records import publish_snapshot
from zeekagent.application.process_records import require_idle_processes
from zeekagent.application.processes import ProcessService
from zeekagent.application.working_copies import owned_thread
from zeekagent.config import AppSettings
from zeekagent.configuration.model_selection import ModelResolver
from zeekagent.configuration.tool_permissions import tool_permissions
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.models import Limits
from zeekagent.domain.operations import ExecutionContext
from zeekagent.domain.processes import ShellInput
from zeekagent.domain.runs import Run, RunConfiguration
from zeekagent.domain.serialization import content_digest, new_id
from zeekagent.domain.tool_permissions import ToolPermissionSnapshot
from zeekagent.domain.working_copies import WorkingCopy, WorkingCopySettings
from zeekagent.integrations.file_reads import ReadOnlyFiles
from zeekagent.persistence.file_snapshots import SnapshotContentStore
from zeekagent.persistence.operation_tables import operations
from zeekagent.persistence.run_repository import run_record, run_row
from zeekagent.persistence.workspace_capture import StableCapture
from zeekagent.persistence.workspace_git import CaptureControl
from zeekagent.runtime.human_tools import review_operation
from zeekagent.runtime.policy import SteeringBoundary
from zeekagent.runtime.process_tools import process_summary


def shell_command(request: ShellInput) -> list[str]:
    choice = request.shell
    if choice == "default":
        choice = "powershell" if os.name == "nt" else "sh"
    candidates = {
        "powershell": ["pwsh", "powershell"],
        "cmd": ["cmd"],
        "bash": ["bash"],
        "sh": ["sh"],
    }
    executable = next((path for name in candidates[choice] if (path := shutil.which(name))), None)
    if executable is None:
        raise ServiceError(
            ErrorCode.DEPENDENCY_UNAVAILABLE, "The selected shell is not installed.", 503
        )
    if choice == "powershell":
        return [executable, "-NoLogo", "-NoProfile", "-NonInteractive", "-Command", request.command]
    if choice == "cmd":
        return [executable, "/d", "/s", "/c", request.command]
    return [executable, "-c", request.command]


class ShellTools:
    def __init__(
        self,
        service: ProcessService,
        settings: AppSettings,
        run: Run,
        configuration: RunConfiguration,
        invocation_id: str,
    ) -> None:
        self.service, self.settings, self.run, self.configuration = (
            service,
            settings,
            run,
            configuration,
        )
        self.resolver = ModelResolver(service.database, settings)
        self.frozen = ToolPermissionSnapshot.model_validate(configuration.tool_permissions)
        self.invocation_id = invocation_id

    async def authorize(self) -> None:
        user, workspace = await self.resolver.documents(self.configuration.workspace_id)
        live = tool_permissions(user, workspace)
        if (
            self.configuration.mode != "build"
            or self.configuration.execution_mode != "trusted_local"
        ):
            raise ServiceError(
                ErrorCode.PERMISSION_DENIED, "Native shell requires trusted Build execution.", 403
            )
        for limit in (*self.frozen.limits("frozen"), *live.limits("live")):
            if limit.permission != "full" or (
                limit.allowed_tools is not None and "run_shell" not in limit.allowed_tools
            ):
                raise ServiceError(
                    ErrorCode.PERMISSION_DENIED,
                    "Native shell exceeds the current tool or filesystem ceiling.",
                    403,
                )
        async with self.service.database.engine.connect() as connection:
            current = run_record(await run_row(connection, self.run.id))
        if current.status != "running" or current.generation != self.run.generation:
            raise ServiceError(
                ErrorCode.RUN_GENERATION_CONFLICT, "The command owner is no longer active.", 409
            )
        if current.pending_input_ids:
            raise SteeringBoundary()

    async def execute(
        self, args: dict[str, Any], copy: WorkingCopy, files: ReadOnlyFiles, call: FileMutationCall
    ) -> dict[str, JsonValue]:
        request = ShellInput.model_validate(args)
        if Path(copy.root_path) != files.root:
            raise ServiceError(
                ErrorCode.PERMISSION_DENIED, "The command copy binding changed.", 403
            )
        argv = await asyncio.to_thread(shell_command, request)
        cwd = await asyncio.to_thread(files.target, request.cwd)
        if not await asyncio.to_thread(cwd.is_dir):
            raise ServiceError(
                ErrorCode.INVALID_REQUEST, "The command working directory must exist.", 422
            )
        cwd_stat = await asyncio.to_thread(cwd.stat)

        async def authorize() -> None:
            await self.authorize()
            current = await asyncio.to_thread(lambda: files.target(request.cwd).stat())
            if (current.st_dev, current.st_ino) != (cwd_stat.st_dev, cwd_stat.st_ino):
                raise ServiceError(
                    ErrorCode.PERMISSION_DENIED, "The command directory was replaced.", 403
                )

        await self.authorize()
        async with self.service.database.engine.connect() as connection:
            await require_idle_processes(connection, copy.id)
            pending = await connection.scalar(
                select(operations.c.id)
                .where(
                    operations.c.snapshot_json["execution_context"]["working_copy_id"].as_string()
                    == copy.id,
                    operations.c.status.in_(["running", "unknown"]),
                )
                .limit(1)
            )
        if pending is not None:
            raise ServiceError(
                ErrorCode.OPERATION_RESULT_UNKNOWN,
                "Finish or reconcile the copy's current effect first.",
                409,
            )
        previous = await self.service.operations.find_run_operation(self.run.id, call.logical_key)
        request_digest = content_digest(
            {
                "arguments": request.model_dump(mode="json"),
                "argv": [str(item) for item in argv],
                "root": copy.root_path,
            }
        )
        if previous is not None:
            call.operation = previous
            if previous.normalized_action.get("request_digest") != request_digest:
                raise ServiceError(ErrorCode.DEPENDENCY_CONFLICT, "The saved command changed.", 409)
            if previous.status == "succeeded" and isinstance(previous.result, dict):
                return previous.result
            if previous.status != "not_started":
                raise ServiceError(
                    ErrorCode.OPERATION_RESULT_UNKNOWN,
                    "Reconcile the command before retrying.",
                    409,
                    details={"recovery_required": True},
                )
        _, project = await self.resolver.documents(copy.workspace_id)
        project_settings = WorkingCopySettings.model_validate(
            project.settings.get("working_copies", {})
        )
        store = SnapshotContentStore(self.service.artifacts.blobs)

        async def snapshot(identifier: str, operation_id: str) -> None:
            control = CaptureControl(self.settings.working_copies.prepare_timeout_seconds)
            capture = StableCapture(
                store,
                self.settings.working_copies,
                control,
                project_settings.exclude,
                include_empty_directories=True,
                force_include=await mutated_paths(self.service.database, copy.id),
            )
            tree = await owned_thread(
                lambda: capture.capture(
                    files.root,
                    {
                        "device": files.root_identity[0],
                        "inode": files.root_identity[1],
                    },
                    expected_git=copy.kind == "worktree",
                ),
                control,
            )
            manifest = await asyncio.to_thread(store.verify, tree.manifest)
            async with self.service.database.transaction() as transaction:
                await publish_snapshot(
                    transaction,
                    identifier=identifier,
                    workspace_id=copy.workspace_id,
                    session_id=self.run.session_id,
                    job_id=None,
                    reference=tree.manifest,
                    manifest=manifest,
                    captured_at=tree.captured_at,
                    owner_kind="operation",
                    owner_id=operation_id,
                    run_id=self.run.id,
                )

        if previous is None:
            before_id, after_id = new_id("snapshot"), new_id("snapshot")
            previous = await self.service.operations.register(
                call.logical_key,
                {
                    "tool": "run_shell",
                    "arguments": request.model_dump(mode="json"),
                    "argv": [str(item) for item in argv],
                    "request_digest": request_digest,
                    "before_snapshot_id": before_id,
                    "after_snapshot_id": after_id,
                },
                {"path": request.cwd, "root_path": copy.root_path},
                ExecutionContext(mode="trusted_local", working_copy_id=copy.id),
                run_id=self.run.id,
                generation=self.run.generation,
                invocation_id=self.invocation_id,
            )
            call.operation = previous
            await snapshot(before_id, previous.id)
        else:
            before_id = str(previous.normalized_action["before_snapshot_id"])
            after_id = str(previous.normalized_action["after_snapshot_id"])
        # Arbitrary host programs cannot be confined by path policy; this approval is one-off.
        await review_operation(ApprovalService(self.service.database), previous, high_risk=True)
        await self.authorize()
        await snapshot(before_id, previous.id)

        async def finalize() -> dict[str, JsonValue]:
            await snapshot(after_id, previous.id)
            return {"before_snapshot_id": before_id, "after_snapshot_id": after_id}

        timeout_seconds = (
            request.timeout_seconds
            or Limits.model_validate(self.configuration.limits).tool_timeout_seconds
        )
        process = await self.service.launch(
            previous,
            self.run,
            call.attempt_id,
            argv,
            cwd,
            timeout_seconds,
            authorize,
            finalize,
        )
        if not request.background:
            process = await self.service.wait(process.id)
        current = await self.service.operations.get(previous.id)
        call.operation = current
        return {**await process_summary(self.service, process), "process_id": process.id}
