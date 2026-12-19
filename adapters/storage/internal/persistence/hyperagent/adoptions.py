"""Pin a native execution selected by the user and revalidate its identity at handover."""

from sqlalchemy import and_, false, func, insert, or_, select, update
from sqlalchemy.engine import RowMapping
from sqlalchemy.ext.asyncio import AsyncConnection
from sqlalchemy.sql import ColumnElement

from zeekagent.adapters.storage.internal.persistence.conversation_tables import (
    sessions,
    workspace_binding_revision,
    workspaces,
)
from zeekagent.adapters.storage.internal.persistence.development_repository import require_settled
from zeekagent.adapters.storage.internal.persistence.development_tables import (
    development_executions,
    developments,
)
from zeekagent.adapters.storage.internal.persistence.directory_cursor import (
    DirectoryCursor,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent import native_bindings
from zeekagent.adapters.storage.internal.persistence.hyperagent.tables import (
    objectives,
    run_grants,
    target_resolutions,
    transitions,
    work_items,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.target_directory import lookup
from zeekagent.adapters.storage.internal.persistence.run_access import read_run_access
from zeekagent.adapters.storage.internal.persistence.run_repository import (
    run_event,
    run_record,
    run_row,
    save_run,
)
from zeekagent.adapters.storage.internal.persistence.run_tables import config_snapshots, runs
from zeekagent.adapters.storage.internal.persistence.transactions import Transaction
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.events import EventDraft
from zeekagent.domain.hyper_native_reference import NativeReference
from zeekagent.domain.hyper_targets import (
    HyperAdoptionCandidate,
    HyperAdoptionPage,
    HyperTaskAdoption,
)
from zeekagent.domain.runs import Run
from zeekagent.domain.serialization import canonical_json, content_digest, new_id, utc_now
from zeekagent.domain.tool_permissions import RunExecutionLimit

ADOPT = native_bindings.ADOPTION_ACTION
PREFIX = native_bindings.ADOPTION_PREFIX
LIVE = ("queued", "running", "waiting_input", "waiting_approval", "paused")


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
        work_items.c.dispatch_state != "dispatch_blocked",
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
        _r.status.label("run_status"),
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
        _s.context_epoch == config_snapshots.c.snapshot_json["context_epoch"].as_integer(),
        config_snapshots.c.digest == _r.snapshot_json["config_digest"].as_string(),
        _e.epoch == _d.snapshot_json["execution_epoch"].as_integer(),
        or_(
            and_(
                _r.status == "succeeded",
                _s.active_run_id.is_(None),
                _d.status == "completed",
                _e.status == "settled",
            ),
            and_(
                _r.status.in_(LIVE),
                _e.status.in_(("queued", "active")),
                _d.status.in_(("open", "active", "waiting", "paused")),
                or_(
                    _s.active_run_id == _r.id,
                    and_(_s.active_run_id.is_(None), _r.status == "queued"),
                ),
            ),
        ),
        _r.snapshot_json["development_id"].as_string() == _d.id,
        _r.snapshot_json["execution_limit_ref"].as_string().is_(None),
        _r.snapshot_json["workflow_version_id"].as_string().is_(None),
        config_snapshots.c.snapshot_json["task_binding"].as_string().is_(None),
        config_snapshots.c.snapshot_json["workflow"].as_string().is_(None),
        config_snapshots.c.snapshot_json["replay_preview_id"].as_string().is_(None),
        ~_managed,
        ~select(_busy.c.id)
        .where(_busy.c.session_id == _s.id, _busy.c.id != _r.id, _busy.c.status == "queued")
        .exists(),
        ~select(_other.c.id)
        .where(
            _other.c.session_id == _s.id,
            _other.c.id != _d.id,
            _other.c.status.not_in(("completed", "cancelled")),
        )
        .exists(),
    )
)


