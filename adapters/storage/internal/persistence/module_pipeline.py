"""Persist pipeline progress within the development snapshot using revision guards."""

from sqlalchemy import insert, select
from sqlalchemy.ext.asyncio import AsyncConnection

from zeekagent.adapters.storage.internal.persistence.development_repository import (
    get_development,
    save,
)
from zeekagent.adapters.storage.internal.persistence.operation_tables import retention_pins
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.module_pipeline_state import ModulePipelineState


async def load_pipeline(
    connection: AsyncConnection, development_id: str
) -> ModulePipelineState | None:
    return (await get_development(connection, development_id)).module_pipeline


async def save_pipeline(
    connection: AsyncConnection,
    development_id: str,
    state: ModulePipelineState,
    expected_revision: int | None,
) -> ModulePipelineState:
    """None creates once; updates require the last observed pipeline revision."""
    development = await get_development(connection, development_id)
    current = development.module_pipeline
    actual_revision = current.revision if current is not None else None
    if expected_revision != actual_revision:
        raise ServiceError(
            ErrorCode.VERSION_CONFLICT,
            "The module pipeline changed; reload its progress before updating it.",
            409,
            details={"current_revision": actual_revision},
        )
    value = state.model_dump(mode="python")
    value["revision"] = 1 if current is None else current.revision + 1
    updated = ModulePipelineState.model_validate(value)
    await save(connection, development, module_pipeline=updated)
    snapshots = {
        str(snapshot["snapshot_id"])
        for snapshot in (
            updated.baseline_snapshot,
            *(record.snapshot for record in updated.checks.values()),
        )
        if snapshot.get("snapshot_id")
    }
    existing = set(
        await connection.scalars(
            select(retention_pins.c.target_id).where(
                retention_pins.c.target_kind == "snapshot",
                retention_pins.c.target_id.in_(snapshots),
                retention_pins.c.owner_kind == "development",
                retention_pins.c.owner_id == development_id,
            )
        )
    )
    if missing := snapshots - existing:
        await connection.execute(
            insert(retention_pins),
            [
                {
                    "target_kind": "snapshot",
                    "target_id": identifier,
                    "owner_kind": "development",
                    "owner_id": development_id,
                    "reason": "Module pipeline recovery and verification inputs",
                }
                for identifier in missing
            ],
        )
    return updated
