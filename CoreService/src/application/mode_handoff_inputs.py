"""Carry unresolved questions and exact reviews without granting new authority."""

from typing import Any

from sqlalchemy import insert, select, update
from sqlalchemy.ext.asyncio import AsyncConnection

from zeekagent.domain.approvals import Approval
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.operations import Operation
from zeekagent.domain.runs import Run, RunInput
from zeekagent.domain.serialization import new_id, utc_now
from zeekagent.persistence.approval_repository import approval_event, finish_approval
from zeekagent.persistence.approval_tables import approvals
from zeekagent.persistence.mode_handoff_input_tables import mode_handoff_intents
from zeekagent.persistence.operation_tables import operations
from zeekagent.persistence.run_tables import run_inputs, run_questions
from zeekagent.persistence.transactions import Transaction


async def transfer_pending(transaction: Transaction, source: Run, target: Run) -> dict[str, Any]:
    if (
        source.id == target.id
        or source.session_id != target.session_id
        or source.development_id != target.development_id
    ):
        raise ServiceError(
            ErrorCode.DEPENDENCY_CONFLICT,
            "Pending decisions must stay in the same task conversation.",
            409,
        )
    connection = transaction.connection
    now = utc_now()
    questions = list(
        (
            await connection.execute(
                select(run_questions).where(
                    run_questions.c.run_id == source.id,
                    run_questions.c.status.in_(["pending", "answer_received"]),
                )
            )
        ).mappings()
    )
    inputs = [
        RunInput.model_validate(value)
        for value in await connection.scalars(
            select(run_inputs.c.snapshot_json)
            .where(run_inputs.c.run_id == source.id, run_inputs.c.status == "pending")
            .order_by(run_inputs.c.created_at, run_inputs.c.id)
        )
    ]
    for question in questions:
        if question["generation"] != source.generation:
            raise ServiceError(
                ErrorCode.RUN_GENERATION_CONFLICT,
                "A pending question belongs to an obsolete execution.",
                409,
            )
        await connection.execute(
            update(run_questions)
            .where(run_questions.c.id == question["id"])
            .values(
                run_id=target.id,
                generation=target.generation,
                version=question["version"] + 1,
                updated_at=now.isoformat(),
            )
        )
    for item in inputs:
        if item.expected_generation != source.generation:
            raise ServiceError(
                ErrorCode.RUN_GENERATION_CONFLICT,
                "A pending answer belongs to an obsolete execution.",
                409,
            )
        moved = item.model_copy(
            update={
                "run_id": target.id,
                "expected_generation": target.generation,
                "version": item.version + 1,
                "updated_at": now,
            }
        )
        await connection.execute(
            update(run_inputs)
            .where(run_inputs.c.id == item.id)
            .values(
                run_id=target.id,
                expected_generation=target.generation,
                version=moved.version,
                updated_at=now.isoformat(),
                snapshot_json=moved.model_dump(mode="json"),
            )
        )
    values = list(
        (
            await connection.execute(
                select(approvals.c.snapshot_json, approvals.c.decision_json)
                .where(approvals.c.run_id == source.id)
                .order_by(approvals.c.request_version.desc())
            )
        ).mappings()
    )
    pending_approval_ids: list[str] = []
    intents: list[dict[str, Any]] = []
    seen: set[str] = set()
    for value in values:
        decision = value["decision_json"]
        review = Approval.model_validate(value["snapshot_json"])
        if review.operation_id in seen:
            continue
        seen.add(review.operation_id)
        operation_value = await connection.scalar(
            select(operations.c.snapshot_json).where(
                operations.c.id == review.operation_id,
            )
        )
        original = Operation.model_validate(operation_value)
        if original.status in {"succeeded", "failed"}:
            continue
        if review.status == "superseded" and not decision:
            continue
        if original.generation != source.generation and review.status != "pending":
            continue
        if (original.run_id, original.generation, original.status, original.action_digest) != (
            source.id,
            source.generation,
            "not_started",
            review.action_digest,
        ):
            raise ServiceError(
                ErrorCode.OPERATION_RESULT_UNKNOWN,
                "Only an unstarted, unchanged reviewed effect can transfer.",
                409,
            )
        copied = original.model_copy(
            update={
                "id": new_id("operation"),
                "run_id": target.id,
                "generation": target.generation,
                "invocation_id": None,
                "version": 1,
                "created_at": now,
                "updated_at": now,
                "edited_from_approval_id": None,
            }
        )
        clone = review.model_copy(
            update={
                "id": new_id("approval"),
                "operation_id": copied.id,
                "run_id": target.id,
                "generation": target.generation,
                "version": 1,
                "request_version": 1,
                "interrupt_ref": None,
                "created_at": now,
                "updated_at": now,
                "edited_from_approval_id": None,
            }
        )
        await connection.execute(
            insert(operations).values(
                id=copied.id,
                version=1,
                owner_key="run:" + target.id,
                logical_key="handoff:" + original.id,
                run_id=target.id,
                job_id=None,
                status="not_started",
                snapshot_json=copied.model_dump(mode="json"),
            )
        )
        await connection.execute(
            insert(approvals).values(
                id=clone.id,
                version=1,
                operation_id=copied.id,
                request_version=1,
                run_id=target.id,
                job_id=None,
                status=clone.status,
                snapshot_json=clone.model_dump(mode="json"),
                decision_json=decision,
            )
        )
        await connection.execute(
            insert(mode_handoff_intents).values(
                operation_id=copied.id,
                source_operation_id=original.id,
                source_approval_id=review.id,
                approval_id=clone.id,
                source_run_id=source.id,
                target_run_id=target.id,
                action_digest=original.action_digest,
            )
        )
        if review.status == "pending":
            await finish_approval(transaction, review, "superseded")
        await approval_event(transaction, clone)
        if clone.status == "pending":
            pending_approval_ids.append(clone.id)
        intents.append(
            {
                "source_operation_id": original.id,
                "source_approval_id": review.id,
                "approval_id": clone.id,
                "operation_id": copied.id,
                "action_digest": original.action_digest,
                "action": original.normalized_action,
                "target": original.target,
                "tool": review.editable_tool_name,
                "arguments": review.editable_args,
                "status": clone.status,
                "decision": decision,
            }
        )
    return {
        "pending_question_ids": [row["id"] for row in questions if row["status"] == "pending"],
        "pending_input_ids": [item.id for item in inputs],
        "pending_approval_ids": pending_approval_ids,
        "pending_intents": intents,
        "transferred_questions": [
            {
                "question_id": row["id"],
                "source_run_id": source.id,
                "prompt": row["prompt"],
                "input_schema": row["input_schema"],
                "reason": row["reason"],
            }
            for row in questions
        ],
    }


