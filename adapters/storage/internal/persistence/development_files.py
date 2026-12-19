"""Cross-task reservations outlive individual tools and pause without expiring."""

from pathlib import Path

from sqlalchemy import delete, insert, select, update
from sqlalchemy.ext.asyncio import AsyncConnection

from zeekagent.adapters.storage.internal.persistence.development_processes import (
    absolute_key,
    reap_run_reservations,
    require_no_opaque_process,
)
from zeekagent.adapters.storage.internal.persistence.development_tables import (
    development_file_reservations,
)
from zeekagent.domain.errors import ErrorCode, ServiceError


def overlaps(left: str, right: str) -> bool:
    return (
        left == "."
        or right == "."
        or left == right
        or left.startswith(right + "/")
        or right.startswith(left + "/")
    )


async def reserve_paths(
    connection: AsyncConnection,
    development_id: str,
    root: Path,
    keys: list[str],
    executor: str,
    *,
    scope_id: str | None = None,
) -> None:
    from zeekagent.adapters.storage.internal.persistence.file_ownership import root_key

    if not keys:
        return
    await reap_run_reservations(connection)
    await require_no_opaque_process(connection, root)
    key = root_key(root)
    rows = (await connection.execute(select(development_file_reservations))).mappings().all()
    from zeekagent.adapters.storage.internal.persistence.workflow_reservations import (
        check_workflow_reservations,
    )

    await check_workflow_reservations(
        connection,
        [row for row in rows if row["root_key"] == key],
        keys,
        executor,
        scope_id,
    )
    for path in keys:
        requested = absolute_key(key.rsplit(":", 2)[0], path)
        if any(
            row["development_id"] != development_id
            and overlaps(
                absolute_key(row["root_key"].rsplit(":", 2)[0], row["path_key"]), requested
            )
            for row in rows
        ):
            raise ServiceError(
                ErrorCode.PERMISSION_DENIED,
                "This file range is occupied by another development; settle it before writing.",
                403,
            )
    for path in keys:
        existing = next(
            (row for row in rows if row["root_key"] == key and row["path_key"] == path), None
        )
        if existing:
            await connection.execute(
                update(development_file_reservations)
                .where(
                    development_file_reservations.c.root_key == key,
                    development_file_reservations.c.path_key == path,
                )
                .values(
                    executor=existing["executor"]
                    if existing["executor"].startswith("workflow:")
                    and not executor.startswith("workflow:")
                    else executor,
                    version=existing["version"] + 1,
                )
            )
        else:
            await connection.execute(
                insert(development_file_reservations).values(
                    root_key=key,
                    path_key=path,
                    development_id=development_id,
                    executor=executor,
                    version=1,
                )
            )


async def release_paths(connection: AsyncConnection, development_id: str) -> None:
    """Caller proves all execution segments and unknown effects have settled."""
    await connection.execute(
        delete(development_file_reservations).where(
            development_file_reservations.c.development_id == development_id
        )
    )
