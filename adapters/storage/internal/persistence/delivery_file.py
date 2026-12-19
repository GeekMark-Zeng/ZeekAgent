"""Read one file receipt without loading the original conversation or file contents."""

import json
from typing import Any

from sqlalchemy import Select, bindparam, func, select, true
from sqlalchemy.ext.asyncio import AsyncConnection

from zeekagent.adapters.storage.internal.persistence.run_tables import runs

_phases = func.json_each(runs.c.snapshot_json, "$.phases").table_valued("key", "value")
_response = (
    select(_phases.c.value.label("phase"))
    .select_from(runs.join(_phases, true()))
    .where(
        runs.c.id == bindparam("source_run"),
        func.json_extract(_phases.c.value, "$.phase") == "response",
        func.json_extract(_phases.c.value, "$.status") == "completed",
        func.json_extract(_phases.c.value, "$.details.delivery.final_message_id")
        == bindparam("message"),
    )
    .order_by(_phases.c.key.desc())
    .limit(1)
    .subquery()
)


def _lookup(name: str) -> Select[Any]:
    entries = func.json_each(_response.c.phase, f"$.details.delivery.{name}").table_valued(
        "type", "value", "key"
    )
    return (
        select(entries.c.value)
        .select_from(_response.join(entries, true()))
        .where(
            entries.c.type == "object",
            func.json_extract(entries.c.value, "$.path") == bindparam("path"),
        )
        .order_by(entries.c.key)
        .limit(1)
    )


_changed = _lookup("files")
_revalidated = _lookup("revalidated_handoffs")


async def recorded_delivery_file(
    connection: AsyncConnection, run_id: str, message_id: str, path: str
) -> tuple[dict[str, Any], bool] | None:
    params = {"source_run": run_id, "message": message_id, "path": path}
    for query, revalidated in ((_changed, False), (_revalidated, True)):
        value = await connection.scalar(query, params)
        if value is not None:
            return json.loads(value), revalidated
    return None
