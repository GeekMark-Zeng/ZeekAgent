"""Version declarative MCP sources without connecting or launching their servers."""

import asyncio
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sqlalchemy import insert, select, update

from zeekagent.config import AppSettings
from zeekagent.domain.configuration import ResourceSource
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.events import EventDraft
from zeekagent.domain.mcp import HttpConnectionConfig, McpFileEntry, McpServer
from zeekagent.domain.models import Diagnostic
from zeekagent.domain.serialization import content_digest, sha256_hex, utc_now
from zeekagent.modules.execution.internal.configuration.mcp_files import McpDocument, read_mcp
from zeekagent.modules.storage.api.configuration_tables import configuration_mutations
from zeekagent.modules.storage.api.conversation_tables import workspaces
from zeekagent.modules.storage.api.resource_tables import resource_catalog, resource_versions
from zeekagent.modules.storage.api.transactions import Database, Transaction


@dataclass(frozen=True)
class McpSource:
    root: Path
    relative: str
    workspace_id: str | None

    def identifier(self, name: str, entry: McpFileEntry) -> str:
        return (
            entry.id
            or "mcp_"
            + sha256_hex({"root": str(self.root), "path": self.relative, "name": name})[:32]
        )


async def publish_server(
    transaction: Transaction,
    source: McpSource,
    name: str,
    entry: McpFileEntry,
    *,
    deleted: bool = False,
) -> McpServer:
    identifier = source.identifier(name, entry)
    previous = (
        (
            await transaction.connection.execute(
                select(resource_catalog).where(resource_catalog.c.id == identifier)
            )
        )
        .mappings()
        .one_or_none()
    )
    if previous is not None and (
        previous["kind"] != "mcp"
        or previous["root"] != str(source.root)
        or previous["relative_path"] != source.relative
    ):
        raise ServiceError(
            ErrorCode.DEPENDENCY_CONFLICT, "The MCP identity belongs to another source.", 409
        )
    digest = content_digest({"name": name, **entry.model_dump(mode="json")})
    now = utc_now()
    old = McpServer.model_validate(previous["snapshot_json"]) if previous else None
    server = McpServer(
        id=identifier,
        version=old.version if old else 1,
        created_at=old.created_at if old else now,
        updated_at=old.updated_at if old else now,
        name=name,
        description=entry.description,
        connection=entry.connection,
        enabled=entry.enabled and not deleted,
        source=ResourceSource(
            scope="workspace_zeek" if source.workspace_id else "user_zeek",
            scope_id=source.workspace_id,
            path=str(source.root / source.relative),
            qualified_name=(f"workspace:{source.workspace_id}:" if source.workspace_id else "user:")
            + name,
            writable=True,
            digest=digest,
        ),
        authorization_status="required"
        if isinstance(entry.connection, HttpConnectionConfig)
        and entry.connection.auth.type != "none"
        else "not_required",
    )
    if (
        previous is not None
        and old
        and old.model_dump() == server.model_dump()
        and previous["deleted"] == deleted
    ):
        return old
    if old:
        server.version += 1
        server.updated_at = now
    payload = server.model_dump(mode="json")
    values = dict(
        version=server.version,
        updated_at=now.isoformat(),
        root=str(source.root),
        relative_path=source.relative,
        workspace_id=source.workspace_id,
        source_scope=server.source.scope,
        source_key=name,
        entry_json=entry.model_dump(mode="json"),
        source_digest=digest,
        enabled_override=entry.enabled,
        deleted=deleted,
        snapshot_json=payload,
    )
    if old:
        await transaction.connection.execute(
            update(resource_catalog).where(resource_catalog.c.id == identifier).values(**values)
        )
    else:
        await transaction.connection.execute(
            insert(resource_catalog).values(
                id=identifier, kind="mcp", created_at=now.isoformat(), **values
            )
        )
    await transaction.connection.execute(
        insert(resource_versions).values(
            resource_id=identifier, version=server.version, snapshot_json=payload
        )
    )
    await transaction.append_event(
        EventDraft(
            type="configuration.changed",
            payload={
                "resource_kind": "mcp",
                "resource_id": identifier,
                "version": server.version,
                "scope": "workspace" if source.workspace_id else "user",
                "scope_id": source.workspace_id,
            },
        )
    )
    return server


