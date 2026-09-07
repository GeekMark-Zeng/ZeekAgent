"""Native tool middleware binding reads to durable runs and ready copies."""

import asyncio
import json
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Annotated, Any, Literal

from langchain.agents.middleware import AgentMiddleware, AgentState, ModelRequest, ModelResponse
from langchain.agents.middleware.types import ToolCallRequest
from langchain_core.messages import ToolMessage
from langchain_core.tools import BaseTool, StructuredTool
from langgraph.types import Command
from pydantic import Field, field_validator
from sqlalchemy import select

from zeekagent.application.execution import require_running
from zeekagent.application.history import HistoryService
from zeekagent.application.working_copies import owned_thread
from zeekagent.config import AppSettings
from zeekagent.configuration.model_selection import ModelResolver
from zeekagent.configuration.tool_permissions import tool_permissions
from zeekagent.domain.contexts import ContextSource
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.models import Diagnostic, Limits, StrictModel
from zeekagent.domain.resources import ContentBlock
from zeekagent.domain.runs import Run, RunConfiguration
from zeekagent.domain.serialization import canonical_json, new_id
from zeekagent.domain.tool_permissions import ToolPermissionSnapshot
from zeekagent.domain.working_copies import WorkingCopy
from zeekagent.integrations.file_reads import ReadOnlyFiles
from zeekagent.persistence.conversation_tables import sessions
from zeekagent.persistence.execution_repository import execution_event, get_invocation
from zeekagent.persistence.run_repository import run_record, run_row
from zeekagent.persistence.working_copy_tables import working_copies
from zeekagent.persistence.workspace_git import CaptureControl
from zeekagent.runtime.event_projection import GraphEventProjection
from zeekagent.runtime.model_observer import ModelObserver
from zeekagent.runtime.policy import SteeringBoundary
from zeekagent.security.permissions import ActionFacts, HardLimit, PermissionPolicy

READ_TOOLS = frozenset({"read_file", "list_directory", "search_files"})
PathArgument = Annotated[str, Field(min_length=1, max_length=4096)]


class ReadFileInput(StrictModel):
    path: PathArgument
    start_line: Annotated[int, Field(strict=True, ge=1)] = 1
    max_lines: Annotated[int, Field(strict=True, ge=1, le=2000)] = 200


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


