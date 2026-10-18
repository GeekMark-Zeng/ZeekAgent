"""Bound tool text before provider dispatch and persist the native projected state."""

from collections.abc import Awaitable, Callable
from typing import Any

from langchain.agents.middleware import AgentMiddleware, AgentState, ModelRequest, ModelResponse
from langchain_core.messages import AIMessage, AnyMessage, ToolMessage

from zeekagent.application.artifacts import ArtifactService
from zeekagent.application.context_artifacts import publish_context_artifact
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.model_budgets import requested_output_tokens
from zeekagent.domain.models import Diagnostic
from zeekagent.domain.runs import Run, RunConfiguration
from zeekagent.domain.serialization import canonical_json, content_digest
from zeekagent.runtime.context_limits import estimate_input
from zeekagent.runtime.model_observer import ModelObserver
from zeekagent.runtime.tool_previews import project_tool_previews
from zeekagent.runtime.write_history import (
    EXPANDED_INLINE_SNAPSHOT_BYTES,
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
        configuration: RunConfiguration | None = None,
    ) -> None:
        self.artifacts, self.run, self.observer = artifacts, run, observer
        self.context_epoch, self.max_chars = context_epoch, max_chars
        self.configuration = configuration
        self.input_artifacts: dict[str, str] = {}

    def file_page_fits(self, request: ModelRequest[Any], messages: list[AnyMessage]) -> bool:
        if self.configuration is None or self.configuration.model_binding is None:
            return False
        candidates = [self.configuration.model_binding, *self.configuration.fallback_bindings]
        reference = (request.model.metadata or {}).get("zeek_model_ref")
        binding = next((item for item in candidates if item.model_ref == reference), None)
        if binding is None:
            if reference is not None:
                return False
            binding = candidates[0]
        limit = binding.profile.context_window_tokens - requested_output_tokens(
            binding.profile, request.model_settings
        )
        system = [request.system_message] if request.system_message is not None else []
        return estimate_input([system + list(messages)], {"tools": request.tools}).total <= limit

    async def awrap_model_call(
        self,
        request: ModelRequest[Any],
        handler: Callable[[ModelRequest[Any]], Awaitable[ModelResponse[Any]]],
    ) -> ModelResponse[Any]:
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

        async def restore(message: ToolMessage) -> ToolMessage:
            saved = message.additional_kwargs.get("zeek_tool_preview")
            if not (
                isinstance(saved, dict)
                and isinstance(saved.get("artifact_id"), str)
                and isinstance(message.content, str)
            ):
                return message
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
            return message.model_copy(
                update={
                    "content": content,
                    "additional_kwargs": {
                        key: value
                        for key, value in message.additional_kwargs.items()
                        if key != "zeek_tool_preview"
                    },
                }
            )

        projected: list[AnyMessage] = []
        capacity_view = list(request.messages)
        previews = []
        calls: dict[str, str] = {}
        for index, message in enumerate(request.messages):
            if isinstance(message, AIMessage):
                calls = {
                    identifier: item["name"]
                    for item in message.tool_calls
                    if isinstance(identifier := item.get("id"), str)
                }
            file_page = (
                isinstance(message, ToolMessage)
                and calls.get(message.tool_call_id) == "read_file"
                and isinstance(message.content, str)
            )
            if file_page and isinstance(message, ToolMessage):
                complete = await restore(message)
                assert isinstance(complete.content, str)
                candidate = [*capacity_view[:index], complete, *capacity_view[index + 1 :]]
                # Native reads already page by lines and bytes. Preserve that page when
                # the frozen model can accept it; small/unknown models retain previews.
                if len(complete.content) <= MAX_INLINE_FILE_PAGE_CHARS or self.file_page_fits(
                    request, candidate
                ):
                    capacity_view = candidate
                    projected.append(complete)
                    continue
            if isinstance(message, ToolMessage) and (
                calls.get(message.tool_call_id)
                in {
                    "web_fetch",
                    "web_search",
                    "read_artifact",
                    "run_shell",
                    "run_validation",
                    "get_process",
                }
            ):
                # These tools already own bounded previews or explicit paging semantics.
                projected.append(await restore(message))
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
            publish=publish_input,
            max_snapshot_bytes=(EXPANDED_INLINE_SNAPSHOT_BYTES),
        )
        self.observer.context_diagnostics = [
            item for item in self.observer.context_diagnostics if item.code != "write_history"
        ]
        self.observer.context_diagnostics.extend(write_details)
        return await handler(request.override(messages=projected))
