"""Inherit only exact network grants whose execution environment remains identical."""

from sqlalchemy import insert, select

from zeekagent.adapters.engines.langgraph.execution.api.grants import active_chain
from zeekagent.adapters.storage.api.approval_tables import grants
from zeekagent.adapters.storage.api.transactions import Transaction
from zeekagent.domain.approvals import Grant
from zeekagent.domain.resources import Session
from zeekagent.domain.serialization import new_id, utc_now


async def inherit_network_grants(
    transaction: Transaction, source: Session, child: Session
) -> list[str]:
    values = list(
        (
            await transaction.connection.scalars(
                select(grants.c.snapshot_json).where(
                    grants.c.scope == "session",
                    grants.c.scope_id == source.id,
                )
            )
        ).all()
    )
    inherited = []
    for value in values:
        grant = Grant.model_validate(value)
        if (
            set(grant.target) != {"url"}
            or not isinstance(grant.target["url"], str)
            or grant.execution_context.working_copy_id is not None
            or grant.execution_context.environment_id is not None
            or grant.execution_context.trusted_host_mcp
            or grant.execution_context.mode != child.execution_mode
            or not await active_chain(transaction, grant)
        ):
            continue
        now = utc_now()
        copied = grant.model_copy(
            update={
                "id": new_id("grant"),
                "version": 1,
                "created_at": now,
                "updated_at": now,
                "scope_id": child.id,
                "source_grant_id": grant.id,
            }
        )
        await transaction.connection.execute(
            insert(grants).values(
                id=copied.id,
                version=1,
                scope=copied.scope,
                scope_id=child.id,
                fingerprint=copied.fingerprint,
                snapshot_json=copied.model_dump(mode="json"),
            )
        )
        inherited.append(copied.id)
    return inherited
