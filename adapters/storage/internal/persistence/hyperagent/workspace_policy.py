"""Versioned intake restrictions owned by the coordinator and scoped to registered workspaces."""

from pydantic import JsonValue
from sqlalchemy import JSON, insert, literal, select, tuple_
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.ext.asyncio import AsyncConnection

from zeekagent.adapters.storage.internal.persistence.conversation_tables import workspaces
from zeekagent.adapters.storage.internal.persistence.hyperagent.settings import INTAKE_PREFIX
from zeekagent.adapters.storage.internal.persistence.resource_scope import require_workspace
from zeekagent.adapters.storage.internal.persistence.tables import service_meta
from zeekagent.adapters.storage.internal.persistence.transactions import (
    Database,
    MutationResult,
    Transaction,
    database_epoch,
)
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.events import EventDraft
from zeekagent.domain.hyper_workspace_policy import HyperWorkspacePolicy, HyperWorkspacePolicyPatch
from zeekagent.domain.serialization import content_digest


async def preserve_workspace_pauses(connection: AsyncConnection, later: dict[str, str]) -> None:
    identities = list(later.items())
    for start in range(0, len(identities), 400):
        rows = select(
            literal(INTAKE_PREFIX) + workspaces.c.id,
            literal({"intake": "paused"}, type_=JSON),
            literal(2),
        ).where(
            tuple_(workspaces.c.id, workspaces.c.created_at).in_(identities[start : start + 400]),
            workspaces.c.deleted_at.is_(None),
        )
        statement = sqlite_insert(service_meta).from_select(["key", "value_json", "version"], rows)
        await connection.execute(
            statement.on_conflict_do_update(
                index_elements=[service_meta.c.key],
                set_={
                    "value_json": statement.excluded.value_json,
                    "version": service_meta.c.version + 1,
                },
            )
        )


async def read_policy(
    connection: AsyncConnection, workspace: str, *, writable: bool = False
) -> HyperWorkspacePolicy:
    await require_workspace(connection, workspace, writable=writable)
    row = (
        await connection.execute(
            select(service_meta.c.version, service_meta.c.value_json).where(
                service_meta.c.key == INTAKE_PREFIX + workspace
            )
        )
    ).first()
    return HyperWorkspacePolicy(
        workspace_id=workspace,
        database_epoch=await database_epoch(connection),
        version=row.version if row else 1,
        intake=row.value_json["intake"] if row else "inherit",
    )


async def update_policy(
    database: Database, workspace: str, body: HyperWorkspacePolicyPatch, key: str, version: int
) -> MutationResult:
    async def save(tx: Transaction) -> MutationResult:
        policy = await read_policy(tx.connection, workspace, writable=True)
        if policy.version != version:
            raise ServiceError(
                ErrorCode.VERSION_CONFLICT, "The workspace dispatch policy changed.", 412
            )
        if policy.intake != body.intake:
            identifier = INTAKE_PREFIX + workspace
            value: dict[str, JsonValue] = {"intake": body.intake}
            if version == 1:
                await tx.connection.execute(
                    insert(service_meta).values(key=identifier, value_json=value, version=2)
                )
            else:
                await tx.update_versioned(
                    service_meta, identifier, version, {"value_json": value}, key_column="key"
                )
            policy = policy.model_copy(update={"version": version + 1, "intake": body.intake})
            await tx.append_event(
                EventDraft(
                    type="configuration.changed",
                    payload={
                        "resource_kind": "hyper_workspace_policy",
                        "resource_id": workspace,
                        "version": policy.version,
                        "config_digest": content_digest(value),
                    },
                )
            )
            tx.may_unblock_runs = True
        return MutationResult(
            status_code=200,
            headers={"ETag": f'"{policy.version}"'},
            body=policy.model_dump(mode="json"),
        )

    return await database.mutate(
        "PATCH",
        f"/api/v1/workspaces/{workspace}/hyperagent-policy",
        key,
        body.model_dump(mode="json"),
        save,
        semantic_headers={"If-Match": f'"{version}"'},
        expected_database_epoch=body.database_epoch,
    )
