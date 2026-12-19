"""Manage MCP definitions with durable source writes and stable resource identities."""

import asyncio
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Literal

from pydantic import Field, JsonValue
from sqlalchemy import insert, select

from zeekagent.adapters.engines.runtime.execution.internal.configuration.mcp_catalog import (
    McpCatalog,
    McpSource,
    publish_server,
)
from zeekagent.adapters.engines.runtime.execution.internal.configuration.mcp_files import (
    parse_mcp,
    render_mcp,
)
from zeekagent.adapters.engines.runtime.execution.internal.configuration.mutations import (
    ConfigurationMutations,
)
from zeekagent.adapters.storage.api.job_tables import jobs
from zeekagent.adapters.storage.api.mcp_tables import mcp_connections
from zeekagent.adapters.storage.api.oauth_tables import authorizations
from zeekagent.adapters.storage.api.pagination import Paginator
from zeekagent.adapters.storage.api.resource_tables import resource_catalog
from zeekagent.adapters.storage.api.tables import idempotency
from zeekagent.adapters.storage.api.transactions import (
    Database,
    MutationResult,
    Transaction,
    request_fingerprint,
)
from zeekagent.config import AppSettings
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.mcp import (
    McpFileEntry,
    McpServer,
    McpServerCreate,
    McpServerPage,
    McpServerPatch,
)
from zeekagent.domain.models import Diagnostic, StrictModel
from zeekagent.domain.serialization import new_id, sha256_hex, utc_now


class McpMutation(StrictModel):
    resource_kind: Literal["mcp"] = "mcp"
    action: Literal["create", "patch", "delete"]
    root: str
    relative: str
    workspace_id: str | None
    name: str
    entry: McpFileEntry
    expected_version: int | None = None
    key: str | None = None
    request: dict[str, JsonValue] = Field(default_factory=dict)


