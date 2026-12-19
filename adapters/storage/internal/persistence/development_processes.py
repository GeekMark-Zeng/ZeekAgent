"""Reject file admission while another unbounded writer can still affect its real root."""

import os
from pathlib import Path

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncConnection

from zeekagent.adapters.storage.internal.persistence.development_tables import (
    development_file_reservations,
)
from zeekagent.adapters.storage.internal.persistence.operation_tables import operations
from zeekagent.adapters.storage.internal.persistence.process_tables import processes
from zeekagent.adapters.storage.internal.persistence.run_tables import runs
from zeekagent.adapters.storage.internal.persistence.validation_boundaries import (
    isolated_workspace_operations,
)
from zeekagent.adapters.storage.internal.persistence.working_copy_tables import working_copies
from zeekagent.domain.errors import ErrorCode, ServiceError


def absolute_key(root: str | Path, path: str = ".") -> str:
    return os.path.normcase(str(Path(root) / path)).replace("\\", "/").rstrip("/")


async def reap_run_reservations(connection: AsyncConnection) -> None:
    owner = development_file_reservations.c.development_id
    run_owned = owner.op("GLOB")("run:*")
    if await connection.scalar(select(owner).where(run_owned).limit(1)) is None:
        return
    reserved = (
        select(owner.label("owner"), func.substr(owner, 5).label("run_id"))
        .where(run_owned)
        .distinct()
        .subquery()
    )
    op, proc = operations.c, processes.c
    uncertain = select(op.run_id).where(
        op.run_id.is_not(None), op.status.in_(("running", "unknown"))
    )
    active = select(proc.run_id).where(
        proc.run_id.is_not(None),
        proc.status.in_(("starting", "running", "stopping", "recovery_required")),
    )
    # Start at reserved owners, including when the Run history is large and none hold files.
    state = select(runs.c.status).where(runs.c.id == reserved.c.run_id).scalar_subquery()
    settled = select(reserved.c.owner).where(
        state.in_(("succeeded", "failed", "cancelled")),
        reserved.c.run_id.not_in(uncertain),
        reserved.c.run_id.not_in(active),
    )
    await connection.execute(delete(development_file_reservations).where(owner.in_(settled)))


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
