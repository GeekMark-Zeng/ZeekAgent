"""Native tool middleware binding reads to durable runs and ready copies."""

import asyncio
import json
from collections.abc import Awaitable, Callable
from contextlib import asynccontextmanager
from contextvars import ContextVar
from pathlib import Path
from typing import Annotated, Any, Literal

import httpx
from langchain.agents.middleware import AgentMiddleware, AgentState, ModelRequest, ModelResponse
from langchain.agents.middleware.types import ToolCallRequest
from langchain_core.messages import ToolCall, ToolMessage
from langchain_core.tools import BaseTool
from langgraph.errors import GraphInterrupt
from langgraph.types import Command
from pydantic import Field, ValidationError, field_validator
from sqlalchemy import select

from zeekagent.config import AppSettings
from zeekagent.domain.content_search import ContentSearchInput
from zeekagent.domain.contexts import ContextSource
from zeekagent.domain.encoded_files import EncodedReadFileInput, EncodedWriteFileInput
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.file_tools import (
    WRITE_TOOLS,
    BatchedEditFileInput,
    DeleteDirectoryInput,
    DeleteFileInput,
)
from zeekagent.domain.git_tools import GIT_READ_TOOLS, GitDiffInput, GitLogInput, GitStatusInput
from zeekagent.domain.hyper_handoffs import ListHandoffsInput, ReadHandoffInput
from zeekagent.domain.models import Diagnostic, Limits, StrictModel
from zeekagent.domain.processes import (
    GetProcessInput,
    ScopedShellInput,
    StopProcessInput,
)
from zeekagent.domain.resources import ContentBlock
from zeekagent.domain.runs import Run, RunConfiguration
from zeekagent.domain.serialization import canonical_json, new_id
from zeekagent.domain.task_execution import TaskExecutionBinding
from zeekagent.domain.tool_permissions import ToolPermissionSnapshot
from zeekagent.domain.web_tools import ReadArtifactInput, WebFetchInput, WebSearchInput
from zeekagent.domain.working_copies import WorkingCopy
from zeekagent.modules.agent.internal.runtime.coordination_reports import register_report_tool
from zeekagent.modules.agent.internal.runtime.mcp_tools import McpTools
from zeekagent.modules.agent.internal.runtime.pipeline_snapshots import PipelineSnapshots
from zeekagent.modules.agent.internal.runtime.process_tools import process_tool
from zeekagent.modules.agent.internal.runtime.shell_tools import ShellTools
from zeekagent.modules.agent.internal.runtime.skill_context import (
    SkillContext,
    SkillState,
    UseSkillInput,
)
from zeekagent.modules.agent.internal.runtime.task_file_policy import (
    authorize_task_tool,
    prepare_read_view,
)
from zeekagent.modules.agent.internal.runtime.tool_feedback import ToolFeedback
from zeekagent.modules.agent.internal.runtime.tool_model_request import prepare_tool_request
from zeekagent.modules.agent.internal.runtime.tool_observations import bind_tool_observation
from zeekagent.modules.agent.internal.runtime.verification_tools import (
    register_verification_tools,
)
from zeekagent.modules.agent.internal.runtime.web_tools import WebTools
from zeekagent.modules.agent.internal.runtime.workflow_guidance import guard_proposal
from zeekagent.modules.capabilities.files.api.content_search import ContentSearch
from zeekagent.modules.capabilities.files.api.encoded_files import read_encoded_file
from zeekagent.modules.capabilities.files.api.file_reads import ReadOnlyFiles
from zeekagent.modules.capabilities.files.api.file_writes import FileWrites
from zeekagent.modules.capabilities.files.api.git_reads import GitReads
from zeekagent.modules.capabilities.files.api.workspace_git import CaptureControl
from zeekagent.modules.context.api.instruction_context import InstructionContext
from zeekagent.modules.contracts.api.cleanup import complete_cleanup
from zeekagent.modules.contracts.api.permissions import ActionFacts, HardLimit
from zeekagent.modules.execution.api.agent_policy import AgentPolicy
from zeekagent.modules.execution.api.approval_editing import editable_review
from zeekagent.modules.execution.api.approvals import ApprovalService
from zeekagent.modules.execution.api.credentials import CredentialService
from zeekagent.modules.execution.api.event_projection import GraphEventProjection
from zeekagent.modules.execution.api.external_reads import READ_NAMES, ExternalReads
from zeekagent.modules.execution.api.external_writes import EXTERNAL_WRITE_NAMES, ExternalWrites
from zeekagent.modules.execution.api.file_mutations import FileMutationCall, FileMutationService
from zeekagent.modules.execution.api.human_tools import AskUserInput, ask_user, review_operation
from zeekagent.modules.execution.api.mcp_connections import McpConnectionService
from zeekagent.modules.execution.api.model_observer import ModelObserver
from zeekagent.modules.execution.api.model_selection import ModelResolver
from zeekagent.modules.execution.api.operations import OperationService
from zeekagent.modules.execution.api.permissions import PermissionPolicy
from zeekagent.modules.execution.api.policy import SteeringBoundary
from zeekagent.modules.execution.api.processes import ProcessService
from zeekagent.modules.execution.api.review_dispatch import prepare_reviewed_call, reviewed_result
from zeekagent.modules.execution.api.run_inputs import RunInputService
from zeekagent.modules.execution.api.session_permissions import current_permissions
from zeekagent.modules.execution.api.skills import SkillService
from zeekagent.modules.execution.api.task_read_scope import single_admitted_file
from zeekagent.modules.execution.api.task_read_view import TaskReadView
from zeekagent.modules.execution.api.tool_argument_recovery import recover_tool_arguments
from zeekagent.modules.execution.api.tool_contracts import create_runtime_tool
from zeekagent.modules.execution.api.tool_validation import tool_validation_message
from zeekagent.modules.execution.api.working_copies import owned_thread
from zeekagent.modules.storage.api.artifacts import ArtifactService
from zeekagent.modules.storage.api.conversation_tables import sessions
from zeekagent.modules.storage.api.execution import require_running
from zeekagent.modules.storage.api.execution_repository import execution_event, get_invocation
from zeekagent.modules.storage.api.file_snapshots import SnapshotContentStore
from zeekagent.modules.storage.api.fork_tables import copy_snapshot_cursors
from zeekagent.modules.storage.api.handoff_reads import HandoffReader
from zeekagent.modules.storage.api.history import HistoryService
from zeekagent.modules.storage.api.run_repository import run_record, run_row
from zeekagent.modules.storage.api.workflow_activity import workflow_in_progress
from zeekagent.modules.storage.api.working_copy_tables import working_copies

