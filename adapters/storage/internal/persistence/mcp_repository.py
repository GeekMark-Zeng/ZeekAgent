"""Publish MCP connection states and invalidate approval when a server catalog changes."""

from collections.abc import Sequence
from typing import Any, cast

from pydantic import JsonValue
from sqlalchemy import insert, select
from sqlalchemy.ext.asyncio import AsyncConnection

from zeekagent.adapters.storage.internal.persistence.mcp_tables import mcp_connections, mcp_tools
from zeekagent.adapters.storage.internal.persistence.transactions import Database, Transaction
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.events import EventDraft
from zeekagent.domain.mcp import McpConnection, McpTool
from zeekagent.domain.serialization import content_digest, sha256_hex, utc_now


async def tools_by_ids(database: Database, identifiers: Sequence[str]) -> dict[str, McpTool]:
    """Read current metadata for known identities without connecting to any MCP server."""
    if not identifiers:
        return {}
    async with database.engine.connect() as connection:
        rows = await connection.scalars(
            select(mcp_tools.c.snapshot_json).where(
                mcp_tools.c.id.in_(identifiers), mcp_tools.c.deleted.is_(False)
            )
        )
        records = [McpTool.model_validate(row) for row in rows]
    return {tool.id: tool for tool in records}


async def connection_row(connection: AsyncConnection, identifier: str) -> Any:
    row = (
        (
            await connection.execute(
                select(mcp_connections).where(mcp_connections.c.id == identifier)
            )
        )
        .mappings()
        .one_or_none()
    )
    if row is None:
        raise ServiceError(ErrorCode.RESOURCE_NOT_FOUND, "MCP connection not found.", 404)
    return row


async def connection_event(transaction: Transaction, resource: McpConnection) -> None:
    await transaction.append_event(
        EventDraft(
            type="mcp.status",
            session_id=resource.session_id,
            job_id=resource.job_id,
            payload={
                "server_id": resource.server_id,
                "connection_id": resource.id,
                "version": resource.version,
                "status": resource.status,
                "diagnostics": [resource.last_error.model_dump(mode="json")]
                if resource.last_error
                else [],
            },
        )
    )


async def save_connection(
    transaction: Transaction, current: McpConnection, **changes: Any
) -> McpConnection:
    updated = McpConnection.model_validate(
        {**current.model_dump(), **changes, "version": current.version + 1, "updated_at": utc_now()}
    )
    await transaction.update_versioned(
        mcp_connections,
        current.id,
        current.version,
        {
            "status": updated.status,
            "job_id": updated.job_id,
            "updated_at": updated.updated_at.isoformat(),
            "snapshot_json": updated.model_dump(mode="json"),
        },
    )
    await connection_event(transaction, updated)
    return updated


async def publish_catalog(
    transaction: Transaction, server_id: str, catalog: list[dict[str, Any]]
) -> list[McpTool]:
    ordered = sorted(catalog, key=lambda item: item["name"])
    digest = content_digest(cast(JsonValue, ordered))
    previous = {
        row["name"]: row
        for row in (
            await transaction.connection.execute(
                select(mcp_tools).where(mcp_tools.c.server_id == server_id)
            )
        ).mappings()
    }
    now = utc_now()
    result = []
    for item in sorted(catalog, key=lambda value: value["name"]):
        row = previous.pop(item["name"], None)
        old = McpTool.model_validate(row["snapshot_json"]) if row else None
        if row is not None and old and old.catalog_digest == digest and not row["deleted"]:
            result.append(old)
            continue
        tool = McpTool(
            id=old.id
            if old
            else "mcp_tool_" + sha256_hex({"server": server_id, "name": item["name"]})[:32],
            version=old.version + 1 if old else 1,
            created_at=old.created_at if old else now,
            updated_at=now,
            server_id=server_id,
            name=item["name"],
            qualified_name=f"mcp:{server_id}/{item['name']}",
            description=item.get("description", ""),
            input_schema=item["input_schema"],
            output_schema=item.get("output_schema"),
            catalog_digest=digest,
            annotations=item.get("metadata", {})
            .get("mcp", {})
            .get("tool", {})
            .get("annotations", {}),
        )
        values = {
            "catalog_digest": digest,
            "deleted": False,
            "updated_at": now.isoformat(),
            "snapshot_json": tool.model_dump(mode="json"),
        }
        if old:
            await transaction.update_versioned(mcp_tools, old.id, old.version, values)
        else:
            await transaction.connection.execute(
                insert(mcp_tools).values(
                    id=tool.id,
                    version=1,
                    created_at=now.isoformat(),
                    server_id=server_id,
                    name=tool.name,
                    **values,
                )
            )
        result.append(tool)
    for row in previous.values():
        if not row["deleted"]:
            old = McpTool.model_validate(row["snapshot_json"])
            removed = old.model_copy(
                update={
                    "version": old.version + 1,
                    "updated_at": now,
                    "enabled": False,
                    "catalog_approved": False,
                }
            )
            await transaction.update_versioned(
                mcp_tools,
                old.id,
                old.version,
                {
                    "deleted": True,
                    "updated_at": now.isoformat(),
                    "snapshot_json": removed.model_dump(mode="json"),
                },
            )
    return result
