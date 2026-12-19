"""Prepare and review a concrete native command before admitting a managed process."""

import asyncio
import hashlib
import os
import shutil
from pathlib import Path
from typing import Any

from pydantic import JsonValue
from sqlalchemy import select

from zeekagent.adapters.engines.langgraph.agent.internal.tools.process_tools import process_summary
from zeekagent.adapters.engines.langgraph.agent.internal.tools.shell_access import (
    shell_access_error,
)
from zeekagent.adapters.engines.langgraph.execution.api.agent_policy import AgentPolicy
from zeekagent.adapters.engines.langgraph.execution.api.approvals import ApprovalService
from zeekagent.adapters.engines.langgraph.execution.api.file_mutations import (
    FileMutationCall,
    mutated_paths,
)
from zeekagent.adapters.engines.langgraph.execution.api.human_tools import review_operation
from zeekagent.adapters.engines.langgraph.execution.api.policy import SteeringBoundary
from zeekagent.adapters.engines.langgraph.execution.api.processes import ProcessService
from zeekagent.adapters.engines.langgraph.execution.api.session_permissions import (
    current_permissions,
)
from zeekagent.adapters.engines.langgraph.execution.api.working_copies import owned_thread
from zeekagent.adapters.engines.langgraph.verification.validation_failures import environment_digest
from zeekagent.adapters.engines.runtime.execution.api.approval_editing import editable_review
from zeekagent.adapters.engines.runtime.execution.api.model_selection import ModelResolver
from zeekagent.adapters.engines.runtime.execution.api.runtime import overlay
from zeekagent.adapters.filesystem.api.file_reads import ReadOnlyFiles
from zeekagent.adapters.filesystem.api.workspace_capture import StableCapture
from zeekagent.adapters.filesystem.api.workspace_git import CaptureControl
from zeekagent.adapters.processes.api.container_engine import probe_image, service_label
from zeekagent.adapters.processes.api.container_process import (
    ContainerExecutor,
    joined_thread,
)
from zeekagent.adapters.processes.api.native_process import guard_interpreter
from zeekagent.adapters.processes.api.shell_runtime import ShellRuntimeUnavailable
from zeekagent.adapters.processes.api.workspace_process import WorkspaceExecutor
from zeekagent.adapters.storage.api.approval_tables import approvals
from zeekagent.adapters.storage.api.file_snapshot_records import publish_snapshot
from zeekagent.adapters.storage.api.file_snapshots import SnapshotContentStore
from zeekagent.adapters.storage.api.operation_tables import operations
from zeekagent.adapters.storage.api.process_records import require_idle_processes
from zeekagent.adapters.storage.api.run_repository import run_record, run_row
from zeekagent.config import AppSettings
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.models import Limits
from zeekagent.domain.operation_receipts import process_receipt
from zeekagent.domain.operations import ExecutionContext, Operation
from zeekagent.domain.processes import NetworkShellInput, ScopedShellInput, ShellInput
from zeekagent.domain.runs import Run, RunConfiguration
from zeekagent.domain.sandbox import SandboxSettings
from zeekagent.domain.serialization import content_digest, new_id
from zeekagent.domain.tool_permissions import ToolPermissionSnapshot
from zeekagent.domain.working_copies import WorkingCopy, WorkingCopySettings
from zeekagent.security.shell_scope import CommandScope, command_scope


def shell_command(request: ShellInput) -> list[str]:
    if request.program is not None:
        executable = (
            guard_interpreter()
            if os.name == "nt" and request.program.casefold() in {"python", "python3"}
            else shutil.which(request.program)
        )
        if executable is None:
            raise ServiceError(
                ErrorCode.DEPENDENCY_UNAVAILABLE,
                "The requested executable could not be resolved. program requires an executable, "
                "not a shell alias or cmdlet. Prefer the advertised file tools for listings and "
                "reads, or use command for shell syntax. No process was started; do not install "
                "software or switch execution boundaries to bypass this error.",
                503,
            )
        return [executable, *request.argv]
    assert request.command is not None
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


def container_command(request: ShellInput) -> list[str]:
    if request.program is not None:
        return [request.program, *request.argv]
    if request.shell not in {"default", "sh", "bash"}:
        raise ServiceError(
            ErrorCode.INVALID_REQUEST, "Select sh or bash for the Linux container.", 422
        )
    assert request.command is not None
    return ["/bin/bash" if request.shell == "bash" else "/bin/sh", "-c", request.command]


