"""Bound tool text before provider dispatch while retaining reversible source artifacts."""

import asyncio
from collections.abc import Awaitable, Callable
from copy import copy
from typing import Any

from langchain.agents.middleware import AgentMiddleware, AgentState, ModelRequest, ModelResponse
from langchain_core.messages import AnyMessage, ToolMessage
from langchain_core.tools import BaseTool

from zeekagent.adapters.engines.langgraph.context.internal.application.context_artifacts import (
    publish_context_artifact,
)
from zeekagent.adapters.engines.langgraph.context.internal.runtime.request_estimate import (
    estimate_parameters,
)
from zeekagent.adapters.engines.langgraph.context.internal.runtime.request_history import (
    RequestHistory,
    current_history,
    includes_conversation,
)
from zeekagent.adapters.engines.langgraph.context.internal.runtime.tool_context_projection import (
    project_tool_messages,
)
from zeekagent.adapters.engines.langgraph.context.internal.runtime.working_context import (
    MARKER,
    RETAINED,
    ContextOwner,
    WorkingContext,
)
from zeekagent.adapters.engines.langgraph.execution.api.model_observer import ModelObserver
from zeekagent.adapters.engines.langgraph.execution.api.write_history import (
    EXPANDED_INLINE_SNAPSHOT_BYTES,
    project_write_history,
)
from zeekagent.adapters.engines.langgraph.ports.api.context_limits import estimate_input
from zeekagent.adapters.storage.api.artifacts import ArtifactService
from zeekagent.adapters.storage.api.context_history import InputHistory
from zeekagent.domain.model_capacity import requested_input_capacity
from zeekagent.domain.models import Diagnostic
from zeekagent.domain.runs import Run, RunConfiguration
from zeekagent.domain.serialization import canonical_json, content_digest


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
        self.settled_source_ids: frozenset[str] = frozenset()

    def for_settled_phase(self, messages: list[AnyMessage]) -> "ContextToolMiddleware":
        """Bind the service's handoff prefix, never a marker supplied by model or user text."""
        scoped = copy(self)
        scoped.settled_source_ids = frozenset(
            self.observer.source_aliases.get(message.id, message.id)
            for message in messages
            if message.id is not None
        )
        return scoped

    def image_readback_available(self, request: ModelRequest[Any]) -> bool:
        if (
            self.configuration is None
            or self.configuration.model_binding is None
            or not self.configuration.model_binding.profile.vision
        ):
            return False
        candidates = [self.configuration.model_binding, *self.configuration.fallback_bindings]
        reference = (request.model.metadata or {}).get("zeek_model_ref")
        binding = next(
            (item for item in candidates if item.model_ref == reference),
            candidates[0] if reference is None else None,
        )
        return (
            binding is not None
            and binding.profile.vision
            and any(
                isinstance(tool, BaseTool) and tool.name == "read_artifact"
                for tool in request.tools
            )
        )

    def readable_image_types(self) -> frozenset[str] | None:
        if self.configuration is None or self.configuration.model_binding is None:
            return frozenset()
        restrictions = [
            frozenset(binding.profile.image_media_types)
            for binding in [self.configuration.model_binding, *self.configuration.fallback_bindings]
            if binding.profile.image_media_types
        ]
        return frozenset.intersection(*restrictions) if restrictions else None

    def file_page_budget(self, request: ModelRequest[Any]) -> int:
        if self.configuration is None or self.configuration.model_binding is None:
            return 0
        candidates = [self.configuration.model_binding, *self.configuration.fallback_bindings]
        reference = (request.model.metadata or {}).get("zeek_model_ref")
        binding = next((item for item in candidates if item.model_ref == reference), None)
        if binding is None:
            if reference is not None:
                return 0
            binding = candidates[0]
        limit = requested_input_capacity(binding.profile, request.model_settings)
        overhead = estimate_input(
            [[request.system_message] if request.system_message is not None else []],
            estimate_parameters(request),
        )
        return limit - overhead.total

    async def protect_retained(
        self, messages: list[AnyMessage], request: ModelRequest[Any], history: InputHistory
    ) -> list[AnyMessage]:
        # Explicit pin/restore takes precedence over older lossless duplicate-page indexes.
        # Only recheck sources if such an edit exists. An old tag is never authoritative.
        pinned: set[str] = set()
        harness = getattr(self.configuration, "harness", None)
        if (
            harness
            and harness.enables("working_context")
            and any(
                isinstance(record := msg.additional_kwargs.get(MARKER), dict)
                and record.get("action") in ("pin", "restore")
                for msg in messages
                if isinstance(msg, ToolMessage)
            )
        ):
            allowed = frozenset(getattr(tool, "name", "") for tool in request.tools)
            owner = ContextOwner.current(
                self.run, self.observer.invocation_id, self.context_epoch, history.scope_version
            )
            working = await asyncio.to_thread(
                WorkingContext.read,
                messages,
                owner,
                history.records,
                dict(self.observer.source_aliases),
                allowed | (self.observer.discovery.get() or frozenset()),
                history.settled_turns,
                model_managed=harness.single_agent,
            )
            pinned = working.retained_pages()
        result = []
        for msg in messages:
            if isinstance(msg, ToolMessage) and (
                RETAINED in msg.additional_kwargs or msg.id in pinned
            ):
                fields = dict(msg.additional_kwargs)
                fields.pop(RETAINED, None)
                if msg.id in pinned:
                    fields[RETAINED] = True
                msg = msg.model_copy(update={"additional_kwargs": fields})
            result.append(msg)
        return result

    async def awrap_model_call(
        self,
        request: ModelRequest[Any],
        handler: Callable[[ModelRequest[Any]], Awaitable[ModelResponse[Any]]],
    ) -> ModelResponse[Any]:
        frame = await RequestHistory.load(
            self.artifacts.history,
            self.run,
            self.observer.invocation_id,
            self.context_epoch,
            self.configuration,
        )
        token = current_history.set(frame)
        try:
            return await self._project(request, handler, frame.inputs)
        finally:
            current_history.reset(token)

    async def _project(
        self,
        request: ModelRequest[Any],
        handler: Callable[[ModelRequest[Any]], Awaitable[ModelResponse[Any]]],
        history: InputHistory,
    ) -> ModelResponse[Any]:
        messages = await self.protect_retained(list(request.messages), request, history)
        self.observer.context_diagnostics = [
            item
            for item in self.observer.context_diagnostics
            if item.code != "settled_history_index"
        ]
        if includes_conversation(self.configuration):
            from .settled_history import (
                project_settled_history,
            )

            async def archive(text: str) -> str:
                artifact = await publish_context_artifact(
                    self.artifacts,
                    self.run,
                    self.observer.invocation_id,
                    content_digest({"settled_history": text}),
                    text.encode(),
                    "tool_output",
                )
                return artifact.id

            messages, saved = await project_settled_history(
                messages,
                history.records,
                self.observer.source_aliases,
                self.run.turn_id,
                archive,
                settled_turns=history.settled_turns,
                image_readback=self.image_readback_available(request),
                readable_image_types=self.readable_image_types(),
                settled_source_ids=self.settled_source_ids,
            )
            if saved:
                self.observer.context_diagnostics.append(
                    Diagnostic(
                        code="settled_history_index",
                        severity="info",
                        message="Completed prior-turn or settled phase tools are indexed; "
                        "requirements, replies, unresolved effects and exact sources are retained.",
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

        page_budget: int | None = None

        def file_page_fits(candidate: list[AnyMessage]) -> bool:
            nonlocal page_budget
            if page_budget is None:
                page_budget = self.file_page_budget(request)
            return estimate_input([list(candidate)], {}).total <= page_budget

        harness = getattr(self.configuration, "harness", None)
        projected, previews = await project_tool_messages(
            messages,
            artifacts=self.artifacts,
            session_id=self.run.session_id,
            max_chars=self.max_chars,
            publish=publish,
            publish_input=publish_input,
            stable_reads=bool(harness and harness.compact_sim),
            file_page_fits=file_page_fits,
            receipt_readback=any(
                isinstance(tool, BaseTool) and tool.name == "read_artifact"
                for tool in request.tools
            ),
            image_readback=self.image_readback_available(request),
            readable_image_types=self.readable_image_types(),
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
