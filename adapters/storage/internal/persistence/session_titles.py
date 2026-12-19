"""Prevent a delayed generated title from overwriting an explicit rename."""

from sqlalchemy import select, update

from zeekagent.adapters.storage.internal.persistence.job_tables import jobs
from zeekagent.adapters.storage.internal.persistence.transactions import Transaction


async def protect_manual_title(transaction: Transaction, session_id: str) -> None:
    rows = await transaction.connection.execute(
        select(jobs.c.id, jobs.c.payload_json).where(
            jobs.c.kind == "session_title",
            jobs.c.payload_json["session_id"].as_string() == session_id,
        )
    )
    for identifier, payload in rows:
        await transaction.connection.execute(
            update(jobs)
            .where(jobs.c.id == identifier)
            .values(payload_json={**payload, "user_renamed": True})
        )