def saved_command_argv(previous: Operation, arguments: dict[str, JsonValue]) -> list[str]:
    saved = previous.normalized_action
    argv = saved.get("argv")
    if (
        saved.get("arguments") != arguments
        or not isinstance(argv, list)
        or not argv
        or any(not isinstance(item, str) for item in argv)
    ):
        raise ServiceError(ErrorCode.DEPENDENCY_CONFLICT, "The saved command changed.", 409)
    return [str(item) for item in argv]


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
        self.agent_policy = AgentPolicy(service.database, settings, configuration)

    async def authorize(
        self,
        *,
        scope: CommandScope | None = None,
        escalated: bool = False,
        task_snapshot: bool = False,
    ) -> ToolPermissionSnapshot:
        from zeekagent.adapters.storage.api.task_constraints import read_scope, scope_id
        from zeekagent.adapters.storage.api.task_scope_admission import TaskScopeDenied

        async with self.service.database.engine.connect() as connection:
            constraint = await read_scope(connection, scope_id(self.run))
        if constraint is not None and (
            constraint.pending or (constraint.restrictions and not task_snapshot)
        ):
            raise TaskScopeDenied(
                "Task scope prevents unconfined command execution; use an isolated snapshot.",
                constraint,
            )
        user, workspace = await self.resolver.documents(self.configuration.workspace_id)
        live = await current_permissions(
            self.resolver,
            self.run.session_id,
            self.run.id,
        )
        live.agent = await self.agent_policy.current_limit("run_shell")
        isolated = self.configuration.execution_mode == "isolated"
        if error := shell_access_error(
            self.configuration, (*self.frozen.limits("frozen"), *live.limits("live"))
        ):
            raise error
        if scope == "native" and command_scope(self.frozen, live, escalated=escalated)[0] != scope:
            raise ServiceError(
                ErrorCode.PERMISSION_DENIED,
                "Command permissions changed before dispatch; prepare a new scoped command.",
                403,
            )
        if isolated:
            current_settings = SandboxSettings.model_validate(
                overlay(self.settings.sandbox, user.settings.get("sandbox", {}))
            )
            frozen_settings = SandboxSettings.model_validate(self.configuration.sandbox)
            if not current_settings.enabled or current_settings != frozen_settings:
                raise ServiceError(
                    ErrorCode.PERMISSION_DENIED,
                    "The sandbox configuration changed or was disabled.",
                    403,
                )
        async with self.service.database.engine.connect() as connection:
            current = run_record(await run_row(connection, self.run.id))
        if current.status != "running" or current.generation != self.run.generation:
            raise ServiceError(
                ErrorCode.RUN_GENERATION_CONFLICT, "The command owner is no longer active.", 409
            )
        if current.pending_input_ids and not self.configuration.inline_workflow_guidance:
            from zeekagent.adapters.storage.api.workflow_activity import inline_guidance_enabled

            if not await inline_guidance_enabled(
                self.service.database, current, self.configuration
            ):
                raise SteeringBoundary()
        return live

    async def execute(
        self, args: dict[str, Any], copy: WorkingCopy, files: ReadOnlyFiles, call: FileMutationCall
    ) -> dict[str, JsonValue]:
        request = ScopedShellInput.model_validate(args)
        targets = request.network_targets if isinstance(request, NetworkShellInput) else []
        if Path(copy.root_path) != files.root:
            raise ServiceError(
                ErrorCode.PERMISSION_DENIED, "The command copy binding changed.", 403
            )
        isolated = self.configuration.execution_mode == "isolated"
        if targets and not isolated:
            raise ServiceError(
                ErrorCode.INVALID_REQUEST,
                "Network target enforcement requires isolated execution.",
                422,
            )
        sandbox = SandboxSettings.model_validate(self.configuration.sandbox)
        scoped = not isolated
        requested_cwd = Path(request.cwd)
        resolved_cwd = await asyncio.to_thread(
            lambda: (
                requested_cwd if requested_cwd.is_absolute() else files.root / requested_cwd
            ).resolve(strict=True)
        )
        outside_cwd = not resolved_cwd.is_relative_to(files.root)
        escalated = scoped and (
            outside_cwd
            or (
                isinstance(request, ScopedShellInput)
                and request.sandbox_permissions == "require_escalated"
            )
        )
        if (
            isolated
            and isinstance(request, ScopedShellInput)
            and (request.sandbox_permissions == "require_escalated")
        ):
            raise ServiceError(
                ErrorCode.PERMISSION_DENIED,
                "This run is isolated; host execution requires a separate authorized run.",
                403,
            )
        bound_cwd = (
            resolved_cwd.relative_to(files.root).as_posix()
            if scoped and not outside_cwd
            else request.cwd
        )
        cwd = resolved_cwd if escalated else await asyncio.to_thread(files.target, bound_cwd)
        if not await asyncio.to_thread(cwd.is_dir):
            raise ServiceError(
                ErrorCode.INVALID_REQUEST, "The command working directory must exist.", 422
            )
        cwd_stat = await asyncio.to_thread(cwd.stat)
        live = await self.authorize()
        scope, scope_review = (
            command_scope(self.frozen, live, escalated=escalated) if scoped else (None, False)
        )
        workspace_native = scope == "workspace"
        timeout_seconds = (
            request.timeout_seconds
            or Limits.model_validate(self.configuration.limits).tool_timeout_seconds
        )
        workspace_executor = (
            WorkspaceExecutor(files.root, self.settings.data_dir) if workspace_native else None
        )

        async def authorize() -> None:
            await self.authorize(scope=scope, escalated=escalated)
            current = await asyncio.to_thread(
                lambda: (resolved_cwd if escalated else files.target(bound_cwd)).stat()
            )
            if (current.st_dev, current.st_ino) != (cwd_stat.st_dev, cwd_stat.st_ino):
                raise ServiceError(
                    ErrorCode.PERMISSION_DENIED, "The command directory was replaced.", 403
                )

        await authorize()
        previous = await self.service.operations.find_run_operation(self.run.id, call.logical_key)
        arguments = request.model_dump(mode="json")
        if previous is not None:
            argv = saved_command_argv(previous, arguments)
        elif isolated:
            argv = container_command(request)
        else:
            argv = await asyncio.to_thread(shell_command, request)

        async def prepare_workspace_command(*, select_runtime: bool) -> list[str]:
            assert workspace_executor is not None
            try:
                if select_runtime and request.command is not None:
                    return await workspace_executor.prepare_shell(
                        argv, cwd, timeout_seconds=timeout_seconds
                    )
                await workspace_executor.preflight(argv, cwd, timeout_seconds=timeout_seconds)
                return argv
            except ShellRuntimeUnavailable as error:
                raise ServiceError(
                    ErrorCode.DEPENDENCY_UNAVAILABLE, "No command was started. " + str(error), 503
                ) from error
            except OSError as error:
                raise ServiceError(
                    ErrorCode.DEPENDENCY_UNAVAILABLE,
                    "The workspace command boundary is unavailable. No command was started. "
                    "If host execution is necessary, request sandbox_permissions=require_escalated "
                    "with the exact command and justification for user approval. " + str(error),
                    503,
                ) from error

        if previous is None and workspace_executor is not None:
            argv = await prepare_workspace_command(select_runtime=True)
        request_digest = content_digest(
            {
                "arguments": request.model_dump(mode="json"),
                "argv": [str(item) for item in argv],
                "root": copy.root_path,
                **(
                    {
                        "cwd": str(cwd),
                        "cwd_identity": [cwd_stat.st_dev, cwd_stat.st_ino],
                        "scope": scope,
                        "review_required": scope_review,
                    }
                    if scoped
                    else {}
                ),
                **({"sandbox": self.configuration.sandbox} if isolated else {}),
            }
        )
        if previous is not None:
            call.operation = previous
            if previous.normalized_action.get("request_digest") != request_digest:
                raise ServiceError(ErrorCode.DEPENDENCY_CONFLICT, "The saved command changed.", 409)
            if previous.status == "succeeded":
                process = await self.service.for_operation(previous.id)
                process_receipt(previous.result, process, previous)
                return {**await process_summary(self.service, process), "process_id": process.id}
            if previous.status != "not_started":
                raise ServiceError(
                    ErrorCode.OPERATION_RESULT_UNKNOWN,
                    "Reconcile the command before retrying.",
                    409,
                    details={"recovery_required": True},
                )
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
        if previous is not None and workspace_executor is not None:
            await prepare_workspace_command(select_runtime=False)
        if isolated:
            await joined_thread(probe_image, sandbox)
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
                    repository=tree.repository,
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
                    "environment_digest": await asyncio.to_thread(
                        environment_digest, [str(item) for item in argv]
                    ),
                    "before_snapshot_id": before_id,
                    "after_snapshot_id": after_id,
                    **(
                        {
                            "capture_config_digest": content_digest(
                                {
                                    "settings": self.settings.working_copies.model_dump(),
                                    "exclude": list(project_settings.exclude),
                                }
                            ),
                            "sandbox_permissions": (
                                "require_escalated" if escalated else "use_default"
                            ),
                            "execution_scope": scope if scoped else "container",
                            "resolved_cwd": str(cwd),
                            "cwd_identity": [cwd_stat.st_dev, cwd_stat.st_ino],
                            "justification": request.justification
                            if isinstance(request, ScopedShellInput)
                            else None,
                        }
                    ),
                },
                {"path": request.cwd, "root_path": copy.root_path},
                ExecutionContext(
                    mode=self.configuration.execution_mode,
                    working_copy_id=copy.id,
                    environment_id=(
                        "zeek-"
                        + service_label(self.settings.data_dir)
                        + "-"
                        + hashlib.sha256(call.logical_key.encode()).hexdigest()[:24]
                    )
                    if isolated
                    else None,
                ),
                run_id=self.run.id,
                generation=self.run.generation,
                invocation_id=self.invocation_id,
            )
            call.operation = previous
            before_id = str(previous.normalized_action["before_snapshot_id"])
            after_id = str(previous.normalized_action["after_snapshot_id"])
            await snapshot(before_id, previous.id)
        else:
            before_id = str(previous.normalized_action["before_snapshot_id"])
            after_id = str(previous.normalized_action["after_snapshot_id"])
        live = await current_permissions(
            self.resolver,
            self.run.session_id,
            self.run.id,
        )
        automatic_full = bool(live.session and live.session.automatic_level == "full")
        needs_review = (scope_review if scoped else (not isolated and not automatic_full)) or any(
            settings.automatic_level == "workspace_readonly"
            for settings in (
                *self.frozen.automatic_settings(frozen=True),
                *live.automatic_settings(),
            )
        )
        async with self.service.database.engine.connect() as connection:
            existing_review = await connection.scalar(
                select(approvals.c.id).where(approvals.c.operation_id == previous.id)
            )
        edited_review = editable_review.get()
        if (
            needs_review
            or existing_review is not None
            or (
                edited_review is not None
                and edited_review.matches(self.run.id, self.invocation_id)
                and edited_review.edited_from is not None
            )
        ):
            await review_operation(
                ApprovalService(self.service.database), previous, high_risk=not isolated
            )
        await authorize()
        await snapshot(before_id, previous.id)
        if (
            self.configuration.inline_workflow_guidance
            or self.configuration.tracks_workflow_guidance
        ):
            from zeekagent.adapters.engines.langgraph.workflows.workflow_guidance import (
                guard_proposal,
            )
            from zeekagent.adapters.storage.api.workflow_activity import inline_guidance_enabled

            await guard_proposal(
                self.service.database,
                self.run,
                call.source_message_id,
                apply_pending=await inline_guidance_enabled(
                    self.service.database, self.run, self.configuration
                ),
            )

        async def finalize() -> dict[str, JsonValue]:
            await snapshot(after_id, previous.id)
            return {"before_snapshot_id": before_id, "after_snapshot_id": after_id}

        from zeekagent.adapters.engines.langgraph.agent.internal.tools.shell_network import (
            prepare_network,
        )

        authorize_network = (
            await prepare_network(self, targets, copy.id, call.logical_key) if targets else None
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
            executor=ContainerExecutor(
                sandbox,
                files.root,
                self.settings.data_dir,
                previous.id,
                str(previous.execution_context.environment_id),
                network_targets=targets,
                authorize_network=authorize_network,
            )
            if isolated
            else workspace_executor
            if workspace_executor is not None
            else None,
        )
        if not request.background:
            try:
                process = await self.service.wait(process.id)
            except Exception:
                current = await self.service.operations.get(previous.id)
                call.operation = current
                if current.status == "unknown":
                    raise ServiceError(
                        ErrorCode.OPERATION_RESULT_UNKNOWN,
                        "Reconcile the command result before continuing.",
                        409,
                        details={"recovery_required": True, "operation_id": current.id},
                    ) from None
                raise
        current = await self.service.operations.get(previous.id)
        call.operation = current
        if current.status == "unknown":
            raise ServiceError(
                ErrorCode.OPERATION_RESULT_UNKNOWN,
                "Reconcile the command result before continuing.",
                409,
                details={"recovery_required": True, "operation_id": current.id},
            )
        return {**await process_summary(self.service, process), "process_id": process.id}
