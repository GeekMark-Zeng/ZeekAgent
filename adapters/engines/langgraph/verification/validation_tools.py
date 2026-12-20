"""Execute verification against immutable inputs with scratch-only command effects."""

import asyncio
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Annotated, Any

from pydantic import Field, JsonValue
from sqlalchemy import select

from zeekagent.adapters.engines.langgraph.agent.internal.tasks.pipeline_snapshots import (
    PipelineSnapshots,
)
from zeekagent.adapters.engines.langgraph.agent.internal.tasks.task_file_policy import (
    authorize_task_tool,
    candidate_snapshot,
)
from zeekagent.adapters.engines.langgraph.agent.internal.tools.process_tools import (
    command_preview,
    process_summary,
)
from zeekagent.adapters.engines.langgraph.agent.internal.tools.shell_tools import (
    saved_command_argv,
    shell_command,
)
from zeekagent.adapters.engines.langgraph.execution.api.file_mutations import FileMutationCall
from zeekagent.adapters.engines.langgraph.execution.api.policy import SteeringBoundary
from zeekagent.adapters.engines.langgraph.execution.api.session_permissions import (
    current_permissions,
)
from zeekagent.adapters.engines.langgraph.execution.api.working_copies import owned_thread
from zeekagent.adapters.engines.langgraph.verification.validation_failures import (
    blocked_commands,
    environment_digest,
    unavailable,
)
from zeekagent.adapters.engines.runtime.execution.api.task_read_view import TaskReadView
from zeekagent.adapters.filesystem.api.file_reads import ReadOnlyFiles
from zeekagent.adapters.filesystem.api.workspace_git import CaptureControl
from zeekagent.adapters.processes.api.workspace_process import WorkspaceExecutor
from zeekagent.adapters.storage.api.conversation_tables import workspaces
from zeekagent.adapters.storage.api.run_repository import run_record, run_row
from zeekagent.adapters.storage.api.working_copy_tables import file_snapshots
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.file_snapshots import FileManifest, SnapshotBlob
from zeekagent.domain.models import Limits
from zeekagent.domain.operation_receipts import process_receipt
from zeekagent.domain.operations import ExecutionContext, Operation
from zeekagent.domain.processes import CommandInput, ShellInput
from zeekagent.domain.serialization import content_digest
from zeekagent.domain.working_copies import WorkingCopy

if TYPE_CHECKING:
    from zeekagent.adapters.engines.langgraph.agent.internal.tools.file_tools import (
        FileToolMiddleware,
    )

VALIDATION_DESCRIPTION = (
    "Preferred tool for project tests and read-only checks: execute directly on a fixed "
    "read-only snapshot with no network or live workspace "
    "access. Only private scratch is writable; use ZEEK_VALIDATION_SCRATCH for caches and outputs. "
    "For Python tempfile, omit dir= to use private scratch. The bundled Windows interpreter "
    "rejects temporary files inside the read-only source tree. "
    "Close SQLite connections explicitly before temporary directory cleanup on Windows. "
    "A connection context alone only ends the transaction. "
    "Commands are foreground and return real process and snapshot receipts. Unsupported isolation "
    "fails without host fallback. Test files must already exist in your assigned input snapshot."
    ' Prefer the project\'s documented test entry, e.g. {"program":"node",'
    '"argv":["--test","tests/core.test.js"]}; argv contains arguments only, not the program '
    "name. program is an executable, not a shell alias or cmdlet. "
    "Inspect real export names before writing ad hoc import probes. On Windows, Node ESM "
    "dynamic imports of absolute filesystem paths require node:url pathToFileURL(...).href. "
    "Alternatively use command for shell text, without "
    "program or argv; shell scripts undergo startup preflight. "
    "On Windows the default command shell is PowerShell, never Bash. Declare input_paths "
    "for scoped checks, including every imported source, fixture and configuration dependency. "
    "Prefer exact files or the necessary source/test subtrees over the whole project directory. "
    "Include documentation only when the check actually reads it: changing any captured file "
    "invalidates that receipt, even when the test command ignores the changed file. "
    "Only declared files and complete directory subtrees are present in a scoped snapshot; "
    "include dependencies outside those subtrees explicitly. "
    "Use ['.'] only after all required developer outputs are accepted. "
    "Successful scoped run_shell receipts can also be evaluated by the verification pipeline; "
    "do not rerun a covered check solely to convert its receipt to run_validation. Receipt "
    "reuse still requires current inputs, ownership, environment, permissions and coverage."
)


