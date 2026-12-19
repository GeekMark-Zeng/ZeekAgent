"""Hold restored work and invalidate authority in the same transaction as the epoch rotation."""

from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncConnection

from zeekagent.adapters.storage.internal.persistence.hyperagent.handoff_tables import file_rules
from zeekagent.adapters.storage.internal.persistence.hyperagent.tables import (
    assignments,
    handoffs,
    inputs,
    inquiries,
    mandates,
    notifications,
    objectives,
    transitions,
)


async def fence_objectives(connection: AsyncConnection, now: str) -> list[str]:
    held = await connection.scalars(
        update(objectives)
        .values(
            review_required=True,
            closure="open",
            control_epoch=objectives.c.control_epoch + 1,
            version=objectives.c.version + 1,
            updated_at=now,
        )
        .returning(objectives.c.id)
    )
    await connection.execute(
        update(inputs)
        .where(inputs.c.delivery_state.in_(("pending", "held", "delivering")))
        .values(delivery_state="held")
    )
    await connection.execute(
        update(transitions)
        .where(transitions.c.status.in_(("pending", "held", "leased")))
        .values(
            status="held",
            reason="recovery_review_required",
            lease_token=None,
            version=transitions.c.version + 1,
            updated_at=now,
        )
    )
    for table in (mandates, assignments, handoffs, file_rules):
        await connection.execute(
            update(table)
            .where(table.c.status == "active")
            .values(
                status="review_required",
                version=table.c.version + 1,
                updated_at=now,
            )
        )
    await connection.execute(
        update(inquiries)
        .where(inquiries.c.status == "queued")
        .values(status="blocked", reason="recovery_review_required", source_manifest=None)
    )
    await connection.execute(
        update(notifications)
        .where(notifications.c.status.in_(("staged", "aggregating")))
        .values(status="superseded", updated_at=now, version=notifications.c.version + 1)
    )
    await connection.execute(
        update(notifications)
        .where(notifications.c.status == "published")
        .values(status="restore_history", updated_at=now, version=notifications.c.version + 1)
    )
    return sorted(held)
