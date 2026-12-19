"""Allocate session-wide context versions without overwriting prior input facts."""

from sqlalchemy import update

from zeekagent.adapters.storage.internal.persistence.conversation_tables import sessions
from zeekagent.adapters.storage.internal.persistence.transactions import Transaction


async def next_context_revision(transaction: Transaction, session_id: str) -> int:
    revision = await transaction.connection.scalar(
        update(sessions)
        .where(sessions.c.id == session_id)
        .values(context_revision=sessions.c.context_revision + 1)
        .returning(sessions.c.context_revision)
    )
    assert revision is not None
    return int(revision)
