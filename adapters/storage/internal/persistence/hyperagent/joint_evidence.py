"""Project settled native browser observations from their original owned process records."""

from collections.abc import Sequence

from sqlalchemy import JSON, func, select, true, tuple_, type_coerce
from sqlalchemy.engine import RowMapping
from sqlalchemy.ext.asyncio import AsyncConnection

from zeekagent.adapters.storage.internal.persistence.conversation_tables import sessions, workspaces
from zeekagent.adapters.storage.internal.persistence.hyperagent.directory import DirectoryCursor
from zeekagent.adapters.storage.internal.persistence.hyperagent.handoff_tables import consumptions
from zeekagent.adapters.storage.internal.persistence.hyperagent.handoff_validity import valid_grants
from zeekagent.adapters.storage.internal.persistence.hyperagent.tables import (
    assignments,
    target_resolutions,
    work_items,
)
from zeekagent.adapters.storage.internal.persistence.operation_tables import operations
from zeekagent.adapters.storage.internal.persistence.process_tables import processes
from zeekagent.adapters.storage.internal.persistence.run_tables import runs
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.hyper_joint import HyperJointAttempt, HyperJointAttemptPage

_process = processes.c.snapshot_json
_op = operations.c.snapshot_json
_action = _op["normalized_action"]
_browser = _process["joint_browser"]
_source = _browser["source"]
_checks = func.json_each(_process, "$.joint_browser.checks").table_valued("key", "value")
_check = type_coerce(_checks.c.value, JSON())
_attempts = (
    select(
        assignments.c.run_id,
        assignments.c.generation,
        processes.c.id.label("process_id"),
        operations.c.id.label("operation_id"),
        _action["before_snapshot_id"].as_string().label("snapshot_id"),
        _action["snapshot_digest"].as_string().label("snapshot_digest"),
        _process["stdout_artifact_id"].as_string().label("report_artifact_id"),
        _browser["page_digest"].as_string().label("page_digest"),
        _source.label("source"),
        _check.label("check"),
        processes.c.created_at,
        _checks.c.key.label("ordinal"),
    )
    .select_from(
        assignments.join(operations, operations.c.owner_key == "run:" + assignments.c.run_id)
        .join(processes, processes.c.operation_id == operations.c.id)
        .join(_checks, true())
    )
    .where(
        operations.c.run_id == assignments.c.run_id,
        processes.c.run_id == assignments.c.run_id,
        operations.c.status == "succeeded",
        processes.c.status == "exited",
        _process["generation"].as_integer() == assignments.c.generation,
        _op["generation"].as_integer() == assignments.c.generation,
        _op["result"]["process_id"].as_string() == processes.c.id,
        _op["result"]["stdout_artifact_id"].as_string()
        == _process["stdout_artifact_id"].as_string(),
        _action["execution_scope"].as_string() == "readonly_snapshot",
        _action["browser_engine"].as_string() == "chromium",
        _action["service_source"]["receipt_id"].as_string() == _source["receipt_id"].as_string(),
        _browser["page_digest"].as_string().is_not(None),
    )
)
_order = (processes.c.created_at.desc(), processes.c.id.desc(), _checks.c.key.desc())


def attempt(row: RowMapping) -> HyperJointAttempt:
    return HyperJointAttempt.model_validate(
        {name: row[name] for name in HyperJointAttempt.model_fields}
    )


async def last_requirement_attempts(
    conn: AsyncConnection, goal: str, requests: set[tuple[str, str]]
) -> dict[tuple[str, str], HyperJointAttempt]:
    if not requests:
        return {}
    a, w, r, s = assignments.c, work_items.c, runs.c, sessions.c
    requirement = _check["requirement"].as_string()
    scoped = (
        _attempts.join(work_items, w.id == a.work_item_id)
        .join(
            runs,
            (r.id == a.run_id) & (r.generation == a.generation) & (r.session_id == w.session_id),
        )
        .join(sessions, (s.id == w.session_id) & (s.workspace_id == w.workspace_id))
        .join(workspaces, workspaces.c.id == w.workspace_id)
        .join(
            valid_grants,
            (valid_grants.c.id == _source["handoff_id"].as_string())
            & (valid_grants.c.recipient_item_id == w.id)
            & (valid_grants.c.producer_item_id == _source["producer_task_id"].as_string())
            & (valid_grants.c.publication_id == _source["publication_id"].as_string())
            & (valid_grants.c.publication_version == _source["publication_version"].as_integer())
            & (valid_grants.c.digest == _source["digest"].as_string()),
        )
        .join(
            consumptions,
            (consumptions.c.id == _source["receipt_id"].as_string())
            & (consumptions.c.handoff_id == valid_grants.c.id)
            & (consumptions.c.run_id == a.run_id)
            & (consumptions.c.generation == a.generation),
        )
        .where(
            w.objective_id == goal,
            w.management_state == "managed",
            a.status == "active",
            s.deleted_at.is_(None),
            s.archived_at.is_(None),
            workspaces.c.deleted_at.is_(None),
            workspaces.c.archived_at.is_(None),
            tuple_(a.work_item_id, requirement).in_(requests),
        )
        .add_columns(a.work_item_id.label("owner"), requirement.label("requirement"))
    )
    if len(requests) == 1:
        query = scoped.order_by(*_order).limit(1)
    else:
        ranked = scoped.add_columns(
            func.row_number()
            .over(partition_by=(a.work_item_id, requirement), order_by=_order)
            .label("position")
        ).subquery()
        query = select(ranked).where(ranked.c.position == 1)
    return {
        (row.owner, row.requirement): attempt(row) for row in (await conn.execute(query)).mappings()
    }