class FileToolMiddleware(AgentMiddleware[AgentState[Any], Any]):
    tools: list[BaseTool]

    def __init__(
        self,
        run: Run,
        configuration: RunConfiguration,
        settings: AppSettings,
        observer: ModelObserver,
        projection: GraphEventProjection,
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
        self.copy_id: str | None = None
        self.tools = []

    async def prepare(self) -> None:
        copy = await self.copy()
        if copy is None:
            return
        self.copy_id = copy.id
        self.files = await asyncio.to_thread(
            ReadOnlyFiles,
            Path(copy.root_path),
            max_file_bytes=min(self.settings.working_copies.max_file_bytes, 4 * 1024 * 1024),
            max_entries=self.settings.working_copies.max_files,
        )
        definitions: list[tuple[str, str, type[StrictModel]]] = [
            (
                "read_file",
                "Read UTF-8 text in the session copy using one-based lines.",
                ReadFileInput,
            ),
            (
                "list_directory",
                "List direct children of a session copy directory.",
                ListDirectoryInput,
            ),
            (
                "search_files",
                "Find copy files by gitwildmatch pattern, respecting nested gitignore.",
                SearchFilesInput,
            ),
        ]
        for name, description, schema in definitions:
            if all(
                limit.allowed_tools is None or name in limit.allowed_tools
                for limit in self.frozen.limits("frozen")
            ):
                self.tools.append(
                    StructuredTool.from_function(
                        coroutine=self.executor(name),
                        name=name,
                        description=description,
                        args_schema=schema,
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
                ErrorCode.DEPENDENCY_CONFLICT, "The working copy is not available.", 409
            )
        return copy

    def executor(self, name: str) -> Callable[..., Awaitable[str]]:
        async def execute(**arguments: Any) -> str:
            assert self.files is not None
            control = CaptureControl(
                Limits.model_validate(self.configuration.limits).tool_timeout_seconds
            )
            method = getattr(self.files, name)
            result = await owned_thread(lambda: method(**arguments, control=control), control)
            encoded = canonical_json(result)
            if len(encoded.encode("utf-8")) > 128 * 1024:
                raise ServiceError(
                    ErrorCode.CAPACITY_EXCEEDED, "Tool output exceeded its limit.", 413
                )
            return encoded

        return execute

    async def authorize(self, name: str, arguments: dict[str, Any]) -> None:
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
        user, workspace = await self.resolver.documents(self.configuration.workspace_id)
        live = tool_permissions(user, workspace)
        path = arguments.get("path", ".")
        if not isinstance(path, str):
            raise ServiceError(ErrorCode.INVALID_REQUEST, "A path must be a string.", 422)
        action = ActionFacts(name, "file_read", (Path(path),), read_only=True)
        limits = (
            HardLimit("registered read tools", "workspace_readonly", READ_TOOLS),
            *self.frozen.limits("frozen"),
            *live.limits("live"),
        )
        for settings in (self.frozen.user, self.frozen.workspace, live.user, live.workspace):
            decision = await asyncio.to_thread(
                PermissionPolicy().evaluate,
                action,
                workspace=self.files.root,
                automatic=settings.automatic_level,
                limits=limits,
                mode="plan" if self.configuration.mode == "plan" else "build",
            )
            if decision.disposition != "allow":
                raise ServiceError(ErrorCode.PERMISSION_DENIED, decision.reason, 403)
        async with self.journal.database.engine.connect() as connection:
            current = run_record(await run_row(connection, self.run.id))
        require_running(current, self.run.generation)
        if current.pending_input_ids:
            raise SteeringBoundary()

    async def awrap_model_call(
        self,
        request: ModelRequest[Any],
        handler: Callable[[ModelRequest[Any]], Awaitable[ModelResponse[Any]]],
    ) -> ModelResponse[Any]:
        await self.projection.settle_completed()
        return await handler(request)

    async def awrap_tool_call(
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
        result: ToolMessage | None = None
        cancelled = False
        try:
            await self.authorize(call["name"], call["args"])
            await self.event(call, attempt.id, "running")
            value = await handler(request)
            if not isinstance(value, ToolMessage):
                raise ServiceError(
                    ErrorCode.INTERNAL_ERROR, "A read tool must return a message.", 500
                )
            result = value
        except (asyncio.CancelledError, SteeringBoundary):
            cancelled = True
            raise
        except (ServiceError, OSError, ValueError) as error:
            text = (
                error.message
                if isinstance(error, ServiceError)
                else "The file read could not complete."
            )
            result = ToolMessage(content=text, tool_call_id=call["id"], status="error")
        finally:
            status: Literal["succeeded", "failed", "cancelled"] = (
                "cancelled"
                if cancelled
                else (
                    "succeeded" if result is not None and result.status == "success" else "failed"
                )
            )
            await self.journal.finish_attempt(
                attempt.id,
                status,
                error=None
                if status == "succeeded"
                else Diagnostic(
                    code="tool_" + status,
                    message="The tool did not complete successfully.",
                    severity="error",
                ),
            )
            if result is not None:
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
                                text=result.content
                                if isinstance(result.content, str)
                                else json.dumps(result.content, ensure_ascii=False),
                                data={"status": result.status},
                            )
                        ],
                        turn_id=self.run.turn_id,
                        invocation_id=self.observer.invocation_id,
                        attempt_id=attempt.id,
                        agent_name="builtin:" + self.configuration.mode,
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
            await self.event(call, attempt.id, "succeeded" if status == "succeeded" else "failed")
        assert result is not None
        return result

    async def event(self, call: Any, attempt_id: str, status: str) -> None:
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
                    "operation_id": None,
                    "status": status,
                    "input": call["args"],
                },
                attempt_id,
            )
