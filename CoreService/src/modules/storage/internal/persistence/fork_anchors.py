"""Invalidate exact file boundaries before effects and bind only fenced snapshots to messages."""

from sqlalchemy import and_, func, select
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.ext.asyncio import AsyncConnection

from zeekagent.domain.operations import Operation
from zeekagent.domain.resources import Message
from zeekagent.domain.serialization import content_digest, utc_now
from zeekagent.modules.storage.internal.persistence.conversation_tables import (
    session_messages,
    sessions,
)
from zeekagent.modules.storage.internal.persistence.fork_tables import (
    copy_snapshot_cursors,
    fork_anchors,
)
from zeekagent.modules.storage.internal.persistence.job_tables import jobs
from zeekagent.modules.storage.internal.persistence.mcp_tables import mcp_connections
from zeekagent.modules.storage.internal.persistence.operation_tables import (
    operations,
    retention_pins,
)
from zeekagent.modules.storage.internal.persistence.transactions import Transaction
from zeekagent.modules.storage.internal.persistence.validation_boundaries import (
    isolated_workspace_operations,
)
from zeekagent.modules.storage.internal.persistence.working_copy_tables import working_copies


async def invalidate_snapshot(transaction: Transaction, operation: Operation) -> None:
    copy_id = operation.execution_context.working_copy_id
    if copy_id is None or operation.normalized_action.get("tool") in {"web_fetch", "web_search"}:
        return
    if operation.id in await isolated_workspace_operations(transaction.connection, copy_id):
        return
    if (
        await transaction.connection.scalar(
            select(working_copies.c.id).where(working_copies.c.id == copy_id)
        )
        is None
    ):
        return
    await transaction.connection.execute(
        insert(copy_snapshot_cursors)
        .values(
            working_copy_id=copy_id,
            effect_epoch=1,
        )
        .on_conflict_do_update(
            index_elements=[copy_snapshot_cursors.c.working_copy_id],
            set_={"effect_epoch": copy_snapshot_cursors.c.effect_epoch + 1},
        )
    )


async def has_container_writer(connection: AsyncConnection, copy_id: str) -> bool:
    return (
        await connection.scalar(
            select(mcp_connections.c.id)
            .join(jobs, jobs.c.id == mcp_connections.c.job_id)
            .where(
                mcp_connections.c.status.in_(["connecting", "ready", "idle", "closing"]),
                jobs.c.payload_json["container"]["working_copy_id"].as_string() == copy_id,
                jobs.c.payload_json["container"]["read_only"].as_boolean().is_(False),
            )
            .limit(1)
        )
        is not None
    )


async def snapshot_epoch(
    transaction: Transaction, copy_id: str, *, readonly_ids: frozenset[str] = frozenset()
) -> int | None:
    if await has_container_writer(transaction.connection, copy_id):
        return None
    verified = (
        readonly_ids & await isolated_workspace_operations(transaction.connection, copy_id)
        if readonly_ids
        else frozenset()
    )
    unsettled = await transaction.connection.scalar(
        select(operations.c.id)
        .where(
            operations.c.snapshot_json["execution_context"]["working_copy_id"].as_string()
            == copy_id,
            operations.c.status.in_(["running", "unknown"]),
            operations.c.id.not_in(verified),
        )
        .limit(1)
    )
    if unsettled is not None:
        return None
    return int(
        await transaction.connection.scalar(
            select(copy_snapshot_cursors.c.effect_epoch).where(
                copy_snapshot_cursors.c.working_copy_id == copy_id,
            )
        )
        or 0
    )


async def save_anchor(
    transaction: Transaction,
    *,
    session_id: str,
    ordinal: int,
    snapshot_id: str,
    message_id: str | None = None,
    message_version: int | None = None,
) -> None:
    identifier = "anchor_" + content_digest(
        {
            "session": session_id,
            "ordinal": ordinal,
            "snapshot": snapshot_id,
            "message": message_id,
            "version": message_version,
        }
    ).removeprefix("sha256:")
    await transaction.connection.execute(
        insert(fork_anchors)
        .values(
            id=identifier,
            source_session_id=session_id,
            message_ordinal=ordinal,
            message_id=message_id,
            message_version=message_version,
            snapshot_id=snapshot_id,
            exact=message_id is not None,
            created_at=utc_now().isoformat(),
        )
        .on_conflict_do_nothing()
    )
    await transaction.connection.execute(
        insert(retention_pins)
        .values(
            target_kind="snapshot",
            target_id=snapshot_id,
            owner_kind="fork_anchor",
            owner_id=identifier,
            reason="Message file boundary",
        )
        .on_conflict_do_nothing()
    )


async def confirm_snapshot(
    transaction: Transaction,
    session_id: str,
    copy_id: str,
    snapshot_id: str,
    expected_epoch: int,
    *,
    readonly_ids: frozenset[str] = frozenset(),
) -> bool:
    if await snapshot_epoch(transaction, copy_id, readonly_ids=readonly_ids) != expected_epoch:
        return False
    await transaction.connection.execute(
        insert(copy_snapshot_cursors)
        .values(
            working_copy_id=copy_id,
            effect_epoch=expected_epoch,
            snapshot_epoch=expected_epoch,
            snapshot_id=snapshot_id,
        )
        .on_conflict_do_update(
            index_elements=[copy_snapshot_cursors.c.working_copy_id],
            set_={
                "snapshot_epoch": expected_epoch,
                "snapshot_id": snapshot_id,
            },
        )
    )
    ordinal = int(
        await transaction.connection.scalar(
            select(func.coalesce(func.max(session_messages.c.ordinal), 0)).where(
                session_messages.c.session_id == session_id,
            )
        )
        or 0
    )
    await save_anchor(transaction, session_id=session_id, ordinal=ordinal, snapshot_id=snapshot_id)
    return True


async def anchor_message(transaction: Transaction, message: Message) -> None:
    row = (
        await transaction.connection.execute(
            select(
                copy_snapshot_cursors.c.snapshot_id,
                session_messages.c.ordinal,
            )
            .select_from(
                sessions.join(
                    copy_snapshot_cursors,
                    sessions.c.working_copy_id == copy_snapshot_cursors.c.working_copy_id,
                ).join(
                    session_messages,
                    and_(
                        session_messages.c.session_id == sessions.c.id,
                        session_messages.c.message_id == message.id,
                    ),
                )
            )
            .where(
                sessions.c.id == message.session_id,
                copy_snapshot_cursors.c.snapshot_id.is_not(None),
                copy_snapshot_cursors.c.snapshot_epoch == copy_snapshot_cursors.c.effect_epoch,
            )
        )
    ).one_or_none()
    if row is not None:
        await save_anchor(
            transaction,
            session_id=message.session_id,
            ordinal=row.ordinal,
            snapshot_id=row.snapshot_id,
            message_id=message.id,
            message_version=message.version,
        )
