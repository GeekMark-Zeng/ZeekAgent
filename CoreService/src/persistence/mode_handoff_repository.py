"""Persist one idempotent handoff intent for each immutable source execution."""

from typing import Any

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncConnection

from zeekagent.domain.mode_handoffs import ModeSwitch
from zeekagent.domain.serialization import utc_now
from zeekagent.persistence.mode_handoff_tables import mode_handoffs


async def get_switch(connection: AsyncConnection, source_run_id: str) -> ModeSwitch | None:
    value = await connection.scalar(
        select(mode_handoffs.c.snapshot_json).where(mode_handoffs.c.source_run_id == source_run_id)
    )
    return ModeSwitch.model_validate(value) if value is not None else None


async def save_switch(
    connection: AsyncConnection, current: ModeSwitch, **changes: Any
) -> ModeSwitch:
    if all(getattr(current, key) == value for key, value in changes.items()):
        return current
    updated = current.model_copy(
        update={**changes, "version": current.version + 1, "updated_at": utc_now()}
    )
    await connection.execute(
        update(mode_handoffs)
        .where(mode_handoffs.c.id == current.id, mode_handoffs.c.version == current.version)
        .values(
            version=updated.version,
            status=updated.status,
            snapshot_json=updated.model_dump(mode="json"),
        )
    )
    return updated
