"""Verify an addressed input at its native execution boundary and journal the receiving message."""

from dataclasses import dataclass, replace
from typing import Any

from sqlalchemy import or_, select, update
from sqlalchemy.engine import Row
from sqlalchemy.ext.asyncio import AsyncConnection
from sqlalchemy.sql import ColumnElement, Select

from zeekagent.adapters.storage.internal.application.history import HistoryService
from zeekagent.adapters.storage.internal.persistence.conversation_tables import sessions
from zeekagent.adapters.storage.internal.persistence.hyperagent.assigned_passages import (
    assignment_scope,
    superseded_ranges,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.directed_inputs import (
    ADDRESSED,
    DELIVER,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.execution_references import (
    execution_owner,
    result_scopes,
    same_result,
    unavailable,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.execution_settings import (
    read_settings,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.handoff_validity import (
    stale_execution_input,
    unmet_prerequisite,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.plan_membership import (
    assignment_in_plan,
    continued_instruction,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.receiver_passages import (
    acceptance_instruction,
    followup_instruction,
    receiver_passages,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.seats import unsettled_work
from zeekagent.adapters.storage.internal.persistence.hyperagent.settings import (
    dispatch_allowed,
    require_activation,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.source_grants import (
    active_input_mandate,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.tables import (
    assignments,
    inputs,
    mandates,
    objectives,
    plan_edges,
    plan_outcomes,
    source_spans,
    target_resolutions,
    transitions,
    work_items,
)
from zeekagent.adapters.storage.internal.persistence.run_access import (
    read_run_access,
    read_run_model_routes,
)
from zeekagent.adapters.storage.internal.persistence.run_tables import runs
from zeekagent.adapters.storage.internal.persistence.transactions import (
    Database,
    Transaction,
    database_epoch,
)
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.events import EventDraft
from zeekagent.domain.hyper_source_text import addressed_ranges, native_execution_reference
from zeekagent.domain.resources import ContentBlock, InputTextBlock, UserInput
from zeekagent.domain.runs import Run
from zeekagent.domain.serialization import content_digest, utc_now
from zeekagent.domain.tool_permissions import narrower_permission
from zeekagent.ports.api.coordination import CoordinationInput, ReceiverPassage


@dataclass(frozen=True)
class DirectedInput:
    activation_epoch: int
    ticket: str
    command: str
    objective: str
    item: str
    source: str
    session: str
    development: str
    previous_run: str
    generation: int
    parent_epoch: int
    item_epoch: int
    revision: int
    instruction: str
    passages: tuple[ReceiverPassage, ...]
    routes: dict[str, str]

    def user_input(self) -> UserInput:
        return UserInput(
            content_blocks=[InputTextBlock(type="text", text=p.text) for p in self.passages]
        )


def pending_tickets() -> Select[tuple[str, str, str]]:
    t, a, w, g, r = transitions.c, assignments.c, work_items.c, objectives.c, runs.c
    restart = transitions.alias("delivery_restart")
    prerequisite = t.coordinator_binding_snapshot["settings_restart"].as_string()
    return (
        select(t.id, w.development_id, r.id.label("run"))
        .select_from(
            transitions.join(work_items, w.id == t.scope_id)
            .join(objectives, g.id == w.objective_id)
            .join(assignments, a.work_item_id == w.id)
            .join(runs, r.id == a.run_id)
        )
        .where(
            t.action == DELIVER,
            t.status == "pending",
            prerequisite.is_(None)
            | select(restart.c.id)
            .where(
                restart.c.id == prerequisite,
                restart.c.objective_id == t.objective_id,
                restart.c.scope_id == t.scope_id,
                restart.c.action == "restart_with_settings",
                restart.c.status.in_(("accepted", "superseded")),
            )
            .correlate(transitions)
            .exists(),
            t.scope_kind == "work_item",
            t.objective_id == g.id,
            t.input_revision == g.input_revision,
            w.input_revision == g.input_revision,
            w.management_state == "managed",
            w.intent == "active",
            g.intent == "active",
            ~g.review_required,
            a.status == "active",
            a.generation == r.generation,
            # Let resolve_input record a hold if authority was withdrawn after enqueueing.
            assignment_in_plan(w.input_revision, require_active_grant=False),
            w.session_id == r.session_id,
            w.development_id.is_not(None),
            dispatch_allowed(),
        )
        .order_by(t.created_at, t.id)
    )


_pending = pending_tickets()


async def pending_input_scope(conn: AsyncConnection, run_id: str) -> str | None:
    return await conn.scalar(
        _pending.with_only_columns(work_items.c.development_id)
        .where(runs.c.id == run_id, runs.c.status == "running")
        .limit(1)
    )


async def pending_run_tickets(conn: AsyncConnection, run_id: str) -> list[str]:
    return list(
        await conn.scalars(
            _pending.where(runs.c.id == run_id, runs.c.status == "running").limit(32)
        )
    )


def changed(reason: str) -> ServiceError:
    return ServiceError(
        ErrorCode.DEPENDENCY_CONFLICT,
        "The addressed work item needs review.",
        409,
        details={"reason": reason},
    )


async def resolve_input(conn: AsyncConnection, ticket: str) -> DirectedInput:
    epoch = await require_activation(conn, pending=True)
    t, i, w, m, x = (
        transitions.c,
        inputs.c,
        work_items.c,
        mandates.c,
        target_resolutions.c,
    )
    root = inputs.alias("addressed_user_input")
    u = root.c
    row = (
        await conn.execute(
            select(
                t.id,
                t.database_epoch,
                t.input_revision,
                t.coordinator_binding_snapshot,
                i.id.label("command"),
                i.text.label("instruction"),
                i.content_digest.label("command_digest"),
                w.objective_id,
                w.id.label("item"),
                u.id.label("source"),
                u.input_revision.label("source_revision"),
                u.text,
                u.content_digest,
                m.allowed_model_routes,
                m.permission_ceiling,
                m.scope_refs,
                x.proposal_index,
            )
            .select_from(
                transitions.join(inputs, (i.id == t.cause_ref) & (i.work_item_id == t.scope_id))
                .join(work_items, (w.id == i.work_item_id) & (w.objective_id == t.objective_id))
                .join(root, (u.id == i.parent_input_id) & (u.objective_id == w.objective_id))
                .join(mandates, active_input_mandate(inputs))
                .join(
                    target_resolutions,
                    (x.work_item_id == w.id)
                    & (x.input_revision == w.input_revision)
                    & (x.objective_id == w.objective_id),
                )
            )
            .where(
                t.id == ticket,
                t.action == DELIVER,
                t.status == "pending",
                t.input_revision == w.input_revision,
                t.expected_version == w.control_epoch,
                i.objective_id == w.objective_id,
                or_(
                    u.delivery_state == ADDRESSED,
                    m.scope_refs[2]["kind"].as_string() == "acceptance_assignment",
                ),
                u.issuer_kind == "user",
                i.issuer_kind == "coordinator",
                i.input_revision == u.input_revision,
                i.request_epoch == t.database_epoch,
            )
        )
    ).one_or_none()
    if (
        not row
        or row.database_epoch != await database_epoch(conn)
        or content_digest(row.text) != row.content_digest
    ):
        raise changed("source_dispatch_not_authorized")
    current = await read_settings(conn, row.item, routes=False)
    if (
        not current.active
        or not current.session
        or not current.development
        or not current.run
        or not current.generation
    ):
        raise changed("execution_scope_changed")
    session_level, limit = await read_run_access(conn, current.session, current.run)
    if not limit or limit.work_item_id != row.item:
        raise changed("run_limit_unverified")
    effective = narrower_permission(session_level, limit.permission_level)
    if narrower_permission(effective, row.permission_ceiling) != effective:
        raise changed("source_dispatch_not_authorized")
    if await conn.scalar(
        select(runs.c.id)
        .join(work_items, w.id == row.item)
        .where(
            runs.c.id == current.run,
            stale_execution_input() | unmet_prerequisite(plan_outcomes, plan_edges, work_items),
        )
    ):
        raise changed("source_revision_changed")
    live = await read_run_model_routes(conn, current.session, current.run)
    routes = {
        key: value
        for key, value in live.items()
        if (row.allowed_model_routes or {}).get(key) == value
    }
    if not routes:
        raise changed("required_source_route_denied")
    allocation = assignment_scope(row.scope_refs)
    scopes = [] if allocation else result_scopes(row.scope_refs)
    if allocation:
        release = allocation.release_on_run
        if release and (
            release != (current.run, current.generation)
            or not await conn.scalar(
                select(runs.c.id).where(
                    runs.c.id == current.run,
                    runs.c.generation == current.generation,
                    runs.c.status == "running",
                )
            )
        ):
            raise changed("acceptance_notice_expired")
        origin = (
            await conn.execute(
                select(inputs.c.text, inputs.c.content_digest, inputs.c.input_revision).where(
                    inputs.c.id == current.source, inputs.c.objective_id == current.objective
                )
            )
        ).one()
        if (
            origin.content_digest != content_digest(origin.text)
            or allocation.source_digest != row.content_digest
        ):
            raise changed("source_revision_changed")
        accepted = await receiver_passages(
            conn,
            row.item,
            CoordinationInput(
                current.objective,
                current.source,
                origin.input_revision,
                origin.text,
                plan_revision=current.input_revision,
            ),
            assigned_ranges={(row.source, start, end) for start, end in allocation.ranges},
        )
        if [(p.start, p.end) for p in accepted] != allocation.ranges:
            raise changed("source_revision_changed")
        # Authenticate the original batch before projecting only its still-current duties.
        original = acceptance_instruction(
            tuple(replace(p, acceptance_owner=not release) for p in accepted),
            released=bool(release),
        )
        if original != row.instruction:
            raise changed("source_revision_changed")
        moved = await superseded_ranges(
            conn, row.objective_id, current.input_revision, row.source, allocation
        )
        passages = tuple(p for p in accepted if (p.start, p.end) not in moved)
        if not passages:
            raise changed("acceptance_reassigned")
        if any(p.acceptance_owner != (release is None) for p in passages):
            raise changed("source_revision_changed")
        instruction = acceptance_instruction(passages, released=bool(release))
    else:
        passages = await addressed_passages(conn, row)
        binding = row.coordinator_binding_snapshot or {}
        if "source_ranges" in binding and (
            binding.get("source_digest") != row.content_digest
            or binding["source_ranges"] != [[p.start, p.end] for p in passages]
        ):
            raise changed("source_revision_changed")
        instruction = followup_instruction(passages, scopes)
    if (
        not passages
        or (not allocation and instruction != row.instruction)
        or content_digest(row.instruction) != row.command_digest
    ):
        raise changed("source_revision_changed")
    native_refs = {
        ref
        for p in passages
        for _, _, ref in addressed_ranges(p.text)
        if native_execution_reference(ref)
    }
    pins = {scope.result.id: scope.result for scope in scopes}
    for ref in native_refs | pins.keys():
        owner = await execution_owner(conn, ref, objective=current.objective)
        if (
            owner.task != row.item
            or ref in pins
            and (not owner.result or not same_result(pins[ref], owner.result))
        ):
            raise unavailable()
    return DirectedInput(
        epoch,
        ticket,
        row.command,
        row.objective_id,
        row.item,
        row.source,
        current.session,
        current.development,
        current.run,
        current.generation,
        current.parent_epoch,
        current.control_epoch,
        row.source_revision,
        instruction,
        passages,
        routes,
    )


async def addressed_passages(conn: AsyncConnection, row: Row[Any]) -> tuple[ReceiverPassage, ...]:
    s = source_spans.c
    spans = await conn.execute(
        select(s.start_offset, s.end_offset)
        .where(
            s.source_input_id == row.source,
            s.objective_id == row.objective_id,
            s.source_revision == row.source_revision,
            s.plan_revision == row.input_revision,
            s.owner_index == row.proposal_index,
            ~s.joint_required,
            s.participant_indices == [row.proposal_index],
        )
        .order_by(s.start_offset)
    )
    return tuple(
        ReceiverPassage(
            row.source, row.source_revision, left, right, row.text[left:right], True, False
        )
        for left, right in spans
        if 0 <= left < right <= len(row.text)
    )


def can_start_followup() -> ColumnElement[bool]:
    # Replanning preserves the native checkpoint. Only a clean finish opens its next turn.
    return (runs.c.status == "succeeded") | (
        runs.c.status.in_(("failed", "cancelled")) & ~continued_instruction()
    )


async def terminal_ticket(database: Database) -> str | None:
    busy = runs.alias("other_session_run")
    async with database.engine.connect() as conn:
        ticket: str | None = await conn.scalar(
            _pending.with_only_columns(transitions.c.id)
            .join(sessions, sessions.c.id == work_items.c.session_id)
            .where(
                can_start_followup(),
                sessions.c.active_run_id.is_(None),
                ~unsettled_work,
                ~select(busy.c.id)
                .where(
                    busy.c.session_id == work_items.c.session_id,
                    busy.c.status == "queued",
                )
                .exists(),
            )
            .limit(1)
        )
        return ticket


async def validate_turn(tx: Transaction, expected: DirectedInput) -> None:
    conn = tx.connection
    await require_activation(conn, expected.activation_epoch)
    live = (
        await conn.execute(
            _pending.with_only_columns(
                runs.c.id, can_start_followup().label("can_start"), unsettled_work.label("busy")
            ).where(transitions.c.id == expected.ticket)
        )
    ).one_or_none()
    if not live:
        raise changed("execution_scope_changed")
    if live.id != expected.previous_run:
        # Another native turn won admission. Its own boundary can now receive the same ticket.
        raise ServiceError(
            ErrorCode.DEPENDENCY_CONFLICT,
            "The work item has a newer execution.",
            409,
            retryable=True,
        )
    if not live.can_start or live.busy or await resolve_input(conn, expected.ticket) != expected:
        raise changed("execution_scope_changed")


async def input_changed(tx: Transaction, objective: str, source: str, revision: int) -> None:
    version = await tx.connection.scalar(
        update(objectives)
        .where(objectives.c.id == objective)
        .values(version=objectives.c.version + 1, updated_at=utc_now().isoformat())
        .returning(objectives.c.version)
    )
    await tx.append_event(
        EventDraft(
            type="hyper.input.changed",
            payload={
                "objective_id": objective,
                "input_id": source,
                "input_revision": revision,
                "version": version,
            },
        )
    )


async def hold_input(tx: Transaction, ticket: str, reason: str) -> None:
    t, i = transitions.c, inputs.c
    state = (
        "superseded" if reason in {"acceptance_reassigned", "acceptance_notice_expired"} else "held"
    )
    command = await tx.connection.scalar(
        update(transitions)
        .where(t.id == ticket, t.action == DELIVER, t.status == "pending")
        .values(
            status=state, reason=reason, version=t.version + 1, updated_at=utc_now().isoformat()
        )
        .returning(t.cause_ref)
    )
    if command:
        row = (
            await tx.connection.execute(
                update(inputs)
                .where(i.id == command)
                .values(delivery_state=state)
                .returning(i.objective_id, i.parent_input_id, i.input_revision)
            )
        ).one()
        await input_changed(tx, *row)


async def record_delivery(
    tx: Transaction,
    delivery: DirectedInput,
    run: Run,
    history: HistoryService,
    native_input_id: str | None = None,
) -> None:
    now = utc_now().isoformat()
    await history.record_message(
        tx,
        run.session_id,
        "coordinator",
        [ContentBlock(type="text", text=delivery.instruction)],
        turn_id=run.turn_id,
        agent_name="HyperAgent",
        source_ids=[delivery.source, delivery.command],
    )
    await tx.connection.execute(
        update(inputs)
        .where(inputs.c.id == delivery.command)
        .values(delivery_state="delivered", consumed_at=now, run_input_id=native_input_id)
    )
    await tx.connection.execute(
        update(transitions)
        .where(transitions.c.id == delivery.ticket)
        .values(status="delivered", reason=None, version=transitions.c.version + 1, updated_at=now)
    )
    await input_changed(tx, delivery.objective, delivery.source, delivery.revision)
