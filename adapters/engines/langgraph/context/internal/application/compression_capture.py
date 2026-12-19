"""Freeze a bounded, complete historical prefix and verify it again before application."""

from langchain_core.messages.utils import count_tokens_approximately
from sqlalchemy import select

from zeekagent.adapters.engines.langgraph.context.internal.runtime.context import ContextAssembler
from zeekagent.adapters.engines.langgraph.context.internal.runtime.summary_content import (
    quoted_history_profile,
)
from zeekagent.adapters.engines.langgraph.execution.api.mcp_content import McpResultLoader
from zeekagent.adapters.storage.api.artifacts import ArtifactService
from zeekagent.adapters.storage.api.context_tables import contexts
from zeekagent.adapters.storage.api.conversation_tables import session_messages, sessions
from zeekagent.adapters.storage.api.execution_repository import nested_invocation_ids
from zeekagent.adapters.storage.api.export_capture import BoundedReader
from zeekagent.adapters.storage.api.history_queries import message_view
from zeekagent.adapters.storage.api.transactions import Transaction
from zeekagent.context.internal.runtime.context_order import order_context_messages
from zeekagent.context.internal.runtime.context_plan import stable_prefix_boundary
from zeekagent.domain.contexts import Context
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.manual_compression import CompressionCapture
from zeekagent.domain.resources import Message
from zeekagent.domain.runs import RunConfiguration
from zeekagent.domain.serialization import canonical_json, content_digest

from .large_compression_capture import (
    capture_large,
    history_metadata,
)


async def capture(
    transaction: Transaction,
    artifacts: ArtifactService,
    session_id: str,
    version: int,
    configuration: RunConfiguration,
) -> CompressionCapture:
    row = (
        (await transaction.connection.execute(select(sessions).where(sessions.c.id == session_id)))
        .mappings()
        .one_or_none()
    )
    if row is None:
        raise ServiceError(ErrorCode.RESOURCE_NOT_FOUND, "Session not found.", 404)
    if row["archived_at"] is not None:
        raise ServiceError(ErrorCode.DEPENDENCY_CONFLICT, "The session is archived.", 409)
    value = await transaction.connection.scalar(
        select(contexts.c.snapshot_json)
        .where(
            contexts.c.session_id == session_id, contexts.c.context_epoch == row["context_epoch"]
        )
        .order_by(contexts.c.ordinal.desc())
        .limit(1)
    )
    if value is None:
        raise ServiceError(
            ErrorCode.RESOURCE_NOT_FOUND,
            "No model input has been captured in this context epoch.",
            404,
        )
    context = Context.model_validate(value)
    if context.version != version or row["context_revision"] != version:
        raise ServiceError(
            ErrorCode.VERSION_CONFLICT, "The context changed after the selected observation.", 412
        )
    nested = nested_invocation_ids()
    try:
        values = await BoundedReader(transaction, 16 * 1024 * 1024).rows(
            message_view(session_id).where(
                session_messages.c.context_epoch == row["context_epoch"],
            )
        )
    except ServiceError as error:
        if error.code != ErrorCode.PAYLOAD_TOO_LARGE:
            raise
        return await capture_large(
            transaction,
            artifacts,
            session_id,
            context,
            row["context_epoch"],
            configuration,
        )
    child_ids = set(await transaction.connection.scalars(nested))
    records = order_context_messages(
        [
            Message.model_validate(value)
            for value in values
            if value.get("invocation_id") not in child_ids
        ]
    )
    # Keep the current user boundary. Independently exclude unfinished exchanges below;
    # one old proposal must not pin every later completed exchange forever.
    boundary = stable_prefix_boundary([(item.turn_id, item.role, "completed") for item in records])
    selected, retained = records[:boundary], records[boundary:]
    if not selected:
        raise ServiceError(
            ErrorCode.INVALID_REQUEST,
            "No completed history precedes the current user input or unfinished work.",
            422,
        )
    assert configuration.model_binding is not None

    # Images are represented by immutable references, never embedded base64 or invented captions.
    async def image_reference(identifier: str, detail: object) -> dict[str, str]:
        return {"type": "text", "text": f"[Image artifact: {identifier}]"}

    assembler = ContextAssembler(
        artifacts.database, image_loader=image_reference, tool_loader=McpResultLoader(artifacts)
    )
    profile = quoted_history_profile(configuration)
    projected = await assembler.project(selected, profile)
    if set(projected.source_ids) != {item.id for item in selected}:
        included = set(projected.source_ids)
        if not included:
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT,
                "No complete historical exchanges can be compressed before the current input.",
                409,
            )
        # No missing receipt is synthesized and no uncertain outcome becomes a success.
        retained = [*[item for item in selected if item.id not in included], *retained]
        selected = [item for item in selected if item.id in included]
        projected = await assembler.project(selected, profile)
    tail = await assembler.project(retained, profile, has_user_context=True)
    text = canonical_json(
        [
            {
                "id": item.id,
                "role": item.role,
                "content": [
                    {"type": "image", "artifact_id": block.artifact_id}
                    if block.type == "image"
                    else block.model_dump(mode="json")
                    for block in item.content_blocks
                ],
            }
            for item in selected
        ]
    )
    return CompressionCapture(
        session_id=session_id,
        context=context,
        context_epoch=row["context_epoch"],
        history_digest=content_digest(values),
        sources=projected.message_sources,
        retained_ids=tail.source_ids,
        selected_text=text,
        tokens_before=int(count_tokens_approximately([*projected.messages, *tail.messages])),
        retained_tokens=int(count_tokens_approximately(tail.messages)),
        configuration=configuration,
    )


async def verify_capture(transaction: Transaction, frozen: CompressionCapture) -> None:
    row = (
        (
            await transaction.connection.execute(
                select(sessions).where(sessions.c.id == frozen.session_id)
            )
        )
        .mappings()
        .one_or_none()
    )
    if row is None or row["archived_at"] is not None:
        raise ServiceError(
            ErrorCode.DEPENDENCY_CONFLICT, "The compression session is unavailable.", 409
        )
    if (row["context_epoch"], row["context_revision"]) != (
        frozen.context_epoch,
        frozen.context.version,
    ):
        raise ServiceError(
            ErrorCode.VERSION_CONFLICT,
            "The context changed after preview capture.",
            412,
        )
    values = (
        await history_metadata(transaction, frozen.session_id, frozen.context_epoch)
        if frozen.source_groups
        else await BoundedReader(transaction, 16 * 1024 * 1024).rows(
            message_view(frozen.session_id).where(
                session_messages.c.context_epoch == frozen.context_epoch
            )
        )
    )
    if content_digest(values) != frozen.history_digest:
        raise ServiceError(
            ErrorCode.VERSION_CONFLICT, "The conversation changed after preview capture.", 412
        )