def candidate(row: RowMapping) -> HyperAdoptionCandidate:
    # Renaming a workspace or session does not grant permission or change the selected execution.
    display = {"session_title", "workspace_name", "goal", "run_status"}
    if row.run_status in LIVE:
        # Native accounting, phase progress and a legitimate claim cannot invalidate a click.
        # Still bind the Run, generation, native execution epoch and original configuration.
        display.update(("run_version", "development_revision"))
        revision = content_digest(["live", *[row[k] for k in row if k not in display]])
    else:
        # Preserve settled-task receipts written before live adoption was available.
        revision = content_digest([row[k] for k in row if k not in display])
    return HyperAdoptionCandidate.model_validate(
        {**row, "source_version": revision}, extra="ignore"
    )


def reference_column(reference: str) -> ColumnElement[str] | None:
    return {"session": _s.id, "development": _d.id, "run": _r.id, "turn": _r.turn_id}.get(
        reference.partition("_")[0]
    )


async def multiple_developments(conn: AsyncConnection, session: str) -> bool:
    return bool(await conn.scalar(select(_d.id).where(_d.session_id == session).limit(1).offset(1)))


async def capture_reference(conn: AsyncConnection, reference: str) -> NativeReference | None:
    field = reference_column(reference)
    if field is None:
        return None
    if reference.startswith("session_") and await conn.scalar(
        select(work_items.c.id).where(work_items.c.session_id == reference).limit(1)
    ):
        return None
    rows = (
        (await conn.execute(_sources.where(field == reference, ~_pending.exists()).limit(2)))
        .mappings()
        .all()
    )
    if not rows:
        return None
    original = candidate(rows[0])
    (workspace,) = await lookup(conn, original.workspace_id)
    selected = NativeReference(
        reference=reference, workspace=workspace, session_id=original.session_id
    )
    if reference.startswith("session_") and (
        len(rows) > 1 or await multiple_developments(conn, reference)
    ):
        return selected
    await verify(conn, original.run_id, original.source_version)
    selected.development_id = original.development_id
    selected.run_id = original.run_id
    selected.source_version = original.source_version
    return selected


def accepts_reference(pin: NativeReference, selected: HyperAdoptionCandidate) -> bool:
    if pin.workspace.id != selected.workspace_id or pin.session_id != selected.session_id:
        return False
    if pin.reference.startswith("development_"):
        return selected.development_id == pin.development_id
    return pin.reference.startswith("session_") or selected.run_id == pin.run_id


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
                select(t.version, t.state, t.candidates, t.workspace, t.basis).where(
                    t.id == resolution
                )
            )
        ).first()
        if choice is None:
            raise changed()
        if choice.basis == "existing_session":
            return HyperAdoptionPage(items=[])
        if choice.workspace:
            query = query.where(_w.id == choice.workspace["id"])
        elif choice.state == "needs_choice":
            query = query.where(_w.id.in_([item["id"] for item in choice.candidates]))
        pin = await native_bindings.for_target(conn, resolution)
        if pin:
            field = reference_column(pin.reference)
            query = query.where(
                _w.location_epoch == pin.workspace.location_epoch,
                _s.id == pin.session_id,
                field == pin.reference if field is not None else false(),
            )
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
    if source.run_status not in LIVE:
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
                w.dispatch_state,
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
    if (
        matches
        and previous.dispatch_state != "dispatch_blocked"
        and version in (previous.expected_version, current)
    ):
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
        .returning(transitions.c.scope_id)
    )
    if previous:
        if previous != source.run_id or source.run_status not in LIVE:
            await clear_pending(tx, previous, item)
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
    if source.run_status in LIVE:
        native = run_record(await run_row(tx.connection, source.run_id))
        # verify() excluded every other current selection inside this same writer.
        # A stopped or superseded objective can leave an obsolete marker on a waiting Run.
        if native.pending_hyper_adoption and native.pending_hyper_adoption != item:
            await expire_request(tx, native, "adoption_source_changed")
        if native.pending_hyper_adoption != item:
            await save_selection(tx, native, item)
        tx.may_unblock_runs = True


