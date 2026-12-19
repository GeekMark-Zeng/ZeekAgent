"""Recover action-first display titles for earlier automatically shortened workspace addresses."""

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncConnection

from zeekagent.adapters.storage.internal.persistence.hyperagent.tables import inputs
from zeekagent.domain.hyper_source_text import may_hide_action, objective_title, original_title


async def display_titles(conn: AsyncConnection, stored: dict[str, str]) -> dict[str, str]:
    candidates = [identity for identity, title in stored.items() if may_hide_action(title)]
    if candidates:
        # Bound legacy reads to this visible page and to enough text for a long path and its action.
        rows = await conn.execute(
            select(inputs.c.objective_id, func.substr(inputs.c.text, 1, 65536)).where(
                inputs.c.objective_id.in_(candidates),
                inputs.c.input_revision == 1,
                inputs.c.issuer_kind == "user",
            )
        )
        for identity, excerpt in rows:
            if original_title(excerpt) == stored[identity]:
                stored[identity] = objective_title(excerpt)
    return stored