async def pending_ready(connection: AsyncConnection, target_run_id: str) -> bool:
    pending = await connection.scalar(
        select(run_questions.c.id)
        .where(
            run_questions.c.run_id == target_run_id,
            run_questions.c.status == "pending",
        )
        .limit(1)
    )
    if pending is not None:
        return False
    reviews = await connection.scalars(
        select(approvals.c.snapshot_json).where(
            approvals.c.run_id == target_run_id,
            approvals.c.status == "pending",
        )
    )
    return all(
        (review := Approval.model_validate(value)).expires_at is not None
        and review.expires_at <= utc_now()
        for value in reviews
    )


async def pending_context(connection: AsyncConnection, target_run_id: str) -> dict[str, Any]:
    decisions = []
    rows = (
        await connection.execute(
            select(mode_handoff_intents).where(
                mode_handoff_intents.c.target_run_id == target_run_id,
            )
        )
    ).mappings()
    for row in rows:
        value = (
            await connection.execute(
                select(approvals.c.snapshot_json, approvals.c.decision_json).where(
                    approvals.c.id == row["approval_id"]
                )
            )
        ).one()
        review = Approval.model_validate(value.snapshot_json)
        decisions.append(
            {
                "source_approval_id": row["source_approval_id"],
                "approval_id": review.id,
                "status": review.status,
                "action_digest": review.action_digest,
                "action": review.normalized_action,
                "target": review.target,
                "tool": review.editable_tool_name,
                "arguments": review.editable_args,
                "decision": value.decision_json,
            }
        )
    return {"approval_decisions": decisions}