class McpCatalog:
    def __init__(self, database: Database, settings: AppSettings):
        self.database, self.settings = database, settings
        self.diagnostics: list[Diagnostic] = []

    async def source(self, workspace_id: str | None) -> McpSource:
        if workspace_id is None:
            return McpSource(self.settings.data_dir, "mcp.json", None)
        async with self.database.engine.connect() as connection:
            root = await connection.scalar(
                select(workspaces.c.canonical_root).where(workspaces.c.id == workspace_id)
            )
        if root is None:
            raise ServiceError(ErrorCode.RESOURCE_NOT_FOUND, "Workspace not found.", 404)
        return McpSource(Path(root), ".zeek/mcp.json", workspace_id)

    async def read(self, source: McpSource) -> McpDocument:
        try:
            document = await asyncio.to_thread(read_mcp, source.root, source.relative)
        except (ServiceError, OSError):
            self.diagnostics = [
                Diagnostic(
                    code="invalid_mcp_source",
                    severity="error",
                    message="An MCP source cannot be read or validated.",
                    path=str(source.root / source.relative),
                )
            ]
            raise ServiceError(
                ErrorCode.DEPENDENCY_UNAVAILABLE,
                "Repair the invalid MCP source before resolving its server definitions.",
                503,
            ) from None
        self.diagnostics = []
        return document

    async def refresh(self, workspace_id: str | None) -> None:
        source = await self.source(workspace_id)
        document = await self.read(source)
        async with self.database.transaction() as transaction:
            pending = await transaction.connection.scalar(
                select(configuration_mutations.c.id).where(
                    configuration_mutations.c.root == str(source.root),
                    configuration_mutations.c.relative_path == source.relative,
                    configuration_mutations.c.state == "prepared",
                )
            )
            if pending is not None:
                return
            identifiers = set()
            for name, entry in document.entries.items():
                server = await publish_server(transaction, source, name, entry)
                identifiers.add(server.id)
            missing = (
                (
                    await transaction.connection.execute(
                        select(resource_catalog).where(
                            resource_catalog.c.kind == "mcp",
                            resource_catalog.c.root == str(source.root),
                            resource_catalog.c.relative_path == source.relative,
                            resource_catalog.c.deleted.is_(False),
                        )
                    )
                )
                .mappings()
                .all()
            )
            for row in missing:
                if row["id"] not in identifiers:
                    await publish_server(
                        transaction,
                        source,
                        row["source_key"],
                        McpFileEntry.model_validate(row["entry_json"]),
                        deleted=True,
                    )

    async def row(self, identifier: str) -> Any:
        async with self.database.engine.connect() as connection:
            row = (
                (
                    await connection.execute(
                        select(resource_catalog).where(
                            resource_catalog.c.id == identifier, resource_catalog.c.kind == "mcp"
                        )
                    )
                )
                .mappings()
                .one_or_none()
            )
        if row is None or row["deleted"]:
            raise ServiceError(ErrorCode.RESOURCE_NOT_FOUND, "MCP server not found.", 404)
        if row["source_scope"] == "plugin":
            from zeekagent.modules.execution.internal.configuration.plugin_integrity import (
                validate_component,
            )

            await validate_component(self.database, self.settings, identifier)
        return row

    async def available(self, workspace_id: str | None) -> list[McpServer]:
        await self.refresh(None)
        if workspace_id is not None:
            await self.refresh(workspace_id)
        async with self.database.engine.connect() as connection:
            rows = (
                (
                    await connection.execute(
                        select(resource_catalog).where(
                            resource_catalog.c.kind == "mcp", resource_catalog.c.deleted.is_(False)
                        )
                    )
                )
                .mappings()
                .all()
            )
        selected: dict[str, McpServer] = {}
        for row in sorted(rows, key=lambda value: value["workspace_id"] is not None):
            if row["workspace_id"] in {None, workspace_id}:
                server = McpServer.model_validate(row["snapshot_json"])
                selected[
                    server.source.qualified_name if server.source.scope == "plugin" else server.name
                ] = server
        return [selected[name] for name in sorted(selected)]
