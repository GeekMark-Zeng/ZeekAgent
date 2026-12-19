"""Readmit a fresh user instruction only after its scoped offline evidence still matches."""

import json
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import func, insert, select, text, update
from sqlalchemy.ext.asyncio import AsyncConnection
from sqlalchemy.sql import ColumnElement

from zeekagent.adapters.storage.internal.persistence.conversation_tables import workspaces
from zeekagent.adapters.storage.internal.persistence.hyperagent.restore_reviews import (
    COMPARE,
    review_header,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.restore_task_scope import (
    CHOICE_PREFIX,
    TASK_SCOPE,
    task_scope_digest,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.tables import (
    assignments,
    inputs,
    objectives,
    transitions,
    work_items,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.work_plan import UNSTARTED
from zeekagent.adapters.storage.internal.persistence.transactions import Database
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.hyper_restore import (
    HyperRestoreDecision,
    HyperRestoreTaskReview,
    workspace_binding,
)
from zeekagent.domain.serialization import content_digest, new_id
from zeekagent.domain.tool_permissions import narrower_permission

RESUME = "resume_after_restore"
VerifyRoot = Callable[[Path, dict[str, int]], Awaitable[None]]


def restore_input_floor(goal: str | ColumnElement[str]) -> ColumnElement[int]:
    """Earlier user inputs remain history; they can never authorize the new epoch's decisions."""
    t = transitions.alias("restored_admission")
    return (
        select(func.coalesce(func.max(t.c.input_revision), 1))
        .where(
            t.c.scope_kind == "objective",
            t.c.scope_id == goal,
            t.c.action == RESUME,
            t.c.status == "accepted",
        )
        .correlate_except(t)
        .scalar_subquery()
    )


def conflict(reason: str) -> ServiceError:
    return ServiceError(
        ErrorCode.DEPENDENCY_CONFLICT,
        "Review the current restore evidence before continuing.",
        409,
        details={"reason": reason},
    )


@dataclass(frozen=True, slots=True)
class ReviewedRoot:
    workspace: str
    path: str
    device: int
    inode: int
    location_epoch: int


async def scoped_root(
    conn: AsyncConnection, goal: str, decision: HyperRestoreDecision, epoch: str
) -> ReviewedRoot:
    t = transitions.c
    task = decision.task_id
    raw = await conn.scalar(
        select(t.coordinator_binding_snapshot).where(
            t.id == f"{decision.restore_id}:{task}",
            t.scope_kind == "restore_work_item",
            t.scope_id == task,
            t.objective_id == goal,
            t.database_epoch == epoch,
            t.cause_ref == decision.restore_id,
            t.action == COMPARE,
        )
    )
    if not raw:
        raise ServiceError(ErrorCode.RESOURCE_NOT_FOUND, "Restored work item not found.", 404)
    receipt = HyperRestoreTaskReview.model_validate(raw)
    if (
        not receipt.permission_ceiling
        or not receipt.backup
        or receipt.reason != "new_instruction_allowed"
    ):
        raise conflict(
            receipt.reason
            if receipt.reason != "new_instruction_allowed"
            else "requires_reconciliation"
        )
    permission = decision.permission_level or "workspace_readonly"
    if narrower_permission(permission, receipt.permission_ceiling) != permission:
        raise ServiceError(
            ErrorCode.PERMISSION_DENIED,
            "The requested permission exceeds the reviewed scope.",
            403,
            details={"reason": "permission_ceiling_exceeded"},
        )
    if await conn.scalar(select(t.id).where(t.id == f"{CHOICE_PREFIX}{epoch}:{task}")):
        raise conflict("task_already_continued")
    live = (
        (
            await conn.execute(
                text(
                    TASK_SCOPE
                    + " WHERE w.objective_id=:goal AND w.id=:task AND w.input_revision=:revision"
                ),
                {"goal": goal, "task": task, "revision": receipt.backup.input_revision},
            )
        )
        .mappings()
        .one_or_none()
    )
    if (
        not live
        or live["mandate_status"] != "review_required"
        or live["linked"]
        or live["declaration"] != "array"
    ):
        raise conflict("restore_evidence_changed")
    if (
        live["intent"] != "active"
        or live["management_state"] != "managed"
        or live["closure"] != "open"
        or live["dispatch_state"] not in UNSTARTED
        or live["session_id"]
        or live["development_id"]
        or task_scope_digest(live) != receipt.backup.scope_digest
        or await conn.scalar(
            select(assignments.c.id).where(assignments.c.work_item_id == task).limit(1)
        )
    ):
        raise conflict("restore_evidence_changed")
    root, identity, location = (
        live["canonical_root"],
        json.loads(live["root_identity"]),
        live["location_epoch"],
    )
    if (
        live["deleted_at"]
        or live["archived_at"]
        or receipt.backup.workspace_binding != workspace_binding(root, identity, location)
    ):
        raise conflict("workspace_changed")
    return ReviewedRoot(live["workspace_id"], root, identity["device"], identity["inode"], location)


async def admission_roots(
    conn: AsyncConnection, goal: str, decision: HyperRestoreDecision, version: int
) -> tuple[ReviewedRoot, ...]:
    g, w, s, t = objectives.c, work_items.c, workspaces.c, transitions.c
    current = (
        await conn.execute(select(g.version, g.review_required, g.intent).where(g.id == goal))
    ).one_or_none()
    if not current:
        raise ServiceError(ErrorCode.RESOURCE_NOT_FOUND, "Coordination objective not found.", 404)
    if current.version != version:
        raise ServiceError(
            ErrorCode.VERSION_CONFLICT, "The objective changed during recovery review.", 412
        )
    if not current.review_required or current.intent == "stopped":
        raise conflict("recovery_review_required")
    header = await review_header(conn, goal)
    if (header.restore_id, header.review_digest) != (decision.restore_id, decision.review_digest):
        raise conflict("restore_evidence_changed")
    if decision.task_id:
        if current.intent != "active" or header.comparison != "matched":
            raise conflict("recovery_review_required")
        return (await scoped_root(conn, goal, decision, header.database_epoch),)
    if header.eligibility != "new_instruction_allowed":
        raise conflict(header.eligibility)

    receipt = t.coordinator_binding_snapshot["backup"]
    bound = select(assignments.c.id).where(assignments.c.work_item_id == w.id).exists()
    rows = (
        await conn.execute(
            select(
                w.id,
                w.intent,
                w.management_state,
                w.closure,
                w.session_id,
                w.development_id,
                s.id.label("workspace"),
                s.root_identity,
                s.canonical_root,
                s.location_epoch,
                s.archived_at,
                s.deleted_at,
                receipt["workspace_binding"].as_string().label("expected"),
                bound.label("bound"),
            )
            .select_from(
                work_items.join(workspaces, s.id == w.workspace_id).outerjoin(
                    transitions,
                    (t.objective_id == w.objective_id)
                    & (t.scope_kind == "restore_work_item")
                    & (t.scope_id == w.id)
                    & (t.cause_ref == header.restore_id)
                    & (t.action == COMPARE)
                    & (t.database_epoch == header.database_epoch),
                )
            )
            .where(w.objective_id == goal)
            .order_by(w.id)
        )
    ).all()
    if len(rows) != header.task_count:
        raise conflict("restore_evidence_changed")
    roots = {}
    for row in rows:
        if (
            row.intent == "stopped"
            or row.management_state != "managed"
            or row.closure != "open"
            or row.session_id
            or row.development_id
            or row.bound
        ):
            raise conflict("restore_evidence_changed")
        if (
            row.archived_at
            or row.deleted_at
            or row.expected
            != workspace_binding(row.canonical_root, row.root_identity, row.location_epoch)
        ):
            raise conflict("workspace_changed")
        roots[row.workspace] = ReviewedRoot(
            row.workspace,
            row.canonical_root,
            row.root_identity["device"],
            row.root_identity["inode"],
            row.location_epoch,
        )
    return tuple(roots[k] for k in sorted(roots))


async def verify_review_roots(
    database: Database,
    goal: str,
    decision: HyperRestoreDecision,
    version: int,
    verify: VerifyRoot | None,
) -> tuple[ReviewedRoot, ...]:
    async with database.engine.connect() as conn:
        await conn.exec_driver_sql("BEGIN")
        roots = await admission_roots(conn, goal, decision, version)
    for root in roots:
        if verify is None:
            raise conflict("workspace_changed")
        try:
            await verify(Path(root.path), {"device": root.device, "inode": root.inode})
        except (OSError, ValueError, ServiceError) as error:
            raise conflict("workspace_changed") from error
    return roots


async def record_admission(
    conn: AsyncConnection,
    goal: str,
    decision: HyperRestoreDecision,
    source: str,
    revision: int,
    version: int,
    epoch: str,
    now: str,
) -> None:
    await conn.execute(
        insert(transitions).values(
            id=new_id("hrestore"),
            objective_id=goal,
            scope_kind="objective",
            scope_id=goal,
            cause_ref=decision.restore_id,
            expected_version=version,
            input_revision=revision,
            database_epoch=epoch,
            action=RESUME,
            status="accepted",
            coordinator_binding_snapshot={
                "review_digest": decision.review_digest,
                "input_id": source,
                "input_digest": content_digest(decision.remaining_instruction),
            },
            created_at=now,
            updated_at=now,
        )
    )
    await conn.execute(
        update(transitions)
        .where(
            transitions.c.objective_id == goal,
            transitions.c.action == "coordinate_input",
            transitions.c.status == "held",
            transitions.c.input_revision < revision,
        )
        .values(status="superseded", reason="reviewed_remaining_work", updated_at=now)
    )
    await conn.execute(
        update(inputs)
        .where(
            inputs.c.objective_id == goal,
            inputs.c.delivery_state == "held",
            inputs.c.input_revision < revision,
        )
        .values(delivery_state="superseded")
    )
