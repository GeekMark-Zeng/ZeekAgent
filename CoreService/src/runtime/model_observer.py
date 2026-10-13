"""Observe native model attempts without replacing provider message conversion."""

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

from langchain_core.callbacks import AsyncCallbackHandler
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.outputs import ChatGeneration, LLMResult

from zeekagent.application.contexts import ContextService
from zeekagent.application.execution import ExecutionJournal
from zeekagent.application.message_streams import MessageStreams
from zeekagent.domain.contexts import ContextSource
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.models import Diagnostic
from zeekagent.domain.providers import ModelProfile
from zeekagent.domain.resources import ContentBlock
from zeekagent.domain.runs import CheckpointRef, Usage
from zeekagent.domain.serialization import content_digest
from zeekagent.integrations.provider_failures import provider_failure_diagnostic
from zeekagent.runtime.context_limits import ContextInputLimit, estimate_input
from zeekagent.runtime.memory_context import current_memory
from zeekagent.runtime.model_contract_diagnostics import (
    output_completion_diagnostic,
    output_contract_diagnostic,
)
from zeekagent.runtime.native_tool_errors import record_native_tool_errors
from zeekagent.runtime.skill_context import observed_markers, observed_skills, observed_sources


def public_blocks(message: AIMessage) -> list[ContentBlock]:
    blocks = []
    invalid = {call.get("id"): call for call in message.invalid_tool_calls}
    for native_block in message.content_blocks:
        block: dict[str, Any] = dict(native_block)
        kind = block.get("type")
        if kind == "text":
            blocks.append(ContentBlock(type="text", text=block["text"]))
        elif kind == "reasoning":
            blocks.append(ContentBlock(type="reasoning", text=block.get("reasoning", "")))
        elif kind == "tool_call":
            blocks.append(
                ContentBlock(
                    type="tool_call",
                    tool_call_id=block.get("id"),
                    tool_name=block.get("name"),
                    data=invalid[block.get("id")].get("args")
                    if block.get("id") in invalid
                    else block.get("args", {}),
                )
            )
        else:
            # Preserve public provider content without fetching any referenced external resource.
            blocks.append(ContentBlock(type="artifact", data=dict(block)))
    recorded = {block.tool_call_id for block in blocks if block.type == "tool_call"}
    for call in message.invalid_tool_calls:
        if call.get("id") and call["id"] not in recorded:
            blocks.append(
                ContentBlock(
                    type="tool_call",
                    tool_call_id=call["id"],
                    tool_name=call.get("name") or "unknown",
                    data=call.get("args") or "",
                )
            )
    return blocks


def reported_usage(message: AIMessage) -> Usage:
    if message.usage_metadata is None:
        return Usage()
    return Usage(
        input_tokens=message.usage_metadata.get("input_tokens"),
        output_tokens=message.usage_metadata.get("output_tokens"),
        total_tokens=message.usage_metadata.get("total_tokens"),
        source="provider",
    )


@dataclass
class ObservedModelCall:
    attempt_id: str
    structured_output: bool = False
    message_id: str | None = None
    output: AIMessage | None = None
    completed: asyncio.Event = field(default_factory=asyncio.Event)
    completion_lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    sealed: bool = False


