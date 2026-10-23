"""Bound tool text before provider dispatch while retaining reversible source artifacts."""

from collections.abc import Awaitable, Callable
from typing import Any

from langchain.agents.middleware import AgentMiddleware, AgentState, ModelRequest, ModelResponse
from langchain_core.messages import AnyMessage, ToolMessage

from zeekagent.application.artifacts import ArtifactService
from zeekagent.application.context_artifacts import publish_context_artifact
from zeekagent.domain.model_budgets import requested_input_capacity
from zeekagent.domain.models import Diagnostic
from zeekagent.domain.runs import Run, RunConfiguration
from zeekagent.domain.serialization import canonical_json, content_digest
from zeekagent.runtime.context_limits import estimate_input
from zeekagent.runtime.model_observer import ModelObserver
from zeekagent.runtime.tool_context_projection import project_tool_messages
from zeekagent.runtime.write_history import (
    EXPANDED_INLINE_SNAPSHOT_BYTES,
    project_write_history,
)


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
        limit = requested_input_capacity(binding.profile, request.model_settings)
        system = [request.system_message] if request.system_message is not None else []
        return estimate_input([system + list(messages)], {"tools": request.tools}).total <= limit

    async def awrap_model_call(
        self,
        request: ModelRequest[Any],
        handler: Callable[[ModelRequest[Any]], Awaitable[ModelResponse[Any]]],
    ) -> ModelResponse[Any]:
        messages = list(request.messages)
        intent = request.state.get("intent", {})
        if (
            isinstance(intent, dict)
            and intent.get("intent") == "question"
            and self.configuration is not None
            and self.configuration.parent_agent_binding is None
        ):
            from zeekagent.persistence.task_constraints import read_scope, scope_id
            from zeekagent.runtime.context_records import context_records
            from zeekagent.runtime.question_history import project_question_history

            async with self.artifacts.database.engine.connect() as connection:
                scope = await read_scope(connection, scope_id(self.run))
                records = (
                    await context_records(connection, self.run.session_id, self.context_epoch)
                    if scope
                    and not scope.pending
                    and any(not item.write_scope.allow for item in scope.restrictions)
                    else {}
                )

            async def archive(text: str) -> str:
                artifact = await publish_context_artifact(
                    self.artifacts,
                    self.run,
                    self.observer.invocation_id,
                    content_digest({"question_history": text}),
                    text.encode(),
                    "tool_output",
                )
                return artifact.id

            messages, saved = await project_question_history(
                messages, records, self.observer.source_aliases, self.run.turn_id, archive
            )
            if saved:
                self.observer.context_diagnostics.append(
                    Diagnostic(
                        code="question_history_index",
                        severity="info",
                        message="Prior settled tool exchanges are indexed for this read-only "
                        "answer; exact sources remain recoverable.",
                        details={"saved_characters": saved},
                    )
                )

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

        projected, previews = await project_tool_messages(
            messages,
            artifacts=self.artifacts,
            session_id=self.run.session_id,
            max_chars=self.max_chars,
            publish=publish,
            file_page_fits=lambda messages: self.file_page_fits(request, messages),
        )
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
