"""Observe native model attempts without replacing provider message conversion."""

import asyncio
from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

from langchain_core.callbacks import AsyncCallbackHandler
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.outputs import ChatGeneration, LLMResult

from zeekagent.application.execution import ExecutionJournal
from zeekagent.application.message_streams import MessageStreams
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.models import Diagnostic
from zeekagent.domain.resources import ContentBlock
from zeekagent.domain.runs import Usage


def public_blocks(message: AIMessage) -> list[ContentBlock]:
    blocks = []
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
                    data=block.get("args", {}),
                )
            )
        else:
            # Preserve public provider content without fetching any referenced external resource.
            blocks.append(ContentBlock(type="artifact", data=dict(block)))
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
    message_id: str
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
    ) -> None:
        self.journal = journal
        self.streams = MessageStreams(journal.database)
        self.invocation_id = invocation_id
        self.parent_attempt_id = parent_attempt_id
        self.source_ids = source_ids
        self.calls: dict[str, ObservedModelCall] = {}

    async def on_chat_model_start(
        self,
        serialized: dict[str, Any],
        messages: list[list[BaseMessage]],
        *,
        run_id: UUID,
        parent_run_id: UUID | None = None,
        **kwargs: Any,
    ) -> None:
        attempt = await self.journal.begin_attempt(
            self.invocation_id,
            "model:" + str(run_id),
            kind="model",
            parent_attempt_id=self.parent_attempt_id,
            model_ref=(kwargs.get("metadata") or {}).get("zeek_model_ref"),
        )
        message = await self.streams.open(attempt.id, source_ids=self.source_ids)
        self.calls[str(run_id)] = ObservedModelCall(attempt.id, message.id)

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
            call.completed.set()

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
                await self.streams.seal(
                    call.attempt_id,
                    public_blocks(call.output) if call.output is not None else None,
                )
                call.sealed = True
