"""Keep execution messages in their frozen context epoch after future-context changes."""

from sqlalchemy import select

from zeekagent.adapters.storage.internal.persistence.conversation_tables import turns
from zeekagent.adapters.storage.internal.persistence.execution_tables import invocations
from zeekagent.adapters.storage.internal.persistence.run_tables import config_snapshots, runs
from zeekagent.adapters.storage.internal.persistence.transactions import Transaction
from zeekagent.domain.errors import ErrorCode, ServiceError


async def message_epoch(
    transaction: Transaction,
    session_id: str,
    default: int,
    turn_id: str | None,
    invocation_id: str | None,
) -> int:
    owner = (
        await transaction.connection.scalar(
            select(invocations.c.run_id).where(invocations.c.id == invocation_id)
        )
        if invocation_id
        else None
    )
    if owner is None and turn_id is not None:
        owner = await transaction.connection.scalar(
            select(turns.c.effective_run_id).where(turns.c.id == turn_id)
        )
    if owner is None:
        return default
    record = (
        await transaction.connection.execute(
            select(runs.c.session_id, config_snapshots.c.snapshot_json)
            .join(config_snapshots, config_snapshots.c.id == runs.c.config_snapshot_id)
            .where(runs.c.id == owner)
        )
    ).one_or_none()
    if record is None:
        return default
    if record.session_id != session_id:
        raise ServiceError(
            ErrorCode.DEPENDENCY_CONFLICT, "The message execution belongs to another session.", 409
        )
    return int(record.snapshot_json["context_epoch"])
