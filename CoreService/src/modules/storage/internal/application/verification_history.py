"""Read immutable review inputs and settled probes without exposing storage tables to agents."""

from collections.abc import Collection
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncConnection

from zeekagent.modules.storage.internal.persistence.execution_tables import invocations
from zeekagent.modules.storage.internal.persistence.operation_tables import operations
from zeekagent.modules.storage.internal.persistence.process_tables import processes
from zeekagent.modules.storage.internal.persistence.working_copy_tables import file_snapshots


async def review_input_history(
    connection: AsyncConnection,
    workspace_id: str | None,
    snapshot_ids: Collection[str | None],
    invocation_ids: Collection[str],
) -> tuple[list[tuple[str, str]], dict[str, str]]:
    rows = (
        await connection.execute(
            select(
                file_snapshots.c.id,
                file_snapshots.c.snapshot_json["manifest"]["digest"].as_string(),
            ).where(
                file_snapshots.c.id.in_(snapshot_ids),
                file_snapshots.c.workspace_id == workspace_id,
            )
        )
    ).all()
    started = (
        await connection.execute(
            select(invocations.c.id, invocations.c.created_at).where(
                invocations.c.id.in_(invocation_ids)
            )
        )
    ).all()
    return [(row[0], row[1]) for row in rows], {str(row[0]): str(row[1]) for row in started}


async def settled_probe_history(
    connection: AsyncConnection, run_id: str, generation: int, invocation_id: str
) -> list[tuple[dict[str, Any], dict[str, Any]]]:
    rows = (
        await connection.execute(
            select(processes.c.snapshot_json, operations.c.snapshot_json)
            .join(operations, operations.c.id == processes.c.operation_id)
            .where(
                processes.c.run_id == run_id,
                processes.c.snapshot_json["generation"].as_integer() == generation,
                processes.c.snapshot_json["invocation_id"].as_string() == invocation_id,
                processes.c.status == "exited",
                operations.c.status == "succeeded",
            )
        )
    ).all()
    return [(row[0], row[1]) for row in rows]
