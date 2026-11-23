"""Persistent local coordinator settings shared by input admission and execution admission."""

from sqlalchemy import ColumnElement, func, literal, select
from sqlalchemy.ext.asyncio import AsyncConnection

from zeekagent.domain.models import PositiveInt, StrictModel
from zeekagent.modules.storage.internal.persistence.tables import service_meta

MODEL_SETTING = "hyperagent.coordinator_model"
INTAKE_PREFIX = "hyperagent.workspace_intake:"


def workspace_intake_paused(workspace: ColumnElement[str]) -> ColumnElement[bool]:
    return (
        select(service_meta.c.key)
        .where(
            service_meta.c.key == literal(INTAKE_PREFIX) + workspace,
            service_meta.c.value_json["intake"].as_string() == "paused",
        )
        .correlate_except(service_meta)
        .exists()
    )


def workspace_intake_revision(workspace: ColumnElement[str]) -> ColumnElement[int]:
    stored = (
        select(service_meta.c.version)
        .where(service_meta.c.key == literal(INTAKE_PREFIX) + workspace)
        .correlate_except(service_meta)
        .scalar_subquery()
    )
    return func.coalesce(stored, 1)


class CoordinationSettings(StrictModel):
    model_ref: str | None = None
    provider_id: str | None = None
    dispatch_enabled: bool = False
    max_active_work_items: PositiveInt = 5


async def selection(connection: AsyncConnection) -> tuple[CoordinationSettings, int]:
    row = (
        await connection.execute(
            select(service_meta.c.value_json, service_meta.c.version).where(
                service_meta.c.key == MODEL_SETTING
            )
        )
    ).first()
    if row is None:
        return CoordinationSettings(), 1
    return CoordinationSettings.model_validate(row.value_json), row.version
