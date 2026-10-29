"""Reject file admission while another unbounded writer can still affect its real root."""

import os
from pathlib import Path

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncConnection

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.modules.storage.internal.persistence.development_tables import (
    development_file_reservations,
)
from zeekagent.modules.storage.internal.persistence.operation_tables import operations
from zeekagent.modules.storage.internal.persistence.process_tables import processes
from zeekagent.modules.storage.internal.persistence.run_tables import runs
from zeekagent.modules.storage.internal.persistence.validation_boundaries import (
    isolated_workspace_operations,
)
from zeekagent.modules.storage.internal.persistence.working_copy_tables import working_copies


def absolute_key(root: str | Path, path: str = ".") -> str:
    return os.path.normcase(str(Path(root) / path)).replace("\\", "/").rstrip("/")


async def reap_run_reservations(connection: AsyncConnection) -> None:
    owners = set(
        await connection.scalars(
            select(development_file_reservations.c.development_id).where(
                development_file_reservations.c.development_id.startswith("run:")
            )
        )
    )
    for owner in owners:
        run_id = owner.removeprefix("run:")
        status = await connection.scalar(select(runs.c.status).where(runs.c.id == run_id))
        if status not in {"succeeded", "failed", "cancelled"}:
            continue
        uncertain = await connection.scalar(
            select(operations.c.id)
            .where(operations.c.run_id == run_id, operations.c.status.in_(["running", "unknown"]))
            .limit(1)
        )
        active = await connection.scalar(
            select(processes.c.id)
            .where(
                processes.c.run_id == run_id,
                processes.c.status.in_(["starting", "running", "stopping", "recovery_required"]),
            )
            .limit(1)
        )
        if uncertain is None and active is None:
            await connection.execute(
                delete(development_file_reservations).where(
                    development_file_reservations.c.development_id == owner
                )
            )


async def require_no_opaque_process(connection: AsyncConnection, root: Path) -> None:
    rows = (
        await connection.execute(
            select(
                processes.c.id,
                processes.c.operation_id,
                processes.c.snapshot_json,
                operations.c.snapshot_json,
                working_copies.c.snapshot_json,
            )
            .join(operations, operations.c.id == processes.c.operation_id)
            .outerjoin(
                working_copies,
                working_copies.c.id
                == processes.c.snapshot_json["execution_context"]["working_copy_id"].as_string(),
            )
            .where(processes.c.status.in_(["starting", "running", "stopping", "recovery_required"]))
        )
    ).all()
    readonly: dict[str, frozenset[str]] = {}
    requested = absolute_key(root)
    for identifier, operation_id, process, operation, copy in rows:
        target_root = (copy or {}).get("root_path") or operation.get("target", {}).get("root_path")
        if not isinstance(target_root, str):
            continue
        existing = absolute_key(target_root)
        if not (
            requested == existing
            or requested.startswith(existing + "/")
            or existing.startswith(requested + "/")
        ):
            continue
        copy_id = process.get("execution_context", {}).get("working_copy_id")
        if isinstance(copy_id, str):
            if copy_id not in readonly:
                readonly[copy_id] = await isolated_workspace_operations(connection, copy_id)
            if operation_id in readonly[copy_id]:
                continue
        raise ServiceError(
            ErrorCode.DEPENDENCY_CONFLICT,
            "An opaque process is still using this workspace; settle it before file admission.",
            409,
            details={"process_id": identifier},
        )
