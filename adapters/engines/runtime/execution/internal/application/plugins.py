"""Manage composite activation without rewriting package files or discarding historical versions."""

from collections.abc import Awaitable, Callable

from pydantic import JsonValue
from sqlalchemy import select, update

from zeekagent.adapters.engines.runtime.execution.internal.configuration.plugin_integrity import (
    validate_plugin,
)
from zeekagent.adapters.storage.api.installation_tables import (
    plugin_components,
    plugin_installations,
)
from zeekagent.adapters.storage.api.pagination import Paginator
from zeekagent.adapters.storage.api.resource_tables import resource_catalog, resource_versions
from zeekagent.adapters.storage.api.transactions import Database, MutationResult, Transaction
from zeekagent.adapters.storage.api.workflow_versions import require_no_workflow_references
from zeekagent.config import AppSettings
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.events import EventDraft
from zeekagent.domain.installations import Plugin, PluginPage, PluginPatch
from zeekagent.domain.models import Diagnostic
from zeekagent.domain.serialization import utc_now


async def component_state(
    transaction: Transaction, identifier: str, version: int, enabled: bool, *, deleted: bool = False
) -> dict[str, JsonValue]:
    row = (
        (
            await transaction.connection.execute(
                select(resource_catalog).where(resource_catalog.c.id == identifier)
            )
        )
        .mappings()
        .one()
    )
    value = {
        **row["snapshot_json"],
        "version": version + 1,
        "updated_at": utc_now().isoformat(),
        "enabled": enabled and not deleted,
    }
    if row["kind"] == "workflow" and value.get("current_version_id") is None:
        value["enabled"] = False
    await transaction.update_versioned(
        resource_catalog,
        identifier,
        version,
        {
            "updated_at": value["updated_at"],
            "enabled_override": enabled,
            "deleted": deleted,
            "snapshot_json": value,
        },
    )
    await transaction.connection.execute(
        resource_versions.insert().values(
            resource_id=identifier, version=version + 1, snapshot_json=value
        )
    )
    await transaction.append_event(
        EventDraft(
            type="configuration.changed",
            payload={
                "resource_id": identifier,
                "resource_kind": row["kind"],
                "version": version + 1,
            },
        )
    )
    return value


async def change_component(
    database: Database, identifier: str, version: int, enabled: bool
) -> MutationResult:
    async with database.transaction() as transaction:
        row = (
            (
                await transaction.connection.execute(
                    select(
                        plugin_components.c.plugin_id,
                        plugin_installations.c.enabled,
                        plugin_installations.c.deleted,
                    )
                    .join(
                        plugin_installations,
                        plugin_installations.c.id == plugin_components.c.plugin_id,
                    )
                    .where(plugin_components.c.resource_id == identifier)
                )
            )
            .mappings()
            .one_or_none()
        )
        if row is None or row["deleted"]:
            raise ServiceError(
                ErrorCode.RESOURCE_NOT_FOUND, "The component owner is unavailable.", 404
            )
        value = await component_state(transaction, identifier, version, enabled and row["enabled"])
        await transaction.connection.execute(
            update(plugin_components)
            .where(plugin_components.c.resource_id == identifier)
            .values(enabled=enabled)
        )
        return MutationResult(status_code=200, body=value, headers={"ETag": f'"{version + 1}"'})


