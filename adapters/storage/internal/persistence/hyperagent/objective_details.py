"""Read current objective details and original control receipts with parameterized SQL."""

from functools import lru_cache
from typing import Any

from sqlalchemy import Select, String, bindparam, case, func, select
from sqlalchemy.ext.asyncio import AsyncConnection
from sqlalchemy.sql import ColumnElement

from zeekagent.adapters.storage.internal.persistence.hyperagent.completion import (
    current_completion,
    workspace_manifest,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.delivery_reporting import (
    goal_reporting,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.directed_inputs import latest_input
from zeekagent.adapters.storage.internal.persistence.hyperagent.objective_titles import (
    display_titles,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.planning_reads import (
    latest_decision,
    planning_fields,
    planning_receipt,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.queue_counts import work_item_count
from zeekagent.adapters.storage.internal.persistence.hyperagent.registration_history import (
    directory_objective_status,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.restore_reviews import restore_for
from zeekagent.adapters.storage.internal.persistence.hyperagent.restore_task_scope import (
    reviewed_tasks,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.source_requirements import (
    unassigned_required,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.synthesis import synthesis_state
from zeekagent.adapters.storage.internal.persistence.hyperagent.tables import (
    conversation_goals,
    objectives,
)
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.hyper_objectives import HyperObjectiveDetail, HyperObjectiveSummary
from zeekagent.domain.hyper_planning import PlanView
from zeekagent.domain.mutations import MutationResult

DERIVED_SUMMARY_FIELDS: dict[str, ColumnElement[Any]] = {
    "conversation_id": select(conversation_goals.c.conversation_id)
    .where(conversation_goals.c.objective_id == objectives.c.id)
    .correlate(objectives)
    .scalar_subquery()
    .label("conversation_id"),
    "input_revision": func.coalesce(
        latest_input(objectives.c.id), objectives.c.input_revision
    ).label("input_revision"),
    "directory_status": directory_objective_status().label("directory_status"),
}
OBJECTIVE_FIELDS = [
    DERIVED_SUMMARY_FIELDS[name] if name in DERIVED_SUMMARY_FIELDS else objectives.c[name]
    for name in HyperObjectiveSummary.model_fields
]


def missing() -> ServiceError:
    return ServiceError(ErrorCode.RESOURCE_NOT_FOUND, "Coordination objective not found.", 404)


def has_reviewed_tasks(identity: str | ColumnElement[str]) -> ColumnElement[bool]:
    return case((objectives.c.review_required, reviewed_tasks(identity)), else_=False).label(
        "has_reviewed_tasks"
    )


@lru_cache(maxsize=2)
def detail_query(plan_view: PlanView) -> Select[tuple[Any, ...]]:
    identity = bindparam("selected_objective", type_=String)
    return (
        select(
            *OBJECTIVE_FIELDS,
            unassigned_required(identity).label("unassigned_required"),
            work_item_count(identity).label("work_item_count"),
            restore_for(identity).scalar_subquery().label("restore_id"),
            has_reviewed_tasks(identity),
            *planning_fields(plan_view),
        )
        .select_from(latest_decision())
        .where(objectives.c.id == identity)
    )


async def objective_detail(
    connection: AsyncConnection, identity: str, *, plan_view: PlanView = "full"
) -> HyperObjectiveDetail:
    row = (
        (await connection.execute(detail_query(plan_view), {"selected_objective": identity}))
        .mappings()
        .one_or_none()
    )
    if row is None:
        raise missing()
    notice = (
        await current_completion(connection, identity) if row["closure"] == "completed" else None
    )
    titles = await display_titles(connection, {identity: row["title"]})
    synthesis = notice.synthesis if notice else None
    if notice is None:
        reporting = await goal_reporting(connection, identity)
        if reporting and reporting.synthesis:
            synthesis = await synthesis_state(
                connection, identity, await workspace_manifest(connection, identity), reporting
            )
    return HyperObjectiveDetail.model_validate(
        {
            **{name: row[name] for name in HyperObjectiveSummary.model_fields},
            "title": titles[identity],
            "unassigned_required": row["unassigned_required"],
            "work_item_count": row["work_item_count"],
            "completion": notice,
            "synthesis": synthesis,
            "closure": "open" if row["closure"] == "completed" and not notice else row["closure"],
            "planning": planning_receipt(row),
            "restore_id": row["restore_id"],
            "has_reviewed_tasks": row["has_reviewed_tasks"],
        }
    )


async def control_receipt(
    conn: AsyncConnection, identity: str, plan_view: PlanView
) -> MutationResult:
    detail = await objective_detail(conn, identity, plan_view="summary")
    if plan_view == "full" and detail.planning is not None:
        detail.planning.summary = None
    return MutationResult(
        status_code=202,
        body=detail.model_dump(mode="json"),
        headers={"ETag": f'"{detail.version}"'},
    )
