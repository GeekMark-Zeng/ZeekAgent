"""Read bounded candidate snapshots from the local directory, without accessing project files."""

import os
from functools import lru_cache
from typing import Any

from sqlalchemy import JSON, Select, bindparam, case, func, literal, or_, select, union
from sqlalchemy.engine import RowMapping
from sqlalchemy.ext.asyncio import AsyncConnection
from sqlalchemy.sql import ColumnElement
from sqlalchemy.sql.selectable import ScalarSelect

from zeekagent.adapters.storage.internal.persistence.conversation_tables import (
    workspace_aliases,
    workspace_binding_revision,
    workspaces,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.workspace_activity import (
    has_recent_sources,
    recent_activity,
)
from zeekagent.domain.hyperagent import HyperWorkspaceActivityRef, HyperWorkspaceSummary
from zeekagent.domain.workspace_profile import label_key

MAX_OFFERED = 12


def workspace_summaries() -> Select[tuple[Any, ...]]:
    w = workspaces.c
    return select(
        w.id,
        w.version,
        w.display_name.label("name"),
        w.canonical_root.label("root_path"),
        w.description,
        w.aliases,
        w.location_epoch,
        case((w.directory_edits != 0, workspace_binding_revision())).label("binding_revision"),
    ).where(w.archived_at.is_(None), w.deleted_at.is_(None))


def matching_metadata(reference: str) -> ColumnElement[bool]:
    w, a = workspaces.c, workspace_aliases.c
    return or_(
        w.display_name_key.contains(label_key(reference), autoescape=True),
        w.canonical_root.contains(reference, autoescape=True),
        w.description.contains(reference, autoescape=True),
        w.id.in_(
            select(a.workspace_id).where(
                a.alias_key.contains(label_key(reference), autoescape=True)
            )
        ),
    )


async def matching_profile(connection: AsyncConnection, reference: str) -> ColumnElement[bool]:
    metadata = matching_metadata(reference)
    if (
        os.path.isabs(reference)
        or reference.startswith("workspace_")
        or not await has_recent_sources(connection)
    ):
        return metadata
    recent = recent_activity(query=reference).subquery()
    return metadata | workspaces.c.id.in_(select(recent.c.workspace_id))


async def alias_still_confirmed(
    connection: AsyncConnection, workspace_id: str, reference: str, cutoff: int
) -> bool:
    a = workspace_aliases.c
    return bool(
        await connection.scalar(
            select(a.id).where(
                a.workspace_id == workspace_id, a.alias_key == label_key(reference), a.id <= cutoff
            )
        )
    )


def current_alias_cutoff() -> ScalarSelect[int]:
    return select(func.coalesce(func.max(workspace_aliases.c.id), 0)).scalar_subquery()


async def candidates(
    connection: AsyncConnection, predicate: ColumnElement[bool]
) -> list[HyperWorkspaceSummary]:
    rows = await connection.execute(
        workspace_summaries().where(predicate).order_by(workspaces.c.id).limit(MAX_OFFERED + 1)
    )
    return [HyperWorkspaceSummary.model_validate(row) for row in rows.mappings()]


def activity_ref(row: RowMapping) -> HyperWorkspaceActivityRef:
    return HyperWorkspaceActivityRef.model_validate(
        {field: row[field] for field in HyperWorkspaceActivityRef.model_fields}
    )


async def suggested_workspaces(
    connection: AsyncConnection, reference: str
) -> list[HyperWorkspaceSummary]:
    found = await candidates(connection, matching_metadata(reference))
    if (
        len(found) > MAX_OFFERED
        or reference.startswith("workspace_")
        or not await has_recent_sources(connection)
    ):
        return found
    activity = recent_activity(query=reference).subquery()
    rank = func.row_number().over(
        partition_by=activity.c.workspace_id,
        order_by=(activity.c.occurred_at.desc(), activity.c.task_id.desc()),
    )
    evidence = select(activity, rank.label("position"))
    if found:
        evidence = evidence.where(activity.c.workspace_id.not_in([row.id for row in found]))
    ranked = evidence.subquery()
    hits = await connection.execute(
        select(ranked)
        .where(ranked.c.position == 1)
        .order_by(ranked.c.workspace_id)
        .limit(MAX_OFFERED + 1 - len(found))
    )
    matches = {row.workspace_id: activity_ref(row) for row in hits.mappings()}
    if len(found) + len(matches) > MAX_OFFERED:
        return []
    if matches:
        profiles = await candidates(connection, workspaces.c.id.in_(matches.keys()))
        found.extend(row.model_copy(update={"recent_match": matches[row.id]}) for row in profiles)
    return sorted(found, key=lambda row: row.id)


async def live_candidates(
    connection: AsyncConnection, offered: list[HyperWorkspaceSummary]
) -> list[HyperWorkspaceSummary]:
    profiles = {
        row.id: row
        for row in await candidates(connection, workspaces.c.id.in_([w.id for w in offered]))
    }
    snapshots = [
        w for w in offered if w.model_copy(update={"recent_match": None}) == profiles.get(w.id)
    ]
    task_ids = [w.recent_match.task_id for w in snapshots if w.recent_match]
    if not task_ids:
        return snapshots
    current = await connection.execute(recent_activity(task_ids=task_ids))
    proofs = {(row.workspace_id, row.task_id): activity_ref(row) for row in current.mappings()}
    return [
        w
        for w in snapshots
        if not w.recent_match or proofs.get((w.id, w.recent_match.task_id)) == w.recent_match
    ]


@lru_cache(maxsize=1)
def candidate_batch() -> Select[tuple[Any, ...]]:
    rows = func.json_each(bindparam("lookup_keys", type_=JSON)).table_valued("value")
    refs = select(
        func.json_extract(rows.c.value, "$[0]").label("ref"),
        func.json_extract(rows.c.value, "$[1]").label("path"),
        func.json_extract(rows.c.value, "$[2]").label("name"),
    ).cte("requested_workspaces")
    w, a, r = workspaces.c, workspace_aliases.c, refs.c
    root = w.canonical_root.collate("NOCASE") if os.name == "nt" else w.canonical_root
    live = w.archived_at.is_(None) & w.deleted_at.is_(None)
    # An ID takes precedence over any directory name or alias with the same spelling.
    matches = union(
        select(r.ref, w.id.label("workspace"), literal(0).label("priority"))
        .join_from(refs, workspaces, w.id == r.ref)
        .where(live),
        select(r.ref, w.id, literal(1)).join_from(refs, workspaces, root == r.path).where(live),
        select(r.ref, w.id, literal(1))
        .join_from(refs, workspaces, w.display_name_key == r.name)
        .where(live),
        select(r.ref, a.workspace_id, literal(1)).join_from(
            refs, workspace_aliases, a.alias_key == r.name
        ),
    ).subquery()
    summaries = workspace_summaries()
    candidates = (
        summaries.join_from(workspaces, matches, matches.c.workspace == w.id)
        .add_columns(
            matches.c.ref,
            matches.c.priority,
            func.row_number()
            .over(partition_by=matches.c.ref, order_by=(matches.c.priority, w.id))
            .label("rank"),
        )
        .subquery()
    )
    return (
        select(candidates)
        .where(candidates.c.rank <= MAX_OFFERED + 1)
        .order_by(candidates.c.ref, candidates.c.rank)
    )


async def exact_candidates(
    connection: AsyncConnection, references: set[str]
) -> dict[str, list[HyperWorkspaceSummary]]:
    """Resolve a plan's distinct references against the current directory in one snapshot."""
    if len(references) < 2:
        return {ref: await lookup(connection, ref) for ref in references}
    keys: list[tuple[str, str | None, str | None]] = []
    for ref in references:
        if os.path.isabs(ref):
            keys.append((ref, ref.replace("/", os.sep) if os.name == "nt" else ref, None))
        else:
            keys.append((ref, None, label_key(ref)))
    result: dict[str, list[HyperWorkspaceSummary]] = {ref: [] for ref in references}
    exact_ids = set()
    query = candidate_batch()
    fields = set(query.selected_columns.keys()) - {"ref", "priority", "rank"}
    for row in (await connection.execute(query, {"lookup_keys": keys})).mappings():
        if row.ref in exact_ids:
            continue
        if row.priority == 0:
            exact_ids.add(row.ref)
        result[row.ref].append(
            HyperWorkspaceSummary.model_validate({field: row[field] for field in fields})
        )
    return result


async def planning_hints(
    connection: AsyncConnection, references: set[str]
) -> dict[str, list[HyperWorkspaceSummary]]:
    matches = await exact_candidates(connection, references)
    for reference, found in matches.items():
        if not os.path.isabs(reference):
            if not found:
                found = await suggested_workspaces(connection, reference)
            matches[reference] = found if len(found) <= MAX_OFFERED else []
    return matches


async def lookup(
    connection: AsyncConnection, reference: str, *, search: bool = False
) -> list[HyperWorkspaceSummary]:
    if exact := await candidates(connection, workspaces.c.id == reference):
        return exact
    if os.path.isabs(reference):
        root = workspaces.c.canonical_root
        if os.name == "nt":
            # SQLite NOCASE folds ASCII. Preserve the registered spelling of Unicode components.
            return await candidates(
                connection, root.collate("NOCASE") == reference.replace("/", os.sep)
            )
        return await candidates(connection, root == reference)
    w = workspaces.c
    key = label_key(reference)
    names = select(w.id).where(
        w.archived_at.is_(None),
        w.deleted_at.is_(None),
        w.display_name_key == key,
    )
    owners = select(workspace_aliases.c.workspace_id).where(workspace_aliases.c.alias_key == key)
    found = await candidates(connection, w.id.in_(union(names, owners)))
    if search and not found:
        found = await suggested_workspaces(connection, reference)
    # An ordinal may refer only to a complete, frozen set. Ask for a closer reference if necessary.
    return [] if search and len(found) > MAX_OFFERED else found
