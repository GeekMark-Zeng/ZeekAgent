"""Read owned source observations without exposing raw histories to the scheduler."""

import json

from sqlalchemy import select

from zeekagent.domain.resources import Message
from zeekagent.modules.storage.internal.persistence.conversation_tables import messages
from zeekagent.modules.storage.internal.persistence.execution_tables import invocations
from zeekagent.modules.storage.internal.persistence.history_queries import message_view
from zeekagent.modules.storage.internal.persistence.transactions import Database


async def observed_main_files(
    database: Database,
    session_id: str,
    run_id: str,
    generation: int,
    *,
    scope_id: str | None = None,
) -> set[str]:
    async with database.engine.connect() as connection:
        owners = select(invocations.c.id).where(
            invocations.c.run_id == run_id,
            invocations.c.generation == generation,
            invocations.c.id == scope_id
            if scope_id is not None
            else (
                (invocations.c.snapshot_json["kind"].as_string() == "main_agent")
                & invocations.c.parent_id.is_(None)
            ),
        )
        records = list(
            await connection.scalars(
                message_view(session_id, role="tool").where(messages.c.invocation_id.in_(owners))
            )
        )
    paths = set()
    for value in records:
        for block in Message.model_validate(value).content_blocks:
            if (
                block.type != "tool_result"
                or block.tool_name != "read_file"
                or not isinstance(block.data, dict)
                or block.data.get("status") != "success"
            ):
                continue
            try:
                result = json.loads(block.text or "")
            except ValueError:
                continue
            if isinstance(result, dict) and isinstance(result.get("path"), str):
                paths.add(result["path"])
    return paths
