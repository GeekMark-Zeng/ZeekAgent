"""Freeze a bounded, complete historical prefix and verify it again before application."""

from langchain_core.messages.utils import count_tokens_approximately
from sqlalchemy import select

from zeekagent.application.artifacts import ArtifactService
from zeekagent.application.export_capture import BoundedReader
from zeekagent.application.large_compression_capture import capture_large, history_metadata
from zeekagent.domain.context_compression import ContextSettings
from zeekagent.domain.contexts import Context
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.manual_compression import CompressionCapture
from zeekagent.domain.resources import Message
from zeekagent.domain.runs import RunConfiguration
from zeekagent.domain.serialization import canonical_json, content_digest
from zeekagent.persistence.context_tables import contexts
from zeekagent.persistence.conversation_tables import session_messages, sessions
from zeekagent.persistence.execution_repository import nested_invocation_ids
from zeekagent.persistence.history_queries import message_view
from zeekagent.persistence.transactions import Transaction
from zeekagent.runtime.context import ContextAssembler
from zeekagent.runtime.context_order import order_context_messages
from zeekagent.runtime.mcp_content import McpResultLoader
from zeekagent.runtime.summary_content import quoted_history_profile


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
        if error.code != ErrorCode.PAYLOAD_TOO_LARGE or configuration.file_tool_version < 30:
            raise
        return await capture_large(
            transaction,
            artifacts,
            session_id,
            context,
            row["context_epoch"],
            row["pin_version"],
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
    pins = set(
        await transaction.connection.scalars(
            select(session_messages.c.message_id).where(
                session_messages.c.session_id == session_id,
                session_messages.c.context_epoch == row["context_epoch"],
                session_messages.c.pinned.is_(True),
            )
        )
    )
    settings = ContextSettings.model_validate(configuration.context)
    turns = list(dict.fromkeys(item.turn_id for item in records if item.role == "user"))
    retained_turns = set(turns[-settings.recent_turns :])
    boundary = next(
        (
            index
            for index, item in enumerate(records)
            if item.id in pins or item.turn_id in retained_turns or item.status != "completed"
        ),
        len(records),
    )
    selected, retained = records[:boundary], records[boundary:]
    if not selected:
        raise ServiceError(
            ErrorCode.INVALID_REQUEST,
            "No complete unpinned prefix is older than the retained turns. "
            "Reduce context.recent_turns or add more history.",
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
        raise ServiceError(
            ErrorCode.DEPENDENCY_CONFLICT,
            "The selected prefix contains an incomplete or incompatible message group.",
            409,
        )
    tail = await assembler.project(
        retained, profile, has_user_context=True
    )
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
        pin_version=row["pin_version"],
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
    if (row["context_epoch"], row["pin_version"], row["context_revision"]) != (
        frozen.context_epoch,
        frozen.pin_version,
        frozen.context.version,
    ):
        raise ServiceError(
            ErrorCode.VERSION_CONFLICT,
            "The context or pinned sources changed after preview capture.",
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
