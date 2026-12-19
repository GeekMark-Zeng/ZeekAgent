"""Resolve lifecycle visibility through resource ownership and shared aliases."""

from itertools import batched

from pydantic import JsonValue
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncConnection

from zeekagent.adapters.storage.internal.persistence.conversation_tables import (
    message_versions,
    messages,
    session_messages,
    sessions,
    workspaces,
)
from zeekagent.adapters.storage.internal.persistence.lifecycle_records import strings
from zeekagent.adapters.storage.internal.persistence.resource_scope import (
    require_session,
    require_workspace,
)
from zeekagent.adapters.storage.internal.persistence.run_tables import runs
from zeekagent.adapters.storage.internal.persistence.tables import metadata
from zeekagent.domain.errors import ServiceError

PARAMETERS = {
    "copy_id": "zeek_working_copies",
    "authorization_id": "zeek_authorizations",
    "tool_id": "zeek_mcp_tools",
    "plugin_id": "zeek_plugin_installations",
    "plan_id": "zeek_installation_plans",
    "grant_id": "zeek_grants",
    "run_id": "zeek_runs",
    "turn_id": "zeek_turns",
    "job_id": "zeek_jobs",
    "invocation_id": "zeek_invocations",
    "attempt_id": "zeek_attempts",
    "working_copy_id": "zeek_working_copies",
    "changeset_id": "zeek_changesets",
    "operation_id": "zeek_operations",
    "approval_id": "zeek_approvals",
    "process_id": "zeek_processes",
    "connection_id": "zeek_mcp_connections",
    "provider_id": "zeek_providers",
    "artifact_id": "zeek_artifacts",
    "credential_id": "zeek_credentials",
    "preview_id": "zeek_share_previews",
    "agent_id": "zeek_resource_catalog",
    "skill_id": "zeek_resource_catalog",
    "server_id": "zeek_resource_catalog",
    "workflow_id": "zeek_resource_catalog",
}


async def shared_artifact(
    connection: AsyncConnection, identifier: str, snapshot_id: str | None
) -> bool:
    query = (
        select(message_versions.c.snapshot_json)
        .select_from(
            session_messages.join(sessions, sessions.c.id == session_messages.c.session_id)
            .join(messages, messages.c.id == session_messages.c.message_id)
            .join(
                message_versions,
                (message_versions.c.message_id == messages.c.id)
                & (
                    message_versions.c.version
                    == func.coalesce(session_messages.c.frozen_version, messages.c.version)
                ),
            )
        )
        .where(sessions.c.deleted_at.is_(None))
    )
    async for row in await connection.stream(query):
        if identifier in strings(row[0]):
            return True
    if snapshot_id is not None:
        anchors = metadata.tables["zeek_fork_anchors"]
        return bool(
            await connection.scalar(
                select(anchors.c.id)
                .join(sessions, sessions.c.id == anchors.c.source_session_id)
                .where(anchors.c.snapshot_id == snapshot_id, sessions.c.deleted_at.is_(None))
                .limit(1)
            )
        )
    return False


async def check_target(
    connection: AsyncConnection, name: str, identifier: str, seen: set[tuple[str, str]]
) -> None:
    if (name, identifier) in seen:
        return
    seen.add((name, identifier))
    if name == "session_id":
        await require_session(connection, identifier)
        return
    if name == "workspace_id":
        await require_workspace(connection, identifier)
        return
    table_name = PARAMETERS.get(name)
    if table_name is None:
        return
    table = metadata.tables[table_name]
    row = (
        (await connection.execute(select(table).where(table.c.id == identifier)))
        .mappings()
        .one_or_none()
    )
    if row is None:
        return  # The owning endpoint supplies its specific not-found response.
    if table_name == "zeek_jobs" and row["kind"] == "session_delete":
        return
    values = dict(row)
    if table_name == "zeek_grants" and values.get("scope") in {"session", "workspace"}:
        await check_target(connection, values["scope"] + "_id", values["scope_id"], seen)
    if table_name == "zeek_artifacts":
        origin = values["snapshot_json"].get("origin", {})
        if await shared_artifact(connection, identifier, origin.get("snapshot_id")):
            return
        values = origin
    for parent in (
        "session_id",
        "workspace_id",
        "run_id",
        "job_id",
        "working_copy_id",
        "operation_id",
        "server_id",
    ):
        value = values.get(parent)
        if isinstance(value, str):
            await check_target(connection, parent, value, seen)
    if table_name == "zeek_jobs":
        payload = values["payload_json"]
        for source in (payload, payload.get("target", {}), payload.get("capture", {})):
            if not isinstance(source, dict):
                continue
            for parent in ("session_id", "workspace_id", "working_copy_id"):
                value = source.get(parent)
                if isinstance(value, str):
                    await check_target(connection, parent, value, seen)


