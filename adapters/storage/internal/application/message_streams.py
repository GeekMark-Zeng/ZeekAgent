"""Persist idempotent public model output and transactional stream events."""

from collections.abc import Sequence
from contextlib import nullcontext
from typing import Literal

from sqlalchemy import insert, select, update
from sqlalchemy.engine import RowMapping

from zeekagent.adapters.storage.internal.application.execution import require_running
from zeekagent.adapters.storage.internal.application.history import HistoryService
from zeekagent.adapters.storage.internal.application.tool_streams import (
    BlockCursor,
    ToolCallFragment,
    apply_tool_fragment,
    complete_blocks,
)
from zeekagent.adapters.storage.internal.persistence import execution_tables as tables
from zeekagent.adapters.storage.internal.persistence.conversation_tables import messages
from zeekagent.adapters.storage.internal.persistence.execution_repository import (
    execution_event,
    get_attempt,
    get_invocation,
)
from zeekagent.adapters.storage.internal.persistence.history_queries import latest_message
from zeekagent.adapters.storage.internal.persistence.run_repository import run_record, run_row
from zeekagent.adapters.storage.internal.persistence.transactions import Database, Transaction
from zeekagent.domain.contexts import ContextSource
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.models import Diagnostic, StrictModel
from zeekagent.domain.resources import ContentBlock, Message, NonemptyString
from zeekagent.domain.runs import NonnegativeInt
from zeekagent.domain.serialization import content_digest


class StreamFragment(StrictModel):
    event_key: NonemptyString
    block_index: NonnegativeInt
    kind: Literal["text", "reasoning"]
    text: str


async def stream_row(transaction: Transaction, attempt_id: str) -> RowMapping:
    row = (
        (
            await transaction.connection.execute(
                select(tables.message_streams).where(
                    tables.message_streams.c.attempt_id == attempt_id
                )
            )
        )
        .mappings()
        .one_or_none()
    )
    if row is None:
        raise ServiceError(ErrorCode.RESOURCE_NOT_FOUND, "The model stream is not open.", 404)
    return row


