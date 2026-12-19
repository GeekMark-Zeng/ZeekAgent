"""Versioned workspace registration edits shared by settings and explicit user commands."""

from pathlib import Path
from typing import Any, Literal

from pydantic import JsonValue
from sqlalchemy import delete, insert, select
from sqlalchemy.exc import IntegrityError

from zeekagent.adapters.storage.api.resource_records import configuration_event, workspace_record
from zeekagent.adapters.storage.internal.persistence.conversation_tables import (
    workspace_aliases,
    workspaces,
)
from zeekagent.adapters.storage.internal.persistence.resource_scope import require_workspace
from zeekagent.adapters.storage.internal.persistence.transactions import Transaction
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.resources import Workspace, WorkspaceCreate, WorkspacePatch
from zeekagent.domain.serialization import new_id, utc_now
from zeekagent.domain.workspace_profile import label_key


async def index_aliases(tx: Transaction, workspace_id: str, labels: list[str]) -> None:
    """Keep unchanged grants and issue fresh identities when a label becomes available again."""
    a = workspace_aliases.c
    wanted = {label_key(label): label for label in labels}
    current = set(
        await tx.connection.scalars(select(a.alias_key).where(a.workspace_id == workspace_id))
    )
    added = wanted.keys() - current
    if added:
        conflict = (
            await tx.connection.execute(
                select(a.alias_key, workspaces.c.display_name)
                .join(workspaces, workspaces.c.id == a.workspace_id)
                .where(
                    a.alias_key.in_(added),
                    a.workspace_id != workspace_id,
                    workspaces.c.deleted_at.is_(None),
                    workspaces.c.archived_at.is_(None),
                )
                .limit(1)
            )
        ).first()
        if conflict:
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT,
                "Another active workspace already uses this alias.",
                409,
                details={
                    "reason": "workspace_alias_conflict",
                    "alias": wanted[conflict.alias_key],
                    "workspace_name": conflict.display_name,
                },
            )
    if removed := current - wanted.keys():
        await tx.connection.execute(
            delete(workspace_aliases).where(
                a.workspace_id == workspace_id, a.alias_key.in_(removed)
            )
        )
    if added:
        await tx.connection.execute(
            insert(workspace_aliases),
            [{"workspace_id": workspace_id, "alias_key": k} for k in sorted(added)],
        )


async def edit_workspace(
    tx: Transaction, identifier: str, request: WorkspacePatch, version: int
) -> Workspace:
    row = await require_workspace(tx.connection, identifier)
    if row["version"] != version:
        raise ServiceError(ErrorCode.VERSION_CONFLICT, "The workspace version changed.", 412)
    fields = request.model_dump(exclude_unset=True)
    now = utc_now().isoformat()
    values: dict[str, Any] = {}
    for field in ("description", "aliases"):
        if field in fields and fields[field] != row[field]:
            values[field] = fields[field]
    if values:
        values["profile_modified_at"] = now
    if "description" in values:
        values["purpose_revision"] = workspaces.c.purpose_revision + 1
    if request.name is not None and request.name != row["display_name"]:
        values["display_name"] = request.name
        values["display_name_key"] = label_key(request.name)
    if "archived" in fields and request.archived != bool(row["archived_at"]):
        values["archived_at"] = now if request.archived else None
    if not values:
        return workspace_record(row)
    if "aliases" in values or "archived_at" in values:
        archived = values.get("archived_at", row["archived_at"])
        await index_aliases(
            tx, identifier, [] if archived else values.get("aliases", row["aliases"])
        )
    if "archived_at" not in values:
        values["directory_edits"] = workspaces.c.directory_edits + 1
    values["updated_at"] = now
    await tx.update_versioned(workspaces, identifier, version, values)
    result = workspace_record(await require_workspace(tx.connection, identifier))
    await configuration_event(tx, "workspace", result)
    return result


async def insert_workspace(
    transaction: Transaction,
    request: WorkspaceCreate,
    path: Path,
    vcs: Literal["git", "none"],
    identity: dict[str, JsonValue],
    *,
    identifier: str | None = None,
) -> Workspace:
    now = utc_now()
    resource = Workspace(
        id=identifier or new_id("workspace"),
        created_at=now,
        updated_at=now,
        root_path=str(path),
        name=request.name or path.name or str(path),
        description=request.description,
        aliases=request.aliases,
        modified_at=now if request.aliases or request.description else None,
        vcs_kind=vcs,
    )
    try:
        await transaction.connection.execute(
            insert(workspaces).values(
                id=resource.id,
                version=1,
                created_at=now.isoformat(),
                updated_at=now.isoformat(),
                canonical_root=str(path),
                display_name=resource.name,
                display_name_key=label_key(resource.name),
                description=resource.description,
                aliases=resource.aliases,
                profile_modified_at=now.isoformat() if resource.modified_at else None,
                vcs_kind=vcs,
                root_identity=identity,
                configuration_version=1,
            )
        )
    except IntegrityError as exc:
        raise ServiceError(
            ErrorCode.DEPENDENCY_CONFLICT, "This workspace is already registered.", 409
        ) from exc
    if resource.aliases:
        await index_aliases(transaction, resource.id, resource.aliases)
    await configuration_event(transaction, "workspace", resource)
    return resource
