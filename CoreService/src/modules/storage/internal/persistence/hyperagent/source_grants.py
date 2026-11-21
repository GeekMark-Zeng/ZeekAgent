"""Resolve the model routes shared by all original inputs that contributed to a plan."""

from sqlalchemy import and_, bindparam, select
from sqlalchemy.ext.asyncio import AsyncConnection

from zeekagent.modules.storage.internal.persistence.hyperagent.tables import inputs, mandates

_origin = inputs.alias("dispatch_input")
_issued = mandates.alias("dispatch_mandate")
_contributing_routes = (
    select(mandates.c.allowed_model_routes)
    .select_from(
        _issued.join(
            _origin,
            and_(
                _origin.c.id == _issued.c.issuer_ref,
                _origin.c.objective_id == _issued.c.objective_id,
            ),
        )
        .join(
            inputs,
            and_(
                inputs.c.objective_id == _origin.c.objective_id,
                inputs.c.input_revision <= _origin.c.input_revision,
                inputs.c.issuer_kind == "user",
            ),
        )
        .outerjoin(
            mandates,
            and_(
                mandates.c.id == "mandate:" + inputs.c.id,
                mandates.c.objective_id == inputs.c.objective_id,
                mandates.c.issuer_ref == inputs.c.id,
                mandates.c.revocation_epoch == inputs.c.control_epoch,
                mandates.c.status == "active",
            ),
        )
    )
    .where(
        _issued.c.id == bindparam("mandate"),
        _issued.c.id == "mandate:" + _origin.c.id,
        _origin.c.issuer_kind == "user",
    )
)


async def source_model_routes(connection: AsyncConnection, mandate: str) -> dict[str, str]:
    grants = await connection.scalars(_contributing_routes, {"mandate": mandate})
    common: dict[str, str] | None = None
    for allowed in grants:
        if not allowed:
            return {}
        common = (
            dict(allowed)
            if common is None
            else {
                provider: digest
                for provider, digest in common.items()
                if allowed.get(provider) == digest
            }
        )
        if not common:
            return {}
    return common or {}