class MessageStreams:
    def __init__(self, database: Database) -> None:
        self.database = database
        self.history = HistoryService(database)

    async def open(
        self,
        attempt_id: str,
        source_ids: list[str] | None = None,
        *,
        transaction: Transaction | None = None,
    ) -> Message:
        scope = self.database.transaction() if transaction is None else nullcontext(transaction)
        async with scope as transaction:
            previous = await transaction.connection.scalar(
                select(tables.message_streams.c.message_id).where(
                    tables.message_streams.c.attempt_id == attempt_id
                )
            )
            if previous is not None:
                return await latest_message(transaction.connection, previous)
            attempt = await get_attempt(transaction.connection, attempt_id)
            assert attempt.invocation_id is not None
            invocation = await get_invocation(transaction.connection, attempt.invocation_id)
            run = run_record(await run_row(transaction.connection, attempt.run_id))
            require_running(run, invocation.generation)
            if attempt.kind != "model" or attempt.status != "running":
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT, "An active model attempt is required.", 409
                )
            message = await self.history.record_message(
                transaction,
                run.session_id,
                "assistant",
                [],
                turn_id=run.turn_id,
                invocation_id=invocation.id,
                attempt_id=attempt_id,
                agent_name=invocation.agent_ref,
                status="streaming",
                source_ids=source_ids,
            )
            await transaction.connection.execute(
                insert(tables.message_streams).values(
                    attempt_id=attempt_id,
                    message_id=message.id,
                    blocks_json={},
                )
            )
            return message

    async def source(self, attempt_id: str) -> ContextSource:
        async with self.database.engine.connect() as connection:
            row = (
                await connection.execute(
                    select(messages.c.id, messages.c.version, messages.c.content_digest)
                    .join(
                        tables.message_streams, tables.message_streams.c.message_id == messages.c.id
                    )
                    .where(tables.message_streams.c.attempt_id == attempt_id)
                )
            ).one_or_none()
        if row is None:
            raise ServiceError(ErrorCode.RESOURCE_NOT_FOUND, "The model stream is not open.", 404)
        return ContextSource(id=row.id, version=row.version, digest=row.content_digest)

    async def append(
        self, attempt_id: str, fragments: Sequence[StreamFragment | ToolCallFragment]
    ) -> Message:
        async with self.database.transaction() as transaction:
            row = await stream_row(transaction, attempt_id)
            message = await latest_message(transaction.connection, row["message_id"])
            attempt = await get_attempt(transaction.connection, attempt_id)
            assert attempt.invocation_id is not None
            invocation = await get_invocation(transaction.connection, attempt.invocation_id)
            run = run_record(await run_row(transaction.connection, attempt.run_id))
            cursors = {
                key: BlockCursor.model_validate(value) for key, value in row["blocks_json"].items()
            }
            blocks = list(message.content_blocks)
            for fragment in fragments:
                digest = content_digest(fragment.model_dump(mode="json"))
                stored = await transaction.connection.scalar(
                    select(tables.stream_fragments.c.digest).where(
                        tables.stream_fragments.c.attempt_id == attempt_id,
                        tables.stream_fragments.c.event_key == fragment.event_key,
                    )
                )
                if stored is not None:
                    if digest != stored:
                        raise ServiceError(
                            ErrorCode.DEPENDENCY_CONFLICT,
                            "A stream event identity was reused.",
                            409,
                        )
                    continue
                if message.status != "streaming":
                    raise ServiceError(
                        ErrorCode.DEPENDENCY_CONFLICT, "The model message is already sealed.", 409
                    )
                key = str(fragment.block_index)
                cursor = cursors.get(key)
                if cursor is None:
                    block = ContentBlock(type=fragment.kind, text="")
                    blocks.append(block)
                    cursor = BlockCursor(block_id=block.block_id, kind=fragment.kind)
                    cursors[key] = cursor
                if cursor.kind != fragment.kind:
                    raise ServiceError(
                        ErrorCode.DEPENDENCY_CONFLICT, "A content block changed its type.", 409
                    )
                for index, block in enumerate(blocks):
                    if block.block_id == cursor.block_id:
                        if isinstance(fragment, ToolCallFragment):
                            blocks[index] = await apply_tool_fragment(
                                transaction,
                                run,
                                invocation,
                                attempt_id,
                                message.id,
                                block,
                                cursor,
                                fragment,
                            )
                        else:
                            blocks[index] = block.model_copy(
                                update={"text": (block.text or "") + fragment.text}
                            )
                        break
                if not isinstance(fragment, ToolCallFragment):
                    await execution_event(
                        transaction,
                        run,
                        invocation,
                        "message.delta" if fragment.kind == "text" else "reasoning.delta",
                        {
                            "message_id": message.id,
                            "block_id": cursor.block_id,
                            "delta_index": cursor.next_delta_index,
                            "text": fragment.text,
                        },
                        attempt_id,
                    )
                    cursor.next_delta_index += 1
                await transaction.connection.execute(
                    insert(tables.stream_fragments).values(
                        attempt_id=attempt_id,
                        event_key=fragment.event_key,
                        digest=digest,
                    )
                )
            updated = await self.history.update_message(
                transaction, message.id, blocks, message.status
            )
            await transaction.connection.execute(
                update(tables.message_streams)
                .where(tables.message_streams.c.attempt_id == attempt_id)
                .values(
                    blocks_json={
                        key: value.model_dump(mode="json") for key, value in cursors.items()
                    }
                )
            )
            return updated

    async def seal(
        self, attempt_id: str, final_blocks: list[ContentBlock] | None = None
    ) -> Message:
        async with self.database.transaction() as transaction:
            row = await stream_row(transaction, attempt_id)
            message = await latest_message(transaction.connection, row["message_id"])
            if message.status != "streaming":
                return message
            attempt = await get_attempt(transaction.connection, attempt_id)
            if attempt.status == "running":
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT,
                    "Finish the model attempt before sealing its message.",
                    409,
                )
            assert attempt.invocation_id is not None
            invocation = await get_invocation(transaction.connection, attempt.invocation_id)
            run = run_record(await run_row(transaction.connection, attempt.run_id))
            blocks = (
                message.content_blocks
                if final_blocks is None
                else await complete_blocks(
                    transaction,
                    run,
                    invocation,
                    attempt_id,
                    message,
                    {
                        key: BlockCursor.model_validate(value)
                        for key, value in row["blocks_json"].items()
                    },
                    final_blocks,
                )
            )
            status: Literal["completed", "failed", "superseded"] = (
                "superseded"
                if invocation.generation != run.generation
                else (
                    "completed"
                    if attempt.status == "succeeded"
                    and run.status not in {"cancelling", "cancelled"}
                    else "failed"
                )
            )
            updated = await self.history.update_message(transaction, message.id, blocks, status)
            if status == "completed":
                await execution_event(
                    transaction,
                    run,
                    invocation,
                    "message.completed",
                    {
                        "message_id": message.id,
                        "content_digest": updated.content_digest,
                        "message_url": f"/api/v1/messages/{message.id}",
                    },
                    attempt_id,
                )
            else:
                diagnostic = attempt.error or Diagnostic(
                    code="output_superseded"
                    if status == "superseded"
                    else "model_output_incomplete",
                    severity="info" if status == "superseded" else "error",
                    message="This attempt did not produce an effective completed answer.",
                )
                await execution_event(
                    transaction,
                    run,
                    invocation,
                    "message.failed",
                    {
                        "message_id": message.id,
                        "error": diagnostic.model_dump(mode="json"),
                        "effective_attempt_id": None,
                    },
                    attempt_id,
                )
            return updated