async def save_selection(tx: Transaction, run: Run, item: str | None) -> None:
    selected = await save_run(tx, run.model_copy(update={"pending_hyper_adoption": item}))
    await run_event(
        tx, selected, "run.status", {"status": selected.status, "version": selected.version}
    )


async def clear_pending(tx: Transaction, run_id: str, item: str) -> None:
    value = await tx.connection.scalar(
        select(_r.snapshot_json).where(
            _r.id == run_id, _r.snapshot_json["pending_hyper_adoption"].as_string() == item
        )
    )
    if value is not None:
        await save_selection(tx, Run.model_validate(value), None)


async def issue_run_grant(tx: Transaction, run: Run, limit: RunExecutionLimit) -> Run:
    if (
        not run.development_id
        or run.pending_hyper_adoption != limit.work_item_id
        or run.execution_limit_ref
    ):
        raise changed()
    await tx.connection.execute(
        insert(run_grants).values(
            run_id=run.id,
            session_id=run.session_id,
            development_id=run.development_id,
            config_digest=run.config_digest,
            source_generation=run.generation,
            source_checkpoint=run.checkpoint_ref.model_dump(mode="json")
            if run.checkpoint_ref
            else None,
            issued_limit=limit.model_dump(mode="json"),
        )
    )
    return await save_run(
        tx,
        run.model_copy(
            update={
                "execution_limit": limit,
                "execution_limit_ref": limit.id,
                "pending_hyper_adoption": None,
                # The original checkpoint remains retained and cited in the issued grant.
                # The new responsibility captures its own baseline and checkpoint.
                "generation": run.generation + 1,
                "checkpoint_ref": None,
                "checkpoint_sync": "unverified",
            }
        ),
    )


async def expire_request(tx: Transaction, run: Run, reason: str) -> Run:
    item = run.pending_hyper_adoption
    if not item:
        return run
    now = utc_now().isoformat()
    owner = await tx.connection.scalar(
        update(work_items)
        .where(
            work_items.c.id == item,
            work_items.c.session_id.is_(None),
            work_items.c.dispatch_state.in_(("registered", "ready", "waiting_dependency")),
            select(transitions.c.id)
            .where(
                transitions.c.id == PREFIX + item,
                transitions.c.scope_id == run.id,
                transitions.c.action == ADOPT,
                transitions.c.status == "pending",
            )
            .exists(),
        )
        .values(
            dispatch_state="dispatch_blocked",
            ready_since=None,
            updated_at=now,
            version=work_items.c.version + 1,
        )
        .returning(work_items.c.objective_id)
    )
    if owner:
        await tx.connection.execute(
            update(transitions)
            .where(transitions.c.id == PREFIX + item, transitions.c.status == "pending")
            .values(reason=reason, updated_at=now, version=transitions.c.version + 1)
        )
        version = await tx.connection.scalar(
            update(objectives)
            .where(objectives.c.id == owner)
            .values(version=objectives.c.version + 1, updated_at=now)
            .returning(objectives.c.version)
        )
        await tx.append_event(
            EventDraft(
                type="hyper.objective.changed", payload={"objective_id": owner, "version": version}
            )
        )
    # The caller persists the new selection or terminal status in a single Run write.
    return run.model_copy(update={"pending_hyper_adoption": None})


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
    target = (
        await conn.execute(
            select(target_resolutions.c.id, target_resolutions.c.answer_text).where(
                target_resolutions.c.work_item_id == item,
                target_resolutions.c.objective_id == goal,
                target_resolutions.c.input_revision == revision,
            )
        )
    ).one()
    if not target.answer_text:
        pin = await native_bindings.for_target(conn, target.id)
        if (
            pin
            and pin.reference.startswith("session_")
            and await multiple_developments(conn, pin.session_id)
        ):
            raise changed()
    proof = ticket.cause_ref.rsplit("/", 1)[-1]
    result = await verify(conn, ticket.scope_id, proof, item=item)
    if result.workspace_id != workspace or ticket.cause_ref != decision_ref(
        item, ticket.expected_version, proof
    ):
        raise changed()
    return result