class McpServerService:
    def __init__(self, database: Database, settings: AppSettings):
        self.database, self.settings = database, settings
        self.catalog = McpCatalog(database, settings)
        self.mutations = ConfigurationMutations(database, settings.data_dir / "configuration-locks")
        self.paginator = Paginator(database)
        self.lock = asyncio.Lock()
        self.diagnostics: list[Diagnostic] = []
        self.on_change: Callable[[str], Awaitable[None]] | None = None
        self.decorate: Callable[[McpServer], Awaitable[McpServer]] | None = None

    async def finalize(
        self, transaction: Transaction, payload: dict[str, JsonValue]
    ) -> MutationResult:
        change = McpMutation.model_validate(payload)
        source = McpSource(Path(change.root), change.relative, change.workspace_id)
        if change.expected_version is not None:
            current = await transaction.connection.scalar(
                select(resource_catalog.c.version).where(
                    resource_catalog.c.id == source.identifier(change.name, change.entry),
                    resource_catalog.c.kind == "mcp",
                    resource_catalog.c.deleted.is_(False),
                )
            )
            if current != change.expected_version:
                raise ServiceError(
                    ErrorCode.VERSION_CONFLICT,
                    "The MCP server version changed during publication.",
                    412,
                )
        server = await publish_server(
            transaction, source, change.name, change.entry, deleted=change.action == "delete"
        )
        result = MutationResult(
            status_code=201
            if change.action == "create"
            else 204
            if change.action == "delete"
            else 200,
            body={} if change.action == "delete" else server.model_dump(mode="json"),
            headers={}
            if change.action == "delete"
            else {"Location": "/api/v1/mcp-servers/" + server.id, "ETag": f'"{server.version}"'},
        )
        if change.key is not None:
            await transaction.connection.execute(
                insert(idempotency).values(
                    method="POST",
                    normalized_path="/api/v1/mcp-servers",
                    key=change.key,
                    request_hash=request_fingerprint(change.request),
                    response_json=result.model_dump(mode="json"),
                    created_at=utc_now().isoformat(),
                )
            )
        return result

    async def _recover(self) -> None:
        self.diagnostics = []
        for identifier in await self.mutations.pending():
            row = await self.mutations.get(identifier)
            if row["payload_json"].get("resource_kind") == "mcp":
                try:
                    await self.mutations.apply(identifier, self.finalize)
                except (ServiceError, OSError):
                    self.diagnostics.append(
                        Diagnostic(
                            code="mcp_recovery_required",
                            severity="error",
                            message="An MCP source write requires reconciliation.",
                            details={"operation_id": identifier},
                        )
                    )

    async def recover(self) -> None:
        async with self.lock:
            await self._recover()

    async def _get(self, identifier: str) -> McpServer:
        await self.catalog.refresh(None)
        row = await self.catalog.row(identifier)
        if row["workspace_id"] is not None:
            await self.catalog.refresh(row["workspace_id"])
        return McpServer.model_validate((await self.catalog.row(identifier))["snapshot_json"])

    async def get(self, identifier: str) -> McpServer:
        async with self.lock:
            await self._recover()
            value = await self._get(identifier)
        return await self.decorate(value) if self.decorate else value

    async def list(
        self,
        workspace_id: str | None,
        *,
        limit: int,
        cursor: str | None,
        snapshot_cursor: str | None,
    ) -> McpServerPage:
        async with self.lock:
            await self._recover()
            values = (
                [
                    (await self.decorate(server) if self.decorate else server).model_dump(
                        mode="json"
                    )
                    for server in await self.catalog.available(workspace_id)
                ]
                if cursor is None and snapshot_cursor is None
                else []
            )

            async def read(transaction: Transaction) -> list[dict[str, JsonValue]]:
                return values

            return McpServerPage.model_validate(
                (
                    await self.paginator.page(
                        {"kind": "mcp_servers", "workspace_id": workspace_id},
                        read,
                        limit=limit,
                        cursor=cursor,
                        snapshot_cursor=snapshot_cursor,
                    )
                ).model_dump()
            )

    async def create(self, body: McpServerCreate, key: str) -> MutationResult:
        request = body.model_dump(mode="json")
        identifier = "mcp_write_" + sha256_hex({"key": key})
        async with self.lock:
            replay = await self.database.replay("POST", "/api/v1/mcp-servers", key, request)
            if replay is not None:
                return replay
            try:
                previous = await self.mutations.get(identifier)
            except ServiceError as error:
                if error.status_code != 404:
                    raise
            else:
                if previous["payload_json"].get("request") != request:
                    raise ServiceError(
                        ErrorCode.IDEMPOTENCY_CONFLICT,
                        "The MCP creation key has different semantics.",
                        409,
                    )
                return await self.mutations.apply(identifier, self.finalize)
            await self._recover()
            source = await self.catalog.source(body.write_scope.workspace_id)
            document = await self.catalog.read(source)
            if body.name in document.entries:
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT, "The MCP source already contains this name.", 409
                )
            entry = McpFileEntry(
                id=new_id("mcp"),
                description=body.description,
                connection=body.connection,
                enabled=body.enabled,
            )
            entries = {**document.entries, body.name: entry}
            raw = render_mcp(entries)
            parse_mcp(raw)
            change = McpMutation(
                action="create",
                root=str(source.root),
                relative=source.relative,
                workspace_id=source.workspace_id,
                name=body.name,
                entry=entry,
                key=key,
                request=request,
            )
            await self.mutations.prepare_write(
                identifier,
                source.root,
                source.workspace_id is not None,
                source.relative,
                document.digest,
                raw,
                change.model_dump(mode="json"),
            )
            return await self.mutations.apply(identifier, self.finalize)

    async def change(
        self, identifier: str, body: McpServerPatch | None, version: int
    ) -> MutationResult:
        result = await self._change(identifier, body, version)
        if body is not None and self.on_change is not None:
            await self.on_change(identifier)
        return result

    async def _change(
        self, identifier: str, body: McpServerPatch | None, version: int
    ) -> MutationResult:
        async with self.lock:
            await self._recover()
            current = await self._get(identifier)
            if current.version != version:
                raise ServiceError(
                    ErrorCode.VERSION_CONFLICT, "The MCP server version changed.", 412
                )
            if current.source.scope == "plugin":
                if body is None or body.model_fields_set != {"enabled"}:
                    raise ServiceError(
                        ErrorCode.PERMISSION_DENIED,
                        "Manage package definitions through their owning plugin.",
                        403,
                    )
                from .plugins import (
                    change_component,
                )

                assert body.enabled is not None
                return await change_component(self.database, identifier, version, body.enabled)
            if body is None:
                from zeekagent.adapters.storage.api.workflow_versions import (
                    require_no_workflow_references,
                )

                await require_no_workflow_references(self.database, "mcp", identifier)
                async with self.database.engine.connect() as connection:
                    references = list(
                        await connection.scalars(
                            select(mcp_connections.c.id)
                            .outerjoin(jobs, jobs.c.id == mcp_connections.c.job_id)
                            .where(
                                mcp_connections.c.server_id == identifier,
                                mcp_connections.c.status.in_(
                                    ["ready", "idle", "connecting", "closing"]
                                )
                                | jobs.c.status.in_(
                                    [
                                        "queued",
                                        "running",
                                        "cancelling",
                                        "waiting_approval",
                                        "recovery_required",
                                    ]
                                ),
                            )
                        )
                    )
                    references.extend(
                        await connection.scalars(
                            select(authorizations.c.id).where(
                                authorizations.c.server_id == identifier,
                                authorizations.c.status == "pending",
                            )
                        )
                    )
                if references:
                    raise ServiceError(
                        ErrorCode.DEPENDENCY_CONFLICT,
                        "Close or reconcile dependent MCP connections before deleting the server.",
                        409,
                        details={"referenced_by": references},
                    )
            source = await self.catalog.source(current.source.scope_id)
            document = await self.catalog.read(source)
            entry = document.entries.get(current.name)
            if entry is None or source.identifier(current.name, entry) != identifier:
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT, "The MCP source changed before editing.", 409
                )
            entry = entry.model_copy(update={"id": identifier})
            name = current.name
            entries = dict(document.entries)
            entries.pop(current.name)
            if body is not None:
                patch = body.model_dump(exclude_unset=True)
                name = patch.pop("name", name)
                if name in entries:
                    raise ServiceError(
                        ErrorCode.DEPENDENCY_CONFLICT,
                        "Another MCP server already uses the target name.",
                        409,
                    )
                entry = McpFileEntry.model_validate({**entry.model_dump(), **patch})
                entries[name] = entry
            raw = render_mcp(entries)
            parse_mcp(raw)
            change = McpMutation(
                action="delete" if body is None else "patch",
                root=str(source.root),
                relative=source.relative,
                workspace_id=source.workspace_id,
                name=name,
                entry=entry,
                expected_version=version,
            )
            operation_id = new_id("mcp_write")
            await self.mutations.prepare_write(
                operation_id,
                source.root,
                source.workspace_id is not None,
                source.relative,
                document.digest,
                raw,
                change.model_dump(mode="json"),
            )
            return await self.mutations.apply(operation_id, self.finalize)
