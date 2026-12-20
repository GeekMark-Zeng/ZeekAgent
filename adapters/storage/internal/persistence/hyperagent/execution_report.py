"""Read binding-scoped execution evidence without loading conversation text or file contents."""

from typing import Any, cast

from sqlalchemy import (
    JSON,
    Select,
    and_,
    bindparam,
    case,
    func,
    literal,
    or_,
    select,
    true,
    type_coerce,
    union_all,
)
from sqlalchemy.engine import RowMapping
from sqlalchemy.ext.asyncio import AsyncConnection
from sqlalchemy.sql import ColumnElement, FromClause, Subquery

from zeekagent.adapters.storage.internal.persistence.approval_tables import approvals
from zeekagent.adapters.storage.internal.persistence.conversation_tables import (
    message_versions,
    messages,
    session_messages,
    sessions,
)
from zeekagent.adapters.storage.internal.persistence.development_tables import (
    development_executions,
    developments,
)
from zeekagent.adapters.storage.internal.persistence.execution_tables import invocations
from zeekagent.adapters.storage.internal.persistence.hyperagent.tables import assignments
from zeekagent.adapters.storage.internal.persistence.operation_tables import operations
from zeekagent.adapters.storage.internal.persistence.run_tables import run_questions, runs
from zeekagent.adapters.storage.internal.persistence.tables import events
from zeekagent.adapters.storage.internal.persistence.working_copy_tables import file_snapshots
from zeekagent.domain.hyper_tasks import (
    HyperCheckSummary,
    HyperDeliveryReference,
    HyperPendingSubject,
    HyperTaskDetail,
    HyperTaskExecution,
)


def matches_work_item_assignment(
    work_item_id: ColumnElement[str], development_id: ColumnElement[str]
) -> ColumnElement[bool]:
    return func.json_extract(
        runs.c.snapshot_json,
        "$.development_id",
        "$.config_digest",
        "$.execution_limit.id",
        "$.execution_limit.work_item_id",
    ) == func.json_array(
        development_id, assignments.c.config_digest, assignments.c.run_limit_ref, work_item_id
    )


def latest_phase(name: str) -> Subquery:
    phases = func.json_each(runs.c.snapshot_json, "$.phases").table_valued("key", "value")
    return (
        select(phases.c.value.label("phase"), runs.c.session_id)
        .select_from(runs.join(phases, true()))
        .where(
            runs.c.id == bindparam("source_run"),
            func.json_extract(phases.c.value, "$.generation") == runs.c.generation,
            func.json_extract(phases.c.value, "$.phase") == name,
        )
        .order_by(phases.c.key.desc())
        .limit(1)
        .subquery()
    )


def response_receipts(response: Subquery, *keys: ColumnElement[Any]) -> Select[tuple[Any, ...]]:
    phase = type_coerce(response.c.phase, JSON)
    delivery = phase["details"]["delivery"]
    return select(
        *keys,
        delivery["final_message_id"].as_string().label("message"),
        delivery["final_message_version"].as_integer().label("version"),
        delivery["final_message_digest"].as_string().label("digest"),
        delivery["verification_status"].as_string().label("verification"),
        delivery["user_ended"].as_boolean().label("user_ended"),
        func.json_array_length(response.c.phase, "$.details.delivery.files").label("files"),
    ).where(
        phase["status"].as_string() == "completed",
        func.json_type(response.c.phase, "$.details.delivery.files") == "array",
    )


_receipt = response_receipts(latest_phase("response"))

