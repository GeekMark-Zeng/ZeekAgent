"""Native tool middleware binding reads to durable runs and ready copies."""

import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from contextvars import ContextVar
from pathlib import Path
from typing import Any

import httpx
from langchain.agents.middleware import AgentMiddleware, AgentState, ModelRequest, ModelResponse
from langchain.agents.middleware.types import ToolCallRequest
from langchain_core.messages import ToolCall, ToolMessage
from langgraph.errors import GraphInterrupt
from langgraph.types import Command
from pydantic import ValidationError

from zeekagent.adapters.engines.langgraph.agent.internal.planning.skill_context import (
    SkillContext,
    SkillState,
)
from zeekagent.adapters.engines.langgraph.agent.internal.tasks.pipeline_snapshots import (
    PipelineSnapshots,
)
from zeekagent.adapters.engines.langgraph.agent.internal.tasks.task_file_policy import (
    authorize_task_tool,
    prepare_read_view,
)
from zeekagent.adapters.engines.langgraph.agent.internal.tools.invocation_tools import (
    InvocationTools,
)
from zeekagent.adapters.engines.langgraph.agent.internal.tools.mcp_tools import McpTools
from zeekagent.adapters.engines.langgraph.agent.internal.tools.process_tools import process_tool
from zeekagent.adapters.engines.langgraph.agent.internal.tools.session_capability import (
    permitted_after_session_change,
)
from zeekagent.adapters.engines.langgraph.agent.internal.tools.shell_tools import ShellTools
from zeekagent.adapters.engines.langgraph.agent.internal.tools.tool_feedback import (
    ToolFeedback,
    tool_owner,
)
from zeekagent.adapters.engines.langgraph.agent.internal.tools.tool_observations import (
    bind_tool_observation,
)
from zeekagent.adapters.engines.langgraph.agent.internal.tools.tool_receipts import (
    settle_tool,
    tool_event,
)
from zeekagent.adapters.engines.langgraph.agent.internal.tools.tool_registration import (
    ListDirectoryInput as ListDirectoryInput,
)
from zeekagent.adapters.engines.langgraph.agent.internal.tools.tool_registration import (
    ScopedSearchFilesInput as ScopedSearchFilesInput,
)
from zeekagent.adapters.engines.langgraph.agent.internal.tools.tool_registration import (
    SearchFilesInput as SearchFilesInput,
)
from zeekagent.adapters.engines.langgraph.agent.internal.tools.tool_registration import (
    register_capabilities,
    register_external_paths,
    register_workspace_tools,
)
from zeekagent.adapters.engines.langgraph.agent.internal.tools.web_tools import WebTools
from zeekagent.adapters.engines.langgraph.context.api.instruction_context import InstructionContext
from zeekagent.adapters.engines.langgraph.execution.api.agent_policy import AgentPolicy
from zeekagent.adapters.engines.langgraph.execution.api.approvals import ApprovalService
from zeekagent.adapters.engines.langgraph.execution.api.event_projection import GraphEventProjection
from zeekagent.adapters.engines.langgraph.execution.api.external_reads import (
    READ_NAMES,
    ExternalReads,
)
from zeekagent.adapters.engines.langgraph.execution.api.external_writes import ExternalWrites
from zeekagent.adapters.engines.langgraph.execution.api.file_mutations import (
    FileMutationCall,
    FileMutationService,
)
from zeekagent.adapters.engines.langgraph.execution.api.human_tools import (
    ask_user,
    review_operation,
)
from zeekagent.adapters.engines.langgraph.execution.api.mcp_connections import McpConnectionService
from zeekagent.adapters.engines.langgraph.execution.api.model_observer import ModelObserver
from zeekagent.adapters.engines.langgraph.execution.api.operations import OperationService
from zeekagent.adapters.engines.langgraph.execution.api.policy import SteeringBoundary
from zeekagent.adapters.engines.langgraph.execution.api.processes import ProcessService
from zeekagent.adapters.engines.langgraph.execution.api.review_dispatch import (
    prepare_reviewed_call,
    reviewed_result,
)
from zeekagent.adapters.engines.langgraph.execution.api.run_inputs import RunInputService
from zeekagent.adapters.engines.langgraph.execution.api.session_permissions import (
    current_permissions,
)
from zeekagent.adapters.engines.langgraph.execution.api.tool_argument_recovery import (
    recover_tool_arguments,
)
from zeekagent.adapters.engines.langgraph.execution.api.working_copies import owned_thread
from zeekagent.adapters.engines.langgraph.tool_model_request import prepare_tool_request
from zeekagent.adapters.engines.langgraph.verification.verification_tools import (
    register_verification_tools,
)
from zeekagent.adapters.engines.langgraph.workflows.workflow_guidance import guard_proposal
from zeekagent.adapters.engines.runtime.execution.api.approval_editing import editable_review
from zeekagent.adapters.engines.runtime.execution.api.credentials import CredentialService
from zeekagent.adapters.engines.runtime.execution.api.model_selection import ModelResolver
from zeekagent.adapters.engines.runtime.execution.api.skills import SkillService
from zeekagent.adapters.engines.runtime.execution.api.task_read_view import TaskReadView
from zeekagent.adapters.filesystem.api.content_search import ContentSearch
from zeekagent.adapters.filesystem.api.encoded_files import read_encoded_file
from zeekagent.adapters.filesystem.api.file_reads import ReadOnlyFiles
from zeekagent.adapters.filesystem.api.file_writes import FileWrites
from zeekagent.adapters.filesystem.api.git_reads import GitReads
from zeekagent.adapters.filesystem.api.workspace_git import CaptureControl
from zeekagent.adapters.storage.api.artifacts import ArtifactService
from zeekagent.adapters.storage.api.execution import require_running
from zeekagent.adapters.storage.api.execution_repository import execution_event, get_invocation
from zeekagent.adapters.storage.api.execution_workspace import execution_copy, has_current_snapshot
from zeekagent.adapters.storage.api.file_snapshots import SnapshotContentStore
from zeekagent.adapters.storage.api.run_repository import read_input_boundary
from zeekagent.adapters.storage.api.workflow_activity import workflow_in_progress
from zeekagent.config import AppSettings
from zeekagent.domain.content_search import ContentSearchInput
from zeekagent.domain.encoded_files import EncodedReadFileInput
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.file_tools import (
    WRITE_TOOLS,
    BatchedEditFileInput,
)
from zeekagent.domain.git_tools import GIT_READ_TOOLS
from zeekagent.domain.models import Diagnostic, Limits
from zeekagent.domain.processes import (
    ScopedShellInput,
)
from zeekagent.domain.runs import Run, RunConfiguration
from zeekagent.domain.serialization import canonical_json, new_id
from zeekagent.domain.task_execution import TaskExecutionBinding
from zeekagent.domain.tool_permissions import ToolPermissionSnapshot
from zeekagent.domain.working_copies import WorkingCopy
from zeekagent.ports.api.cleanup import complete_cleanup
from zeekagent.ports.api.permissions import ActionFacts, HardLimit
from zeekagent.security.permissions import PermissionPolicy
from zeekagent.security.tool_validation import tool_validation_message


