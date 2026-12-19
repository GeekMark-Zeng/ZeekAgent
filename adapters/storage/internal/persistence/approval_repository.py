"""Transactional approval projections shared by owner lifecycle transitions."""

from datetime import datetime

from pydantic import JsonValue
from sqlalchemy import and_, func, or_, select, update
from sqlalchemy.sql import ColumnElement

from zeekagent.adapters.storage.internal.persistence.approval_tables import approvals
from zeekagent.adapters.storage.internal.persistence.run_tables import runs
from zeekagent.adapters.storage.internal.persistence.transactions import Transaction
from zeekagent.domain.approvals import Approval, ApprovalStatus
from zeekagent.domain.events import EventDraft
from zeekagent.domain.serialization import utc_now


def due_reviews(now: datetime) -> ColumnElement[bool]:
    deadline = approvals.c.snapshot_json["expires_at"].as_string()
    stamp = func.julianday(deadline)
    return and_(
        approvals.c.status == "pending",
        deadline.is_not(None),
        or_(stamp <= func.julianday(now.isoformat()), stamp.is_(None)),
    )


async def retain_continuation(tx: Transaction, approval: Approval, job_id: str) -> Approval:
    recorded = approval.model_copy(update={"continuation_job_id": job_id})
    await tx.connection.execute(
        update(approvals)
        .where(approvals.c.id == approval.id)
        .values(snapshot_json=recorded.model_dump(mode="json"))
    )
    return recorded


async def approval_event(transaction: Transaction, approval: Approval) -> None:
    owner = None
    if approval.run_id is not None:
        limit = runs.c.snapshot_json["execution_limit"]
        owner = (
            await transaction.connection.execute(
                select(
                    runs.c.session_id,
                    runs.c.turn_id,
                    runs.c.status,
                    limit["work_item_id"].as_string().label("task_id"),
                    limit["id"].as_string().label("limit_id"),
                ).where(runs.c.id == approval.run_id)
            )
        ).one_or_none()
    event = await transaction.append_event(
        EventDraft(
            type="approval.request" if approval.status == "pending" else "approval.resolved",
            run_id=approval.run_id,
            job_id=approval.job_id,
            generation=approval.generation,
            session_id=owner.session_id if owner else None,
            turn_id=owner.turn_id if owner else None,
            payload={
                "approval_id": approval.id,
                "request_version": approval.request_version,
                "operation_id": approval.operation_id,
                "action_digest": approval.action_digest,
                "status": approval.status,
            },
        )
    )
    if owner is not None and owner.task_id and owner.limit_id:
        from zeekagent.adapters.storage.internal.persistence.hyperagent.execution_events import (
            report_event,
        )

        await report_event(
            transaction,
            event,
            work_item_id=owner.task_id,
            limit_id=owner.limit_id,
            status=owner.status,
            version=approval.version,
            subject="approval",
            source_id=approval.id,
        )


async def finish_approval(
    transaction: Transaction,
    current: Approval,
    status: ApprovalStatus,
    decision: dict[str, JsonValue] | None = None,
) -> Approval:
    updated = current.model_copy(
        update={
            "status": status,
            "version": current.version + 1,
            "updated_at": utc_now(),
        }
    )
    await transaction.update_versioned(
        approvals,
        current.id,
        current.version,
        {
            "status": status,
            "snapshot_json": updated.model_dump(mode="json"),
            "decision_json": decision,
        },
    )
    await approval_event(transaction, updated)
    return updated


async def supersede_approvals(
    transaction: Transaction,
    *,
    run_id: str | None = None,
    job_id: str | None = None,
) -> None:
    if (run_id is None) == (job_id is None):
        raise ValueError("Select exactly one approval owner.")
    owner = approvals.c.run_id == run_id if run_id is not None else approvals.c.job_id == job_id
    values = (
        (
            await transaction.connection.execute(
                select(approvals.c.snapshot_json).where(owner, approvals.c.status == "pending")
            )
        )
        .scalars()
        .all()
    )
    for value in values:
        await finish_approval(transaction, Approval.model_validate(value), "superseded")


def approval_query(
    run_id: str | None = None,
    job_id: str | None = None,
    status: ApprovalStatus | None = None,
) -> dict[str, JsonValue]:
    return {"resource": "approvals", "run_id": run_id, "job_id": job_id, "status": status}


async def read_approvals(
    transaction: Transaction,
    run_id: str | None = None,
    job_id: str | None = None,
    status: ApprovalStatus | None = None,
) -> list[dict[str, JsonValue]]:
    query = select(approvals.c.snapshot_json).order_by(approvals.c.id)
    for column, value in (
        (approvals.c.run_id, run_id),
        (approvals.c.job_id, job_id),
        (approvals.c.status, status),
    ):
        if value is not None:
            query = query.where(column == value)
    return list((await transaction.connection.execute(query)).scalars())