async def accepted_joint(
    connection: AsyncConnection,
    objective: str,
    revision: int,
    participants: list[int],
    owner: str,
    run: str,
    generation: int,
    text: str,
    process_ids: Sequence[str],
) -> HyperJointAttempt | None:
    if not process_ids or len(participants) < 2:
        return None
    t = target_resolutions.c
    other = select(t.work_item_id).where(
        t.objective_id == objective,
        t.input_revision == revision,
        t.proposal_index.in_(participants),
        t.work_item_id != owner,
    )
    current = (
        select(valid_grants.c.id)
        .select_from(
            valid_grants.join(consumptions, consumptions.c.handoff_id == valid_grants.c.id)
        )
        .where(
            valid_grants.c.id == _source["handoff_id"].as_string(),
            valid_grants.c.producer_item_id == _source["producer_task_id"].as_string(),
            valid_grants.c.producer_item_id.in_(other),
            valid_grants.c.recipient_item_id == owner,
            valid_grants.c.publication_id == _source["publication_id"].as_string(),
            valid_grants.c.publication_version == _source["publication_version"].as_integer(),
            valid_grants.c.digest == _source["digest"].as_string(),
            consumptions.c.id == _source["receipt_id"].as_string(),
            consumptions.c.run_id == run,
            consumptions.c.generation == generation,
        )
        .correlate(processes)
        .exists()
    )
    row = (
        (
            await connection.execute(
                _attempts.where(
                    assignments.c.work_item_id == owner,
                    assignments.c.run_id == run,
                    assignments.c.generation == generation,
                    assignments.c.status == "active",
                    _check["requirement"].as_string() == text,
                    current,
                )
                .order_by(*_order)
                .limit(1)
            )
        )
        .mappings()
        .first()
    )
    if row is None:
        return None
    result = attempt(row)
    if (
        result.process_id not in process_ids
        or result.check.status != "passed"
        or not result.check.value_confirmed
        or not result.check.resource_confirmed
    ):
        return None
    if len(participants) > 2:
        members = set(
            await connection.scalars(
                select(t.work_item_id).where(
                    t.objective_id == objective,
                    t.input_revision == revision,
                    t.proposal_index.in_(participants),
                )
            )
        )
        used = {
            owner,
            result.source.producer_task_id,
            *(source.producer_task_id for source in result.source.upstream),
        }
        if len(members) != len(participants) or not members <= used:
            return None
    return result


async def attempts_page(
    connection: AsyncConnection,
    task: str,
    objective: str | None,
    limit: int,
    cursor: str | None,
) -> HyperJointAttemptPage:
    target = select(work_items.c.objective_id).where(work_items.c.id == task)
    if objective is not None:
        target = target.where(work_items.c.objective_id == objective)
    goal = await connection.scalar(target)
    if goal is None:
        raise ServiceError(ErrorCode.RESOURCE_NOT_FOUND, "Coordination work item not found.", 404)
    scope = await DirectoryCursor.for_query(connection, "joint_attempts", f"{goal}:{task}")
    query = _attempts.where(assignments.c.work_item_id == task)
    if cursor:
        instant, identity, ordinal = scope.after(cursor).split("|")
        query = query.where(
            tuple_(processes.c.created_at, processes.c.id, _checks.c.key)
            < (instant, identity, int(ordinal))
        )
    rows = (await connection.execute(query.order_by(*_order).limit(limit + 1))).mappings().all()
    page = rows[:limit]
    next_cursor = None
    if len(rows) > limit:
        last = page[-1]
        next_cursor = scope.encode(f"{last.created_at}|{last.process_id}|{last.ordinal}")
    return HyperJointAttemptPage(items=[attempt(row) for row in page], next_cursor=next_cursor)
