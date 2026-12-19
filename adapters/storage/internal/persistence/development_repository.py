"""Admit goals, fence execution segments, and release only settled task reservations."""

from typing import Any, Literal

from sqlalchemy import and_, case, delete, insert, or_, select, update
from sqlalchemy.ext.asyncio import AsyncConnection

from zeekagent.adapters.storage.internal.persistence.agent_task_tables import agent_tasks
from zeekagent.adapters.storage.internal.persistence.development_tables import (
    development_executions,
    development_file_reservations,
    developments,
)
from zeekagent.adapters.storage.internal.persistence.file_ownership_tables import file_ownership
from zeekagent.adapters.storage.internal.persistence.operation_tables import operations
from zeekagent.adapters.storage.internal.persistence.process_tables import processes
from zeekagent.domain.agent_tasks import AgentTask, needs_task_acceptance
from zeekagent.domain.developments import (
    TASK_RELATION_CHOICE_THRESHOLD,
    Development,
    DevelopmentAdmission,
    DevelopmentRouting,
)
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.harness import HarnessPolicy
from zeekagent.domain.serialization import new_id, utc_now
from zeekagent.domain.verification_policy import (
    VerificationPolicy,
    VerificationPolicyTarget,
    VerificationStrategy,
)

TERMINAL = {"completed", "cancelled"}


def conflict(message: str, **details: Any) -> ServiceError:
    return ServiceError(ErrorCode.DEPENDENCY_CONFLICT, message, 409, details=details)


async def get_development(connection: AsyncConnection, identifier: str) -> Development:
    value = await connection.scalar(
        select(developments.c.snapshot_json).where(developments.c.id == identifier)
    )
    if value is None:
        raise ServiceError(ErrorCode.RESOURCE_NOT_FOUND, "Development task not found.", 404)
    return Development.model_validate(value)


async def list_developments(connection: AsyncConnection, session_id: str) -> list[Development]:
    values = await connection.scalars(
        select(developments.c.snapshot_json)
        .where(developments.c.session_id == session_id)
        .order_by(developments.c.id)
    )
    return sorted(
        (Development.model_validate(value) for value in values),
        key=lambda item: (item.updated_at, item.id),
        reverse=True,
    )


async def save(connection: AsyncConnection, previous: Development, **changes: Any) -> Development:
    current = previous.model_copy(
        update={**changes, "revision": previous.revision + 1, "updated_at": utc_now().isoformat()}
    )
    result = await connection.execute(
        update(developments)
        .where(developments.c.id == previous.id, developments.c.revision == previous.revision)
        .values(
            revision=current.revision,
            status=current.status,
            snapshot_json=current.model_dump(mode="json"),
        )
        .returning(developments.c.id)
    )
    if result.scalar_one_or_none() is None:
        raise conflict("The development changed during admission; retry the request.")
    return current