class PluginService:
    def __init__(self, database: Database, settings: AppSettings) -> None:
        self.database = database
        self.settings = settings
        self.paginator = Paginator(database)
        self.on_mcp_change: Callable[[str], Awaitable[None]] | None = None

    async def get(self, identifier: str) -> Plugin:
        async with self.database.engine.connect() as connection:
            value = await connection.scalar(
                select(plugin_installations.c.snapshot_json).where(
                    plugin_installations.c.id == identifier,
                    plugin_installations.c.deleted.is_(False),
                )
            )
        if value is None:
            raise ServiceError(ErrorCode.RESOURCE_NOT_FOUND, "Plugin not found.", 404)
        plugin = Plugin.model_validate(value)
        if plugin.enabled:
            try:
                await validate_plugin(self.database, self.settings, identifier)
            except ServiceError as error:
                plugin = plugin.model_copy(
                    update={
                        "status": "unavailable",
                        "diagnostics": [
                            *plugin.diagnostics,
                            Diagnostic(
                                code="plugin_integrity_failed",
                                severity="error",
                                message=error.message,
                            ),
                        ],
                    }
                )
        return plugin

    async def list(
        self,
        workspace_id: str | None,
        *,
        limit: int,
        cursor: str | None,
        snapshot_cursor: str | None,
    ) -> PluginPage:
        async def read(transaction: Transaction) -> list[dict[str, JsonValue]]:
            return list(
                await transaction.connection.scalars(
                    select(plugin_installations.c.snapshot_json)
                    .where(
                        plugin_installations.c.deleted.is_(False),
                        plugin_installations.c.workspace_id.is_(None)
                        | (plugin_installations.c.workspace_id == workspace_id),
                    )
                    .order_by(plugin_installations.c.name, plugin_installations.c.id)
                )
            )

        page = await self.paginator.page(
            {"resource": "plugins", "workspace_id": workspace_id},
            read,
            limit=limit,
            cursor=cursor,
            snapshot_cursor=snapshot_cursor,
        )
        return PluginPage.model_validate(page.model_dump())

    async def change(
        self, identifier: str, request: PluginPatch | None, version: int
    ) -> MutationResult:
        if request is not None and request.enabled:
            await validate_plugin(self.database, self.settings, identifier)
        servers = []
        async with self.database.transaction() as transaction:
            row = (
                (
                    await transaction.connection.execute(
                        select(plugin_installations).where(
                            plugin_installations.c.id == identifier,
                            plugin_installations.c.deleted.is_(False),
                        )
                    )
                )
                .mappings()
                .one_or_none()
            )
            if row is None:
                raise ServiceError(ErrorCode.RESOURCE_NOT_FOUND, "Plugin not found.", 404)
            if row["version"] != version:
                raise ServiceError(ErrorCode.VERSION_CONFLICT, "The plugin version changed.", 412)
            plugin = Plugin.model_validate(row["snapshot_json"])
            members = (
                (
                    await transaction.connection.execute(
                        select(
                            resource_catalog, plugin_components.c.enabled.label("component_enabled")
                        )
                        .join(
                            plugin_components,
                            plugin_components.c.resource_id == resource_catalog.c.id,
                        )
                        .where(plugin_components.c.plugin_id == identifier)
                    )
                )
                .mappings()
                .all()
            )
            if request is None:
                for member in members:
                    await require_no_workflow_references(
                        self.database, member["kind"], member["id"]
                    )
            enabled = request.enabled if request else False
            for member in members:
                await component_state(
                    transaction,
                    member["id"],
                    member["version"],
                    enabled and member["component_enabled"],
                    deleted=request is None,
                )
                if member["kind"] == "mcp":
                    servers.append(member["id"])
            updated = plugin.model_copy(
                update={
                    "version": version + 1,
                    "updated_at": utc_now(),
                    "enabled": enabled,
                    "status": "installed" if enabled else "disabled",
                }
            )
            await transaction.update_versioned(
                plugin_installations,
                identifier,
                version,
                {
                    "updated_at": updated.updated_at.isoformat(),
                    "enabled": enabled,
                    "deleted": request is None,
                    "snapshot_json": updated.model_dump(mode="json"),
                },
            )
            await transaction.append_event(
                EventDraft(
                    type="configuration.changed",
                    payload={
                        "resource_id": identifier,
                        "resource_kind": "plugin",
                        "version": version + 1,
                    },
                )
            )
        if self.on_mcp_change:
            for server in servers:
                await self.on_mcp_change(server)
        return MutationResult(
            status_code=200 if request else 204,
            body=updated.model_dump(mode="json") if request else {},
            headers={"ETag": f'"{version + 1}"'} if request else {},
        )
