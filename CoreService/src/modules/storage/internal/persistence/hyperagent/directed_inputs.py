"""Route explicitly addressed user passages to existing work without replacing its plan."""

from collections import defaultdict
from dataclasses import dataclass
from typing import Any

from sqlalchemy import case, func, insert, or_, select, update
from sqlalchemy.engine import RowMapping
from sqlalchemy.ext.asyncio import AsyncConnection
from sqlalchemy.sql import ColumnElement
from sqlalchemy.sql.selectable import ScalarSelect

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.hyper_inquiries import NON_PLANNING_STATES, HyperReportReference
from zeekagent.domain.hyper_objectives import HyperInputDelivery
from zeekagent.domain.hyper_optional import split_optional_ranges
from zeekagent.domain.hyper_source_text import addressed_ranges, native_execution_reference
from zeekagent.domain.serialization import content_digest, new_id
from zeekagent.domain.tool_permissions import narrower_permission
from zeekagent.modules.contracts.api.coordination import ReceiverPassage
from zeekagent.modules.contracts.api.permissions import PermissionLevel
from zeekagent.modules.storage.internal.persistence.conversation_tables import workspaces
from zeekagent.modules.storage.internal.persistence.hyperagent.execution_references import (
    ExecutionOwner,
    ResultScope,
    execution_owner,
    selected_result,
    unavailable,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.execution_settings import (
    RESTART,
    read_settings,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.optional_sources import (
    activate_deferred,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.plan_membership import (
    PREFIX as RETAINED_PREFIX,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.receiver_passages import (
    followup_instruction,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.seats import unsettled_work
from zeekagent.modules.storage.internal.persistence.hyperagent.settings import selection
from zeekagent.modules.storage.internal.persistence.hyperagent.source_grants import direct_command
from zeekagent.modules.storage.internal.persistence.hyperagent.tables import (
    assignments,
    inputs,
    mandates,
    objectives,
    setting_changes,
    source_spans,
    target_resolutions,
    transitions,
    work_items,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.target_directory import lookup
from zeekagent.modules.storage.internal.persistence.run_access import read_run_access
from zeekagent.modules.storage.internal.persistence.run_tables import runs

DELIVER = "deliver_input"
ADDRESSED = "addressed"


def latest_input(
    objective: str | ColumnElement[str], *, include_inquiries: bool = False
) -> ScalarSelect[int]:
    source = inputs.alias("user_revision")
    statement = select(func.max(source.c.input_revision)).where(
        source.c.objective_id == objective, source.c.issuer_kind == "user"
    )
    if not include_inquiries:
        statement = statement.where(source.c.delivery_state.not_in(NON_PLANNING_STATES))
    return statement.correlate_except(source).scalar_subquery()


@dataclass(frozen=True)
class Recipient:
    item: str
    index: int
    item_epoch: int
    paused: bool
    permission: PermissionLevel


async def sole_assigned_item(conn: AsyncConnection, objective: RowMapping) -> str | None:
    if objective.review_required:
        return None
    w, t = work_items.c, target_resolutions.c
    targets = (
        await conn.execute(
            select(w.id, w.session_id, w.intent, w.management_state)
            .select_from(target_resolutions.outerjoin(work_items, w.id == t.work_item_id))
            .where(t.objective_id == objective.id, t.input_revision == objective.input_revision)
            .limit(2)
        )
    ).all()
    if len(targets) != 1:
        return None
    (target,) = targets
    if not target.session_id or target.intent == "stopped" or target.management_state != "managed":
        return None
    config, _ = await selection(conn)
    return target.id if config.can_dispatch else None


async def addressed_recipients(
    conn: AsyncConnection,
    objective: RowMapping,
    text: str,
    resolved: dict[str, ExecutionOwner],
    selected: HyperReportReference | None,
    *,
    native_references: frozenset[str] = frozenset(),
    follow_current: bool = False,
) -> dict[Recipient, list[tuple[int, int]]]:
    labels = list(addressed_ranges(text, single_sentence=True, keep_execution_line=True))
    if selected and not labels:
        labels = [(0, len(text), selected.id)]
    if follow_current and not labels and (item := await sole_assigned_item(conn, objective)):
        labels = [(0, len(text), item)]
    if not labels:
        return {}
    # Mixed unaddressed text still requires a coordination decision.
    end = 0
    for left, right, _ in labels:
        if text[end:left].strip():
            return {}
        end = right
    if text[end:].strip():
        return {}
    result: dict[Recipient, list[tuple[int, int]]] = defaultdict(list)
    cached: dict[str, Recipient] = {}
    w, t = work_items.c, target_resolutions.c
    for left, right, reference in labels:
        if reference in native_references:
            continue
        if reference not in cached:
            by_id = reference.startswith("hitem_")
            if by_id:
                criterion = w.id == reference
            elif native_execution_reference(reference):
                if reference not in resolved:
                    resolved[reference] = await execution_owner(
                        conn, reference, objective=objective.id
                    )
                criterion = w.id == resolved[reference].task
            else:
                spaces = await lookup(conn, reference)
                if len(spaces) > 1:
                    raise ServiceError(
                        ErrorCode.DEPENDENCY_CONFLICT,
                        "Several workspaces have this name. Supply the full path or work item ID.",
                        409,
                        details={"reason": "ambiguous_workspace"},
                    )
                criterion = t.outcome == reference
                if spaces:
                    criterion = (w.workspace_id == spaces[0].id) | criterion
            matches = (
                await conn.execute(
                    select(
                        w.id,
                        t.proposal_index,
                        w.control_epoch,
                        w.intent,
                        w.management_state,
                        w.session_id,
                        assignments.c.run_id,
                    )
                    .select_from(
                        work_items.join(
                            target_resolutions,
                            (t.work_item_id == w.id)
                            & (t.objective_id == w.objective_id)
                            & (t.input_revision == w.input_revision),
                        ).outerjoin(
                            assignments,
                            (assignments.c.work_item_id == w.id)
                            & (assignments.c.status == "active"),
                        )
                    )
                    .where(
                        w.objective_id == objective.id,
                        w.input_revision == objective.input_revision,
                        criterion,
                    )
                    .limit(2)
                )
            ).all()
            if len(matches) > 1:
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT,
                    "Several work items match. Use the exact work item title or ID.",
                    409,
                    details={"reason": "ambiguous_work_item"},
                )
            if not matches:
                if by_id:
                    raise ServiceError(
                        ErrorCode.RESOURCE_NOT_FOUND, "The addressed work item is unavailable.", 404
                    )
                return {}
            row = matches[0]
            if selected and selected.task_id != row.id:
                raise unavailable()
            if row.management_state != "managed" or row.intent == "stopped":
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT,
                    "The addressed work item is no longer managed.",
                    409,
                )
            if not row.session_id:
                if not by_id:
                    return {}
                target = await read_settings(conn, row.id, routes=False)
                permission = narrower_permission(
                    target.preferences.permission_level or target.ceiling, target.ceiling
                )
            else:
                if not row.run_id:
                    raise ServiceError(
                        ErrorCode.DEPENDENCY_CONFLICT, "The workspace assignment needs review.", 409
                    )
                session_level, limit = await read_run_access(conn, row.session_id, row.run_id)
                if not limit or limit.work_item_id != row.id:
                    raise ServiceError(
                        ErrorCode.DEPENDENCY_CONFLICT, "The workspace permission needs review.", 409
                    )
                permission = narrower_permission(limit.permission_level, session_level)
            cached[reference] = Recipient(
                row.id,
                row.proposal_index,
                row.control_epoch,
                row.intent == "paused",
                permission,
            )
        while right > left and text[right - 1].isspace():
            right -= 1
        while left < right and text[left].isspace():
            left += 1
        result[cached[reference]].append((left, right))
    return result


async def queue_delivery(
    conn: AsyncConnection,
    target: Recipient,
    *,
    objective: str,
    source: str,
    revision: int,
    plan_revision: int,
    version: int,
    epoch: str,
    now: str,
    instruction: str,
    scope_refs: list[dict[str, Any]],
    request_key: str,
    routes: dict[str, str],
    index_route: dict[str, str] | None = None,
    parent_hold: str | None = None,
    pair_restart: bool = False,
    source_pin: tuple[str, list[tuple[int, int]]] | None = None,
) -> None:
    command = new_id("hinput")
    await conn.execute(
        insert(mandates).values(
            id="mandate:" + command,
            objective_id=objective,
            work_item_id=target.item,
            issuer_ref=source,
            scope_refs=[source, target.item, *scope_refs],
            allowed_model_routes=routes,
            permission_ceiling=target.permission,
            verification_strategy="inherit",
            revocation_epoch=target.item_epoch,
            status="active",
            created_at=now,
            updated_at=now,
        )
    )
    reason = parent_hold or ("work_item_pause" if target.paused else None)
    state = "held" if reason else "pending"
    await conn.execute(
        insert(inputs).values(
            id=command,
            objective_id=objective,
            work_item_id=target.item,
            parent_input_id=source,
            client_request_id=request_key,
            request_epoch=epoch,
            accepted_version=version,
            input_revision=revision,
            issuer_kind="coordinator",
            issuer_ref="hyperagent",
            text=instruction,
            content_digest=content_digest(instruction),
            mandate_revision=1,
            control_epoch=target.item_epoch,
            delivery_state=state,
            created_at=now,
        )
    )
    ticket = new_id("hdelivery")
    binding: dict[str, Any] = {"index_route": index_route} if index_route else {}
    if source_pin is not None:
        binding["source_digest"], binding["source_ranges"] = source_pin
    if pair_restart:
        t, d = transitions.c, setting_changes.c
        restart = (
            await conn.execute(
                select(t.id)
                .join(setting_changes, d.id == t.cause_ref)
                .where(
                    t.scope_kind == "work_item",
                    t.scope_id == target.item,
                    t.objective_id == objective,
                    t.action == RESTART,
                    t.status == "pending",
                    d.work_item_id == target.item,
                    d.decision["control_input"].as_string() == source,
                )
            )
        ).scalar_one()
        binding["settings_restart"] = restart
        await conn.execute(
            update(transitions)
            .where(t.id == restart)
            .values(coordinator_binding_snapshot={"delivery_ticket": ticket})
        )
    await conn.execute(
        insert(transitions).values(
            id=ticket,
            objective_id=objective,
            scope_kind="work_item",
            scope_id=target.item,
            cause_ref=command,
            expected_version=target.item_epoch,
            input_revision=plan_revision,
            database_epoch=epoch,
            action=DELIVER,
            coordinator_binding_snapshot=binding or None,
            status=state,
            reason=reason,
            created_at=now,
            updated_at=now,
        )
    )


async def queue_recipients(
    conn: AsyncConnection,
    recipients: dict[Recipient, list[tuple[int, int]]],
    *,
    objective: str,
    source: str,
    revision: int,
    plan_revision: int,
    version: int,
    text: str,
    epoch: str,
    parent_hold: str | None,
    now: str,
    routes: dict[str, str],
    index_route: dict[str, str] | None,
    resolved: dict[str, ExecutionOwner],
    selected: HyperReportReference | None,
    restarting: frozenset[str] = frozenset(),
    optional: list[tuple[int, int]],
) -> None:
    digest = content_digest(text)
    for target, ranges in recipients.items():
        passages = tuple(
            ReceiverPassage(source, revision, start, end, text[start:end], True, False)
            for start, end in split_optional_ranges(text, ranges, optional)
        )
        scopes = [
            ResultScope(result=o.result, selected=bool(selected and selected.id == ref))
            for ref, o in sorted(resolved.items())
            if o.task == target.item and o.result
        ]
        instruction = followup_instruction(passages, scopes)
        await queue_delivery(
            conn,
            target,
            objective=objective,
            source=source,
            revision=revision,
            plan_revision=plan_revision,
            version=version,
            epoch=epoch,
            now=now,
            instruction=instruction,
            routes=routes,
            index_route=index_route,
            parent_hold=parent_hold,
            request_key="deliver:" + source + ":" + target.item,
            pair_restart=target.item in restarting,
            source_pin=(digest, [(p.start, p.end) for p in passages]),
            scope_refs=[s.model_dump(mode="json") for s in scopes],
        )
        await conn.execute(
            insert(source_spans),
            [
                dict(
                    objective_id=objective,
                    source_input_id=source,
                    source_revision=revision,
                    start_offset=p.start,
                    end_offset=p.end,
                    plan_revision=plan_revision,
                    owner_index=target.index,
                    participant_indices=[target.index],
                    joint_required=False,
                )
                for p in passages
            ],
        )
    await activate_deferred(
        conn, objective, plan_revision, now, {target.item for target in recipients}
    )


async def control_deliveries(
    conn: AsyncConnection,
    objective: str,
    action: str,
    now: str,
    *,
    item: str | None = None,
    before_plan: int | None = None,
) -> None:
    t = transitions.c
    match: ColumnElement[bool]
    if action == "resume":
        match = (t.status == "held") & (t.reason == "paused")
        state, reason = "pending", None
    elif action == "pause":
        match = t.status == "pending"
        state, reason = "held", "paused"
    else:
        match = t.status.in_(("pending", "held"))
        state, reason = (
            ("cancelled", "stopped")
            if action == "stop"
            else ("superseded", "source_revision_changed")
        )
    affected = [t.objective_id == objective, t.action == DELIVER, match]
    if action == "supersede":
        if before_plan is None:
            # The new objective revision fences delivery while its planner chooses recipients.
            affected.append(
                ~select(inputs.c.id)
                .where(inputs.c.id == t.cause_ref, direct_command(inputs))
                .correlate(transitions)
                .exists()
            )
        else:
            affected.append(t.input_revision < before_plan)
    if item:
        affected.extend((t.scope_kind == "work_item", t.scope_id == item))
    await conn.execute(
        update(inputs)
        .where(inputs.c.id.in_(select(t.cause_ref).where(*affected)))
        .values(delivery_state=state)
    )
    await conn.execute(
        update(transitions)
        .where(*affected)
        .values(status=state, reason=reason, updated_at=now, version=t.version + 1)
    )


async def delivery_rows(
    conn: AsyncConnection, objective: str, sources: list[str], replanned: list[str]
) -> dict[str, list[HyperInputDelivery]]:
    result: dict[str, list[HyperInputDelivery]] = defaultdict(list)
    if not sources and not replanned:
        return result
    t, i, w, g = transitions.c, inputs.c, work_items.c, objectives.c
    rows = await conn.execute(
        select(
            i.parent_input_id,
            w.id,
            w.workspace_id,
            target_resolutions.c.outcome,
            workspaces.c.display_name,
            t.status,
            t.input_revision.label("ticket_plan"),
            g.input_revision.label("current_plan"),
            t.reason,
            w.intent,
            g.intent.label("parent_intent"),
            w.session_id,
            runs.c.status.label("run_state"),
            case(
                ((t.status == "pending") & (runs.c.status == "succeeded"), unsettled_work),
                else_=False,
            ).label("unsettled"),
            i.client_request_id.startswith("acceptance:" + RETAINED_PREFIX).label("continued"),
            mandates.c.scope_refs,
        )
        .select_from(
            transitions.join(inputs, i.id == t.cause_ref)
            .outerjoin(mandates, mandates.c.id == "mandate:" + i.id)
            .join(work_items, w.id == t.scope_id)
            .join(objectives, g.id == t.objective_id)
            .join(workspaces, workspaces.c.id == w.workspace_id)
            .join(
                target_resolutions,
                (target_resolutions.c.input_revision == t.input_revision)
                & (target_resolutions.c.work_item_id == w.id)
                & (target_resolutions.c.objective_id == w.objective_id),
            )
            .outerjoin(
                assignments,
                (assignments.c.work_item_id == w.id) & (assignments.c.status == "active"),
            )
            .outerjoin(runs, runs.c.id == assignments.c.run_id)
        )
        .where(
            t.objective_id == objective,
            i.objective_id == objective,
            t.action == DELIVER,
            i.parent_input_id.in_([*sources, *replanned]),
            or_(
                i.parent_input_id.in_(sources),
                i.client_request_id.startswith("acceptance:" + RETAINED_PREFIX),
            ),
        )
        .order_by(workspaces.c.display_name, w.id)
    )
    for row in rows:
        state, reason = row.status, row.reason
        if state == "pending" and row.ticket_plan != row.current_plan:
            state, reason = "held", "source_revision_changed"
        elif state == "pending" and "paused" in (row.intent, row.parent_intent):
            state, reason = "held", "paused"
        elif state == "pending" and row.session_id is None:
            reason = "awaiting_assignment"
        elif state == "pending" and (
            (row.run_state == "succeeded" and row.unsettled)
            or (row.continued and row.run_state in {"failed", "cancelled"})
        ):
            reason = "recovery_required"
        elif state == "pending" and row.run_state in {
            "waiting_input",
            "waiting_approval",
            "paused",
            "recovery_required",
        }:
            reason = row.run_state
        result[row.parent_input_id].append(
            HyperInputDelivery(
                work_item_id=row.id,
                workspace_id=row.workspace_id,
                workspace_name=row.display_name,
                outcome=row.outcome,
                session_id=row.session_id,
                state=state,
                reason=reason,
                continue_from=selected_result(row.scope_refs),
            )
        )
    return result