_verification = latest_phase("verify")
_checks = func.json_each(_verification.c.phase, "$.details.reports").table_valued(
    "key", "value", "type"
)
_entry = type_coerce(case((_checks.c.type == "object", _checks.c.value), else_="{}"), JSON)
_meta = type_coerce(_verification.c.phase, JSON)["details"]
# Resolve the current phase, owning workspace and check states in the same read.
# A missing retained snapshot must not hide a required check in its own workspace.
_check_rows = (
    select(
        _meta["required_checks"].label("required_names"),
        file_snapshots.c.id.label("snapshot"),
        _checks.c.key.label("name"),
        _entry["required"].as_boolean().label("required"),
        _entry["stale"].as_boolean().label("stale"),
        _entry["report"]["status"].as_string().label("status"),
    )
    .select_from(
        _verification.join(sessions, sessions.c.id == _verification.c.session_id)
        .outerjoin(
            file_snapshots,
            and_(
                file_snapshots.c.id == _meta["snapshot"]["snapshot_id"].as_string(),
                file_snapshots.c.workspace_id == sessions.c.workspace_id,
            ),
        )
        .outerjoin(_checks, func.typeof(_checks.c.key) == "text")
    )
    .where(sessions.c.workspace_id == bindparam("owner_workspace"), sessions.c.deleted_at.is_(None))
)


def reply_messages(
    run_id: str | ColumnElement[str],
    session_id: str | ColumnElement[str],
    turn_id: str | ColumnElement[str],
    generation: int | ColumnElement[int],
    *,
    source: FromClause = messages,
) -> Select[tuple[Any, ...]]:
    return (
        select(messages.c.id, messages.c.version, messages.c.content_digest)
        .select_from(source)
        .join(invocations, invocations.c.id == messages.c.invocation_id)
        .join(
            session_messages,
            and_(
                session_messages.c.message_id == messages.c.id,
                session_messages.c.session_id == session_id,
            ),
        )
        .where(
            messages.c.role == "assistant",
            messages.c.status == "completed",
            messages.c.owner_session_id == session_id,
            messages.c.turn_id == turn_id,
            or_(
                session_messages.c.frozen_version.is_(None),
                session_messages.c.frozen_version == messages.c.version,
            ),
            select(message_versions.c.search_id)
            .where(
                message_versions.c.message_id == messages.c.id,
                message_versions.c.version == messages.c.version,
            )
            .exists(),
            invocations.c.run_id == run_id,
            invocations.c.generation == generation,
            invocations.c.parent_id.is_(None),
            invocations.c.snapshot_json["kind"].as_string() != "subagent",
        )
    )


def observed_reply_digest(
    run_id: str | ColumnElement[str], generation: int | ColumnElement[int]
) -> ColumnElement[bool]:
    # Older receipts only recorded the final message ID. The completion event pins its digest.
    return (
        select(events.c.event_id)
        .where(
            events.c.run_id == run_id,
            events.c.generation == generation,
            events.c.type == "message.completed",
            events.c.invocation_id == messages.c.invocation_id,
            events.c.payload_json["message_id"].as_string() == messages.c.id,
            events.c.payload_json["content_digest"].as_string() == messages.c.content_digest,
        )
        .exists()
    )


async def confirmed_reply(
    connection: AsyncConnection,
    run: RowMapping,
    receipt: RowMapping,
) -> HyperDeliveryReference | None:
    query = reply_messages(run.id, run.session_id, run.turn_id, run.generation).where(
        messages.c.id == receipt.message
    )
    if receipt.version is None and receipt.digest is None:
        query = query.where(observed_reply_digest(run.id, run.generation))
    else:
        query = query.where(
            messages.c.version == receipt.version, messages.c.content_digest == receipt.digest
        )
    row = (await connection.execute(query)).one_or_none()
    if row is None or receipt.verification not in {"completed", "incomplete", "not_applicable"}:
        return None
    return HyperDeliveryReference(
        message_id=row.id,
        message_version=row.version,
        message_digest=row.content_digest,
        verification_status=receipt.verification,
        file_count=receipt.files,
        user_ended=receipt.user_ended,
    )


async def reply_receipt(
    connection: AsyncConnection, run: RowMapping
) -> tuple[HyperDeliveryReference | None, bool]:
    receipt = (await connection.execute(_receipt, {"source_run": run.id})).mappings().first()
    return (await confirmed_reply(connection, run, receipt), True) if receipt else (None, False)


