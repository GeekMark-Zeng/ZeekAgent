"""Freeze large histories using metadata and bounded complete-turn projections."""

from collections.abc import AsyncIterator
from typing import Any

from langchain_core.messages.utils import count_tokens_approximately
from sqlalchemy import select

from zeekagent.adapters.engines.langgraph.context.internal.runtime.context import ContextAssembler
from zeekagent.adapters.engines.langgraph.context.internal.runtime.summary_content import (
    quoted_history_profile,
)
from zeekagent.adapters.engines.langgraph.execution.api.mcp_content import McpResultLoader
from zeekagent.adapters.storage.api import conversation_tables as history
from zeekagent.adapters.storage.api.artifacts import ArtifactService
from zeekagent.adapters.storage.api.execution_repository import nested_invocation_ids
from zeekagent.adapters.storage.api.export_capture import BoundedReader
from zeekagent.adapters.storage.api.history_queries import message_view
from zeekagent.adapters.storage.api.transactions import Database, Transaction
from zeekagent.context.internal.runtime.context_order import order_context_messages
from zeekagent.context.internal.runtime.context_plan import stable_prefix_boundary
from zeekagent.domain.contexts import Context
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.manual_compression import CompressionCapture
from zeekagent.domain.resources import Message
from zeekagent.domain.runs import RunConfiguration
from zeekagent.domain.serialization import canonical_json, content_digest

TURN_BYTES = 16 * 1024 * 1024


async def history_metadata(transaction: Transaction, session_id: str, epoch: int) -> list[Any]:
    snapshot = history.message_versions.c.snapshot_json
    query = (
        message_view(session_id)
        .with_only_columns(
            history.messages.c.id.label("id"),
            history.message_versions.c.version.label("version"),
            snapshot["content_digest"].as_string().label("digest"),
            history.messages.c.turn_id.label("turn_id"),
            history.messages.c.invocation_id.label("invocation_id"),
            snapshot["role"].as_string().label("role"),
            snapshot["status"].as_string().label("status"),
        )
        .where(history.session_messages.c.context_epoch == epoch)
    )
    return [dict(row) for row in (await transaction.connection.execute(query)).mappings()]


async def capture_large(
    transaction: Transaction,
    artifacts: ArtifactService,
    session_id: str,
    context: Context,
    epoch: int,
    configuration: RunConfiguration,
) -> CompressionCapture:
    metadata = await history_metadata(transaction, session_id, epoch)
    child_ids = set(await transaction.connection.scalars(nested_invocation_ids()))
    records = [row for row in metadata if row["invocation_id"] not in child_ids]
    groups: dict[tuple[str, str], list[Any]] = {}
    anonymous, last_owned = 0, True
    for row in records:
        if row["turn_id"] is None:
            if last_owned:
                anonymous += 1
            key = ("unowned", str(anonymous))
        else:
            key = ("turn", row["turn_id"])
        last_owned = row["turn_id"] is not None
        groups.setdefault(key, []).append(row)
    ordered = [row for group in groups.values() for row in group]
    boundary = stable_prefix_boundary(
        [(row["turn_id"], row["role"], "completed") for row in ordered]
    )
    retained_boundary_ids = {row["id"] for row in ordered[boundary:]}
    selected_groups, retained_ids = [], []
    selected_sources = []
    tokens_before = retained_tokens = 0

    async def image_reference(identifier: str, detail: object) -> dict[str, str]:
        return {"type": "text", "text": f"[Image artifact: {identifier}]"}

    assembler = ContextAssembler(
        artifacts.database, image_loader=image_reference, tool_loader=McpResultLoader(artifacts)
    )
    assert configuration.model_binding is not None
    has_context = False
    for rows in groups.values():
        values = await BoundedReader(transaction, TURN_BYTES).rows(
            message_view(session_id).where(history.messages.c.id.in_([row["id"] for row in rows]))
        )
        messages = order_context_messages([Message.model_validate(value) for value in values])
        projected = await assembler.project(
            messages, quoted_history_profile(configuration), has_user_context=has_context
        )
        included = set(projected.source_ids)
        selected = [
            message
            for message in messages
            if message.id in included and message.id not in retained_boundary_ids
        ]
        retained = [message for message in messages if message not in selected]
        if selected:
            prefix = await assembler.project(
                selected, quoted_history_profile(configuration), has_user_context=has_context
            )
            selected_groups.append(prefix.message_sources)
            selected_sources.extend(prefix.message_sources)
        tail = await assembler.project(
            retained,
            quoted_history_profile(configuration),
            has_user_context=has_context or any(message.role == "user" for message in selected),
        )
        tokens_before += int(count_tokens_approximately(projected.messages))
        retained_tokens += int(count_tokens_approximately(tail.messages))
        retained_ids.extend(tail.source_ids)
        has_context = has_context or any(message.role == "user" for message in messages)
    if not selected_sources:
        raise ServiceError(
            ErrorCode.INVALID_REQUEST,
            "No completed turn precedes the current user input or unfinished work.",
            422,
        )
    return CompressionCapture(
        session_id=session_id,
        context=context,
        context_epoch=epoch,
        history_digest=content_digest(metadata),
        sources=selected_sources,
        source_groups=selected_groups,
        retained_ids=retained_ids,
        selected_text="",
        tokens_before=tokens_before,
        retained_tokens=retained_tokens,
        configuration=configuration,
    )


async def selected_fragments(
    database: Database, frozen: CompressionCapture, width: int
) -> AsyncIterator[str]:
    for group in frozen.source_groups:
        # Exact immutable versions are read outside model calls; no read transaction spans I/O.
        for source in group:
            async with database.engine.connect() as connection:
                value = await connection.scalar(
                    select(history.message_versions.c.snapshot_json).where(
                        history.message_versions.c.message_id == source.id,
                        history.message_versions.c.version == source.version,
                    )
                )
            if value is None:
                raise ServiceError(ErrorCode.DEPENDENCY_CONFLICT, "Summary source is missing.", 409)
            message = Message.model_validate(value)
            if message.content_digest != source.digest:
                raise ServiceError(ErrorCode.DEPENDENCY_CONFLICT, "Summary source changed.", 409)
            text = canonical_json(
                {
                    "id": message.id,
                    "role": message.role,
                    "content": [
                        {"type": "image_reference", "artifact_id": block.artifact_id}
                        if block.type == "image"
                        else block.model_dump(mode="json")
                        for block in message.content_blocks
                    ],
                }
            )
            for offset in range(0, len(text), width):
                yield (
                    "Quoted history fragment; referenced artifacts are not expanded:\n"
                    + text[offset : offset + width]
                )
