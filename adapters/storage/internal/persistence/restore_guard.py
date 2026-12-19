"""Read offline restoration guards before opening any runtime or framework writer."""

import json
import sqlite3
from contextlib import closing
from pathlib import Path

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncConnection

from zeekagent.adapters.storage.internal.persistence.tables import service_meta
from zeekagent.domain.database_restore import RestoreEnvelope
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.serialization import content_digest

GUARD_KEY = "database_restore"
PENDING_RUNS_KEY = "restore_pending_run_ids"
JOURNAL_NAME = "restore.pending.json"


def checked_file(path: Path, *, exists: bool = True, directory: bool = False) -> Path:
    for part in (path, *path.parents):
        if part.is_symlink() or part.is_junction():
            raise ValueError("Maintenance paths cannot follow links or junctions.")
    if directory:
        if path.exists() and not path.is_dir():
            raise ValueError("Maintenance work paths must be directories.")
    elif (exists or path.exists()) and (not path.is_file() or path.stat().st_nlink != 1):
        raise ValueError("Maintenance inputs must be unshared regular files.")
    return path


def read_envelope(database: Path) -> RestoreEnvelope | None:
    checked_file(database, exists=False)
    if not database.exists():
        return None
    checked_file(database)
    with closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)) as connection:
        if not connection.execute(
            "SELECT 1 FROM sqlite_master WHERE name='zeek_service_meta'"
        ).fetchone():
            return None
        row = connection.execute(
            "SELECT value_json FROM zeek_service_meta WHERE key=?", (GUARD_KEY,)
        ).fetchone()
    if row is None:
        return None
    value = RestoreEnvelope.model_validate(json.loads(row[0]))
    if content_digest(value.report.model_dump(mode="json")) != value.review_digest:
        raise ValueError("The restore report digest does not match its content.")
    return value


def require_runtime_ready(directory: Path) -> None:
    marker = checked_file(directory / JOURNAL_NAME, exists=False)
    if marker.exists():
        raise ServiceError(
            ErrorCode.DEPENDENCY_CONFLICT,
            "An offline database restore was interrupted. "
            "Run database recover before starting the service.",
            409,
        )
    value = read_envelope(directory / "zeek.db")
    if value is not None and value.state != "activated":
        raise ServiceError(
            ErrorCode.DEPENDENCY_CONFLICT,
            "The restored database needs offline review and activation before service startup.",
            409,
            details={"restore_id": value.report.restore_id},
        )


async def pending_restored_runs(connection: AsyncConnection) -> set[str]:
    value = await connection.scalar(
        select(service_meta.c.value_json).where(service_meta.c.key == PENDING_RUNS_KEY)
    )
    if value is None:
        return set()
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise ValueError("The restored run review list is invalid.")
    return set(value)


async def release_restored_run(connection: AsyncConnection, identifier: str) -> None:
    values = await pending_restored_runs(connection)
    if identifier in values:
        await connection.execute(
            update(service_meta)
            .where(service_meta.c.key == PENDING_RUNS_KEY)
            .values(value_json=sorted(values - {identifier}))
        )
