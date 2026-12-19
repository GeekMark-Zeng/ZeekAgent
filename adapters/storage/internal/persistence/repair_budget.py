"""Reserve automatic repairs once across module checks, final checks and run continuations."""

from sqlalchemy.ext.asyncio import AsyncConnection

from zeekagent.adapters.storage.internal.persistence.development_repository import (
    get_development,
    save,
)
from zeekagent.domain.errors import ErrorCode, ServiceError


async def reserve_repair(
    connection: AsyncConnection, development_id: str, receipt: str, limit: int
) -> None:
    development = await get_development(connection, development_id)
    if development.verification_policy is not None:
        # New policies use shared review admission plus outcome-progress protection.
        # Keep the old finite receipt ceiling only for frozen legacy developments.
        return
    if receipt in development.automatic_repair_receipts:
        return
    ceiling = (
        min(limit, development.automatic_repair_limit or 0)
        if development.automatic_repair_limit is not None
        else limit
    )
    if len(development.automatic_repair_receipts) >= ceiling:
        raise ServiceError(
            ErrorCode.DEPENDENCY_CONFLICT,
            "The development-wide automatic repair budget is exhausted. Progress and evidence "
            "are saved; inspect the remaining defects and request a user decision.",
            409,
            details={"reason": "repair_budget_exhausted", "development_id": development_id},
        )
    await save(
        connection,
        development,
        automatic_repair_limit=ceiling,
        automatic_repair_receipts=[*development.automatic_repair_receipts, receipt],
    )
