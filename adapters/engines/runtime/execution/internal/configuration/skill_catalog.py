"""Publish layered skill files as stable resources while retaining immutable versions."""

import asyncio
import os
from pathlib import Path
from typing import Any

from sqlalchemy import insert, select
from sqlalchemy.engine import RowMapping
from sqlalchemy.ext.asyncio import AsyncConnection

import zeekagent.resources
from zeekagent.adapters.engines.runtime.execution.internal.configuration.skill_discovery import (
    PRIORITY,
    DiscoveredSkill,
    SkillDiscovery,
    discover_skills,
    skill_roots,
)
from zeekagent.adapters.storage.api.configuration_tables import configuration_mutations
from zeekagent.adapters.storage.api.conversation_tables import workspaces
from zeekagent.adapters.storage.api.resource_tables import resource_catalog, resource_versions
from zeekagent.adapters.storage.api.transactions import Database, Transaction
from zeekagent.config import AppSettings
from zeekagent.domain.configuration import ResourceSource
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.events import EventDraft
from zeekagent.domain.models import Diagnostic
from zeekagent.domain.serialization import utc_now
from zeekagent.domain.skills import Skill

from .pending_installations import (
    exclude_pending_skills,
)


async def skill_row(transaction: Transaction, identifier: str) -> RowMapping | None:
    return (
        (
            await transaction.connection.execute(
                select(resource_catalog).where(
                    resource_catalog.c.id == identifier,
                    resource_catalog.c.kind == "skill",
                )
            )
        )
        .mappings()
        .one_or_none()
    )


def skill_source(source: DiscoveredSkill) -> ResourceSource:
    return ResourceSource(
        scope=source.root.scope,
        scope_id=source.root.workspace_id,
        path=str(source.directory / "SKILL.md"),
        qualified_name=source.qualified_name,
        writable=source.root.scope in {"user_zeek", "workspace_zeek"},
        digest=source.parsed.digest,
    )


def projected_skill(
    source: DiscoveredSkill,
    previous: RowMapping | None,
    enabled: bool | None,
    deleted: bool,
) -> Skill:
    now = utc_now()
    return Skill(
        id=source.id,
        version=previous["version"] + 1 if previous else 1,
        created_at=previous["created_at"] if previous else now,
        updated_at=now,
        definition=source.parsed.definition,
        source=skill_source(source),
        enabled=enabled is not False and not deleted,
        resource_paths=source.resource_paths,
        diagnostics=source.parsed.diagnostics,
    )


def same_skill(
    previous: RowMapping, value: dict[str, Any], enabled: bool | None, deleted: bool
) -> bool:
    before = previous["snapshot_json"]
    return (
        previous["deleted"] == deleted
        and previous["enabled_override"] == enabled
        and all(
            value.get(key) == before.get(key)
            for key in value
            if key not in {"version", "updated_at"}
        )
    )


async def publish_skill(
    transaction: Transaction,
    source: DiscoveredSkill,
    *,
    enabled: bool | None = None,
    deleted: bool = False,
) -> Skill:
    previous = await skill_row(transaction, source.id)
    if enabled is None and previous is not None:
        enabled = previous["enabled_override"]
    resource = projected_skill(source, previous, enabled, deleted)
    now = resource.updated_at
    value = resource.model_dump(mode="json")
    if previous is not None and same_skill(previous, value, enabled, deleted):
        return Skill.model_validate(previous["snapshot_json"])
    values = {
        "kind": "skill",
        "root": str(source.root.path),
        "relative_path": source.directory.relative_to(source.root.path).as_posix() + "/SKILL.md",
        "workspace_id": source.root.workspace_id,
        "source_scope": source.root.scope,
        "source_key": source.parsed.definition.name,
        "entry_json": source.parsed.definition.model_dump(mode="json"),
        "source_digest": source.parsed.digest,
        "enabled_override": enabled,
        "deleted": deleted,
        "snapshot_json": value,
        "updated_at": now.isoformat(),
    }
    if previous is None:
        await transaction.connection.execute(
            insert(resource_catalog).values(
                id=source.id,
                version=1,
                created_at=now.isoformat(),
                **values,
            )
        )
    else:
        await transaction.update_versioned(resource_catalog, source.id, previous["version"], values)
    await transaction.connection.execute(
        insert(resource_versions).values(
            resource_id=source.id,
            version=resource.version,
            snapshot_json=value,
        )
    )
    await transaction.append_event(
        EventDraft(
            type="configuration.changed",
            payload={
                "resource_kind": "skill",
                "resource_id": source.id,
                "version": resource.version,
                "scope": "workspace" if source.root.workspace_id else "user",
                "scope_id": source.root.workspace_id,
            },
        )
    )
    return resource


async def catalog_changes(
    connection: AsyncConnection, discovered: SkillDiscovery, workspace_id: str | None
) -> tuple[list[DiscoveredSkill], list[RowMapping]]:
    pending = set(
        await connection.scalars(
            select(configuration_mutations.c.pending_path).where(
                configuration_mutations.c.state == "prepared",
                configuration_mutations.c.payload_json["resource_kind"].as_string() == "skill",
            )
        )
    )
    known = {
        row["id"]: row
        for row in (
            await connection.execute(
                select(resource_catalog).where(
                    resource_catalog.c.kind == "skill",
                    resource_catalog.c.source_scope != "plugin",
                    resource_catalog.c.workspace_id.is_(None)
                    | (resource_catalog.c.workspace_id == workspace_id),
                    resource_catalog.c.deleted.is_(False),
                )
            )
        ).mappings()
    }
    changed = []
    present = set()
    for source in discovered.skills:
        identifier = source.id
        present.add(identifier)
        if os.path.normcase(str(source.directory / "SKILL.md")) in pending:
            continue
        previous = known.get(identifier)
        if previous is None:
            changed.append(source)
            continue
        enabled = previous["enabled_override"]
        value = projected_skill(source, previous, enabled, False).model_dump(mode="json")
        if not same_skill(previous, value, enabled, False):
            changed.append(source)
    removed = [
        row
        for identifier, row in known.items()
        if identifier not in present
        and os.path.normcase(str(Path(row["root"]) / row["relative_path"])) not in pending
    ]
    return changed, removed


