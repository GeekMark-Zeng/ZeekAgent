"""Persist native tool argument snapshots without treating partial JSON as executable input."""

import json
from typing import Literal

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.execution import Invocation
from zeekagent.domain.models import StrictModel
from zeekagent.domain.resources import ContentBlock, Message, NonemptyString
from zeekagent.domain.runs import NonnegativeInt, Run
from zeekagent.domain.serialization import canonical_json
from zeekagent.modules.storage.internal.application.reasoning_timing import complete_reasoning
from zeekagent.modules.storage.internal.persistence.execution_repository import execution_event
from zeekagent.modules.storage.internal.persistence.transactions import Transaction


class ToolCallFragment(StrictModel):
    event_key: NonemptyString
    block_index: NonnegativeInt
    kind: Literal["tool_call"] = "tool_call"
    text: str = ""
    tool_call_id: NonemptyString | None = None
    tool_name: NonemptyString | None = None
    mode: Literal["snapshot", "append", "final"] = "snapshot"


class BlockCursor(StrictModel):
    block_id: str
    kind: Literal["text", "reasoning", "tool_call"]
    next_delta_index: NonnegativeInt = 0


async def apply_tool_fragment(
    transaction: Transaction,
    run: Run,
    invocation: Invocation,
    attempt_id: str,
    message_id: str,
    block: ContentBlock,
    cursor: BlockCursor,
    fragment: ToolCallFragment,
) -> ContentBlock:
    call_id = fragment.tool_call_id or block.tool_call_id
    name = fragment.tool_name or block.tool_name
    if block.tool_call_id is not None and call_id != block.tool_call_id:
        raise ServiceError(
            ErrorCode.DEPENDENCY_CONFLICT, "A tool content block changed its call identity.", 409
        )
    previous = block.text or ""
    current = previous + fragment.text if fragment.mode == "append" else fragment.text
    if fragment.mode == "final":
        try:
            if canonical_json(json.loads(previous)) == canonical_json(json.loads(current)):
                current = previous
        except (ValueError, TypeError):
            pass
    first = cursor.next_delta_index == 0
    reset = not first and (not current.startswith(previous) or name != block.tool_name)
    if call_id and name and (first or reset or current != previous):
        await execution_event(
            transaction,
            run,
            invocation,
            "tool_call.delta",
            {
                "message_id": message_id,
                "block_id": cursor.block_id,
                "tool_call_id": call_id,
                "tool_name": name,
                "operation_id": None,
                "delta_index": cursor.next_delta_index,
                "arguments_delta": current if first or reset else current[len(previous) :],
                "arguments_reset": reset,
                "source": "final" if fragment.mode == "final" else "stream",
            },
            attempt_id,
        )
        cursor.next_delta_index += 1
    return block.model_copy(update={"text": current, "tool_call_id": call_id, "tool_name": name})


async def complete_blocks(
    transaction: Transaction,
    run: Run,
    invocation: Invocation,
    attempt_id: str,
    message: Message,
    cursors: dict[str, BlockCursor],
    final_blocks: list[ContentBlock],
) -> list[ContentBlock]:
    """Keep first-publication order and identities while completing provider output."""
    existing = {block.block_id: block for block in message.content_blocks}
    by_call = {block.tool_call_id: block for block in message.content_blocks if block.tool_call_id}
    used: set[str] = set()
    result = []
    for index, block in enumerate(final_blocks):
        previous = (
            by_call.get(block.tool_call_id)
            if block.type == "tool_call" and block.tool_call_id
            else None
        )
        cursor = cursors.get(str(index))
        if previous is None and cursor is not None and cursor.kind == block.type:
            candidate = existing[cursor.block_id]
            if candidate.tool_call_id in {None, block.tool_call_id}:
                previous = candidate
        if previous is not None and previous.block_id in used:
            previous = None
        if previous is None and block.type != "tool_call":
            previous = next(
                (
                    item
                    for item in message.content_blocks
                    if item.type == block.type and item.block_id not in used
                ),
                None,
            )
        if previous is not None:
            block = block.model_copy(update={"block_id": previous.block_id})
        block = complete_reasoning(block, previous)
        used.add(block.block_id)
        if block.type == "tool_call" and block.tool_call_id and block.tool_name:
            cursor = next(
                (item for item in cursors.values() if item.block_id == block.block_id),
                BlockCursor(block_id=block.block_id, kind="tool_call"),
            )
            await apply_tool_fragment(
                transaction,
                run,
                invocation,
                attempt_id,
                message.id,
                previous or ContentBlock(type="tool_call", block_id=block.block_id, text=""),
                cursor,
                ToolCallFragment(
                    event_key=f"final:{index}",
                    block_index=index,
                    mode="final",
                    text=block.data if isinstance(block.data, str) else canonical_json(block.data),
                    tool_call_id=block.tool_call_id,
                    tool_name=block.tool_name,
                ),
            )
        result.append(block)
    completed = {block.block_id: block for block in result}
    return [
        completed[block.block_id] for block in message.content_blocks if block.block_id in completed
    ] + [block for block in result if block.block_id not in existing]