async def execution_report(
    connection: AsyncConnection, task: HyperTaskDetail
) -> HyperTaskExecution | None:
    run = (
        (
            await connection.execute(
                select(
                    runs.c.id,
                    runs.c.session_id,
                    runs.c.turn_id,
                    runs.c.generation,
                    runs.c.status,
                    select(operations.c.id)
                    .where(operations.c.run_id == runs.c.id, operations.c.status == "unknown")
                    .exists()
                    .label("has_unknown_operations"),
                    runs.c.snapshot_json["reason"].as_string().label("reason"),
                    runs.c.snapshot_json["harness_mode"].as_string().label("harness_mode"),
                    developments.c.status.label("development_status"),
                    developments.c.snapshot_json["verification_policy"]["strategy"]
                    .as_string()
                    .label("verification_strategy"),
                    runs.c.snapshot_json["checkpoint_ref"]["checkpoint_id"]
                    .as_string()
                    .label("checkpoint"),
                    runs.c.snapshot_json["checkpoint_sync"].as_string().label("sync"),
                )
                .join(sessions, sessions.c.id == runs.c.session_id)
                .join(development_executions, development_executions.c.run_id == runs.c.id)
                .join(developments, developments.c.id == development_executions.c.development_id)
                .where(
                    runs.c.id == task.run_id,
                    runs.c.session_id == task.session_id,
                    sessions.c.workspace_id == task.workspace_id,
                    sessions.c.deleted_at.is_(None),
                    developments.c.id == task.development_id,
                    developments.c.session_id == task.session_id,
                )
            )
        )
        .mappings()
        .one_or_none()
    )
    if run is None:
        return None
    result = HyperTaskExecution(
        generation=run.generation,
        run_status=run.status,
        has_unknown_operations=run.has_unknown_operations,
        reason=run.reason,
        development_status=run.development_status,
        harness_mode=run.harness_mode,
        verification_strategy=run.verification_strategy,
        checkpoint_id=run.checkpoint if run.sync == "confirmed" else None,
    )
    pending = union_all(
        select(
            literal("question"),
            run_questions.c.id,
            run_questions.c.version,
            func.substr(run_questions.c.prompt, 1, 160),
        ).where(
            run_questions.c.run_id == run.id,
            run_questions.c.generation == run.generation,
            run_questions.c.status == "pending",
        ),
        select(
            literal("approval"),
            approvals.c.id,
            approvals.c.version,
            approvals.c.snapshot_json["normalized_action"]["tool"].as_string(),
        ).where(
            approvals.c.run_id == run.id,
            approvals.c.snapshot_json["generation"].as_integer() == run.generation,
            approvals.c.status == "pending",
        ),
    )
    for kind, identifier, version, label in await connection.execute(pending.order_by("id")):
        subjects = result.questions if kind == "question" else result.approvals
        subjects.append(HyperPendingSubject(id=identifier, version=version, label=label))
    result.verification_snapshot_id, result.checks = await verification_checks(
        connection, run.id, task.workspace_id
    )
    result.delivery, recorded = await reply_receipt(connection, run)
    if result.delivery is None:
        if recorded:
            result.delivery_gap = "unverified_answer"
        elif run.status == "succeeded":
            result.delivery_gap = "missing_receipt"
    return result


async def verification_checks(
    connection: AsyncConnection, run_id: str, workspace_id: str
) -> tuple[str | None, list[HyperCheckSummary]]:
    """Project only the current generation's check states, never observations or model prose."""
    params = {"source_run": run_id, "owner_workspace": workspace_id}
    rows = (await connection.execute(_check_rows, params)).all()
    if not rows:
        return None, []
    names = rows[0].required_names
    required = (
        {name for name in names if isinstance(name, str)} if isinstance(names, list) else set()
    )
    checks = {}
    for entry in rows:
        if entry.name is None:
            continue
        status = "stale" if entry.stale else entry.status
        checks[entry.name] = HyperCheckSummary(
            name=entry.name,
            required=entry.name in required or entry.required is not False,
            status=cast(Any, status)
            if status in {"passed", "failed", "blocked", "skipped", "stale"}
            else "missing",
        )
    for name in required - checks.keys():
        checks[name] = HyperCheckSummary(name=name, required=True, status="missing")
    return rows[0].snapshot, [checks[name] for name in sorted(checks)]