async def bind_handoff_operation(
    transaction: Transaction,
    candidate: Operation,
    logical_key: str,
) -> Operation | None:
    if candidate.run_id is None:
        return None
    rows = list(
        (
            await transaction.connection.execute(
                select(mode_handoff_intents)
                .where(
                    mode_handoff_intents.c.target_run_id == candidate.run_id,
                    mode_handoff_intents.c.bound_key.is_(None),
                )
                .order_by(mode_handoff_intents.c.operation_id)
            )
        ).mappings()
    )
    for row in rows:
        value = await transaction.connection.scalar(
            select(operations.c.snapshot_json).where(
                operations.c.id == row["operation_id"],
            )
        )
        existing = Operation.model_validate(value)
        if existing.status != "not_started" or existing.generation != candidate.generation:
            continue
        if not same_reviewed_effect(existing, candidate):
            continue
        bound = existing.model_copy(
            update={
                "invocation_id": candidate.invocation_id,
                "version": existing.version + 1,
                "updated_at": utc_now(),
            }
        )
        await transaction.connection.execute(
            update(operations)
            .where(
                operations.c.id == bound.id,
                operations.c.version == existing.version,
            )
            .values(
                logical_key=logical_key,
                version=bound.version,
                snapshot_json=bound.model_dump(mode="json"),
            )
        )
        await transaction.connection.execute(
            update(mode_handoff_intents)
            .where(
                mode_handoff_intents.c.operation_id == bound.id,
            )
            .values(bound_key=logical_key)
        )
        return bound
    return None


def same_reviewed_effect(existing: Operation, candidate: Operation) -> bool:
    if existing.action_digest == candidate.action_digest:
        return True
    if (
        existing.normalized_action.get("tool") != "run_shell"
        or candidate.normalized_action.get("tool") != "run_shell"
        or existing.target != candidate.target
        or existing.execution_context != candidate.execution_context
    ):
        return False
    reservations = {"before_snapshot_id", "after_snapshot_id"}
    if any(
        not isinstance(action.get(key), str)
        for action in (existing.normalized_action, candidate.normalized_action)
        for key in reservations
    ):
        return False
    # Only fresh receipt reservations may differ. The caller recaptures the original
    # immutable before-snapshot; changed inputs fail before any command starts.
    return {
        key: value for key, value in existing.normalized_action.items() if key not in reservations
    } == {
        key: value for key, value in candidate.normalized_action.items() if key not in reservations
    }


async def resolved_handoff_review(
    connection: AsyncConnection,
    operation: Operation,
    approval: Approval,
    *,
    high_risk: bool,
    grant_scopes: tuple[str, ...],
) -> bool:
    value = await connection.scalar(
        select(mode_handoff_intents.c.operation_id).where(
            mode_handoff_intents.c.operation_id == operation.id,
            mode_handoff_intents.c.target_run_id == operation.run_id,
            mode_handoff_intents.c.approval_id == approval.id,
            mode_handoff_intents.c.action_digest == operation.action_digest,
            mode_handoff_intents.c.bound_key.is_not(None),
        )
    )
    if value is None:
        return False
    if (
        approval.action_digest != operation.action_digest
        or approval.generation != operation.generation
        or approval.run_id != operation.run_id
        or approval.high_risk != high_risk
        or approval.allowed_grant_scopes != ["none", *dict.fromkeys(grant_scopes)]
    ):
        raise ServiceError(
            ErrorCode.PERMISSION_DENIED,
            "The transferred review no longer matches the execution boundary.",
            403,
        )
    if approval.status != "approved":
        raise ServiceError(
            ErrorCode.PERMISSION_DENIED, "The transferred operation was not approved.", 403
        )
    return True


async def handoff_review_id(connection: AsyncConnection, operation: Operation) -> str | None:
    return await connection.scalar(
        select(mode_handoff_intents.c.approval_id).where(
            mode_handoff_intents.c.operation_id == operation.id,
            mode_handoff_intents.c.target_run_id == operation.run_id,
            mode_handoff_intents.c.action_digest == operation.action_digest,
            mode_handoff_intents.c.bound_key.is_not(None),
        )
    )
