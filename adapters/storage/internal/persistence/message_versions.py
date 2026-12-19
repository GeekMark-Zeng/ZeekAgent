"""Keep one durable streaming head and immutable snapshots at referenced boundaries."""

from sqlalchemy import delete, exists, insert, or_, select, update

from zeekagent.adapters.storage.internal.persistence import conversation_tables as history
from zeekagent.adapters.storage.internal.persistence.fork_anchors import anchor_message
from zeekagent.adapters.storage.internal.persistence.fork_tables import fork_anchors
from zeekagent.adapters.storage.internal.persistence.operation_tables import retention_pins
from zeekagent.adapters.storage.internal.persistence.search import (
    index_message_version,
    remove_message_version_index,
)
from zeekagent.adapters.storage.internal.persistence.transactions import Transaction
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.resources import Message
from zeekagent.domain.serialization import content_digest


async def version_is_referenced(transaction: Transaction, message: Message) -> bool:
    return bool(
        await transaction.connection.scalar(
            select(
                or_(
                    exists().where(
                        retention_pins.c.target_kind == "message_version",
                        retention_pins.c.target_id == f"{message.id}:{message.version}",
                    ),
                    exists().where(
                        history.session_messages.c.message_id == message.id,
                        history.session_messages.c.frozen_version == message.version,
                    ),
                )
            )
        )
    )


async def retire_stream_anchor(transaction: Transaction, message: Message) -> None:
    scope = (
        fork_anchors.c.source_session_id == message.session_id,
        fork_anchors.c.message_id == message.id,
        fork_anchors.c.message_version == message.version,
    )
    identifiers = select(fork_anchors.c.id).where(*scope)
    await transaction.connection.execute(
        delete(retention_pins).where(
            retention_pins.c.owner_kind == "fork_anchor",
            retention_pins.c.owner_id.in_(identifiers),
        )
    )
    await transaction.connection.execute(delete(fork_anchors).where(*scope))


async def save_message_version(
    transaction: Transaction, message: Message, previous: Message | None = None
) -> None:
    snapshot = message.model_dump(mode="json")
    if (
        previous is not None
        and previous.status == "streaming"
        and not await version_is_referenced(transaction, previous)
    ):
        await remove_message_version_index(transaction.connection, previous.id, previous.version)
        await retire_stream_anchor(transaction, previous)
        result = await transaction.connection.execute(
            update(history.message_versions)
            .where(
                history.message_versions.c.message_id == previous.id,
                history.message_versions.c.version == previous.version,
            )
            .values(version=message.version, snapshot_json=snapshot)
        )
        if result.rowcount != 1:
            raise RuntimeError("The durable streaming message head is missing.")
    else:
        if previous is not None and previous.status == "streaming":
            await index_message_version(transaction.connection, previous)
        await transaction.connection.execute(
            insert(history.message_versions).values(
                message_id=message.id, version=message.version, snapshot_json=snapshot
            )
        )
    await anchor_message(transaction, message)
    if message.status != "streaming":
        await index_message_version(transaction.connection, message)


async def preserve_message_version(transaction: Transaction, message: Message) -> None:
    """Materialize a captured snapshot before its caller publishes a persistent reference."""
    stored = await transaction.connection.scalar(
        select(history.message_versions.c.snapshot_json).where(
            history.message_versions.c.message_id == message.id,
            history.message_versions.c.version == message.version,
        )
    )
    if stored is not None:
        if Message.model_validate(stored) != message:
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT, "The captured message version changed.", 409
            )
    else:
        current = (
            await transaction.connection.execute(
                select(history.messages.c.owner_session_id, history.messages.c.version).where(
                    history.messages.c.id == message.id
                )
            )
        ).one_or_none()
        if (
            current is None
            or current.owner_session_id != message.session_id
            or current.version < message.version
            or content_digest([block.model_dump(mode="json") for block in message.content_blocks])
            != message.content_digest
        ):
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT, "The captured message is no longer available.", 409
            )
        await transaction.connection.execute(
            insert(history.message_versions).values(
                message_id=message.id,
                version=message.version,
                snapshot_json=message.model_dump(mode="json"),
            )
        )
    await index_message_version(transaction.connection, message)
