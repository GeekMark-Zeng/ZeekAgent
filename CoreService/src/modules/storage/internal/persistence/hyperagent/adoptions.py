"""Transfer the next turn of a settled native development using an explicit user decision."""

from sqlalchemy import func, insert, select, update
from sqlalchemy.engine import RowMapping
from sqlalchemy.ext.asyncio import AsyncConnection

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.hyper_targets import (
    HyperAdoptionCandidate,
    HyperAdoptionPage,
    HyperTaskAdoption,
)
from zeekagent.domain.serialization import canonical_json, content_digest, new_id, utc_now
from zeekagent.modules.storage.internal.persistence.conversation_tables import (
    sessions,
    workspace_binding_revision,
    workspaces,
)
from zeekagent.modules.storage.internal.persistence.development_repository import require_settled
from zeekagent.modules.storage.internal.persistence.development_tables import (
    development_executions,
    developments,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.directory_cursor import (
    DirectoryCursor,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.tables import (
    objectives,
    target_resolutions,
    transitions,
    work_items,
)
from zeekagent.modules.storage.internal.persistence.run_access import read_run_access
from zeekagent.modules.storage.internal.persistence.run_tables import config_snapshots, runs
from zeekagent.modules.storage.internal.persistence.transactions import Transaction

ADOPT = "adopt_development"
PREFIX = "adopt:"


def changed() -> ServiceError:
    return ServiceError(
        ErrorCode.DEPENDENCY_CONFLICT,
        "The selected execution is no longer available. Review the original task.",
        409,
        details={"reason": "adoption_source_changed"},
    )


_r, _s, _d, _e, _w = runs.c, sessions.c, developments.c, development_executions.c, workspaces.c
_busy = runs.alias("busy")
_other = developments.alias("unfinished")
_managed = (
    select(work_items.c.id)
    .where(work_items.c.session_id == _s.id, work_items.c.development_id == _d.id)
    .correlate(sessions, developments)
    .exists()
)
_pending = (
    select(transitions.c.id)
    .select_from(
        transitions.join(work_items, transitions.c.id == PREFIX + work_items.c.id).join(
            objectives, objectives.c.id == work_items.c.objective_id
        )
    )
    .where(
        transitions.c.scope_kind == "native_run",
        transitions.c.scope_id == _r.id,
        transitions.c.action == ADOPT,
        transitions.c.status == "pending",
        work_items.c.intent != "stopped",
        work_items.c.management_state == "managed",
        work_items.c.input_revision == transitions.c.input_revision,
        objectives.c.input_revision == work_items.c.input_revision,
        objectives.c.intent != "stopped",
    )
    .correlate(runs)
)
_sources = (
    select(
        _w.id.label("workspace_id"),
        _w.display_name.label("workspace_name"),
        _s.id.label("session_id"),
        _s.title.label("session_title"),
        _d.id.label("development_id"),
        func.substr(_d.snapshot_json["goal"].as_string(), 1, 240).label("goal"),
        _r.id.label("run_id"),
        workspace_binding_revision().label("workspace_revision"),
        _w.configuration_version,
        _s.context_epoch,
        _s.permission_level,
        _s.execution_mode,
        _s.working_copy_id,
        _s.model_ref,
        _s.reasoning_effort,
        _d.revision.label("development_revision"),
        _e.epoch,
        _r.version.label("run_version"),
        _r.generation,
        _r.snapshot_json["config_digest"].as_string().label("config_digest"),
    )
    .select_from(
        developments.join(sessions, _s.id == _d.session_id)
        .join(workspaces, _w.id == _s.workspace_id)
        .join(development_executions, _e.development_id == _d.id)
        .join(runs, (_r.id == _e.run_id) & (_r.session_id == _s.id))
        .join(config_snapshots, config_snapshots.c.id == _r.config_snapshot_id)
    )
    .where(
        _w.deleted_at.is_(None),
        _w.archived_at.is_(None),
        _s.archived_at.is_(None),
        _s.deleted_at.is_(None),
        _s.active_run_id.is_(None),
        _d.status == "completed",
        _s.context_epoch == config_snapshots.c.snapshot_json["context_epoch"].as_integer(),
        config_snapshots.c.digest == _r.snapshot_json["config_digest"].as_string(),
        _e.epoch == _d.snapshot_json["execution_epoch"].as_integer(),
        _e.status == "settled",
        _r.status == "succeeded",
        _r.snapshot_json["development_id"].as_string() == _d.id,
        _r.snapshot_json["execution_limit_ref"].as_string().is_(None),
        _r.snapshot_json["workflow_version_id"].as_string().is_(None),
        ~_managed,
        ~select(_busy.c.id).where(_busy.c.session_id == _s.id, _busy.c.status == "queued").exists(),
        ~select(_other.c.id)
        .where(_other.c.session_id == _s.id, _other.c.status.not_in(("completed", "cancelled")))
        .exists(),
    )
)


def candidate(row: RowMapping) -> HyperAdoptionCandidate:
    # Renaming a workspace or session does not grant permission or change the selected execution.
    revision = content_digest(
        [row[k] for k in row if k not in {"session_title", "workspace_name", "goal"}]
    )
    return HyperAdoptionCandidate.model_validate(
        {**row, "source_version": revision}, extra="ignore"
    )


async def page(
    conn: AsyncConnection,
    workspace: str | None,
    limit: int,
    cursor: str | None,
    resolution: str | None,
) -> HyperAdoptionPage:
    query = _sources.where(~_pending.exists())
    scope = workspace
    if resolution:
        t = target_resolutions.c
        choice = (
            await conn.execute(
                select(t.version, t.state, t.candidates, t.workspace).where(t.id == resolution)
            )
        ).first()
        if choice is None:
            raise changed()
        if choice.workspace:
            query = query.where(_w.id == choice.workspace["id"])
        elif choice.state == "needs_choice":
            query = query.where(_w.id.in_([item["id"] for item in choice.candidates]))
        scope = canonical_json([workspace, resolution, choice.version])
    paging = await DirectoryCursor.for_query(conn, "adoption_candidates", scope)
    if workspace:
        query = query.where(_w.id == workspace)
    if cursor:
        query = query.where(_d.id > paging.after(cursor))
    rows = (await conn.execute(query.order_by(_d.id).limit(limit + 1))).mappings().all()
    return HyperAdoptionPage(
        items=[candidate(row) for row in rows[:limit]],
        next_cursor=paging.encode(rows[limit - 1].development_id) if len(rows) > limit else None,
    )


async def verify(
    conn: AsyncConnection, run: str, revision: str, *, item: str | None = None
) -> HyperAdoptionCandidate:
    other = _pending.where(transitions.c.id != PREFIX + item) if item else _pending
    row = (
        (await conn.execute(_sources.where(_r.id == run, ~other.exists()))).mappings().one_or_none()
    )
    if row is None or (source := candidate(row)).source_version != revision:
        raise changed()
    _, previous_limit = await read_run_access(conn, source.session_id, run)
    if previous_limit is not None:
        raise changed()
    await require_settled(conn, source.development_id)
    return source


def decision_ref(item: str, target_version: int, source_version: str) -> str:
    return f"{item}/{target_version}/{source_version}"


async def same_decision(
    conn: AsyncConnection,
    item: str,
    request: HyperTaskAdoption,
    revision: int,
    version: int,
    current: int,
) -> bool:
    t, w = transitions.c, work_items.c
    previous = (
        await conn.execute(
            select(
                t.scope_id,
                t.cause_ref,
                t.expected_version,
                t.database_epoch,
                t.input_revision,
                t.status,
                w.intent,
                w.management_state,
            )
            .select_from(transitions.join(work_items, t.id == PREFIX + w.id))
            .where(w.id == item, t.action == ADOPT)
        )
    ).first()
    if previous is None:
        return False
    if (
        previous.database_epoch != request.database_epoch
        or previous.input_revision != revision
        or previous.intent != "active"
        or previous.management_state != "managed"
        or previous.status not in ("pending", "accepted")
    ):
        raise changed()
    matches = previous.scope_id == request.run_id and previous.cause_ref == decision_ref(
        item, previous.expected_version, request.source_version
    )
    if matches and version in (previous.expected_version, current):
        return True
    if previous.status != "pending":
        raise changed()
    return False


async def record(
    tx: Transaction,
    item: str,
    goal: str,
    epoch: str,
    revision: int,
    version: int,
    source: HyperAdoptionCandidate,
) -> None:
    now = utc_now().isoformat()
    previous = await tx.connection.scalar(
        update(transitions)
        .where(transitions.c.id == PREFIX + item, transitions.c.status == "pending")
        .values(
            id=new_id("hadoption"),
            status="superseded",
            updated_at=now,
            version=transitions.c.version + 1,
        )
        .returning(transitions.c.id)
    )
    if previous:
        await tx.connection.execute(
            update(transitions)
            .where(
                transitions.c.scope_kind == "work_item",
                transitions.c.scope_id == item,
                transitions.c.action == "dispatch",
                transitions.c.input_revision == revision,
                transitions.c.status == "blocked",
            )
            .values(
                status="released",
                reason="selection_updated",
                version=transitions.c.version + 1,
                updated_at=now,
            )
        )
        await tx.connection.execute(
            update(work_items)
            .where(work_items.c.id == item, work_items.c.dispatch_state == "dispatch_blocked")
            .values(dispatch_state="registered", updated_at=now)
        )
    await tx.connection.execute(
        insert(transitions).values(
            id=PREFIX + item,
            objective_id=goal,
            scope_kind="native_run",
            scope_id=source.run_id,
            cause_ref=decision_ref(item, version, source.source_version),
            action=ADOPT,
            status="pending",
            input_revision=revision,
            expected_version=version,
            database_epoch=epoch,
            created_at=now,
            updated_at=now,
        )
    )


async def for_dispatch(
    conn: AsyncConnection, item: str, goal: str, revision: int, epoch: str, workspace: str
) -> HyperAdoptionCandidate:
    ticket = (
        await conn.execute(
            select(
                transitions.c.scope_id, transitions.c.cause_ref, transitions.c.expected_version
            ).where(
                transitions.c.id == PREFIX + item,
                transitions.c.action == ADOPT,
                transitions.c.scope_kind == "native_run",
                transitions.c.objective_id == goal,
                transitions.c.status == "pending",
                transitions.c.input_revision == revision,
                transitions.c.database_epoch == epoch,
            )
        )
    ).first()
    if ticket is None:
        raise changed()
    proof = ticket.cause_ref.rsplit("/", 1)[-1]
    result = await verify(conn, ticket.scope_id, proof, item=item)
    if result.workspace_id != workspace or ticket.cause_ref != decision_ref(
        item, ticket.expected_version, proof
    ):
        raise changed()
    return result
