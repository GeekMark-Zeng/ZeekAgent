"""Resolve a native execution or published result to its current, authorized work item."""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from pydantic import ValidationError
from sqlalchemy import insert, literal, select
from sqlalchemy.ext.asyncio import AsyncConnection
from sqlalchemy.sql import ColumnElement

from zeekagent.adapters.storage.internal.persistence.conversation_tables import workspaces
from zeekagent.adapters.storage.internal.persistence.development_tables import (
    development_executions,
    developments,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.assigned_passages import (
    assignment_scope,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.handoff_validity import (
    stale_execution_input,
    unmet_prerequisite,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.native_bindings import (
    ADOPTION_ACTION,
    ADOPTION_PREFIX,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.notice_sources import stage_sources
from zeekagent.adapters.storage.internal.persistence.hyperagent.report_sources import (
    current_report_sources,
    live_owner,
    newer_report_exists,
    registered_location,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.tables import (
    inputs,
    mandates,
    notifications,
    plan_edges,
    plan_outcomes,
    target_resolutions,
    transitions,
    work_items,
    workspace_reports,
)
from zeekagent.adapters.storage.internal.persistence.run_tables import runs
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.hyper_inquiries import HyperReportReference
from zeekagent.domain.hyper_source_text import native_execution_reference
from zeekagent.domain.models import StrictModel


@dataclass(frozen=True)
class ExecutionOwner:
    goal: str
    task: str
    result: HyperReportReference | None = None


class ResultScope(StrictModel):
    result: HyperReportReference
    selected: bool


def result_scopes(grant: list[Any] | None) -> list[ResultScope]:
    if assignment_scope(grant):
        return []
    try:
        return [ResultScope.model_validate(s) for s in grant or [] if isinstance(s, dict)]
    except ValidationError as error:
        raise unavailable() from error


def same_result(first: HyperReportReference, second: HyperReportReference) -> bool:
    # A display-name edit preserves the identities of both the recipient and the source.
    return first.model_dump(exclude={"workspace_name"}) == second.model_dump(
        exclude={"workspace_name"}
    )


def selected_result(scopes: list[Any] | None) -> HyperReportReference | None:
    return next((s.result for s in result_scopes(scopes) if s.selected), None)


async def original_selection(conn: AsyncConnection, source: str) -> HyperReportReference | None:
    grants = await conn.scalars(
        select(mandates.c.scope_refs)
        .join(inputs, mandates.c.id == "mandate:" + inputs.c.id)
        .where(inputs.c.parent_input_id == source, inputs.c.issuer_kind == "coordinator")
    )
    return next((ref for scopes in grants if (ref := selected_result(scopes))), None)


def unavailable() -> ServiceError:
    return ServiceError(
        ErrorCode.DEPENDENCY_CONFLICT,
        "This reference does not identify current work in this objective. "
        "Review the original task.",
        409,
        details={"reason": "execution_reference_unavailable"},
    )


async def execution_owner(
    conn: AsyncConnection,
    reference: str,
    *,
    objective: str | None = None,
) -> ExecutionOwner:
    if not native_execution_reference(reference):
        raise unavailable()
    w, r, d, e = work_items.c, runs.c, developments.c, development_executions.c
    kind = reference.partition("_")[0]
    source_fields: list[ColumnElement[Any]] = []
    if kind == "hreport":
        p = workspace_reports.c
        query = current_report_sources().where(p.id == reference, ~newer_report_exists())
        source_fields = [p.kind, p.version, p.content_digest.label("digest")]
    elif kind == "msg":
        n = notifications.c
        query = stage_sources(current=True, allow_paused=True).where(
            n.purpose == "stage_result",
            n.subject_id == reference,
            n.status.in_(("staged", "included")),
        )
        source_fields = [
            literal("delivery").label("kind"),
            n.source_refs["version"].as_integer().label("version"),
            n.source_refs["digest"].as_string().label("digest"),
        ]
    else:
        field = {
            "session": w.session_id,
            "development": w.development_id,
            "run": r.id,
            "turn": r.turn_id,
        }[kind]
        query = (
            live_owner()
            .join(target_resolutions, registered_location())
            .where(
                field == reference,
                ~stale_execution_input(),
                ~unmet_prerequisite(plan_outcomes, plan_edges, work_items),
            )
        )
    checked = (
        query.join(developments, (d.id == w.development_id) & (d.session_id == w.session_id))
        .join(development_executions, (e.run_id == r.id) & (e.development_id == d.id))
        .with_only_columns(
            w.objective_id,
            w.id.label("task_id"),
            w.workspace_id,
            workspaces.c.display_name.label("workspace_name"),
            w.session_id,
            r.id.label("run_id"),
            r.generation,
            *source_fields,
        )
        .distinct()
        .limit(2)
    )
    if objective is not None:
        checked = checked.where(w.objective_id == objective)
    matches = (await conn.execute(checked)).mappings().all()
    if not matches and kind in ("run", "turn"):
        # A settled ordinary Run stays private. Its accepted handover links it to a work item;
        # only the current owner of that exact development can receive a later instruction.
        link = transitions.c
        original = (
            await conn.execute(
                select(link.id, link.objective_id, r.snapshot_json["development_id"].as_string())
                .select_from(runs.join(transitions, link.scope_id == r.id))
                .where(
                    (r.id if kind == "run" else r.turn_id) == reference,
                    r.status == "succeeded",
                    r.snapshot_json["execution_limit_ref"].as_string().is_(None),
                    link.scope_kind == "native_run",
                    link.action == ADOPTION_ACTION,
                    link.status == "accepted",
                )
                .limit(2)
            )
        ).all()
        if len(original) == 1:
            marker, goal, development = original[0]
            if marker.startswith(ADOPTION_PREFIX) and development and objective in (None, goal):
                current = await execution_owner(conn, development, objective=goal)
                if marker == ADOPTION_PREFIX + current.task:
                    return current
    if not matches:
        raise unavailable()
    if (
        len(matches) > 1
        or kind == "session"
        and await conn.scalar(select(d.id).where(d.session_id == reference).limit(1).offset(1))
    ):
        raise ServiceError(
            ErrorCode.DEPENDENCY_CONFLICT,
            "This session contains several tasks. Choose the development, Run or work item.",
            409,
            details={"reason": "ambiguous_session_task"},
        )
    row = matches[0]
    result = (
        HyperReportReference.model_validate(
            {
                "id": reference,
                **{k: row[k] for k in HyperReportReference.model_fields if k != "id"},
            }
        )
        if source_fields
        else None
    )
    return ExecutionOwner(row.objective_id, row.task_id, result)


async def global_execution_goal(
    conn: AsyncConnection, references: Sequence[str]
) -> tuple[str, dict[str, ExecutionOwner]]:
    owners: dict[str, ExecutionOwner] = {}
    goals: set[str] = set()
    for ref in references:
        if ref.startswith("hitem_"):
            goal = await conn.scalar(
                select(work_items.c.objective_id).where(work_items.c.id == ref)
            )
            if not goal:
                raise unavailable()
            owner = ExecutionOwner(goal, ref)
        else:
            owner = await execution_owner(conn, ref)
        goals.add(owner.goal)
        owners[ref] = owner
    if len(goals) != 1:
        raise ServiceError(
            ErrorCode.DEPENDENCY_CONFLICT,
            "These tasks belong to different objectives. Open the objective to continue.",
            409,
            details={"reason": "ambiguous_execution_objective"},
        )
    return goals.pop(), owners


async def record_global_route(
    conn: AsyncConnection,
    marker: str,
    goal: str,
    source: str,
    revision: int,
    version: int,
    epoch: str,
    now: str,
) -> None:
    await conn.execute(
        insert(transitions).values(
            id=marker,
            objective_id=goal,
            scope_kind="objective",
            scope_id=goal,
            cause_ref=source,
            action="route_execution_input",
            status="accepted",
            input_revision=revision,
            expected_version=version,
            database_epoch=epoch,
            created_at=now,
            updated_at=now,
        )
    )
