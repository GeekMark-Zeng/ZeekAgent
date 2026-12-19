"""Version-gated SQLite retention for operations absent from the public saver API."""

from importlib.metadata import version

from sqlalchemy import insert, select
from sqlalchemy.ext.asyncio import AsyncConnection

from zeekagent.adapters.storage.internal.persistence.checkpoint_payloads import (
    collection_statements,
)
from zeekagent.adapters.storage.internal.persistence.operation_tables import retention_pins
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.runs import CheckpointRef
from zeekagent.domain.serialization import canonical_json

SUPPORTED_SQLITE_SAVER = "3.2.0"
SCHEMA = {
    "checkpoints": {
        "thread_id",
        "checkpoint_ns",
        "checkpoint_id",
        "parent_checkpoint_id",
        "type",
        "checkpoint",
        "metadata",
    },
    "writes": {
        "thread_id",
        "checkpoint_ns",
        "checkpoint_id",
        "task_id",
        "task_path",
        "idx",
        "channel",
        "type",
        "value",
    },
}


async def check_retention_schema(connection: AsyncConnection) -> None:
    if version("langgraph-checkpoint-sqlite") != SUPPORTED_SQLITE_SAVER:
        raise ServiceError(
            ErrorCode.DEPENDENCY_CONFLICT,
            "Checkpoint retention requires a validated SQLite saver version.",
            409,
        )
    for table, expected in SCHEMA.items():
        columns = {
            row[1] for row in await connection.exec_driver_sql(f"PRAGMA table_info({table})")
        }
        if columns != expected:
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT,
                "Checkpoint retention found an unsupported framework schema.",
                409,
            )


async def require_checkpoint(connection: AsyncConnection, reference: CheckpointRef) -> None:
    found = await connection.exec_driver_sql(
        "SELECT 1 FROM checkpoints WHERE thread_id = ? AND checkpoint_ns = ? AND checkpoint_id = ?",
        (reference.thread_id, reference.checkpoint_ns, reference.checkpoint_id),
    )
    if found.scalar() is None:
        raise ServiceError(
            ErrorCode.CHECKPOINT_EXPIRED,
            "The checkpoint expired before its dependency could be saved.",
            410,
        )


async def remove_checkpoints(
    connection: AsyncConnection, thread: str, keys: set[tuple[str, str]]
) -> None:
    if not keys:
        return
    parameters = [(thread, namespace, identifier) for namespace, identifier in sorted(keys)]
    await connection.exec_driver_sql(
        "DELETE FROM writes WHERE thread_id = ? AND checkpoint_ns = ? AND checkpoint_id = ?",
        parameters,
    )
    await connection.exec_driver_sql(
        "DELETE FROM checkpoints WHERE thread_id = ? AND checkpoint_ns = ? AND checkpoint_id = ?",
        parameters,
    )


async def collect_checkpoint_payloads(connection: AsyncConnection) -> None:
    """Reclaim only unreferenced data, in bounded maintenance batches."""
    for statement in collection_statements():
        await connection.exec_driver_sql(statement)


async def pin_task_checkpoint(
    connection: AsyncConnection,
    development_id: str,
    owner_id: str,
    thread_id: str,
    checkpoint_ns: str,
    checkpoint_id: str,
) -> None:
    """Pin a native child boundary before publishing a recovery or handoff reference."""
    found = await connection.exec_driver_sql(
        "SELECT 1 FROM checkpoints WHERE thread_id = ? AND checkpoint_ns = ? AND checkpoint_id = ?",
        (thread_id, checkpoint_ns, checkpoint_id),
    )
    if found.scalar() is None:
        raise ServiceError(
            ErrorCode.CHECKPOINT_EXPIRED,
            "The child recovery checkpoint is no longer available.",
            410,
        )
    target = canonical_json(
        {"thread_id": thread_id, "checkpoint_ns": checkpoint_ns, "checkpoint_id": checkpoint_id}
    )
    existing = await connection.scalar(
        select(retention_pins.c.target_id).where(
            retention_pins.c.target_kind == "agent_checkpoint",
            retention_pins.c.target_id == target,
            retention_pins.c.owner_kind == "development",
            retention_pins.c.owner_id == development_id,
        )
    )
    if existing is None:
        await connection.execute(
            insert(retention_pins).values(
                target_kind="agent_checkpoint",
                target_id=target,
                owner_kind="development",
                owner_id=development_id,
                reason="Recovery checkpoint referenced by " + owner_id,
            )
        )
