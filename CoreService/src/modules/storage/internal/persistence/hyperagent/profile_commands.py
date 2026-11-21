"""Apply a genuine global user input to one unambiguous live workspace."""

from sqlalchemy import select

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.hyper_profile_commands import AliasCommand, HyperProfileEdit
from zeekagent.domain.resources import WorkspacePatch
from zeekagent.domain.workspace_profile import label_key
from zeekagent.modules.contracts.api.target_selection import TargetSelection
from zeekagent.modules.storage.api.workspace_profiles import edit_workspace
from zeekagent.modules.storage.internal.persistence.conversation_tables import workspaces
from zeekagent.modules.storage.internal.persistence.hyperagent.tables import (
    objectives,
    target_resolutions,
    work_items,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.target_directory import (
    candidates,
    lookup,
)
from zeekagent.modules.storage.internal.persistence.transactions import Transaction


async def apply_alias(
    tx: Transaction, goal: str, command: AliasCommand, policy: TargetSelection
) -> HyperProfileEdit:
    conn, g, t, w = tx.connection, objectives.c, target_resolutions.c, work_items.c
    parent = (
        await conn.execute(
            select(g.review_required, g.intent, g.input_revision).where(g.id == goal)
        )
    ).one_or_none()
    if not parent:
        raise ServiceError(ErrorCode.RESOURCE_NOT_FOUND, "Coordination objective not found.", 404)
    if parent.review_required or parent.intent == "stopped":
        raise ServiceError(
            ErrorCode.DEPENDENCY_CONFLICT,
            "This objective cannot change workspace registration.",
            409,
        )
    workspace = None
    if command.workspace:
        ref = command.workspace.strip()
        if resolved := policy.exact(ref, await lookup(conn, ref)):
            workspace = resolved[0]
    else:
        pending = await conn.scalar(
            select(t.id)
            .where(
                t.objective_id == goal,
                t.input_revision == parent.input_revision,
                t.state != "registered",
            )
            .limit(1)
        )
        bound = (
            select(w.workspace_id)
            .where(
                w.objective_id == goal,
                w.input_revision == parent.input_revision,
                w.management_state == "managed",
                w.intent != "stopped",
            )
            .distinct()
        )
        owners = await candidates(conn, workspaces.c.id.in_(bound))
        if not pending and len(owners) == 1:
            workspace = owners[0]
        elif not pending and not owners and command.action != "add":
            ref = command.previous or command.alias
            resolved = policy.exact(ref, await lookup(conn, ref))
            if resolved and resolved[1] == "alias":
                workspace = resolved[0]
    if workspace is None:
        raise ServiceError(
            ErrorCode.DEPENDENCY_CONFLICT,
            "Specify the workspace ID, full path or unique confirmed alias for this change.",
            409,
            details={"reason": "workspace_reference_required"},
        )
    labels = list(workspace.aliases)
    normalized = [label_key(a) for a in labels]
    old = label_key(command.previous or command.alias)
    if command.action == "add":
        if old not in normalized:
            labels.append(command.alias)
    elif old not in normalized:
        raise ServiceError(
            ErrorCode.DEPENDENCY_CONFLICT,
            "This workspace no longer has the requested alias.",
            409,
            details={"reason": "workspace_alias_not_found"},
        )
    elif command.action == "remove":
        labels.pop(normalized.index(old))
    else:
        if label_key(command.alias) != old and label_key(command.alias) in normalized:
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT, "This workspace already uses the new alias.", 409
            )
        labels[normalized.index(old)] = command.alias
    if len(labels) > 32:
        raise ServiceError(ErrorCode.INVALID_REQUEST, "The workspace alias list is full.", 422)
    updated = await edit_workspace(
        tx, workspace.id, WorkspacePatch(aliases=labels), workspace.version
    )
    return HyperProfileEdit(
        workspace_id=updated.id,
        workspace_name=updated.name,
        workspace_version=updated.version,
        action=command.action,
        alias=command.alias,
        previous_alias=command.previous,
    )