class FileToolMiddleware(AgentMiddleware[AgentState[Any], Any]):
    state_schema = SkillState

    def __init__(
        self,
        run: Run,
        configuration: RunConfiguration,
        settings: AppSettings,
        observer: ModelObserver,
        projection: GraphEventProjection,
        processes: ProcessService,
        credentials: CredentialService,
        web_transport: httpx.AsyncBaseTransport | None = None,
        mcp_connections: McpConnectionService | None = None,
    ) -> None:
        self.run = run
        self.configuration = configuration
        self.settings = settings
        self.observer = observer
        self.projection = projection
        self.journal = observer.journal
        self.resolver = ModelResolver(self.journal.database, settings)
        self.frozen = ToolPermissionSnapshot.model_validate(configuration.tool_permissions)
        self.files: ReadOnlyFiles | None = None
        self.read_view: TaskReadView | None = None
        self.copy_id: str | None = None
        self.initial_snapshot: dict[str, Any] | None = None
        self.catalog = InvocationTools(self.frozen, self.executor)
        self.tools = self.catalog
        self.mcp = (
            McpTools(mcp_connections, run, configuration, observer.invocation_id)
            if (mcp_connections is not None)
            else None
        )
        self.mcp_bindings = self.catalog.mcp_bindings
        self.file_lock = asyncio.Lock()
        self.read_view_lock = asyncio.Lock()
        self.active_call: ContextVar[FileMutationCall | None] = ContextVar(
            "file_call", default=None
        )
        self.mutations: FileMutationService | None = None
        self.shell = ShellTools(processes, settings, run, configuration, observer.invocation_id)
        self.processes = processes
        self.agent_policy = AgentPolicy(self.journal.database, settings, configuration)
        self.external_reads = ExternalReads(self)
        self.external_writes = ExternalWrites(self)
        self.skill_context = SkillContext(
            SkillService(self.journal.database, settings, settings.user_home),
            configuration,
            self.agent_policy,
            turn_id=run.turn_id,
        )
        self.web = WebTools(
            ArtifactService(self.journal.database, settings),
            credentials,
            settings,
            run,
            configuration,
            observer.invocation_id,
            web_transport,
        )
        self.instructions = InstructionContext(
            self.web.artifacts, settings, run, observer.invocation_id
        )
        from ..planning.execution_preflight import (
            ExecutionPreflight,
        )

        self.execution_preflight = ExecutionPreflight()
        self.feedback = ToolFeedback(self)

    async def prepare(self) -> None:
        self.has_module_pipeline = False
        if self.configuration.development_id:
            from zeekagent.adapters.storage.api.module_pipeline import load_pipeline

            async with self.journal.database.engine.connect() as connection:
                self.has_module_pipeline = (
                    await load_pipeline(connection, self.configuration.development_id)
                ) is not None
        await current_permissions(
            self.resolver,
            self.run.session_id,
            self.run.id,
        )
        if (
            self.configuration.task_binding is not None
            and TaskExecutionBinding.model_validate(self.configuration.task_binding).text_only
        ):
            # A sealed text-only assignment has no workspace, skill or external tools to prepare.
            return
        await register_capabilities(self)
        copy = await self.copy()
        if copy is None:
            register_external_paths(self)
            return
        self.copy_id = copy.id
        if self.instructions is not None:
            self.instructions.root = Path(copy.root_path)
        self.files = await asyncio.to_thread(
            ReadOnlyFiles,
            Path(copy.root_path),
            max_file_bytes=min(self.settings.working_copies.max_file_bytes, 4 * 1024 * 1024),
            max_entries=self.settings.working_copies.max_files,
        )
        from zeekagent.adapters.engines.runtime.execution.api.development_locks import (
            workspace_file_lock,
        )

        self.file_lock = workspace_file_lock(self.journal.database, self.files.root)
        artifacts = self.web.artifacts
        self.mutations = FileMutationService(
            OperationService(self.journal.database, artifacts),
            self.settings,
            FileWrites(self.files, SnapshotContentStore(artifacts.blobs)),
            self.run,
            self.observer.invocation_id,
            execution_mode=self.configuration.execution_mode,
        )
        self.read_view = await prepare_read_view(self)
        register_verification_tools(self)
        if self.configuration.task_binding is not None and self.read_view is not None:
            self.mutations = FileMutationService(
                self.mutations.operations,
                self.settings,
                FileWrites(self.read_view.files, self.mutations.writes.store),
                self.run,
                self.observer.invocation_id,
                execution_mode=self.configuration.execution_mode,
                task_context={
                    "task_candidate": True,
                    "delegation_task_id": self.configuration.delegation_task_id,
                    "delegation_epoch": self.configuration.delegation_epoch,
                    "task_baseline_snapshot_id": self.configuration.baseline_snapshot_id,
                },
            )
        if self.configuration.task_scope_required:
            from .snapshot_tool_registration import (
                register_snapshot_tools,
            )

            register_snapshot_tools(self)
        register_workspace_tools(self, copy)

    async def copy(self) -> WorkingCopy | None:
        return await execution_copy(
            self.journal.database, self.run.session_id, self.configuration.workspace_id
        )

    def executor(self, name: str) -> Callable[..., Awaitable[str | ToolMessage]]:
        async def execute(**arguments: Any) -> str | ToolMessage:
            if name == "edit_file":
                arguments = BatchedEditFileInput.model_validate(arguments).model_dump(
                    mode="json", exclude_unset=True
                )
            if name in self.mcp_bindings and self.mcp is not None:
                active = self.active_call.get()
                assert active is not None
                return await self.mcp.execute(
                    self.mcp_bindings[name], active, arguments, self.check_generation
                )
            if (
                name == "read_file"
                and self.skill_context is not None
                and str(arguments.get("path", "")).startswith("skill://")
            ):
                return canonical_json(await self.skill_context.read(arguments))
            if self.external_writes.handles(name, arguments):
                return canonical_json(await self.external_writes.execute(name, arguments))
            if self.read_view is None and self.external_reads.handles(name, arguments):
                encoded = canonical_json(await self.external_reads.execute(name, arguments))
                if len(encoded.encode("utf-8")) > 128 * 1024:
                    raise ServiceError(
                        ErrorCode.CAPACITY_EXCEEDED, "Tool output exceeded its limit.", 413
                    )
                return encoded
            if extension := self.catalog.handler(name):
                active = self.active_call.get()
                assert active is not None
                result = await extension(active, arguments)
                if name == "wait_agent_tasks" and isinstance(result, dict):
                    from ..tasks.task_mailbox import (
                        waited_event_message,
                    )

                    repository = getattr(getattr(extension, "__self__", None), "repository", None)
                    if repository is not None:
                        return waited_event_message(
                            repository, active.tool_call_id, arguments, result
                        )
                return result if isinstance(result, ToolMessage) else canonical_json(result)
            if name == "read_artifact":
                from .artifact_readback import (
                    read_artifact_result,
                )

                return await read_artifact_result(self, arguments)
            if name in {"web_fetch", "web_search"}:
                active = self.active_call.get()
                assert active is not None
                method = self.web.fetch if name == "web_fetch" else self.web.search_query
                return canonical_json(await method(arguments, active))
            if name in {"get_process", "stop_process"}:
                active = self.active_call.get()
                assert active is not None
                return canonical_json(
                    await process_tool(
                        self.processes,
                        self.run.id,
                        name,
                        arguments["process_id"],
                        active.logical_key,
                        arguments.get("wait_seconds", 0),
                        self.observer.invocation_id
                        if self.configuration.parent_agent_binding
                        else None,
                    )
                )
            if name == "ask_user":
                active = self.active_call.get()
                if active is None:
                    raise ServiceError(
                        ErrorCode.PERMISSION_DENIED, "A managed tool invocation is required.", 403
                    )
                return canonical_json(
                    await ask_user(
                        RunInputService(self.journal.database),
                        self.run.id,
                        self.run.generation,
                        active.logical_key,
                        arguments,
                    )
                )
            assert self.files is not None
            files = self.files
            if name == "run_shell":
                call = self.active_call.get()
                copy = await self.copy()
                if call is None or copy is None:
                    raise ServiceError(
                        ErrorCode.PERMISSION_DENIED, "A managed shell invocation is required.", 403
                    )
                if ScopedShellInput.model_validate(arguments).write_paths is not None:
                    from .scoped_commands import (
                        ScopedCommandTools,
                    )

                    return canonical_json(
                        await ScopedCommandTools(self).execute(arguments, copy, files, call)
                    )
                async with self.file_lock:
                    await authorize_task_tool(self, name, arguments)
                    return canonical_json(await self.shell.execute(arguments, copy, files, call))
            control = CaptureControl(
                Limits.model_validate(self.configuration.limits).tool_timeout_seconds
            )
            if self.read_view is not None and name in READ_NAMES | GIT_READ_TOOLS:
                # Dispatch refreshed this view under the workspace lock; tool_lock retains
                # the private view lock until this read and its persisted receipt settle.
                files = self.read_view.files
            if name in WRITE_TOOLS:
                if self.instructions is not None:
                    pending = await self.instructions.before_write(
                        arguments["path"], recursive=name == "delete_directory"
                    )
                    if pending is not None:
                        return canonical_json(pending)
                call = self.active_call.get()
                copy = await self.copy()
                if call is None or copy is None or self.mutations is None:
                    raise ServiceError(
                        ErrorCode.PERMISSION_DENIED, "A managed file invocation is required.", 403
                    )
                source_path = arguments.get("source_path") if name == "write_file" else None

                async def authorize_write() -> None:
                    if source_path is not None:
                        await self.authorize("read_file", {"path": source_path})
                    await self.authorize(name, arguments)

                if source_path is not None:
                    previous = await self.mutations.operations.find_run_operation(
                        self.run.id, call.logical_key
                    )
                    # Settled effects reuse their receipt without requiring the source again.
                    # Unknown effects go through the existing reconciliation path, never a copy.
                    if previous is None or previous.status == "not_started":
                        await self.authorize("read_file", {"path": source_path})
                result = await self.mutations.execute(
                    name,
                    arguments,
                    copy.model_copy(
                        update={"root_path": str(self.read_view.files.root), "kind": "snapshot"}
                    )
                    if self.configuration.task_binding is not None and self.read_view is not None
                    else copy,
                    call,
                    control,
                    authorize_write,
                    lambda: self.event(
                        {"id": call.tool_call_id, "name": name, "args": arguments},
                        call.attempt_id,
                        "running",
                    ),
                )
                if self.configuration.workflow_parent and self.read_view is not None:
                    self.read_view.owned_paths = tuple(
                        dict.fromkeys([*self.read_view.owned_paths, arguments["path"]])
                    )
            elif name in GIT_READ_TOOLS:
                if self.read_view is not None:
                    view = self.read_view
                    result = await owned_thread(
                        lambda: view.git_read(name, arguments, control), control
                    )
                else:
                    copy = await self.copy()
                    git_reads = GitReads(files, workspace=copy is not None)
                    result = await owned_thread(
                        lambda: git_reads.execute(name, arguments, control), control
                    )
            elif name == "read_file":
                read_request = EncodedReadFileInput.model_validate(arguments)
                result = await owned_thread(
                    lambda: read_encoded_file(files, read_request, control), control
                )
            elif name == "search_content":
                request = ContentSearchInput.model_validate(arguments)
                search = ContentSearch(files)
                result = await owned_thread(lambda: search.search(request, control), control)
            elif name == "search_files" and self.read_view is not None:
                result = await owned_thread(
                    lambda: files.search_files(
                        arguments["pattern"],
                        arguments.get("limit", 200),
                        control,
                        start_path=arguments.get("path", "."),
                    ),
                    control,
                )
            else:
                method = getattr(files, name)
                result = await owned_thread(lambda: method(**arguments, control=control), control)
            encoded = canonical_json(result)
            if len(encoded.encode("utf-8")) > 128 * 1024:
                raise ServiceError(
                    ErrorCode.CAPACITY_EXCEEDED, "Tool output exceeded its limit.", 413
                )
            return encoded

        return execute

    async def authorize(
        self, name: str, arguments: dict[str, Any], *, publication_owner: Any = None
    ) -> None:
        from zeekagent.adapters.engines.langgraph.agent.internal.tasks.task_scope_guard import (
            guard_effect,
        )

        from ..tasks.task_constraint_intent import (
            resolve_effect_scope,
        )

        await resolve_effect_scope()
        await guard_effect(self, name, arguments)
        await authorize_task_tool(self, name, arguments, publication_owner=publication_owner)
        if name in self.mcp_bindings and self.mcp is not None:
            if self.catalog.get(name) is None:
                raise ServiceError(
                    ErrorCode.PERMISSION_DENIED, "The MCP tool is not registered.", 403
                )
            await self.check_generation()
            active = self.active_call.get()
            await self.mcp.authorize(
                self.mcp_bindings[name],
                connect_key=active.logical_key
                if (active is not None and active.operation is None)
                else None,
                arguments=arguments,
            )
            return
        agent_limit = await self.agent_policy.current_limit(name)
        if name in WRITE_TOOLS and self.configuration.delegated_write_paths is not None:
            path = arguments.get("path")
            if self.configuration.delegated_write_paths != ["."] and (
                not isinstance(path, str) or path not in self.configuration.delegated_write_paths
            ):
                raise ServiceError(
                    ErrorCode.PERMISSION_DENIED,
                    "The file is outside this delegate's write scope.",
                    403,
                )
        if name in {"web_fetch", "web_search"}:
            if self.catalog.get(name) is None:
                raise ServiceError(
                    ErrorCode.PERMISSION_DENIED, "The web tool is not registered.", 403
                )
            await self.web.authorize(name)
            return
        if name == "run_shell":
            if self.catalog.get(name) is None:
                raise ServiceError(
                    ErrorCode.PERMISSION_DENIED, "The shell tool is not registered.", 403
                )
            await self.shell.authorize(task_snapshot=isinstance(arguments.get("write_paths"), list))
            return
        skill_read = (
            name == "read_file"
            and self.skill_context is not None
            and str(arguments.get("path", "")).startswith("skill://")
        )
        if (
            name in {"ask_user", "get_process", "stop_process", "read_artifact"}
            or self.catalog.handler(name) is not None
            or skill_read
        ):
            live = await current_permissions(
                self.resolver,
                self.run.session_id,
                self.run.id,
            )
            if self.catalog.get(name) is None or any(
                limit.allowed_tools is not None and name not in limit.allowed_tools
                for limit in (*self.frozen.limits("frozen"), *live.limits("live"))
            ):
                raise ServiceError(
                    ErrorCode.PERMISSION_DENIED,
                    "The tool is excluded by current permissions.",
                    403,
                )
            await self.check_generation()
            return
        if self.external_writes.handles(name, arguments):
            await self.external_writes.policy(name, arguments, agent_limit)
            return
        if self.read_view is None and self.external_reads.handles(name, arguments):
            await self.external_reads.policy(name, arguments, agent_limit)
            return
        copy = await self.copy()
        if (
            self.files is None
            or copy is None
            or copy.id != self.copy_id
            or Path(copy.root_path) != self.files.root
        ):
            raise ServiceError(
                ErrorCode.PERMISSION_DENIED, "The copy binding is no longer current.", 403
            )
        live = await current_permissions(
            self.resolver,
            self.run.session_id,
            self.run.id,
        )
        live.agent = agent_limit
        path = arguments.get("path", ".")
        if not isinstance(path, str):
            raise ServiceError(ErrorCode.INVALID_REQUEST, "A path must be a string.", 422)
        action = ActionFacts(
            name,
            "file_delete"
            if name in {"delete_file", "delete_directory"}
            else "file_write"
            if name in WRITE_TOOLS
            else "git"
            if name in GIT_READ_TOOLS
            else "file_read",
            (Path(path),),
            read_only=name not in WRITE_TOOLS,
            high_risk=name == "delete_directory",
        )
        limits = (
            HardLimit(
                "registered file tools",
                "workspace_full",
                frozenset(tool.name for tool in self.tools),
            ),
            *self.frozen.limits("frozen"),
            *live.limits("live"),
        )
        needs_review = False
        high_risk = False
        for settings in (*self.frozen.automatic_settings(frozen=True), *live.automatic_settings()):
            decision = await asyncio.to_thread(
                PermissionPolicy().evaluate,
                action,
                workspace=self.files.root,
                automatic=settings.automatic_level,
                limits=limits,
            )
            if decision.disposition == "deny":
                raise ServiceError(ErrorCode.PERMISSION_DENIED, decision.reason, 403)
            if decision.disposition == "ask":
                needs_review = True
                high_risk = high_risk or decision.high_risk
        if needs_review:
            active = self.active_call.get()
            if name not in WRITE_TOOLS or active is None:
                raise ServiceError(
                    ErrorCode.PERMISSION_DENIED,
                    "This tool cannot request the required review.",
                    403,
                )
            if active.operation is not None:
                await review_operation(
                    ApprovalService(self.journal.database), active.operation, high_risk
                )
        await self.check_generation()

    async def check_generation(self) -> None:
        async with self.journal.database.engine.connect() as connection:
            current = await read_input_boundary(connection, self.run.id, include_adoption=False)
        require_running(current, self.run.generation)
        if current.pending:
            if self.configuration.delegation_task_id is not None:
                from zeekagent.adapters.storage.api.task_scope_admission import TaskScopeDenied

                from ..tasks.task_scope_guard import (
                    current_scope,
                    suspend_child,
                )

                constraint = await current_scope(self)
                if constraint is not None:
                    suspend_child(
                        TaskScopeDenied("The parent is resolving new user scope.", constraint)
                    )
            if current.pending == "addressed":
                raise SteeringBoundary()
            active = self.active_call.get()
            workflow_active = self.configuration.tracks_workflow_guidance and (
                await workflow_in_progress(self.journal.database, self.run)
            )
            if self.configuration.inline_workflow_guidance or workflow_active:
                continuing_workflow = (
                    workflow_active
                    and active is not None
                    and (
                        await workflow_in_progress(
                            self.journal.database, self.run, active.logical_key
                        )
                    )
                )
                if (
                    active is not None
                    and active.source_message_id is not None
                    and not continuing_workflow
                ):
                    await guard_proposal(self.journal.database, self.run, active.source_message_id)
                else:
                    await RunInputService(self.journal.database).boundary(
                        self.run.id,
                        self.run.generation,
                        preserve_generation=True,
                    )
            else:
                raise SteeringBoundary()

    async def awrap_model_call(
        self,
        request: ModelRequest[Any],
        handler: Callable[[ModelRequest[Any]], Awaitable[ModelResponse[Any]]],
    ) -> ModelResponse[Any]:
        prepared, deferred, discovery = await prepare_tool_request(self, request)
        token = self.observer.session_writes.set(deferred)
        selection = self.observer.discovery.set(discovery)
        try:
            return await recover_tool_arguments(prepared, handler)
        finally:
            self.observer.discovery.reset(selection)
            self.observer.session_writes.reset(token)

    async def abefore_model(self, state: AgentState[Any], runtime: Any) -> dict[str, Any] | None:
        if self.skill_context is None:
            return None
        return {
            "zeek_loaded_skills": await self.skill_context.collect(dict(state)),
            "zeek_instruction_paths": await asyncio.to_thread(self.instructions.paths, dict(state))
            if self.instructions
            else [],
        }

    async def capture_boundary(
        self, *, fresh: bool = False, lock_held: bool = False
    ) -> dict[str, Any] | None:
        if self.copy_id is None:
            return None
        if self.configuration.workflow_parent and not fresh:
            # Node evidence is captured at its graph boundaries, outside the tool's lock.
            return None
        if not fresh and await has_current_snapshot(self.journal.database, self.copy_id):
            return None
        try:
            return await PipelineSnapshots(self).capture(fenced=True, lock_held=lock_held)
        except (ServiceError, OSError, TimeoutError):
            self.observer.context_diagnostics.append(
                Diagnostic(
                    code="fork_boundary_unavailable",
                    severity="warning",
                    message="A stable fork boundary is unavailable; "
                    "select an explicit saved boundary in preview.",
                )
            )
            return None

    async def awrap_tool_call(
        self,
        request: ToolCallRequest,
        handler: Callable[[ToolCallRequest], Awaitable[ToolMessage | Command[Any]]],
    ) -> ToolMessage | Command[Any]:
        async with self.tool_lock(request.tool_call["name"]):
            await self.projection.settle_completed()
            tool_call_id = request.tool_call["id"]
            if not isinstance(tool_call_id, str) or not tool_call_id:
                raise ServiceError(
                    ErrorCode.INVALID_REQUEST, "A tool call requires a stable ID.", 422
                )
            source = tool_owner(self.observer, tool_call_id, name=request.tool_call["name"])
            if source is None:
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT, "The tool call has no observed model owner.", 409
                )
            call = FileMutationCall(
                self.logical_call_key(
                    request.tool_call,
                    f"{self.observer.invocation_id}:{source.attempt_id}:{request.tool_call['id']}",
                ),
                tool_call_id=tool_call_id,
                source_message_id=source.message_id,
            )
            review = None
            name = request.tool_call["name"]
            # Older checkpoints have the recorded call but no separate advertisement audit.
            entry = self.catalog.get(name)
            if (
                source.tool_names or source.tools_parameter_present or source.reduced_tool_view
            ) and name not in source.tool_names:
                if not (
                    source.tool_names
                    and name in source.deferred_session_writes
                    and await permitted_after_session_change(self, request.tool_call["args"])
                ):
                    entry = None
            if entry is not None and entry.review:
                request, call.logical_key, review = await prepare_reviewed_call(
                    self.journal.database,
                    self.run,
                    self.observer.invocation_id,
                    request,
                    call.logical_key,
                    entry.tool,
                    mcp=name in self.mcp_bindings,
                )
            token = self.active_call.set(call)
            review_token = editable_review.set(review)
            try:
                return await self.dispatch(request, handler, available=entry is not None)
            finally:
                editable_review.reset(review_token)
                self.active_call.reset(token)

    @asynccontextmanager
    async def tool_lock(self, name: str) -> AsyncIterator[None]:
        if self.private_read_tool(name):
            async with self.read_view_lock:
                yield
        elif self.uses_file_lock(name):
            async with self.file_lock:
                yield
        else:
            yield

    def private_read_tool(self, name: str) -> bool:
        return self.read_view is not None and name in READ_NAMES | GIT_READ_TOOLS

    def logical_call_key(self, call: ToolCall, default: str) -> str:
        return default

    def uses_file_lock(self, name: str) -> bool:
        entry = self.catalog.get(name)
        return entry is not None and entry.workspace_lock and not self.private_read_tool(name)

    async def dispatch(
        self,
        request: ToolCallRequest,
        handler: Callable[[ToolCallRequest], Awaitable[ToolMessage | Command[Any]]],
        *,
        available: bool,
    ) -> ToolMessage | Command[Any]:
        call = request.tool_call
        attempt = await self.journal.begin_attempt(
            self.observer.invocation_id,
            new_id("tool"),
            kind="tool",
            parent_attempt_id=self.observer.parent_attempt_id,
        )
        state = self.active_call.get()
        assert state is not None
        state.attempt_id = attempt.id
        result: ToolMessage | None = None
        cancelled = False
        suspended = False
        failure_data: dict[str, Any] = {}
        try:
            if not available:
                await self.feedback.reject(call["name"], call["id"])
            from zeekagent.adapters.engines.langgraph.execution.api.user_decisions import (
                guard_completion_tool,
            )

            await guard_completion_tool(
                self.journal.database, self.run, call["name"], state.logical_key
            )
            if (
                self.configuration.inline_workflow_guidance
                or self.configuration.tracks_workflow_guidance
            ):
                resuming_workflow = call["name"] == "run_workflow" and await workflow_in_progress(
                    self.journal.database,
                    self.run,
                    state.logical_key,
                )
                if not resuming_workflow:
                    await guard_proposal(
                        self.journal.database,
                        self.run,
                        state.source_message_id,
                        apply_pending=self.configuration.inline_workflow_guidance,
                    )
            if self.private_read_tool(call["name"]):
                from zeekagent.security.task_contract_guidance import (
                    private_read_arguments,
                )

                assert self.files is not None
                arguments = private_read_arguments(self.files.root, call["name"], call["args"])
                call = {**call, "args": arguments}
                request = request.override(tool_call=call)
                async with self.file_lock:
                    await self.authorize(call["name"], call["args"])
                    if not (
                        call["name"] == "read_file"
                        and str(call["args"].get("path", "")).startswith("skill://")
                    ):
                        view = self.read_view
                        assert view is not None
                        control = CaptureControl(
                            Limits.model_validate(self.configuration.limits).tool_timeout_seconds
                        )
                        await owned_thread(lambda: view.refresh(control), control)
            else:
                await self.authorize(call["name"], call["args"])
            if call["name"] not in WRITE_TOOLS:
                await self.event(call, attempt.id, "running")
            if call["name"] == "submit_verification":
                from zeekagent.adapters.engines.langgraph.verification.source_citations import (
                    source_tool_request,
                )

                request = source_tool_request(request)
                if self.configuration.harness and self.configuration.harness.enables(
                    "automatic_evidence_binding"
                ):
                    from zeekagent.adapters.engines.langgraph.verification.evidence_index import (
                        EvidenceIndex,
                    )

                    args = call["args"]
                    if isinstance(args.get("report"), dict):
                        index = EvidenceIndex().with_results(
                            request.state.get("messages", []), self.observer.invocation_id
                        )
                        bound = index.bind(args["report"])
                        if bound != args["report"]:
                            request = request.override(
                                tool_call={**call, "args": {**args, "report": bound}}
                            )
            if (
                call["name"] == "wait_agent_tasks"
                and "after_cursor" not in call["args"]
                and self.configuration.harness
                and self.configuration.harness.enables("simplified_execution")
            ):
                delivered = request.state.get("task_event_cursor")
                if type(delivered) is int and delivered > 0:
                    # Explicit cursors still support intentional historical reads. The default
                    # starts at the last boundary delivered in this graph's own checkpoint.
                    request = request.override(
                        tool_call={**call, "args": {**call["args"], "after_cursor": delivered}}
                    )
            if call["name"] == "manage_context":
                from .context_tools import (
                    active_history,
                )

                history_token = active_history.set(list(request.state.get("messages", [])))
                try:
                    value = await handler(request)
                finally:
                    active_history.reset(history_token)
            else:
                value = await handler(request)
            if not isinstance(value, ToolMessage):
                raise ServiceError(
                    ErrorCode.INTERNAL_ERROR, "A file tool must return a message.", 500
                )
            result = value
            if (
                call["name"] in {"run_validation", "run_browser"}
                and self.configuration.harness
                and self.configuration.harness.enables("automatic_evidence_binding")
            ):
                from zeekagent.adapters.engines.langgraph.verification.evidence_index import (
                    record_observation,
                )

                record_observation(value, state.operation, self.observer.invocation_id)
            if self.configuration.harness and self.configuration.harness.enables("dynamic_tools"):
                from zeekagent.adapters.engines.langgraph.tool_selection import keep_selection

                keep_selection(value, call["name"], self.observer.invocation_id)
        except GraphInterrupt:
            cancelled = suspended = True
            raise
        except (asyncio.CancelledError, SteeringBoundary):
            cancelled = True
            raise
        except (ServiceError, OSError, ValueError) as error:
            from zeekagent.adapters.engines.langgraph.agent.internal.tasks.task_scope_guard import (
                suspend_child,
            )
            from zeekagent.adapters.storage.api.task_scope_admission import TaskScopeDenied

            if (
                isinstance(error, TaskScopeDenied)
                and self.configuration.delegation_task_id is not None
            ):
                cancelled = suspended = True
                suspend_child(error)
            if isinstance(error, ServiceError) and error.details.get("recovery_required"):
                raise
            text = (
                error.message
                if isinstance(error, ServiceError)
                else tool_validation_message(error)
                if isinstance(error, ValidationError)
                else "The file operation could not complete."
            )
            if isinstance(error, ServiceError) and "validation_blocker" in error.details:
                failure_data = {"validation_blocker": error.details["validation_blocker"]}
                text = canonical_json({"error": error.code, "message": text, **failure_data})
            elif isinstance(error, ServiceError) and (
                "allowed_actions" in error.details
                or "admitted_read_path" in error.details
                or error.details.get("reason") == "command_inputs_unavailable"
            ):
                text = canonical_json(
                    {"error": error.code, "message": text, "details": error.details}
                )
            result = ToolMessage(content=text, tool_call_id=call["id"], status="error")
        finally:
            if result is not None:
                result = reviewed_result(result)
                bind_tool_observation(result, call["name"], self.run, self.observer.invocation_id)
            review_context = editable_review.get()
            edited_from = review_context.edited_from if review_context else None
            await complete_cleanup(
                settle_tool(
                    self,
                    call,
                    state,
                    result,
                    cancelled=cancelled,
                    suspended=suspended,
                    failure_data=failure_data,
                    edited_from=edited_from,
                )
            )
        assert result is not None
        return result

    async def event(self, call: Any, attempt_id: str, status: str) -> None:
        state = self.active_call.get()
        async with self.journal.database.transaction() as transaction:
            invocation = await get_invocation(transaction.connection, self.observer.invocation_id)
            await execution_event(
                transaction,
                self.run,
                invocation,
                "tool.execution",
                tool_event(call, state, status),
                attempt_id,
            )


class FileContextMiddleware(AgentMiddleware[AgentState[Any], Any]):
    """Expose instruction projection to models that cannot call tools."""

    state_schema = SkillState

    def __init__(self, source: FileToolMiddleware) -> None:
        self.source = source

    async def abefore_model(self, state: AgentState[Any], runtime: Any) -> dict[str, Any] | None:
        return await self.source.abefore_model(state, runtime)

    async def awrap_model_call(
        self,
        request: ModelRequest[Any],
        handler: Callable[[ModelRequest[Any]], Awaitable[ModelResponse[Any]]],
    ) -> ModelResponse[Any]:
        return await self.source.awrap_model_call(request, handler)