class ValidationInput(CommandInput):
    timeout_seconds: Annotated[int, Field(strict=True, ge=1, le=600)] | None = None


class SimValidationInput(ValidationInput):
    # Booleans can still occur in an older persisted tool call.
    remeasure: (
        Annotated[str, Field(pattern=r"^process_[0-9a-f]{32}$")]
        | Annotated[bool, Field(strict=True)]
    ) = Field(default=False, exclude_if=lambda value: not value)


class ValidationTools:
    permission_tool = "run_validation"

    def __init__(self, tools: "FileToolMiddleware") -> None:
        self.tools = tools
        self.service = tools.processes

    async def authorize(self, arguments: dict[str, Any]) -> None:
        tools = self.tools
        if not tools.configuration.task_scope_required:
            raise ServiceError(
                ErrorCode.PERMISSION_DENIED, "Validation requires a supported build strategy.", 403
            )
        live = await current_permissions(
            tools.resolver,
            tools.run.session_id,
            tools.run.id,
        )
        live.agent = await tools.agent_policy.current_limit(self.permission_tool)
        for limit in (*tools.frozen.limits("frozen"), *live.limits("live")):
            if limit.allowed_tools is not None and self.permission_tool not in limit.allowed_tools:
                raise ServiceError(
                    ErrorCode.PERMISSION_DENIED,
                    f"Read-only validation is excluded by {limit.source}.",
                    403,
                )
        await authorize_task_tool(tools, self.permission_tool, arguments)
        async with self.service.database.engine.connect() as connection:
            current = run_record(await run_row(connection, tools.run.id))
        if current.status != "running" or current.generation != tools.run.generation:
            raise ServiceError(
                ErrorCode.RUN_GENERATION_CONFLICT, "The validation owner is no longer active.", 409
            )
        if current.pending_input_ids:
            raise SteeringBoundary()

    async def execute(
        self,
        args: dict[str, Any],
        copy: WorkingCopy,
        files: ReadOnlyFiles,
        call: FileMutationCall,
        *,
        fixed_snapshot_id: str | None = None,
        remeasure: bool | str = False,
    ) -> dict[str, JsonValue]:
        request = ValidationInput.model_validate(args)
        tools = self.tools
        binding = tools.configuration.task_binding
        if not request.input_paths and binding is not None and binding.get("read_paths"):
            # Whole-input validation means this worker's frozen view. Make that
            # closure explicit so parent verification can compare the same bytes.
            request = request.model_copy(
                update={"input_paths": [target["path"] for target in binding["read_paths"]]}
            )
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

        def digest(prior_timeout: int | None = None) -> str:
            # Operation replay always uses the original request. Only measurement
            # lookup can reconstitute its identity with a recorded explicit deadline.
            return content_digest(
                {
                    "arguments": arguments
                    if prior_timeout is None
                    else {**arguments, "timeout_seconds": prior_timeout},
                    "argv": [str(item) for item in argv],
                    "root": copy.root_path,
                    "timeout_seconds": prior_timeout if prior_timeout is not None else timeout,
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
            if fixed_snapshot_id is None:
                snapshot = await candidate_snapshot(tools)
            else:
                from ..agent.internal.delivery.change_publication import (
                    load_manifests,
                )
                from ..agent.internal.tasks.task_publication import (
                    snapshot_reference,
                )

                snapshot = await snapshot_reference(tools, fixed_snapshot_id)
                (manifest,) = await load_manifests(tools, copy, snapshot)
                _, policy_digest = await PipelineSnapshots(tools).capture_configuration(
                    copy.workspace_id
                )
                assert tools.mutations is not None
                snapshot.update(
                    manifest=manifest,
                    store=tools.mutations.writes.store,
                    capture_config_digest=policy_digest,
                )
            from zeekagent.security.command_inputs import check_command_inputs

            check_command_inputs(snapshot, request)
            # File and directory declarations become the actual closed input tree. A missing
            # dependency then fails visibly instead of borrowing ambient project files.
            from ..agent.internal.delivery.receipt_inputs import (
                closed_manifest,
            )

            scoped = closed_manifest(snapshot["manifest"], request.input_paths)
            if request.input_paths and scoped is None:
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT,
                    "Use exact snapshot path spelling for every declared input. "
                    "The requested scope could not be closed; no process was started.",
                    409,
                )
            if scoped is not None:
                from zeekagent.adapters.engines.langgraph.verification.validation_snapshots import (
                    project_validation_snapshot,
                )

                snapshot = await project_validation_snapshot(tools, snapshot, scoped)
        self.check_snapshot(snapshot["manifest"], arguments)
        environment = await self.environment(argv)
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
            if tools.read_view is not None:
                denied_paths.add(tools.read_view.files.root)
            async with self.service.database.engine.connect() as connection:
                original_root = await connection.scalar(
                    select(workspaces.c.canonical_root).where(workspaces.c.id == copy.workspace_id)
                )
            if original_root:
                denied_paths.add(Path(original_root))
            executor = self.executor(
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
                environment = await self.environment(argv)
                _, verification_capture_digest = await PipelineSnapshots(
                    tools
                ).capture_configuration(copy.workspace_id)
                if (
                    fixed_snapshot_id is None
                    and scoped is not None
                    and self.permission_tool == "run_validation"
                    and tools.configuration.harness
                    and tools.configuration.harness.compact_sim
                    and tools.configuration.task_binding is None
                    and tools.read_view is None
                    and (
                        verification_capture_digest == snapshot["capture_config_digest"]
                        or snapshot.get("integrated") is False
                    )
                ):
                    from zeekagent.adapters.engines.langgraph.verification.sim_measurements import (
                        retained_measurement,
                    )

                    retained = await retained_measurement(
                        tools,
                        snapshot,
                        arguments,
                        digest,
                        environment,
                        policy_digest=verification_capture_digest,
                        fresh_after=remeasure if isinstance(remeasure, str) else None,
                    )
                    if retained is not None:
                        await self.authorize(arguments)
                        return retained
                previous = await self.service.operations.register(
                    call.logical_key,
                    {
                        "tool": "run_validation",
                        "environment_digest": environment,
                        "arguments": arguments,
                        "argv": [str(item) for item in argv],
                        "request_digest": digest(),
                        "execution_scope": "readonly_snapshot",
                        "before_snapshot_id": snapshot["snapshot_id"],
                        "after_snapshot_id": snapshot["snapshot_id"],
                        "snapshot_digest": snapshot["digest"],
                        "capture_config_digest": snapshot["capture_config_digest"],
                        "verification_capture_config_digest": verification_capture_digest,
                        "closed_input_paths": [entry.path for entry in scoped.files]
                        if scoped is not None
                        else None,
                        **self.action_details(arguments),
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

    async def environment(self, argv: list[str]) -> str:
        return await asyncio.to_thread(environment_digest, argv)

    def executor(self, root: Path, data_dir: Path, **options: Any) -> Any:
        policy = self.tools.configuration.harness
        if policy and policy.compact_sim and self.permission_tool == "run_validation":
            options["observe_unittest"] = True
        return WorkspaceExecutor(root, data_dir, **options)

    def check_snapshot(self, manifest: FileManifest, arguments: dict[str, Any]) -> None:
        """Let specialized checks reject unusable fixed inputs before preparing a process."""

    def action_details(self, arguments: dict[str, Any]) -> dict[str, JsonValue]:
        return {}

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
        summary = (
            await command_preview(self.service, process, operation, max_output_bytes=8192)
            if operation.normalized_action.get("tool") == "run_validation"
            and process.exit_code == 0
            else await process_summary(self.service, process)
        )
        return {
            **summary,
            "process_id": process.id,
            "validation_snapshot_id": snapshot_id,
            "validation_snapshot_digest": operation.normalized_action["snapshot_digest"],
            "execution_scope": "readonly_snapshot",
        }