async def admit_development(
    connection: AsyncConnection,
    *,
    session_id: str,
    run_id: str,
    action: str = "auto",
    requested_id: str | None = None,
    text: str = "",
    routing: DevelopmentRouting | None = None,
    harness: HarnessPolicy | None = None,
    verification_strategy: VerificationStrategy | None = None,
    verification_policy_target: VerificationPolicyTarget | None = None,
) -> DevelopmentAdmission:
    existing = (
        (
            await connection.execute(
                select(development_executions).where(development_executions.c.run_id == run_id)
            )
        )
        .mappings()
        .first()
    )
    if existing:
        owner = await get_development(connection, existing["development_id"])
        if owner.session_id != session_id:
            raise conflict("An execution cannot change its frozen development assignment.")
        return DevelopmentAdmission(
            development_id=owner.id,
            execution_epoch=existing["epoch"],
            relation="continue",
            reason="Previously admitted execution",
        )
    selected: Development | None = None
    reason = "First development in this conversation"
    if action not in {"auto", "new", "continue"}:
        raise ServiceError(ErrorCode.INVALID_REQUEST, "Unknown development relation.", 422)
    if requested_id:
        selected = await get_development(connection, requested_id)
        if selected.session_id != session_id or action == "new":
            raise conflict("The requested development does not match this conversation.")
    elif action == "continue":
        raise ServiceError(ErrorCode.INVALID_REQUEST, "Select the development to continue.", 422)
    d = developments.c
    task_ids = select(d.id).where(d.session_id == session_id)
    recent_ids = task_ids.order_by(d.snapshot_json["updated_at"].as_string().desc(), d.id.desc())
    unfinished = list(await connection.scalars(recent_ids.where(d.status.not_in(TERMINAL))))
    if unfinished:
        if routing is not None and (
            routing.relation != "continue" or routing.development_id != unfinished[0]
        ):
            raise conflict(
                "The active goal changed while classifying this request; retry admission."
            )
        if len(unfinished) != 1 or action == "new" or (selected and selected.id != unfinished[0]):
            raise conflict(
                "Settle the unfinished development before starting independent work.",
                development_ids=unfinished,
            )
        selected = selected or await get_development(connection, unfinished[0])
        reason = "Continue the unfinished development"
    elif selected:
        reason = "Explicitly continue the selected development"
    elif action == "auto" and (routing is not None or await connection.scalar(task_ids.limit(1))):
        if routing is None:
            raise ServiceError(
                ErrorCode.DEPENDENCY_UNAVAILABLE,
                "The task relationship has not been determined. Retry sending your message.",
                503,
                retryable=True,
                details={"phase": "task_routing", "reason": "routing_missing"},
            )
        if routing.relation == "continue":
            snapshot = await connection.scalar(
                select(d.snapshot_json).where(
                    d.id == routing.development_id, d.session_id == session_id
                )
            )
            if snapshot is None:
                raise conflict("The task relation refers to an unavailable development.")
            selected = Development.model_validate(snapshot)
        elif routing.development_id is not None:
            raise conflict("New work cannot reuse a previous development identity.")
        if routing.confidence < TASK_RELATION_CHOICE_THRESHOLD:
            choices = list(await connection.scalars(recent_ids.limit(12)))
            raise conflict(
                "Choose whether this request continues a prior task or starts new work.",
                development_choice_required=True,
                development_ids=list(
                    dict.fromkeys(([selected.id] if selected is not None else []) + choices)
                )[:12],
                routing_confidence=routing.confidence,
                routing_reason=routing.reason,
            )
        reason = routing.reason
    relation: Literal["new", "continue"] = "continue" if selected else "new"
    if (
        verification_strategy
        and verification_policy_target
        and (selected is None or verification_policy_target.development_id != selected.id)
    ):
        raise conflict("The Goal selection belongs to another task; refresh and retry.")
    if selected is not None and verification_strategy is not None:
        if verification_policy_target is not None:
            from zeekagent.adapters.storage.internal.persistence.verification_policy import (
                change_policy,
            )

            selected = await change_policy(
                connection,
                selected.id,
                verification_strategy,
                verification_policy_target.expected_revision,
                "turn:" + run_id,
            )
        elif (
            selected.verification_policy is None
            or selected.verification_policy.strategy != verification_strategy
        ):
            raise conflict(
                "Use a versioned Goal selection to change the existing task's verification policy.",
                reason="goal_requires_versioned_control",
            )
    if selected is None:
        if harness is not None:
            harness.require_available()
        now = utc_now().isoformat()
        selected = Development(
            harness=harness,
            id=new_id("development"),
            session_id=session_id,
            goal=text[:32768],
            created_at=now,
            updated_at=now,
            verification_policy=VerificationPolicy(strategy=verification_strategy or "standard"),
        )
        await connection.execute(
            insert(developments).values(
                id=selected.id,
                session_id=session_id,
                status=selected.status,
                revision=selected.revision,
                snapshot_json=selected.model_dump(mode="json"),
            )
        )
    epoch = selected.execution_epoch + 1
    await save(
        connection,
        selected,
        execution_epoch=epoch,
        status="open" if selected.status in TERMINAL else selected.status,
        completed_at=None,
        baseline_refresh_required=selected.baseline_refresh_required or selected.status in TERMINAL,
    )
    await connection.execute(
        insert(development_executions).values(
            run_id=run_id, development_id=selected.id, epoch=epoch, status="queued"
        )
    )
    return DevelopmentAdmission(
        development_id=selected.id, execution_epoch=epoch, relation=relation, reason=reason
    )


async def require_execution(
    connection: AsyncConnection, development_id: str, run_id: str, execution_epoch: int
) -> None:
    # Read both sides of the permit at the same SQLite snapshot, including outside
    # a write transaction. A missing owner is distinct from a revoked execution.
    owner, execution = developments.c, development_executions.c
    query = (
        select(owner.snapshot_json, execution.run_id)
        .outerjoin(
            development_executions,
            and_(
                execution.development_id == owner.id,
                execution.run_id == run_id,
                execution.epoch == execution_epoch,
                execution.status == "active",
            ),
        )
        .where(owner.id == development_id)
    )
    row = (await connection.execute(query)).one_or_none()
    if row is None:
        raise ServiceError(ErrorCode.RESOURCE_NOT_FOUND, "Development task not found.", 404)
    current = Development.model_validate(row.snapshot_json)
    if row.run_id is None or current.active_run_id != run_id or current.status != "active":
        raise ServiceError(
            ErrorCode.PERMISSION_DENIED,
            "This development execution permit has been revoked or has not started.",
            403,
        )


async def activate_development_execution(
    connection: AsyncConnection, development_id: str, run_id: str, execution_epoch: int
) -> None:
    current = await get_development(connection, development_id)
    entry = (
        (
            await connection.execute(
                select(development_executions).where(
                    development_executions.c.run_id == run_id,
                    development_executions.c.development_id == development_id,
                )
            )
        )
        .mappings()
        .first()
    )
    if (
        entry is None
        or entry["epoch"] != execution_epoch
        or entry["status"] not in {"queued", "active"}
    ):
        raise conflict("The execution cannot be activated with this development permit.")
    if current.active_run_id not in {None, run_id}:
        raise conflict("Another execution still coordinates this development.")
    await save(connection, current, active_run_id=run_id, status="active")
    await connection.execute(
        update(development_executions)
        .where(development_executions.c.run_id == run_id)
        .values(status="active")
    )


