"""Project owned model chunks and graph message events into the durable output protocol."""

import asyncio
from time import monotonic
from typing import Any, Literal

from langchain_core.messages import AIMessage, AIMessageChunk

from zeekagent.adapters.engines.langgraph.execution.internal.runtime.model_observer import (
    ModelObserver,
    public_blocks,
)
from zeekagent.adapters.engines.langgraph.execution.internal.runtime.native_tool_errors import (
    record_invalid_output,
)
from zeekagent.adapters.engines.runtime.execution.internal.runtime.tool_event_projection import (
    tool_fragment,
)
from zeekagent.adapters.storage.api.message_streams import StreamFragment
from zeekagent.adapters.storage.api.tool_streams import ToolCallFragment
from zeekagent.domain.contexts import ContextSource
from zeekagent.domain.errors import ErrorCode, ServiceError


class GraphEventProjection:
    def __init__(
        self, observer: ModelObserver, *, batch_size: int = 32, flush_seconds: float = 0.05
    ) -> None:
        self.observer = observer
        self.batch_size = batch_size
        self.flush_seconds = flush_seconds
        self.pending: dict[str, list[StreamFragment | ToolCallFragment]] = {}
        self.last_flush: dict[str, float] = {}
        self.streamed: set[str] = set()
        self.finished: set[str] = set()
        self.block_indices: dict[str, dict[tuple[str, int | str], int]] = {}
        self.sequence = 0
        self.chunked: set[str] = set()
        self.lock = asyncio.Lock()
        observer.completion_callback = self.complete
        observer.chunk_callback = self.consume_chunk

    async def consume_chunk(self, native_id: str, chunk: AIMessageChunk) -> None:
        async with self.lock:
            call = self.observer.calls[native_id]
            if call.sealed:
                return
            self.chunked.add(native_id)
            fragments: list[StreamFragment | ToolCallFragment] = []
            for position, block in enumerate(chunk.content_blocks):
                kind = block["type"]
                if kind not in {"text", "reasoning"}:
                    continue
                index = block.get("index")
                text = block.get(kind)
                if not isinstance(text, str) or not text:
                    continue
                ordinal = self._block_index(
                    native_id, kind, index if isinstance(index, (int, str)) else position
                )
                if (
                    kind == "text"
                    and call.workflow_stage
                    and not call.workflow_stage.delivery_allowed
                ):
                    continue
                self.sequence += 1
                fragments.append(
                    StreamFragment(
                        event_key=f"chunk:{self.sequence}",
                        block_index=ordinal,
                        kind="text" if kind == "text" else "reasoning",
                        text=text,
                    )
                )
            # Read arguments only from the incremental representation. content_blocks can
            # also contain the same call, with a different provider-specific block index.
            for position, part in enumerate(chunk.tool_call_chunks):
                call.execution_tools_seen = True
                self.sequence += 1
                index = part.get("index")
                fragments.append(
                    ToolCallFragment(
                        event_key=f"chunk:{self.sequence}",
                        block_index=self._block_index(
                            native_id, "tool_call", position if index is None else index
                        ),
                        text=part.get("args") or "",
                        tool_call_id=part.get("id") or None,
                        tool_name=part.get("name") or None,
                        mode="append",
                    )
                )
            if fragments:
                self.streamed.add(native_id)
                self.pending.setdefault(native_id, []).extend(fragments)
                await self._flush_if_ready(native_id)

    async def consume(self, event: dict[str, Any]) -> None:
        async with self.lock:
            await self._consume(event)

    async def _consume(self, event: dict[str, Any]) -> None:
        if event.get("method") != "messages":
            return
        data = event["params"]["data"]
        if not isinstance(data, (list, tuple)) or len(data) != 2:
            raise ServiceError(
                ErrorCode.INTERNAL_ERROR, "Unsupported native message event shape.", 500
            )
        payload, metadata = data
        if isinstance(metadata, dict) and metadata.get("zeek_invocation_id") not in {
            None,
            self.observer.invocation_id,
        }:
            return
        if isinstance(payload, AIMessageChunk):
            # Already projected by the owning model callback, including nested calls.
            return
        if isinstance(payload, AIMessage):
            await self._complete_message(payload, event["seq"])
            return
        if not isinstance(payload, dict) or not isinstance(metadata, dict):
            return
        native_id = metadata.get("run_id")
        if not isinstance(native_id, str):
            return
        call = self.observer.calls.get(native_id)
        if call is None or call.sealed:
            # Historical graph values are not new model attempts or newly generated output.
            return
        event_type = payload.get("event")
        if part := tool_fragment(payload, event["seq"]):
            call.execution_tools_seen = True
            part = part.model_copy(
                update={"block_index": self._block_index(native_id, part.kind, part.block_index)}
            )
            self.streamed.add(native_id)
            self.pending.setdefault(native_id, []).append(part)
            await self._flush_if_ready(native_id)
        elif event_type in {"content-block-delta", "content-block-start"}:
            delta = payload.get("delta", payload.get("content", {}))
            if not isinstance(delta, dict):
                raise ServiceError(
                    ErrorCode.INTERNAL_ERROR, "Unsupported native content block.", 500
                )
            kind: Literal["text", "reasoning"]
            if delta.get("type") in {"text", "text-delta"}:
                kind, text = "text", delta.get("text", "")
            elif delta.get("type") in {"reasoning", "reasoning-delta"}:
                kind, text = "reasoning", delta.get("reasoning", "")
            else:
                return
            if not text:
                return
            if (
                kind == "text"
                and call.workflow_stage is not None
                and not call.workflow_stage.delivery_allowed
            ):
                # Classify the complete native result before accepting conversational text.
                # Reserve its index, while tool arguments keep streaming. The native model
                # already assembles the full message; do not retain a second token buffer.
                self._block_index(native_id, kind, payload["index"])
                return
            self.streamed.add(native_id)
            parts = self.pending.setdefault(native_id, [])
            parts.append(
                StreamFragment(
                    event_key="v3:" + str(event["seq"]),
                    block_index=self._block_index(native_id, kind, payload["index"]),
                    kind=kind,
                    text=text,
                )
            )
            await self._flush_if_ready(native_id)
        elif event_type == "message-finish":
            self.finished.add(native_id)
            await self._seal_completed(native_id)

    def _block_index(self, native_id: str, kind: str, index: int | str) -> int:
        # Native tool indices can restart at zero after reasoning or text blocks.
        # Keep persistence indices unique without changing provider call identities.
        indices = self.block_indices.setdefault(native_id, {})
        return indices.setdefault((kind, index), len(indices))

    async def complete(self, native_id: str) -> None:
        """Join the model callback with the independently consumed stream boundary."""
        async with self.lock:
            if native_id in self.finished or native_id in self.chunked:
                await self._seal_completed(native_id)

    async def _seal_completed(self, native_id: str) -> None:
        await self._flush(native_id)
        call = self.observer.calls[native_id]
        if call.completed.is_set() and not call.sealed:
            # End real reasoning when the model ends. public_output still withholds delivery prose.
            await self.observer.streams.seal(
                call.attempt_id,
                call.public_output() if call.output is not None else None,
            )
            call.sealed = True
            await record_invalid_output(self.observer, call)

    async def _flush_if_ready(self, native_id: str) -> None:
        if (
            len(self.pending.get(native_id, [])) >= self.batch_size
            or monotonic() - self.last_flush.get(native_id, 0) >= self.flush_seconds
        ):
            await self._flush(native_id)

    async def _complete_message(self, message: AIMessage, sequence: int) -> None:
        native_id = next(
            (
                key
                for key, call in self.observer.calls.items()
                if call.output is not None and call.output.id == message.id
            ),
            None,
        )
        if native_id is None:
            return
        call = self.observer.calls[native_id]
        if call.sealed or call.holds_terminal_output:
            return
        await self._flush(native_id)
        blocks = public_blocks(message)
        parts = [
            StreamFragment(
                event_key=f"v3:{sequence}:{index}",
                block_index=index,
                kind="text" if block.type == "text" else "reasoning",
                text=block.text,
            )
            for index, block in enumerate(blocks)
            if block.type in {"text", "reasoning"} and block.text
        ]
        if parts and native_id not in self.streamed:
            await self.observer.streams.append(call.attempt_id, parts)
        if call.completed.is_set() and not call.sealed:
            await self.observer.streams.seal(call.attempt_id, blocks)
            call.sealed = True
            await record_invalid_output(self.observer, call)

    async def flush(self, native_id: str | None = None) -> None:
        async with self.lock:
            await self._flush(native_id)

    async def _flush(self, native_id: str | None = None) -> None:
        for key in [native_id] if native_id is not None else list(self.pending):
            if parts := self.pending.get(key):
                await self.observer.streams.append(self.observer.calls[key].attempt_id, parts)
                self.pending[key] = []
                self.last_flush[key] = monotonic()

    async def finalize(self, *, cancelled: bool = False) -> None:
        async with self.lock:
            error: Exception | None = None
            try:
                await self._flush()
            except Exception as exc:
                error = exc
            try:
                await self.observer.finalize(cancelled=cancelled)
            except Exception:
                if error is None:
                    raise
            if error is not None:
                raise error

    async def settle_completed(self) -> None:
        """Seal prior complete outputs before another model request uses them."""
        async with self.lock:
            await self._flush()
            for call in self.observer.calls.values():
                if call.output is None or not call.completed.is_set():
                    continue
                if call.sealed:
                    source = await self.observer.streams.source(call.attempt_id)
                else:
                    message = await self.observer.streams.seal(
                        call.attempt_id, call.public_output()
                    )
                    call.sealed = True
                    source = ContextSource(
                        id=message.id, version=message.version, digest=message.content_digest
                    )
                await record_invalid_output(self.observer, call)
                if call.output.id is not None:
                    self.observer.source_aliases[call.output.id] = source.id
                self.observer.message_sources = [
                    item for item in self.observer.message_sources if item.id != source.id
                ]
                self.observer.message_sources.append(source)
