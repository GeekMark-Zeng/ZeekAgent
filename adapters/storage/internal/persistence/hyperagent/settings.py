"""Persistent local coordinator settings shared by input admission and execution admission."""

from sqlalchemy import ColumnElement, func, literal, select
from sqlalchemy.ext.asyncio import AsyncConnection

from zeekagent.adapters.storage.internal.persistence.tables import service_meta
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.models import PositiveInt, StrictModel

MODEL_SETTING = "hyperagent.coordinator_model"
# Revision one denotes the legacy implicit choice. Store the first explicit policy at revision two.
INSTALL_DISABLED = (
    "INSERT INTO zeek_service_meta (key, value_json, version) "
    """VALUES (?, '{"enabled":false}', 2) """
    "ON CONFLICT(key) DO NOTHING"
)
INTAKE_PREFIX = "hyperagent.workspace_intake:"
MODEL_JOBS = ("hyper_coordination", "hyper_review", "hyper_experience", "hyper_conversation")


def coordination_enabled() -> ColumnElement[bool]:
    return (
        ~select(service_meta.c.key)
        .where(
            service_meta.c.key == MODEL_SETTING,
            service_meta.c.value_json["enabled"].as_boolean().is_(False),
        )
        .exists()
    )


def activation_epoch() -> ColumnElement[int]:
    stored = (
        select(service_meta.c.value_json["activation_epoch"].as_integer())
        .where(service_meta.c.key == MODEL_SETTING)
        .scalar_subquery()
    )
    return func.coalesce(stored, 1)


def dispatch_allowed() -> ColumnElement[bool]:
    return (
        select(service_meta.c.key)
        .where(
            service_meta.c.key == MODEL_SETTING,
            service_meta.c.value_json["enabled"].as_boolean().is_not(False),
            service_meta.c.value_json["dispatch_enabled"].as_boolean().is_(True),
        )
        .exists()
    )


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
    enabled: bool = True  # Databases that already had coordination may omit this field.
    activation_epoch: PositiveInt = 1
    dispatch_enabled: bool = False
    max_active_work_items: PositiveInt = 5

    @property
    def can_dispatch(self) -> bool:
        return self.enabled and self.dispatch_enabled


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


async def require_activation(
    connection: AsyncConnection, expected: int | None = None, *, pending: bool = False
) -> int:
    current, _ = await selection(connection)
    if not current.enabled or expected is not None and expected != current.activation_epoch:
        raise ServiceError(
            ErrorCode.DEPENDENCY_CONFLICT,
            "HyperAgent was turned off. Check its user setting before sending new work.",
            409,
            retryable=pending or expected is not None,
            details={"reason": "coordination_disabled"},
        )
    return current.activation_epoch
