"""Find model-route grants for the specific workspace history used by task routing."""

from sqlalchemy import or_, select, union
from sqlalchemy.ext.asyncio import AsyncConnection

from zeekagent.adapters.storage.internal.persistence.conversation_tables import messages
from zeekagent.adapters.storage.internal.persistence.development_tables import (
    development_executions,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.tables import (
    assignments,
    run_grants,
)
from zeekagent.adapters.storage.internal.persistence.run_access import read_run_model_routes
from zeekagent.adapters.storage.internal.persistence.run_tables import config_snapshots, runs
from zeekagent.domain.providers import ModelBinding
from zeekagent.ports.api.run_model_routes import require_routes

HistorySources = tuple[tuple[str, str], ...]


async def routing_sources(
    conn: AsyncConnection, developments: list[str], message_ids: list[str]
) -> HistorySources:
    # A development's goal is created with its first execution. Excerpts carry their own turn.
    owners = union(
        select(development_executions.c.run_id).where(
            development_executions.c.development_id.in_(developments),
            development_executions.c.epoch == 1,
        ),
        select(runs.c.id)
        .join(messages, messages.c.turn_id == runs.c.turn_id)
        .where(messages.c.id.in_(message_ids)),
    )
    rows = await conn.execute(
        select(runs.c.session_id, runs.c.id)
        .outerjoin(config_snapshots, config_snapshots.c.id == runs.c.config_snapshot_id)
        .where(
            runs.c.id.in_(owners),
            or_(
                config_snapshots.c.snapshot_json["execution_limit"]["allowed_model_routes"]
                .as_string()
                .is_not(None),
                runs.c.snapshot_json["execution_limit"]["allowed_model_routes"]
                .as_string()
                .is_not(None),
                select(assignments.c.id).where(assignments.c.run_id == runs.c.id).exists(),
                select(run_grants.c.run_id).where(run_grants.c.run_id == runs.c.id).exists(),
            ),
        )
    )
    return tuple((session, run) for session, run in rows)


async def require_history_routes(
    conn: AsyncConnection, binding: ModelBinding, sources: HistorySources
) -> None:
    for session, run in sources:
        require_routes(binding, await read_run_model_routes(conn, session, run))
