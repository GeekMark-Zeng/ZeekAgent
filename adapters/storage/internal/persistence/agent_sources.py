"""Version-fenced publication of one agent source layer after filesystem discovery."""

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sqlalchemy import Select, case, insert, select
from sqlalchemy.engine import RowMapping
from sqlalchemy.ext.asyncio import AsyncConnection

from zeekagent.adapters.storage.internal.persistence.configuration_tables import (
    configuration_mutations,
)
from zeekagent.adapters.storage.internal.persistence.conversation_tables import workspaces
from zeekagent.adapters.storage.internal.persistence.resource_tables import (
    resource_catalog,
    resource_versions,
)
from zeekagent.adapters.storage.internal.persistence.transactions import Database, Transaction
from zeekagent.domain.agents import Agent
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.events import EventDraft


async def agent_row(connection: AsyncConnection, identifier: str) -> RowMapping | None:
    return (
        (
            await connection.execute(
                select(resource_catalog).where(
                    resource_catalog.c.id == identifier, resource_catalog.c.kind == "agent"
                )
            )
        )
        .mappings()
        .one_or_none()
    )


@dataclass(frozen=True, slots=True)
class AgentPublication:
    agent: Agent
    root: Path | None
    relative_path: str | None
    enabled_override: bool | None
    deleted: bool

    async def publish(self, transaction: Transaction) -> Agent:
        agent = self.agent
        body = agent.model_dump(mode="json")
        values = {
            "kind": "agent",
            "root": str(self.root) if self.root else None,
            "relative_path": self.relative_path,
            "workspace_id": agent.source.scope_id,
            "source_scope": agent.source.scope,
            "source_key": agent.definition.name,
            "entry_json": agent.definition.model_dump(mode="json", exclude_unset=True),
            "source_digest": agent.source.digest,
            "enabled_override": self.enabled_override,
            "deleted": self.deleted,
            "snapshot_json": body,
            "updated_at": agent.updated_at.isoformat(),
        }
        if agent.version == 1:
            await transaction.connection.execute(
                insert(resource_catalog).values(
                    id=agent.id, version=1, created_at=agent.created_at.isoformat(), **values
                )
            )
        else:
            await transaction.update_versioned(
                resource_catalog, agent.id, agent.version - 1, values
            )
        await transaction.connection.execute(
            insert(resource_versions).values(
                resource_id=agent.id, version=agent.version, snapshot_json=body
            )
        )
        await transaction.append_event(
            EventDraft(
                type="configuration.changed",
                payload={
                    "resource_kind": "agent",
                    "resource_id": agent.id,
                    "version": agent.version,
                    "config_digest": agent.source.digest,
                },
            )
        )
        return agent


async def workspace_root(database: Database, workspace_id: str) -> Path:
    async with database.engine.connect() as connection:
        value = await connection.scalar(
            select(workspaces.c.canonical_root).where(
                workspaces.c.id == workspace_id,
                workspaces.c.deleted_at.is_(None),
            )
        )
    if value is None:
        raise ServiceError(ErrorCode.RESOURCE_NOT_FOUND, "Workspace not found.", 404)
    return Path(value)


def _layer_query(workspace_id: str | None) -> Select[Any]:
    scope = resource_catalog.c
    return select(resource_catalog).where(
        scope.kind == "agent",
        scope.source_scope.in_(("builtin", "user_zeek"))
        if workspace_id is None
        else scope.source_scope == "workspace_zeek",
        scope.workspace_id == workspace_id,
    )


async def _check_layer(
    connection: AsyncConnection, root: Path, workspace_id: str | None, versions: dict[str, int]
) -> bool:
    if workspace_id is not None:
        current = await connection.scalar(
            select(workspaces.c.canonical_root).where(
                workspaces.c.id == workspace_id, workspaces.c.deleted_at.is_(None)
            )
        )
        if current is None or Path(current) != root:
            return False
    pending = await connection.scalar(
        select(configuration_mutations.c.id)
        .where(
            configuration_mutations.c.state == "prepared",
            configuration_mutations.c.root == str(root),
            configuration_mutations.c.relative_path.is_not(None),
        )
        .limit(1)
    )
    if pending is not None:
        raise ServiceError(
            ErrorCode.DEPENDENCY_CONFLICT, "Complete the pending resource source write first.", 409
        )
    identity = _layer_query(workspace_id).with_only_columns(
        resource_catalog.c.id, resource_catalog.c.version
    )
    current_versions = {key: version for key, version in await connection.execute(identity)}
    return versions == current_versions


@dataclass(frozen=True, slots=True)
class AgentLayer:
    root: Path
    workspace_id: str | None
    records: dict[str, RowMapping]

    @classmethod
    async def read(cls, database: Database, root: Path, workspace_id: str | None) -> "AgentLayer":
        # Retain tombstone versions for create/delete races, without reading old bodies.
        catalog = resource_catalog.c
        query = _layer_query(workspace_id).with_only_columns(
            catalog.id,
            catalog.version,
            catalog.created_at,
            catalog.relative_path,
            catalog.source_key,
            catalog.source_scope,
            catalog.source_digest,
            catalog.enabled_override,
            catalog.deleted,
            case((catalog.deleted.is_(False), catalog.entry_json)).label("entry_json"),
            case((catalog.deleted.is_(False), catalog.snapshot_json)).label("snapshot_json"),
        )
        async with database.engine.connect() as connection:
            rows = (await connection.execute(query)).mappings()
            return cls(root, workspace_id, {row["id"]: row for row in rows})

    async def apply(self, database: Database, updates: list[AgentPublication]) -> bool:
        versions = {identifier: row["version"] for identifier, row in self.records.items()}
        if not updates:
            async with database.engine.connect() as connection:
                await connection.exec_driver_sql("BEGIN")
                return await _check_layer(connection, self.root, self.workspace_id, versions)
        async with database.transaction() as transaction:
            if not await _check_layer(
                transaction.connection, self.root, self.workspace_id, versions
            ):
                return False
            for update in updates:
                await update.publish(transaction)
        return True
