"""Bind offline comparisons to an activated restore and paginate only the requested objective."""

from typing import Any

from sqlalchemy import Select, func, insert, select, update
from sqlalchemy.ext.asyncio import AsyncConnection
from sqlalchemy.sql import ColumnElement

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.hyper_restore import (
    HyperRestoreFile,
    HyperRestoreFilePage,
    HyperRestoreReview,
    HyperRestoreTaskReview,
)
from zeekagent.domain.serialization import canonical_json, content_digest
from zeekagent.modules.storage.internal.persistence.hyperagent.directory_cursor import (
    DirectoryCursor,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.restore_comparison import (
    RestoreComparison,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.restore_task_scope import (
    CHOICE_PREFIX,
    CONTINUE_TASK,
    reviewed_tasks,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.settings import (
    MODEL_SETTING,
    selection,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.tables import (
    objectives,
    transitions,
    work_items,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.workspace_policy import (
    preserve_workspace_pauses,
)
from zeekagent.modules.storage.internal.persistence.restore_guard import GUARD_KEY
from zeekagent.modules.storage.internal.persistence.tables import service_meta
from zeekagent.modules.storage.internal.persistence.transactions import Database, database_epoch

COMPARE = "compare_restore"


async def record_comparisons(
    conn: AsyncConnection, comparisons: RestoreComparison, epoch: str, now: str
) -> str | None:
    digests = []
    await preserve_workspace_pauses(conn, comparisons.later_workspace_pauses)
    if comparisons.disable_dispatch or comparisons.disable_coordination:
        settings, version = await selection(conn)
        if comparisons.disable_dispatch:
            settings.dispatch_enabled = False
        if comparisons.disable_coordination:
            settings.enabled = False
            settings.activation_epoch += 1
        values = {"value_json": settings.model_dump(mode="json"), "version": version + 1}
        if version == 1:
            await conn.execute(insert(service_meta).values(key=MODEL_SETTING, **values))
        else:
            await conn.execute(
                update(service_meta).where(service_meta.c.key == MODEL_SETTING).values(**values)
            )
    for result in comparisons.goals:
        header = result.header
        header.database_epoch = epoch
        header.review_digest = content_digest(
            [
                header.model_dump(mode="json", exclude={"review_digest"}),
                [item.model_dump(mode="json") for item in result.items],
                {
                    task: [f.model_dump(mode="json") for f in files]
                    for task, files in result.files.items()
                    if files
                },
            ]
        )
        digests.append((header.objective_id, header.review_digest))
        base = dict(
            objective_id=header.objective_id,
            cause_ref=header.restore_id,
            input_revision=header.backup_input_revision or 1,
            expected_version=1,
            database_epoch=epoch,
            action=COMPARE,
            status="recorded",
            created_at=now,
            updated_at=now,
        )
        records: list[dict[str, Any]] = [
            {
                **base,
                "id": f"{header.restore_id}:{header.objective_id}",
                "scope_kind": "restore_objective",
                "scope_id": header.objective_id,
                "coordinator_binding_snapshot": header.model_dump(mode="json"),
            }
        ]
        for item in result.items:
            records.append(
                {
                    **base,
                    "id": f"{header.restore_id}:{item.task_id}",
                    "scope_kind": "restore_work_item",
                    "scope_id": item.task_id,
                    "coordinator_binding_snapshot": item.model_dump(mode="json"),
                }
            )
        for task, files in result.files.items():
            for ordinal, file in enumerate(files, 1):
                records.append(
                    {
                        **base,
                        "id": file.id,
                        "scope_kind": "restore_output",
                        "scope_id": task,
                        "input_revision": ordinal,
                        "coordinator_binding_snapshot": file.model_dump(mode="json"),
                    }
                )
        await conn.execute(insert(transitions), records)
        if header.last_known_intent in ("stopped", "paused"):
            await conn.execute(
                update(objectives)
                .where(objectives.c.id == header.objective_id, objectives.c.intent != "stopped")
                .values(intent=header.last_known_intent)
            )
        for intent in ("stopped", "paused"):
            ids = [
                item.task_id
                for item in result.items
                if item.backup and item.last_known and item.last_known.intent == intent
            ]
            if ids:
                await conn.execute(
                    update(work_items)
                    .where(
                        work_items.c.objective_id == header.objective_id,
                        work_items.c.id.in_(ids),
                        work_items.c.intent != "stopped",
                    )
                    .values(
                        intent=intent,
                        version=work_items.c.version + 1,
                        control_epoch=work_items.c.control_epoch + 1,
                        updated_at=now,
                    )
                )
    return content_digest([[goal, digest] for goal, digest in sorted(digests)]) if digests else None


def restore_for(goal: str | ColumnElement[str]) -> Select[Any]:
    envelope = service_meta.c.value_json
    report = envelope["report"]
    held = func.json_each(report["held_objective_ids"]).table_valued("value")
    # New reports have a primary-keyed per-objective receipt. Only legacy reports need a list scan.
    identifier = report["restore_id"].as_string()
    receipt = (
        select(transitions.c.id)
        .where(
            transitions.c.id == identifier + ":" + goal,
            transitions.c.objective_id == goal,
            transitions.c.action == COMPARE,
        )
        .exists()
    )
    return select(identifier).where(
        service_meta.c.key == GUARD_KEY,
        envelope["state"].as_string() == "activated",
        receipt
        | (
            report["coordination_review_digest"].as_string().is_(None)
            & select(1).select_from(held).where(held.c.value == goal).exists()
        ),
    )


async def review_header(conn: AsyncConnection, goal: str) -> HyperRestoreReview:
    identifier = await conn.scalar(restore_for(goal))
    if identifier is None:
        raise ServiceError(
            ErrorCode.RESOURCE_NOT_FOUND, "This objective has no activated restore review.", 404
        )
    epoch = await database_epoch(conn)
    t = transitions.c
    raw = await conn.scalar(
        select(t.coordinator_binding_snapshot).where(
            t.id == f"{identifier}:{goal}",
            t.objective_id == goal,
            t.action == COMPARE,
            t.database_epoch == epoch,
        )
    )
    if not raw:
        stamp = await conn.scalar(
            select(service_meta.c.value_json[("report", "created_at")].as_string()).where(
                service_meta.c.key == GUARD_KEY
            )
        )
        return HyperRestoreReview.model_validate(
            dict(
                restore_id=identifier,
                objective_id=goal,
                database_epoch=epoch,
                restored_at=stamp,
                review_digest=None,
                comparison="legacy_report",
                eligibility="history_unavailable",
                backup_intent=None,
                last_known_intent=None,
                backup_input_revision=None,
                last_known_input_revision=None,
                task_count=0,
            )
        )
    header = HyperRestoreReview.model_validate(raw)
    if (
        header.restore_id != identifier
        or header.database_epoch != epoch
        or header.objective_id != goal
    ):
        raise ServiceError(ErrorCode.DEPENDENCY_CONFLICT, "The restore comparison changed.", 409)
    state = (
        await conn.execute(
            select(
                objectives.c.intent,
                objectives.c.review_required,
                reviewed_tasks(goal).label("partial"),
            ).where(objectives.c.id == goal)
        )
    ).one()
    if not state.review_required:
        header.eligibility = "readmitted"
    elif state.intent == "stopped":
        header.eligibility = "stopped"
    elif state.partial:
        header.eligibility = "partially_readmitted"
    return header


async def read_review(
    conn: AsyncConnection, goal: str, limit: int, cursor: str | None
) -> HyperRestoreReview:
    header = await review_header(conn, goal)
    if header.comparison == "legacy_report" and cursor is None:
        return header
    t = transitions.c
    scope = await DirectoryCursor.for_query(
        conn, "restore_work_items", canonical_json([goal, header.restore_id])
    )
    chosen = transitions.alias("continued")
    rows = (
        await conn.execute(
            select(
                t.scope_id,
                t.coordinator_binding_snapshot,
                chosen.c.coordinator_binding_snapshot["input_id"].as_string().label("continued"),
                work_items.c.intent.label("live_intent"),
            )
            .select_from(
                transitions.outerjoin(
                    chosen,
                    (chosen.c.id == CHOICE_PREFIX + header.database_epoch + ":" + t.scope_id)
                    & (chosen.c.objective_id == goal)
                    & (chosen.c.cause_ref == header.restore_id)
                    & (chosen.c.action == CONTINUE_TASK)
                    & (chosen.c.status == "accepted"),
                ).outerjoin(
                    work_items,
                    (work_items.c.id == t.scope_id) & (work_items.c.objective_id == goal),
                )
            )
            .where(
                t.objective_id == goal,
                t.scope_kind == "restore_work_item",
                t.cause_ref == header.restore_id,
                t.action == COMPARE,
                t.database_epoch == header.database_epoch,
                t.scope_id > scope.after(cursor),
            )
            .order_by(t.scope_id)
            .limit(limit + 1)
        )
    ).all()
    for row in rows[:limit]:
        item = HyperRestoreTaskReview.model_validate(row.coordinator_binding_snapshot)
        if row.continued:
            item.continued_input_id = row.continued
            item.reason = "readmitted"
        elif row.live_intent == "stopped":
            item.reason = "stopped"
        if (
            row.continued
            or row.live_intent != "active"
            or header.eligibility in ("stopped", "readmitted")
        ):
            item.permission_ceiling = None
        header.items.append(item)
    header.next_cursor = scope.encode(rows[limit - 1].scope_id) if len(rows) > limit else None
    return header


async def recorded_files(
    database: Database, goal: str, task: str, limit: int, cursor: str | None, file_id: str | None
) -> tuple[HyperRestoreFilePage, HyperRestoreTaskReview]:
    async with database.engine.connect() as conn:
        await conn.exec_driver_sql("BEGIN")
        return await _file_receipts(conn, goal, task, limit, cursor, file_id)


async def _file_receipts(
    conn: AsyncConnection, goal: str, task: str, limit: int, cursor: str | None, file_id: str | None
) -> tuple[HyperRestoreFilePage, HyperRestoreTaskReview]:
    t = transitions.c
    identifier = await conn.scalar(restore_for(goal))
    scope = await DirectoryCursor.for_query(
        conn, "restore_files", canonical_json([goal, task, identifier])
    )
    base = (
        t.objective_id == goal,
        t.scope_id == task,
        t.action == COMPARE,
        t.cause_ref == identifier,
        t.database_epoch == scope.database_epoch,
    )
    task_receipt = await conn.scalar(
        select(t.coordinator_binding_snapshot).where(
            *base, t.scope_kind == "restore_work_item", t.id == f"{identifier}:{task}"
        )
    )
    if not task_receipt:
        raise ServiceError(ErrorCode.RESOURCE_NOT_FOUND, "Restored task not found.", 404)
    if file_id and cursor:
        raise ServiceError(
            ErrorCode.INVALID_REQUEST, "Inspect a single file without a page cursor.", 422
        )
    query = select(t.input_revision, t.coordinator_binding_snapshot).where(
        *base, t.scope_kind == "restore_output"
    )
    if file_id:
        query = query.where(t.id == file_id)
    after = int(scope.after(cursor) or 0)
    rows = (
        await conn.execute(
            query.where(t.input_revision > after).order_by(t.input_revision).limit(limit + 1)
        )
    ).all()
    if file_id and not rows:
        raise ServiceError(ErrorCode.RESOURCE_NOT_FOUND, "Recorded file not found.", 404)
    page = HyperRestoreFilePage(
        items=[
            HyperRestoreFile.model_validate(row.coordinator_binding_snapshot)
            for row in rows[:limit]
        ],
        next_cursor=scope.encode(str(rows[limit - 1].input_revision))
        if len(rows) > limit
        else None,
    )
    return page, HyperRestoreTaskReview.model_validate(task_receipt)