COLLECTIONS = {
    "sessions": "session_id",
    "workspaces": "workspace_id",
    "runs": "run_id",
    "turns": "turn_id",
    "jobs": "job_id",
    "invocations": "invocation_id",
    "working-copies": "copy_id",
    "changesets": "changeset_id",
    "operations": "operation_id",
    "approvals": "approval_id",
    "processes": "process_id",
    "providers": "provider_id",
}


async def guard_mutation(
    connection: AsyncConnection, method: str, path: str, body: dict[str, JsonValue]
) -> None:
    parts = path.strip("/").split("/")
    if method == "DELETE" and len(parts) == 4 and parts[2] in {"sessions", "workspaces"}:
        return
    for index, part in enumerate(parts[:-1]):
        if part in COLLECTIONS:
            await check_target(connection, COLLECTIONS[part], parts[index + 1], set())
    for key in ("workspace_id", "session_id", "source_session_id", "run_id", "working_copy_id"):
        value = body.get(key)
        if isinstance(value, str):
            await check_target(
                connection, "session_id" if key == "source_session_id" else key, value, set()
            )


async def visible_inventory_ids(
    connection: AsyncConnection, name: str, identifiers: list[str]
) -> set[str]:
    """Match require_session/require_workspace, including archived and projectless sessions."""
    s, w = sessions.c, workspaces.c
    if name == "workspace_id":
        identity = w.id
        query = select(identity).where(w.deleted_at.is_(None))
    else:
        identity = runs.c.id if name == "run_id" else s.id
        source = sessions.outerjoin(workspaces, w.id == s.workspace_id)
        if name == "run_id":
            source = source.join(runs, runs.c.session_id == s.id)
        query = (
            select(identity)
            .select_from(source)
            .where(
                s.deleted_at.is_(None),
                w.deleted_at.is_(None),
                or_(s.workspace_id.is_(None), w.id.is_not(None)),
            )
        )
    visible: set[str] = set()
    for batch in batched(identifiers, 500):
        visible.update(await connection.scalars(query.where(identity.in_(batch))))
    return visible


async def filter_items(
    connection: AsyncConnection,
    items: list[dict[str, JsonValue]],
    *,
    deleted: bool = False,
    resource: JsonValue = None,
) -> list[dict[str, JsonValue]]:
    if deleted or not items:
        return items
    prefixes = {
        "workspace": "workspace_id",
        "session": "session_id",
        "run": "run_id",
        "job": "job_id",
        "approval": "approval_id",
        "grant": "grant_id",
        "provider": "provider_id",
        "copy": "copy_id",
        "connection": "connection_id",
    }
    # The sidebar and run history are homogeneous inventories. Check their complete ownership
    # paths in batches instead of issuing a second read of every row and each ancestor.
    inventory = {
        "workspaces": "workspace_id",
        "sessions": "session_id",
        "session_runs": "run_id",
        "turn_runs": "run_id",
    }
    if isinstance(resource, str) and resource in inventory:
        identifiers = [str(item["id"]) for item in items]
        visible = await visible_inventory_ids(connection, inventory[resource], identifiers)
        return [
            item
            for item, identifier in zip(items, identifiers, strict=True)
            if identifier in visible
        ]
    result = []
    for item in items:
        identifier = item.get("id")
        name = prefixes.get(identifier.split("_", 1)[0]) if isinstance(identifier, str) else None
        if name is not None and isinstance(identifier, str):
            try:
                await check_target(connection, name, identifier, set())
            except ServiceError as error:
                if error.status_code == 404:
                    continue
                raise
        result.append(item)
    return result