async def require_settled(
    connection: AsyncConnection, development_id: str, *, include_pending_children: bool = False
) -> None:
    run_ids = select(development_executions.c.run_id).where(
        development_executions.c.development_id == development_id
    )
    task_runs = select(agent_tasks.c.run_id).where(agent_tasks.c.development_id == development_id)
    invocations = select(agent_tasks.c.snapshot_json["invocation_id"].as_string()).where(
        agent_tasks.c.development_id == development_id
    )
    child_states = ["running", "cancelling", "unknown"]
    if include_pending_children:
        child_states.extend(("queued", "blocked"))
    child = (
        select(agent_tasks.c.id)
        .where(
            agent_tasks.c.development_id == development_id,
            agent_tasks.c.snapshot_json["status"].as_string().in_(child_states),
        )
        .exists()
    )
    effects = [
        select(table.c.id)
        .where(
            or_(
                table.c.run_id.in_(run_ids),
                table.c.run_id.in_(task_runs),
                table.c.snapshot_json["invocation_id"].as_string().in_(invocations),
            ),
            table.c.status.in_(pending),
        )
        .exists()
        for table, pending in (
            (operations, ["running", "unknown"]),
            (processes, ["starting", "running", "stopping", "recovery_required"]),
        )
    ]
    lease = (
        select(file_ownership.c.task_id)
        .where(file_ownership.c.development_id == development_id, file_ownership.c.active.is_(True))
        .exists()
    )
    reason = await connection.scalar(
        select(case((child, "child"), (or_(*effects), "effect"), (lease, "lease")))
    )
    if reason == "child":
        raise conflict(
            "Reconcile active or unknown child executions before transferring execution.",
            recovery_required=True,
        )
    if reason == "effect":
        raise conflict(
            "Reconcile in-flight or unknown effects before transferring execution.",
            recovery_required=True,
        )
    if reason == "lease":
        raise conflict("Settle active developer file leases before transferring execution.")


async def finish_development(
    connection: AsyncConnection, development_id: str, run_id: str, *, succeeded: bool
) -> None:
    current = await get_development(connection, development_id)
    await connection.execute(
        update(development_executions)
        .where(
            development_executions.c.run_id == run_id,
            development_executions.c.development_id == development_id,
            development_executions.c.status != "superseded",
        )
        .values(status="settled")
    )
    if current.active_run_id not in {None, run_id}:
        return
    try:
        await require_settled(connection, development_id)
    except ServiceError:
        await save(connection, current, status="recovery_required", active_run_id=None)
        return
    children = await connection.scalars(
        select(agent_tasks.c.snapshot_json).where(agent_tasks.c.development_id == development_id)
    )
    pending = any(needs_task_acceptance(AgentTask.model_validate(item)) for item in children)
    queued = await connection.scalar(
        select(development_executions.c.run_id)
        .where(
            development_executions.c.development_id == development_id,
            development_executions.c.status == "queued",
        )
        .limit(1)
    )
    pipeline_complete = True
    if current.module_pipeline is not None:
        state = current.module_pipeline
        pipeline_complete = all(
            module.id in state.deliveries and state.deliveries[module.id].status == "accepted"
            for module in state.plan.modules
        ) and all(
            scope.id in state.checks
            and state.checks[scope.id].status == "passed"
            and set(scope.module_ids) <= state.checks[scope.id].module_versions.keys()
            and all(
                identifier in state.deliveries and state.deliveries[identifier].version == version
                for identifier, version in state.checks[scope.id].module_versions.items()
            )
            for scope in state.plan.scopes
            if scope.check.enabled and scope.check.required
        )
    complete = succeeded and not pending and queued is None and pipeline_complete
    await save(
        connection,
        current,
        active_run_id=None,
        status="completed" if complete else "paused",
        completed_at=utc_now().isoformat() if complete else None,
    )
    if complete:
        await connection.execute(
            delete(development_file_reservations).where(
                development_file_reservations.c.development_id == development_id
            )
        )


async def abandon_development(connection: AsyncConnection, development_id: str) -> Development:
    """Explicit abandonment retains history and releases only proven settled effects."""
    current = await get_development(connection, development_id)
    if current.status == "cancelled":
        return current
    pending = await connection.scalar(
        select(development_executions.c.run_id)
        .where(
            development_executions.c.development_id == development_id,
            development_executions.c.status.in_(["queued", "active"]),
        )
        .limit(1)
    )
    if pending is not None:
        raise conflict("Stop and settle accepted executions before abandoning the development.")
    await require_settled(connection, development_id)
    await connection.execute(
        delete(development_file_reservations).where(
            development_file_reservations.c.development_id == development_id
        )
    )
    return await save(
        connection,
        current,
        status="cancelled",
        active_run_id=None,
        completed_at=utc_now().isoformat(),
    )
