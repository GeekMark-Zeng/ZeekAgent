"""Read snapshot-paged runs for the messages visible in a session."""

from pydantic import JsonValue
from sqlalchemy import and_, select
from sqlalchemy.ext.asyncio import AsyncConnection

from zeekagent.domain.events import SnapshotPage
from zeekagent.domain.runs import Run
from zeekagent.modules.storage.internal.persistence.conversation_tables import messages, turns
from zeekagent.modules.storage.internal.persistence.history_queries import message_view
from zeekagent.modules.storage.internal.persistence.pagination import Paginator
from zeekagent.modules.storage.internal.persistence.resource_scope import require_session
from zeekagent.modules.storage.internal.persistence.run_tables import runs
from zeekagent.modules.storage.internal.persistence.transactions import Database, Transaction


async def session_run_turns(
    connection: AsyncConnection, session_id: str
) -> list[tuple[Run, int | None, JsonValue]]:
    rows = await connection.execute(
        select(runs.c.snapshot_json, turns.c.ordinal, turns.c.input_json)
        .outerjoin(
            turns, and_(turns.c.id == runs.c.turn_id, turns.c.session_id == runs.c.session_id)
        )
        .where(runs.c.session_id == session_id)
    )
    return [(Run.model_validate(value), ordinal, user_input) for value, ordinal, user_input in rows]


class RunHistoryQueries:
    def __init__(self, database: Database) -> None:
        self._database = database

    async def session_page(
        self,
        session_id: str,
        *,
        limit: int,
        cursor: str | None,
        snapshot_cursor: str | None,
    ) -> SnapshotPage:
        async def reader(transaction: Transaction) -> list[dict[str, JsonValue]]:
            visible_turns = (
                message_view(session_id)
                .with_only_columns(messages.c.turn_id, maintain_column_froms=True)
                .order_by(None)
                .distinct()
            )
            values = (
                await transaction.connection.execute(
                    select(runs.c.snapshot_json)
                    .where(runs.c.turn_id.in_(visible_turns))
                    .order_by(runs.c.created_at, runs.c.id)
                )
            ).scalars()
            return [Run.model_validate(value).model_dump(mode="json") for value in values]

        async with self._database.transaction() as transaction:
            # Check visibility even when serving an existing snapshot, in the same transaction.
            await require_session(transaction.connection, session_id)
            return await Paginator(self._database).page_in_transaction(
                transaction,
                {"resource": "session_runs", "session_id": session_id},
                reader,
                limit=limit,
                cursor=cursor,
                snapshot_cursor=snapshot_cursor,
            )