READ_TOOLS = frozenset({"read_file", "list_directory", "search_files", "search_content"})
PathArgument = Annotated[str, Field(min_length=1, max_length=4096)]


class ListDirectoryInput(StrictModel):
    path: PathArgument = "."
    limit: Annotated[int, Field(strict=True, ge=1, le=1000)] = 200


class SearchFilesInput(StrictModel):
    pattern: Annotated[str, Field(min_length=1, max_length=1024)]
    limit: Annotated[int, Field(strict=True, ge=1, le=1000)] = 200

    @field_validator("pattern")
    @classmethod
    def single_positive_pattern(cls, value: str) -> str:
        if value.startswith(("!", "#")) or any(char in value for char in "\r\n\x00"):
            raise ValueError("Use one positive gitwildmatch pattern.")
        return value


class ScopedSearchFilesInput(SearchFilesInput):
    path: PathArgument = "."


class FileToolMiddleware(AgentMiddleware[AgentState[Any], Any]):
    state_schema = SkillState
    tools: list[BaseTool]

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
        self.tools = []
        self.external: dict[str, Callable[[FileMutationCall, dict[str, Any]], Awaitable[Any]]] = {}
        self.mcp = (
            McpTools(mcp_connections, run, configuration, observer.invocation_id)
            if (mcp_connections is not None)
            else None
        )
        self.mcp_bindings = {item.tool.id: item for item in configuration.mcp_tools}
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
        from zeekagent.modules.agent.internal.runtime.execution_preflight import ExecutionPreflight

        self.execution_preflight = ExecutionPreflight()
        self.feedback = ToolFeedback(self)

    async def prepare(self) -> None:
        self.has_module_pipeline = False
        if self.configuration.development_id:
            from zeekagent.modules.storage.api.module_pipeline import load_pipeline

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
        self.feedback.register()
        if (
            self.run.execution_limit
            and not self.configuration.task_binding
            and not self.configuration.parent_agent_binding
        ):
            handoffs = HandoffReader(self.web.artifacts, self.run, self.observer.invocation_id)
            register_report_tool(self)
            if await handoffs.available():

                async def list_handoffs(call: FileMutationCall, arguments: dict[str, Any]) -> Any:
                    return await handoffs.listing(ListHandoffsInput.model_validate(arguments))

                async def read_handoff(call: FileMutationCall, arguments: dict[str, Any]) -> Any:
                    return await handoffs.read(ReadHandoffInput.model_validate(arguments))

                for name, handler, handoff_schema, help_text in (
                    (
                        "list_handoffs",
                        list_handoffs,
                        ListHandoffsInput,
                        "List immutable files delivered to this work item. "
                        "Pass next_cursor as after to read the next page.",
                    ),
                    (
                        "read_handoff",
                        read_handoff,
                        ReadHandoffInput,
                        "Read a delivered file by its handoff ID. "
                        "UTF-8 offsets count characters. Base64 offsets count bytes.",
                    ),
                ):
                    if all(
                        bound.allowed_tools is None or name in bound.allowed_tools
                        for bound in self.frozen.limits("frozen")
                    ):
                        self.external[name] = handler
                        self.tools.append(
                            create_runtime_tool(
                                coroutine=self.executor(name),
                                name=name,
                                description=help_text,
                                args_schema=handoff_schema,
                            )
                        )
        if self.mcp is not None:
            for binding in self.mcp_bindings.values():
                if self.mcp.eligible(binding):
                    self.tools.append(
                        create_runtime_tool(
                            coroutine=self.executor(binding.tool.id),
                            name=binding.tool.id,
                            description=(
                                binding.tool.qualified_name + ": " + binding.tool.description
                            ),
                            args_schema=binding.tool.input_schema,
                            metadata={
                                "mcp": {
                                    "server_id": binding.server.id,
                                    "tool_name": binding.tool.name,
                                }
                            },
                        )
                    )
        if self.skill_context is not None and self.configuration.skills:

            async def load_skill(call: FileMutationCall, arguments: dict[str, Any]) -> Any:
                assert self.skill_context is not None
                return await self.skill_context.load(arguments["name"])

            self.external["use_skill"] = load_skill
            if all(
                limit.allowed_tools is None or "use_skill" in limit.allowed_tools
                for limit in self.frozen.limits("frozen")
            ):
                self.tools.append(
                    create_runtime_tool(
                        coroutine=self.executor("use_skill"),
                        name="use_skill",
                        description="Load an available skill's complete instructions and resource "
                        "paths. This does not grant tool permissions.",
                        args_schema=UseSkillInput,
                        examples=[{"name": str(self.configuration.skills[0]["id"])}],
                    )
                )
        for name, description, web_schema in (
            (
                "read_artifact",
                "Read owned immutable text or an image with a vision-capable model. "
                "Image reads return the original pixels; omit offset and max_chars for images. "
                "Inspect saved screenshots by artifact_id instead of rerunning browser actions. "
                "Without max_chars, return up to 16384 characters. Follow next_offset for the "
                "rest; use explicit offset and max_chars for a smaller selected passage.",
                ReadArtifactInput,
            ),
            (
                "web_fetch",
                "Fetch one HTTP(S) page after target authorization. Redirect targets "
                "are authorized separately. Returns bounded text and a complete artifact. "
                "allow_private requests one-time approval for private network access.",
                WebFetchInput,
            ),
            (
                "web_search",
                "Search the web using configured Tavily or Brave credentials. "
                "Returns bounded results, provider usage, and a complete JSON artifact.",
                WebSearchInput,
            ),
        ):
            if all(
                limit.allowed_tools is None or name in limit.allowed_tools
                for limit in self.frozen.limits("frozen")
            ):
                self.tools.append(
                    create_runtime_tool(
                        coroutine=self.executor(name),
                        name=name,
                        description=description,
                        args_schema=web_schema,
                    )
                )
        if all(
            limit.allowed_tools is None or "ask_user" in limit.allowed_tools
            for limit in self.frozen.limits("frozen")
        ):
            self.tools.append(
                create_runtime_tool(
                    coroutine=self.executor("ask_user"),
                    name="ask_user",
                    description="Ask the user a question and durably wait for a textual answer. "
                    "Options are suggestions; a free-text answer is allowed.",
                    args_schema=AskUserInput,
                )
            )
        copy = await self.copy()
        if copy is None:
            self.external_writes.register()
            for name, read_schema in (
                ("read_file", EncodedReadFileInput),
                ("list_directory", ListDirectoryInput),
                ("search_files", ScopedSearchFilesInput),
                ("search_content", ContentSearchInput),
            ):
                if all(
                    limit.allowed_tools is None or name in limit.allowed_tools
                    for limit in self.frozen.limits("frozen")
                ):
                    self.tools.append(
                        create_runtime_tool(
                            coroutine=self.executor(name),
                            name=name,
                            description="Read an absolute local path within granted scope."
                            " Outside access can require review. "
                            "Search patterns use path as root. "
                            "read_file also accepts declared skill:// resources.",
                            args_schema=read_schema,
                            external_paths=True,
                        )
                    )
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
        from zeekagent.modules.execution.api.development_locks import workspace_file_lock

        self.file_lock = workspace_file_lock(self.journal.database, self.files.root)
        artifacts = ArtifactService(self.journal.database, self.settings)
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
            from zeekagent.modules.agent.internal.runtime.snapshot_tool_registration import (
                register_snapshot_tools,
            )

            register_snapshot_tools(self)
        definitions: list[tuple[str, str, type[StrictModel]]] = [
            (
                "read_file",
                (
                    "Read UTF-8 text by one-based lines (start_line=1). Without max_lines, "
                    "finish a small file within 2000 lines and the output byte limit, otherwise "
                    "return up to 200 lines. Explicit max_lines selects a page. "
                    "For text, omit offset, max_bytes and expected_digest; these are binary-only. "
                    "Use encoding=base64 for raw bytes (offset=0, max_bytes=32768). "
                    "Use only the selected pagination mode. Base64 pages return the whole-file "
                    "digest; pass it as expected_digest on later pages to detect changed files."
                ),
                (EncodedReadFileInput),
            ),
            (
                "list_directory",
                "List direct children of a session copy directory.",
                ListDirectoryInput,
            ),
            (
                "search_files",
                "Find copy files by gitwildmatch pattern, respecting nested gitignore.",
                (ScopedSearchFilesInput),
            ),
        ]
        definitions.append(
            (
                "search_content",
                "Search text inside the copy and local gitignore scope. Defaults to literal "
                "matching: set regex=true for alternation (a|b), anchors or other regular "
                "expressions; without it, | and other metacharacters are literal text. "
                "Regex and case-insensitive modes require ripgrep. "
                "Results are bounded line previews.",
                ContentSearchInput,
            )
        )
        definitions.append(
            (
                "write_file",
                "Create UTF-8 text (default) or raw bytes using encoding=base64 and "
                "canonical standard Base64 content. Overwrite with the whole-file "
                "expected_digest from read_file; null requires an absent file. "
                "To reuse exact existing bytes, omit content and provide source_path plus "
                "its current source_digest instead; source read permission is required. "
                "Source and destination are relative keys in this invocation's permitted view. "
                "Parents are created. Decoded content is limited to 4 MiB or the "
                "configured lower file limit.",
                EncodedWriteFileInput,
            )
        )
        definitions.append(
            (
                "delete_directory",
                "Recursively delete a child directory in the session copy. "
                "Its complete contents are captured and rechecked before deletion. "
                "Optional expected_digest checks a known directory inventory; "
                "Git metadata, links, special files, and the copy root are rejected.",
                DeleteDirectoryInput,
            )
        )
        definitions.extend(
            [
                (
                    "edit_file",
                    (
                        "Apply exact UTF-8 edits to one file with one expected_digest. "
                        "Prefer edits=[{old_text,new_text,replace_all?}, ...] for multiple "
                        "changes: edits apply in order in memory, then commit once; any "
                        "failed match rejects the entire batch. Each match must be unique "
                        "unless that edit sets replace_all=true. Use a one-element edits "
                        "array for a single replacement. Use the digest "
                        "from the latest read or successful write/edit receipt. Never send "
                        "separate edits to the same file with the same stale digest. Include "
                        "enough exact surrounding text to make each target unique; a conflict "
                        "reports match positions and leaves the file and digest unchanged."
                    ),
                    (BatchedEditFileInput),
                ),
                (
                    "delete_file",
                    "Delete one regular file using its current digest. "
                    "Directories are not supported.",
                    DeleteFileInput,
                ),
            ]
        )
        if copy.kind == "worktree":
            definitions.extend(
                [
                    (
                        "git_status",
                        "Read the session copy's Git index/worktree status. Two-character "
                        "status codes use Git porcelain v1. Paths are literal; output is bounded.",
                        GitStatusInput,
                    ),
                    (
                        "git_diff",
                        "Read a bounded tracked-file diff in the session copy against HEAD "
                        "(default), the index (unstaged), or HEAD versus index (staged). Untracked "
                        "content is excluded. External diff and text converters are disabled.",
                        GitDiffInput,
                    ),
                    (
                        "git_log",
                        "Read local commit summaries from the session copy's detached HEAD. "
                        "Use a literal path to filter, and limit/skip to page. Pass the returned "
                        "head as expected_head on later pages. No network access.",
                        GitLogInput,
                    ),
                ]
            )
        definitions.append(
            (
                "run_shell",
                "Run a noninteractive command in the session's selected execution backend. "
                "Choose exactly one command form: program plus argv for direct execution "
                '(for example {"program":"node","argv":["--check","src/app.js"],'
                '"write_paths":[]}), '
                "or command for "
                "shell text. argv contains arguments only, never the program name; "
                "do not supply argv alone or combine command with program. "
                "program must resolve to an executable, not a shell alias or cmdlet. "
                "Prefer file tools for directory listings and file reads; use command for "
                "actual shell syntax. "
                "On Windows builds, write_paths=[] runs in a disposable input snapshot and "
                "discards file effects, safely alongside developers. A finite write_paths list "
                "publishes only exact main-owned files after successful execution and conflict "
                "checks. Scoped commands are foreground, without network or host escalation. "
                "For project tests prefer run_validation directly when available. A completed "
                "scoped command already has a real process receipt; do not repeat the same "
                "covered check just to obtain another receipt type. The verification pipeline "
                "rechecks its inputs, ownership, environment, permissions and coverage. "
                "Omit write_paths for exclusive whole-workspace execution. "
                + (
                    "Native workspace access uses a filesystem boundary and no network. "
                    "For necessary host access, use sandbox_permissions=require_escalated "
                    "with a concrete justification for exact-command review. Isolated "
                    "containers use network_targets and cannot escalate to host execution. "
                )
                + "stdout/stderr are streamed "
                "and saved as artifacts; background returns a managed process ID. "
                "Timeout defaults to the run's tool limit; descendants stop with their owner.",
                (ScopedShellInput),
            )
        )
        definitions.extend(
            [
                (
                    "get_process",
                    "Inspect a process owned by this run, with bounded output previews. "
                    "Optionally wait up to 30 seconds without stopping the process.",
                    GetProcessInput,
                ),
                (
                    "stop_process",
                    "Stop an owned process tree; its output and final status remain available.",
                    StopProcessInput,
                ),
            ]
        )
        from zeekagent.modules.agent.internal.runtime.git_tools import GitTools

        GitTools(self).register(copy)
        admitted_file = single_admitted_file(self.configuration.task_binding)
        for name, description, schema in definitions:
            if name == "write_file":
                description += (
                    " Without expected_digest this is CREATE ONLY and fails if the file exists. "
                    "For overwrite, use the digest from the latest read or successful write/edit "
                    "receipt; do not reread solely for a digest already returned in a receipt."
                )
            if name in EXTERNAL_WRITE_NAMES:
                description += (
                    " Use relative paths for the session copy. Absolute external paths "
                    "require full ceilings and may need review; managed originals and "
                    "service data are excluded."
                )
            if name in READ_NAMES:
                description += (
                    " Paths are relative to this task's snapshot root. Omit the workspace name."
                    if self.read_view is not None
                    else " Paths can be relative to the copy or explicit absolute local paths."
                )
            if all(
                limit.allowed_tools is None or name in limit.allowed_tools
                for limit in self.frozen.limits("frozen")
            ):
                self.tools.append(
                    create_runtime_tool(
                        coroutine=self.executor(name),
                        name=name,
                        description=description,
                        args_schema=schema,
                        examples=[{"path": admitted_file}]
                        if name == "read_file" and admitted_file
                        else None,
                    )
                )

    async def copy(self) -> WorkingCopy | None:
        async with self.journal.database.engine.connect() as connection:
            row = (
                (
                    await connection.execute(
                        select(working_copies.c.snapshot_json, working_copies.c.capture_job_id)
                        .join(sessions, sessions.c.working_copy_id == working_copies.c.id)
                        .where(sessions.c.id == self.run.session_id)
                    )
                )
                .mappings()
                .one_or_none()
            )
        if row is None:
            return None
        copy = WorkingCopy.model_validate(row["snapshot_json"])
        if copy.status != "ready" or row["capture_job_id"] is not None:
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT, "The execution directory is not available.", 409
            )
        return copy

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
            if name in self.external:
                active = self.active_call.get()
                assert active is not None
                result = await self.external[name](active, arguments)
                if name == "wait_agent_tasks" and isinstance(result, dict):
                    from zeekagent.modules.agent.internal.runtime.task_mailbox import (
                        waited_event_message,
                    )

                    repository = getattr(
                        getattr(self.external[name], "__self__", None), "repository", None
                    )
                    if repository is not None:
                        return waited_event_message(
                            repository, active.tool_call_id, arguments, result
                        )
                return result if isinstance(result, ToolMessage) else canonical_json(result)
            if name == "read_artifact":
                from zeekagent.modules.agent.internal.runtime.artifact_readback import (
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
                    from zeekagent.modules.agent.internal.runtime.scoped_commands import (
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
            if self.read_view is not None and name in READ_TOOLS | GIT_READ_TOOLS:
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
        from zeekagent.modules.agent.internal.runtime.task_constraint_intent import (
            resolve_effect_scope,
        )
        from zeekagent.modules.agent.internal.runtime.task_scope_guard import guard_effect

        await resolve_effect_scope()
        await guard_effect(self, name, arguments)
        await authorize_task_tool(self, name, arguments, publication_owner=publication_owner)
        if name in self.mcp_bindings and self.mcp is not None:
            if name not in {tool.name for tool in self.tools}:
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
            if name not in {tool.name for tool in self.tools}:
                raise ServiceError(
                    ErrorCode.PERMISSION_DENIED, "The web tool is not registered.", 403
                )
            await self.web.authorize(name)
            return
        if name == "run_shell":
            if name not in {tool.name for tool in self.tools}:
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
            name in {"ask_user", "get_process", "stop_process", "read_artifact", *self.external}
            or skill_read
        ):
            live = await current_permissions(
                self.resolver,
                self.run.session_id,
                self.run.id,
            )
            if name not in {tool.name for tool in self.tools} or any(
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
            current = run_record(await run_row(connection, self.run.id))
            addressed = False
            if current.execution_limit is not None and not current.pending_input_ids:
                from zeekagent.modules.storage.api.hyperagent_inputs import pending_input_scope

                addressed = bool(await pending_input_scope(connection, current.id))
        require_running(current, self.run.generation)
        if current.pending_input_ids or addressed:
            if self.configuration.delegation_task_id is not None:
                from zeekagent.modules.agent.internal.runtime.task_scope_guard import (
                    current_scope,
                    suspend_child,
                )
                from zeekagent.modules.storage.api.task_scope_admission import TaskScopeDenied

                constraint = await current_scope(self)
                if constraint is not None:
                    suspend_child(
                        TaskScopeDenied("The parent is resolving new user scope.", constraint)
                    )
            if addressed:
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
        return await recover_tool_arguments(await prepare_tool_request(self, request), handler)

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
        if not fresh:
            async with self.journal.database.engine.connect() as connection:
                valid = await connection.scalar(
                    select(copy_snapshot_cursors.c.snapshot_id).where(
                        copy_snapshot_cursors.c.working_copy_id == self.copy_id,
                        copy_snapshot_cursors.c.snapshot_epoch
                        == copy_snapshot_cursors.c.effect_epoch,
                    )
                )
            if valid is not None:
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
            source = next(
                (
                    value
                    for value in reversed(list(self.observer.calls.values()))
                    if value.output is not None
                    and any(
                        call["id"] == request.tool_call["id"] for call in value.output.tool_calls
                    )
                ),
                None,
            )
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
            tool = next((tool for tool in self.tools if tool.name == name), None)
            if (tool is not None) and (
                name in WRITE_TOOLS
                or name == "run_shell"
                or name in self.mcp_bindings
                or (name in READ_NAMES)
            ):
                request, call.logical_key, review = await prepare_reviewed_call(
                    self.journal.database,
                    self.run,
                    self.observer.invocation_id,
                    request,
                    call.logical_key,
                    tool,
                    mcp=name in self.mcp_bindings,
                )
            token = self.active_call.set(call)
            review_token = editable_review.set(review)
            try:
                return await self.dispatch(request, handler)
            finally:
                editable_review.reset(review_token)
                self.active_call.reset(token)

    @asynccontextmanager
    async def tool_lock(self, name: str):  # type: ignore[no-untyped-def]
        if self.private_read_tool(name):
            async with self.read_view_lock:
                yield
        elif self.uses_file_lock(name):
            async with self.file_lock:
                yield
        else:
            yield

    def private_read_tool(self, name: str) -> bool:
        return self.read_view is not None and name in READ_TOOLS | GIT_READ_TOOLS

    def logical_call_key(self, call: ToolCall, default: str) -> str:
        return default

    def uses_file_lock(self, name: str) -> bool:
        from zeekagent.modules.agent.internal.runtime.mcp_tools import writable_container

        if name == "run_shell" or self.private_read_tool(name):
            # Shell dispatch locks only live effects; snapshot processes must not hold this lock.
            return False
        if self.configuration.task_scope_required and name in self.mcp_bindings:
            return True
        writable_mcp = name in self.mcp_bindings and writable_container(self.mcp_bindings[name])
        return writable_mcp or (name not in self.external and name not in self.mcp_bindings)

    async def dispatch(
        self,
        request: ToolCallRequest,
        handler: Callable[[ToolCallRequest], Awaitable[ToolMessage | Command[Any]]],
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
            if not any(tool.name == call["name"] for tool in self.tools):
                await self.feedback.reject(call["name"], call["id"])
            from zeekagent.modules.execution.api.user_decisions import guard_completion_tool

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
                from zeekagent.modules.execution.api.task_contract_guidance import (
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
                from zeekagent.modules.agent.internal.runtime.source_citations import (
                    source_tool_request,
                )

                request = source_tool_request(request)
            value = await handler(request)
            if not isinstance(value, ToolMessage):
                raise ServiceError(
                    ErrorCode.INTERNAL_ERROR, "A file tool must return a message.", 500
                )
            result = value
        except GraphInterrupt:
            cancelled = suspended = True
            raise
        except (asyncio.CancelledError, SteeringBoundary):
            cancelled = True
            raise
        except (ServiceError, OSError, ValueError) as error:
            from zeekagent.modules.agent.internal.runtime.task_scope_guard import suspend_child
            from zeekagent.modules.storage.api.task_scope_admission import TaskScopeDenied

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
            status: Literal["succeeded", "failed", "cancelled"] = (
                "cancelled"
                if cancelled
                else (
                    "succeeded" if result is not None and result.status == "success" else "failed"
                )
            )
            await complete_cleanup(
                self.journal.finish_attempt(
                    attempt.id,
                    status,
                    error=None
                    if status == "succeeded"
                    else Diagnostic(
                        code="tool_suspended" if suspended else "tool_" + status,
                        message="The tool is suspended at a native interrupt."
                        if suspended
                        else "The tool did not complete successfully.",
                        severity="info" if suspended else "error",
                    ),
                )
            )
            if result is not None:
                if result.status == "success" and call["name"] != "search_tools":
                    await self.capture_boundary(lock_held=self.uses_file_lock(call["name"]))
                receipt = state.operation.result if state.operation else None
                native_artifact = (
                    result.artifact.get("artifact_id")
                    if isinstance(result.artifact, dict)
                    and any(
                        result.artifact.get(flag) is True
                        for flag in ("native_mcp_result", "native_tool_result")
                    )
                    else None
                )
                artifact_id = (
                    (
                        receipt.get("artifact_id")
                        or receipt.get("after_file_artifact_id")
                        or receipt.get("before_file_artifact_id")
                    )
                    if isinstance(receipt, dict)
                    else None
                )
                artifact_id = native_artifact or artifact_id
                native_preview = (
                    result.artifact.get("preview")
                    if native_artifact and isinstance(result.artifact, dict)
                    else None
                )
                async with self.journal.database.transaction() as transaction:
                    message = await HistoryService(self.journal.database).record_message(
                        transaction,
                        self.run.session_id,
                        "tool",
                        [
                            ContentBlock(
                                type="tool_result",
                                tool_call_id=call["id"],
                                tool_name=call["name"],
                                artifact_id=artifact_id if isinstance(artifact_id, str) else None,
                                text=(
                                    native_preview
                                    if isinstance(native_preview, str)
                                    else json.dumps(result.content, ensure_ascii=False)[:2000]
                                    if (call["name"] in self.mcp_bindings or native_artifact)
                                    and artifact_id
                                    else result.content
                                    if isinstance(result.content, str)
                                    else json.dumps(result.content, ensure_ascii=False)
                                ),
                                data={
                                    "status": result.status,
                                    **failure_data,
                                    "operation_id": state.operation.id if state.operation else None,
                                    **(
                                        {"edited_from_approval_id": edited_from}
                                        if edited_from is not None
                                        else {}
                                    ),
                                    **(
                                        {
                                            "native_tool_result"
                                            if native_artifact
                                            and result.artifact.get("native_tool_result")
                                            else "native_mcp_result": True
                                        }
                                        if (call["name"] in self.mcp_bindings or native_artifact)
                                        and artifact_id
                                        else {}
                                    ),
                                },
                            )
                        ],
                        turn_id=self.run.turn_id,
                        invocation_id=self.observer.invocation_id,
                        attempt_id=attempt.id,
                        agent_name=self.configuration.agent_ref,
                    )
                    invocation = await get_invocation(
                        transaction.connection, self.observer.invocation_id
                    )
                    await execution_event(
                        transaction,
                        self.run,
                        invocation,
                        "message.completed",
                        {
                            "message_id": message.id,
                            "content_digest": message.content_digest,
                            "message_url": "/api/v1/messages/" + message.id,
                        },
                        attempt.id,
                    )
                result.id = message.id
                self.observer.message_sources.append(
                    ContextSource(
                        id=message.id, version=message.version, digest=message.content_digest
                    )
                )
            if not suspended:
                await self.event(
                    call,
                    attempt.id,
                    "unknown"
                    if state.operation and state.operation.status == "unknown"
                    else "succeeded"
                    if status == "succeeded"
                    else "failed",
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
                {
                    "tool_call_id": call["id"],
                    "tool_name": call["name"],
                    "operation_id": state.operation.id if state and state.operation else None,
                    "status": status,
                    "input": call["args"],
                },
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