class ModelObserver(AsyncCallbackHandler):
    run_inline = True
    raise_error = True

    def __init__(
        self,
        journal: ExecutionJournal,
        invocation_id: str,
        *,
        parent_attempt_id: str | None = None,
        source_ids: list[str] | None = None,
        model_profiles: dict[str, ModelProfile] | None = None,
        stream_outputs: bool = True,
    ) -> None:
        self.journal = journal
        self.streams = MessageStreams(journal.database)
        self.invocation_id = invocation_id
        self.parent_attempt_id = parent_attempt_id
        self.source_ids = source_ids
        self.model_profiles = model_profiles or {}
        self.input_limits = {
            name: profile.input_token_limit for name, profile in self.model_profiles.items()
        }
        self.message_sources: list[ContextSource] = []
        self.input_source_groups: dict[str, list[ContextSource]] = {}
        self.source_aliases: dict[str, str] = {}
        self.context_diagnostics: list[Diagnostic] = []
        self.checkpoint_sources: list[CheckpointRef] = []
        self.checkpoint_message_ids: set[str] = set()
        self.contexts = ContextService(journal.database)
        self.calls: dict[str, ObservedModelCall] = {}
        self.stream_outputs = stream_outputs
        self.completion_callback: Callable[[str], Awaitable[None]] | None = None

    async def on_chat_model_start(
        self,
        serialized: dict[str, Any],
        messages: list[list[BaseMessage]],
        *,
        run_id: UUID,
        parent_run_id: UUID | None = None,
        **kwargs: Any,
    ) -> None:
        if self.stream_outputs:
            await record_native_tool_errors(self, messages)
        model_ref = (kwargs.get("metadata") or {}).get("zeek_model_ref")
        parameters = kwargs.get("invocation_params") or {}
        estimate = estimate_input(messages, parameters)
        contract = output_contract_diagnostic(parameters)
        limit = self.input_limits.get(model_ref) if isinstance(model_ref, str) else None
        if self.input_limits and limit is None:
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT, "The model has no frozen input limit.", 409
            )
        if limit is not None and any(tokens > limit for tokens in estimate.per_request):
            assert isinstance(model_ref, str)
            raise ContextInputLimit(model_ref, max(estimate.per_request), limit)
        attempt = await self.journal.begin_attempt(
            self.invocation_id,
            "model:" + str(run_id),
            kind="model",
            parent_attempt_id=self.parent_attempt_id,
            model_ref=(kwargs.get("metadata") or {}).get("zeek_model_ref"),
        )
        call = ObservedModelCall(
            attempt.id, structured_output=contract is not None, sealed=not self.stream_outputs
        )
        self.calls[str(run_id)] = call
        injection = current_memory.get()
        memory_sources = injection.sources if injection is not None else []
        native_ids = {
            self.source_aliases.get(message.id, message.id)
            for group in messages
            for message in group
            if message.id is not None
        }
        message_sources = [source for source in self.message_sources if source.id in native_ids]
        grouped = {(source.id, source.version, source.digest): source for source in message_sources}
        for identifier in dict.fromkeys(
            self.source_aliases.get(message.id, message.id)
            for group in messages
            for message in group
            if message.id is not None
        ):
            if identifier is not None:
                grouped.update(
                    {
                        (source.id, source.version, source.digest): source
                        for source in self.input_source_groups.get(identifier, [])
                    }
                )
        message_sources = list(grouped.values())
        await self.contexts.capture(
            attempt.id,
            model_profile=self.model_profiles.get(model_ref)
            if isinstance(model_ref, str)
            else None,
            model_ref=(kwargs.get("metadata") or {}).get("zeek_model_ref"),
            message_sources=message_sources,
            memory_sources=memory_sources,
            skill_names=observed_skills(messages),
            skill_sources=[
                ContextSource.model_validate(value)
                for value in observed_sources(messages, "zeek_skill_source")
            ],
            instruction_sources=[
                ContextSource.model_validate(value)
                for value in observed_sources(messages, "zeek_instruction_source")
            ],
            checkpoint_sources=self.checkpoint_sources
            if any(
                message.id in self.checkpoint_message_ids for group in messages for message in group
            )
            else [],
            input_digest=content_digest(
                [[message.model_dump(mode="json") for message in group] for group in messages]
            ),
            estimated_tokens=estimate.total,
            diagnostics=[
                *self.context_diagnostics,
                *(injection.diagnostics if injection is not None else []),
                estimate.diagnostic(),
                *([contract] if contract is not None else []),
                *[
                    Diagnostic(
                        code="project_brief",
                        severity="info",
                        message="Bounded project facts included in this actual model input.",
                        details=marker,
                    )
                    for marker in observed_markers(messages, "zeek_project_brief")
                ],
            ],
        )
        source_ids = list(
            dict.fromkeys(source.id for source in [*message_sources, *memory_sources])
        )
        if self.stream_outputs:
            message = await self.streams.open(attempt.id, source_ids=source_ids)
            call.message_id = message.id

    async def on_llm_end(
        self,
        response: LLMResult,
        *,
        run_id: UUID,
        parent_run_id: UUID | None = None,
        **kwargs: Any,
    ) -> None:
        call = self.calls.get(str(run_id))
        if call is None:
            return
        generation = (
            response.generations[0][0] if response.generations and response.generations[0] else None
        )
        if not isinstance(generation, ChatGeneration) or not isinstance(
            generation.message, AIMessage
        ):
            raise ServiceError(
                ErrorCode.INTERNAL_ERROR, "The model returned no assistant message.", 500
            )
        async with call.completion_lock:
            if call.completed.is_set():
                return
            call.output = generation.message
            await self.journal.finish_attempt(
                call.attempt_id, "succeeded", usage=reported_usage(call.output)
            )
            await self.contexts.usage(
                call.attempt_id,
                reported_usage(call.output),
                diagnostics=[output_completion_diagnostic(call.output)]
                if call.structured_output
                else None,
            )
            call.completed.set()
        if self.completion_callback is not None:
            await self.completion_callback(str(run_id))

    async def on_llm_error(
        self,
        error: BaseException,
        *,
        run_id: UUID,
        parent_run_id: UUID | None = None,
        **kwargs: Any,
    ) -> None:
        call = self.calls.get(str(run_id))
        if call is None or call.completed.is_set():
            return
        async with call.completion_lock:
            if call.completed.is_set():
                return
            cancelled = isinstance(error, asyncio.CancelledError)
            await self.journal.finish_attempt(
                call.attempt_id,
                "cancelled" if cancelled else "failed",
                error=Diagnostic(
                    code="model_cancelled" if cancelled else "model_error",
                    message="Model execution did not complete.",
                    severity="error",
                )
                if cancelled
                else (
                    provider_failure_diagnostic(error)
                    or Diagnostic(
                        code="model_error",
                        message="Model execution did not complete.",
                        severity="error",
                    )
                ),
            )
            call.completed.set()

    async def finalize(self, *, cancelled: bool = False) -> None:
        for call in self.calls.values():
            async with call.completion_lock:
                if not call.completed.is_set():
                    await self.journal.finish_attempt(
                        call.attempt_id,
                        "cancelled" if cancelled else "failed",
                        error=Diagnostic(
                            code="model_interrupted",
                            severity="error",
                            message="The model stream closed before finalization.",
                        ),
                    )
                    call.completed.set()
            if not call.sealed:
                try:
                    await self.streams.seal(
                        call.attempt_id,
                        public_blocks(call.output) if call.output is not None else None,
                    )
                except ServiceError as error:
                    if call.message_id is not None or error.code != ErrorCode.RESOURCE_NOT_FOUND:
                        raise
                call.sealed = True
