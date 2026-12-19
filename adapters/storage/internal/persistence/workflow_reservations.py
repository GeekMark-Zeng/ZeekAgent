"""Keep sibling workflow writers out of a live node's declared file ranges."""

from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncConnection

from zeekagent.adapters.storage.internal.persistence.agent_task_tables import agent_tasks
from zeekagent.adapters.storage.internal.persistence.execution_tables import invocations
from zeekagent.adapters.storage.internal.persistence.operation_tables import operations
from zeekagent.domain.errors import ErrorCode, ServiceError


async def check_workflow_reservations(
    connection: AsyncConnection,
    rows: list[Any],
    requested: list[str],
    executor: str,
    scope_id: str | None,
) -> None:
    from zeekagent.adapters.storage.internal.persistence.development_files import overlaps

    if scope_id is None and executor.startswith("workflow:"):
        scope_id = executor.removeprefix("workflow:")
    if scope_id is None:
        value = await connection.scalar(
            select(agent_tasks.c.snapshot_json).where(agent_tasks.c.id == executor)
        )
        if value:
            scope_id = (value.get("execution_binding") or {}).get("parent_invocation_id")
    for row in rows:
        owner = row["executor"]
        if not owner.startswith("workflow:") or not any(
            overlaps(row["path_key"], path) for path in requested
        ):
            continue
        identifier = owner.removeprefix("workflow:")
        if identifier == scope_id:
            continue
        status = await connection.scalar(
            select(invocations.c.status).where(invocations.c.id == identifier)
        )
        descendants = (
            select(invocations.c.id)
            .where(invocations.c.id == identifier)
            .cte("reserved_invocations", recursive=True)
        )
        descendants = descendants.union_all(
            select(invocations.c.id).join(descendants, invocations.c.parent_id == descendants.c.id)
        )
        active_child = await connection.scalar(
            select(invocations.c.id)
            .where(
                invocations.c.id.in_(select(descendants.c.id)),
                invocations.c.status.not_in(["succeeded", "failed", "cancelled"]),
            )
            .limit(1)
        )
        uncertain = await connection.scalar(
            select(operations.c.id)
            .where(
                operations.c.snapshot_json["invocation_id"]
                .as_string()
                .in_(select(descendants.c.id)),
                operations.c.status.in_(["running", "unknown"]),
            )
            .limit(1)
        )
        if status not in {"succeeded", "failed", "cancelled"} or active_child or uncertain:
            raise ServiceError(
                ErrorCode.PERMISSION_DENIED,
                "Another workflow node owns this file range. Wait for its settled result.",
                403,
                details={"reason": "workflow_file_owner", "invocation_id": identifier},
            )
