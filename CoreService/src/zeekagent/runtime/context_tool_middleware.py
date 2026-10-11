"""Bound tool text before provider dispatch and persist the native projected state."""

from collections.abc import Awaitable, Callable
from typing import Any

from langchain.agents.middleware import AgentMiddleware, AgentState, ModelRequest, ModelResponse
from langchain_core.messages import AIMessage, AnyMessage, ToolMessage
from sqlalchemy import select

from zeekagent.application.artifacts import ArtifactService
from zeekagent.application.context_artifacts import publish_context_artifact
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.models import Diagnostic
from zeekagent.domain.resources import Message
from zeekagent.domain.runs import Run
from zeekagent.domain.serialization import canonical_json, content_digest
from zeekagent.persistence.conversation_tables import session_messages
from zeekagent.persistence.history_queries import message_view
from zeekagent.runtime.mcp_content import McpResultLoader
from zeekagent.runtime.model_observer import ModelObserver
from zeekagent.runtime.tool_previews import project_tool_previews
from zeekagent.runtime.write_history import (
    EXPANDED_INLINE_SNAPSHOT_BYTES,
    MAX_INLINE_SNAPSHOT_BYTES,
    project_write_history,
)

MAX_INLINE_FILE_PAGE_CHARS = 8192


class ContextToolMiddleware(AgentMiddleware[AgentState[Any], Any]):
    def __init__(
        self,
        artifacts: ArtifactService,
        run: Run,
        observer: ModelObserver,
        context_epoch: int,
        max_chars: int,
        *,
        file_tool_version: int = 0,
    ) -> None:
        self.artifacts, self.run, self.observer = artifacts, run, observer
        self.context_epoch, self.max_chars = context_epoch, max_chars
        self.file_tool_version = file_tool_version
        self.input_artifacts: dict[str, str] = {}

    async def awrap_model_call(
        self,
        request: ModelRequest[Any],
        handler: Callable[[ModelRequest[Any]], Awaitable[ModelResponse[Any]]],
    ) -> ModelResponse[Any]:
        async with self.artifacts.database.engine.connect() as connection:
            pinned = set(
                await connection.scalars(
                    select(session_messages.c.message_id).where(
                        session_messages.c.session_id == self.run.session_id,
                        session_messages.c.context_epoch == self.context_epoch,
                        session_messages.c.pinned.is_(True),
                    )
                )
            )
            originals = {
                item.id: item
                for row in await connection.scalars(
                    message_view(self.run.session_id).where(
                        session_messages.c.context_epoch == self.context_epoch,
                        session_messages.c.message_id.in_(pinned),
                    )
                )
                if (item := Message.model_validate(row)).role == "tool"
            }

        async def publish(message: ToolMessage) -> str:
            assert isinstance(message.content, str)
            artifact = await publish_context_artifact(
                self.artifacts,
                self.run,
                self.observer.invocation_id,
                content_digest({"message_id": message.id, "content": message.content}),
                message.content.encode("utf-8"),
                "tool_output",
            )
            return artifact.id

        projected: list[AnyMessage] = []
        previews = []
        calls: dict[str, str] = {}
        for message in request.messages:
            if isinstance(message, AIMessage):
                calls = {
                    identifier: item["name"]
                    for item in message.tool_calls
                    if isinstance(identifier := item.get("id"), str)
                }
            saved = message.additional_kwargs.get("zeek_tool_preview")
            # Preserve useful small file pages without unbounding large results or
            # restoring a large legacy preview into a small model context.
            small_file_page = (
                isinstance(message, ToolMessage)
                and calls.get(message.tool_call_id) == "read_file"
                and isinstance(message.content, str)
                and len(message.content) <= MAX_INLINE_FILE_PAGE_CHARS
                and (
                    saved is None
                    or (
                        isinstance(saved, dict)
                        and isinstance(saved.get("original_chars"), int)
                        and 0 < saved["original_chars"] <= MAX_INLINE_FILE_PAGE_CHARS
                    )
                )
            )
            if isinstance(message, ToolMessage) and (
                small_file_page
                or calls.get(message.tool_call_id)
                in {
                    "web_fetch",
                    "web_search",
                    "read_artifact",
                    "run_shell",
                    "get_process",
                }
            ):
                # These tools already own bounded previews or explicit paging semantics.
                saved = message.additional_kwargs.get("zeek_tool_preview")
                if (
                    isinstance(saved, dict)
                    and isinstance(saved.get("artifact_id"), str)
                    and isinstance(message.content, str)
                ):
                    artifact, data = await self.artifacts.content(saved["artifact_id"])
                    content = data.decode("utf-8")
                    if (
                        artifact.origin.get("kind") != "context"
                        or artifact.origin.get("purpose") != "tool_output"
                        or artifact.origin.get("session_id") != self.run.session_id
                        or saved.get("projection_digest") != content_digest(message.content)
                        or saved.get("original_chars") != len(content)
                    ):
                        raise ServiceError(
                            ErrorCode.DEPENDENCY_CONFLICT,
                            "The saved tool preview cannot be restored in this scope.",
                            409,
                        )
                    message = message.model_copy(
                        update={
                            "content": content,
                            "additional_kwargs": {
                                key: value
                                for key, value in message.additional_kwargs.items()
                                if key != "zeek_tool_preview"
                            },
                        }
                    )
                projected.append(message)
                continue
            identifier = self.observer.source_aliases.get(message.id or "", message.id)
            if identifier in pinned:
                original = originals.get(identifier or "")
                if isinstance(message, ToolMessage) and original is not None:
                    block = next(
                        (
                            item
                            for item in original.content_blocks
                            if item.tool_call_id == message.tool_call_id
                        ),
                        None,
                    )
                    if block is not None:
                        if (
                            isinstance(block.data, dict)
                            and block.data.get("native_mcp_result") is True
                        ):
                            if block.artifact_id is None:
                                raise ServiceError(
                                    ErrorCode.DEPENDENCY_CONFLICT,
                                    "The pinned MCP result has no artifact.",
                                    409,
                                )
                            restored = await McpResultLoader(self.artifacts)(block.artifact_id)
                            projected.append(restored.model_copy(update={"id": message.id}))
                            continue
                        message = message.model_copy(
                            update={
                                "content": block.text
                                if block.text is not None
                                else canonical_json(block.data),
                                "additional_kwargs": {
                                    key: value
                                    for key, value in message.additional_kwargs.items()
                                    if key != "zeek_tool_preview"
                                },
                            }
                        )
                projected.append(message)
                continue
            values, details = await project_tool_previews(
                [message], max_chars=self.max_chars, publish=publish
            )
            projected.extend(values)
            previews.extend(details)
        self.observer.context_diagnostics = [
            item for item in self.observer.context_diagnostics if item.code != "tool_output_preview"
        ]
        self.observer.context_diagnostics.extend(
            Diagnostic(
                code="tool_output_preview",
                severity="info",
                message="The model receives a bounded preview; the complete tool output "
                "remains in an immutable artifact.",
                details={
                    "message_id": item.message_id,
                    "artifact_id": item.artifact_id,
                    "original_chars": item.original_chars,
                    "retained_chars": item.retained_chars,
                },
            )
            for item in previews
        )
        if self.file_tool_version >= 36:

            async def publish_input(call: dict[str, Any]) -> str:
                key = content_digest(call)
                if key in self.input_artifacts:
                    return self.input_artifacts[key]
                artifact = await publish_context_artifact(
                    self.artifacts,
                    self.run,
                    self.observer.invocation_id,
                    key,
                    canonical_json(call).encode("utf-8"),
                    "tool_input",
                )
                self.input_artifacts[key] = artifact.id
                return artifact.id

            projected, write_details = await project_write_history(
                projected,
                artifacts=self.artifacts,
                session_id=self.run.session_id,
                protected_ids={
                    message.id
                    for message in request.messages
                    if message.id is not None
                    and self.observer.source_aliases.get(message.id, message.id) in pinned
                },
                publish=publish_input,
                max_snapshot_bytes=(
                    EXPANDED_INLINE_SNAPSHOT_BYTES
                    if self.file_tool_version >= 38
                    else MAX_INLINE_SNAPSHOT_BYTES
                ),
            )
            self.observer.context_diagnostics = [
                item for item in self.observer.context_diagnostics if item.code != "write_history"
            ]
            self.observer.context_diagnostics.extend(write_details)
        return await handler(request.override(messages=projected))