class SkillCatalog:
    def __init__(self, database: Database, settings: AppSettings, home: Path) -> None:
        self.database, self.settings, self.home = database, settings, home
        self.diagnostics: list[Diagnostic] = []

    async def workspace_root(self, workspace_id: str | None) -> Path | None:
        if workspace_id is None:
            return None
        async with self.database.engine.connect() as connection:
            root = await connection.scalar(
                select(workspaces.c.canonical_root).where(workspaces.c.id == workspace_id)
            )
        if root is None:
            raise ServiceError(ErrorCode.RESOURCE_NOT_FOUND, "Workspace not found.", 404)
        return Path(root)

    async def refresh(self, workspace_id: str | None) -> SkillDiscovery:
        root = await self.workspace_root(workspace_id)
        discovered = await asyncio.to_thread(
            discover_skills,
            skill_roots(
                self.home,
                self.settings.data_dir,
                root,
                workspace_id,
                builtin=Path(zeekagent.resources.__file__).parent / "skills",
            ),
        )
        await exclude_pending_skills(self.database, discovered)
        self.diagnostics = discovered.diagnostics
        if not discovered.complete:
            raise ServiceError(
                ErrorCode.DEPENDENCY_UNAVAILABLE,
                "The skill source catalog is incomplete; repair its reported sources "
                "before resolving overrides.",
                503,
                details={
                    "diagnostics": [item.model_dump(mode="json") for item in self.diagnostics]
                },
            )
        async with self.database.engine.connect() as connection:
            # Read the prepared paths and published catalog from the same SQLite snapshot.
            await connection.exec_driver_sql("BEGIN")
            changed, removed = await catalog_changes(connection, discovered, workspace_id)
        if not changed and not removed:
            return discovered
        async with self.database.transaction() as transaction:
            changed, removed = await catalog_changes(
                transaction.connection, discovered, workspace_id
            )
            for source in changed:
                await publish_skill(transaction, source)
            for row in removed:
                value = Skill.model_validate(row["snapshot_json"])
                value.enabled = False
                value.version += 1
                value.updated_at = utc_now()
                value.diagnostics = [
                    Diagnostic(
                        code="skill_source_unavailable",
                        severity="error",
                        message="This skill source is missing or invalid.",
                    )
                ]
                await transaction.update_versioned(
                    resource_catalog,
                    row["id"],
                    row["version"],
                    {
                        "deleted": True,
                        "snapshot_json": value.model_dump(mode="json"),
                        "updated_at": value.updated_at.isoformat(),
                    },
                )
                await transaction.connection.execute(
                    insert(resource_versions).values(
                        resource_id=value.id,
                        version=value.version,
                        snapshot_json=value.model_dump(mode="json"),
                    )
                )
                await transaction.append_event(
                    EventDraft(
                        type="configuration.changed",
                        payload={
                            "resource_kind": "skill",
                            "resource_id": value.id,
                            "version": value.version,
                            "scope": "workspace" if row["workspace_id"] else "user",
                            "scope_id": row["workspace_id"],
                        },
                    )
                )
        return discovered

    async def available(self, workspace_id: str | None) -> list[Skill]:
        discovered = await self.refresh(workspace_id)
        async with self.database.engine.connect() as connection:
            values = await connection.scalars(
                select(resource_catalog.c.snapshot_json).where(
                    resource_catalog.c.kind == "skill",
                    resource_catalog.c.deleted.is_(False),
                    resource_catalog.c.workspace_id.is_(None)
                    | (resource_catalog.c.workspace_id == workspace_id),
                )
            )
            resources = [Skill.model_validate(item) for item in values]
        # Skill names must match their directories. Reserve broken names only in
        # this selection scope; global resource versions remain valid elsewhere.
        unavailable: dict[str, int] = {}
        for source in discovered.unavailable:
            key = (
                source.root.plugin_namespace + "/" + source.directory.name
                if source.root.plugin_namespace
                else source.directory.name
            )
            unavailable[key] = max(unavailable.get(key, -1), PRIORITY[source.root.scope])
        groups: dict[str, list[Skill]] = {}
        for item in resources:
            key = (
                item.source.qualified_name
                if item.source.scope == "plugin"
                else item.definition.name
            )
            if PRIORITY[item.source.scope] <= unavailable.get(key, -1):
                continue
            groups.setdefault(key, []).append(item)
        selected = []
        for items in groups.values():
            highest = max(PRIORITY[item.source.scope] for item in items)
            for item in items:
                if PRIORITY[item.source.scope] == highest:
                    item.overridden_sources = [
                        other.source for other in items if PRIORITY[other.source.scope] < highest
                    ]
                    selected.append(item)
        return sorted(selected, key=lambda item: (item.source.qualified_name, item.id))
