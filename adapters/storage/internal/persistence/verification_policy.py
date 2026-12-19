"""Atomic independent-review admission uses the existing task and development ledger."""

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass

from sqlalchemy import case, func, select
from sqlalchemy.ext.asyncio import AsyncConnection

from zeekagent.adapters.storage.internal.persistence.agent_task_tables import agent_tasks
from zeekagent.adapters.storage.internal.persistence.development_repository import (
    get_development,
    save,
)
from zeekagent.adapters.storage.internal.persistence.development_tables import (
    development_executions,
)
from zeekagent.domain.agent_tasks import AgentTask
from zeekagent.domain.developments import Development
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.verification_policy import (
    STANDARD_REVIEW_LIMIT,
    VerificationPolicy,
    VerificationStrategy,
)


async def current_policy_execution(
    connection: AsyncConnection, development: Development, run_id: str
) -> bool:
    epoch = await connection.scalar(
        select(development_executions.c.epoch).where(
            development_executions.c.development_id == development.id,
            development_executions.c.run_id == run_id,
        )
    )
    return epoch == development.execution_epoch


def review_cost(task: AgentTask) -> int:
    if task.contract.purpose != "verification" or task.command_check is not None:
        return 0
    if task.execution_epoch > 0:
        return task.execution_epoch
    return int(task.status not in {"cancelled", "failed"})


async def review_usage(
    connection: AsyncConnection, development_id: str, *, exclude_task_id: str | None = None
) -> int:
    snapshot = agent_tasks.c.snapshot_json
    epoch = snapshot["execution_epoch"].as_integer()
    cost = case(
        (epoch > 0, epoch),
        (snapshot["status"].as_string().not_in(["cancelled", "failed"]), 1),
        else_=0,
    )
    query = select(func.coalesce(func.sum(cost), 0)).where(
        agent_tasks.c.development_id == development_id,
        snapshot["contract"]["purpose"].as_string() == "verification",
        snapshot["command_check"].as_string().is_(None),
    )
    if exclude_task_id is not None:
        query = query.where(agent_tasks.c.id != exclude_task_id)
    return int(await connection.scalar(query) or 0)


@dataclass(frozen=True)
class FinalReview:
    development: str
    run: str
    generation: int
    revision: int
    workspace: str
    snapshot: str
    digest: str
    check: str


_final: ContextVar[FinalReview | None] = ContextVar("fixed_final_review", default=None)


@contextmanager
def final_review_scope(grant: FinalReview) -> Iterator[None]:
    """Only the scheduler may reserve the fixed-input final check, never a task argument."""
    token = _final.set(grant)
    try:
        yield
    finally:
        _final.reset(token)


async def _final_allowed(
    connection: AsyncConnection,
    task: AgentTask,
    development: Development,
    previous: AgentTask | None,
) -> bool:
    from zeekagent.adapters.storage.internal.persistence.working_copy_tables import file_snapshots

    policy = development.verification_policy
    if (
        not policy
        or policy.strategy != "standard"
        or development.status in {"completed", "cancelled"}
        or not task.logical_key.startswith(f"verify:closing:{policy.revision}:sha256:")
        or task.managed_by != "verification"
        or task.contract.purpose != "verification"
        or task.contract.writable_paths
        or not task.contract.read_paths
        or not task.baseline_snapshot_id
        or task.command_check is not None
        or not await current_policy_execution(connection, development, task.run_id)
    ):
        return False
    if previous is not None:
        # A persisted reservation can start once, including after a scheduler restart.
        return (
            previous.status == "queued"
            and previous.execution_epoch == 0
            and task.status == "running"
            and task.execution_epoch == 1
            and previous.run_id == task.run_id
            and previous.generation == task.generation
            and previous.logical_key == task.logical_key
            and previous.contract == task.contract
            and previous.baseline_snapshot_id == task.baseline_snapshot_id
        )
    grant = _final.get()
    if grant is None or task.execution_epoch != 0 or task.status != "queued":
        return False
    if grant != FinalReview(
        task.development_id,
        task.run_id,
        task.generation,
        policy.revision,
        grant.workspace,
        task.baseline_snapshot_id,
        grant.digest,
        task.contract.title,
    ):
        return False
    from zeekagent.adapters.storage.internal.persistence.run_repository import run_record, run_row

    active = run_record(await run_row(connection, grant.run))
    if (
        active.generation != grant.generation
        or active.development_id != development.id
        or active.session_id != development.session_id
        or active.status != "running"
    ):
        return False
    recorded = await connection.scalar(
        select(file_snapshots.c.snapshot_json["manifest"]["digest"].as_string()).where(
            file_snapshots.c.id == grant.snapshot,
            file_snapshots.c.workspace_id == grant.workspace,
        )
    )
    if not recorded or recorded != grant.digest:
        return False
    a = agent_tasks.c
    data = a.snapshot_json
    prior = await connection.scalars(
        select(data).where(
            a.development_id == task.development_id,
            a.run_id == task.run_id,
            data["generation"].as_integer() == task.generation,
            data["managed_by"].as_string() == "verification",
            data["status"].as_string() == "succeeded",
            data["execution_epoch"].as_integer() == 1,
            data["verification_strategy"].as_string() == "standard",
            data["contract"]["purpose"].as_string() == "verification",
            data["contract"]["title"].as_string() == grant.check,
            data["command_check"].as_string().is_(None),
        )
    )
    # Two settled model reviews, not retries, user-created tasks or module reservations.
    invocations = set()
    for value in prior:
        reviewed = AgentTask.model_validate(value)
        if (
            reviewed.logical_key.startswith("verify:sha256:")
            and reviewed.invocation_id
            and reviewed.invocation_id == reviewed.result.get("invocation_id")
            and reviewed.result.get("structured_result")
            and not reviewed.contract.writable_paths
        ):
            invocations.add(reviewed.invocation_id)
    return len(invocations) == STANDARD_REVIEW_LIMIT


async def require_review_admission(
    connection: AsyncConnection, task: AgentTask, *, previous: AgentTask | None = None
) -> VerificationPolicy | None:
    cost = review_cost(task)
    if not cost:
        return None
    development = await get_development(connection, task.development_id)
    policy = development.verification_policy
    if policy is None or policy.strategy == "goal":
        return policy
    used = await review_usage(connection, task.development_id, exclude_task_id=task.id)
    final = task.logical_key.startswith("verify:closing:")
    if (
        final
        and used == STANDARD_REVIEW_LIMIT
        and cost == 1
        and await _final_allowed(connection, task, development, previous)
    ):
        return policy
    if final or used + cost > STANDARD_REVIEW_LIMIT:
        raise ServiceError(
            ErrorCode.DEPENDENCY_CONFLICT,
            "This task has used its two independent reviews. Preserve existing evidence and "
            "let the main agent verify the remaining fixes. Requirements needing fresh "
            "independent evidence must remain incomplete unless the user enables Goal.",
            409,
            details={
                "reason": "independent_review_limit",
                "development_id": task.development_id,
                "limit": STANDARD_REVIEW_LIMIT,
                "admissions_used": await review_usage(connection, task.development_id),
            },
        )
    return policy


async def change_policy(
    connection: AsyncConnection,
    development_id: str,
    strategy: VerificationStrategy,
    expected_revision: int,
    source_id: str,
) -> Development:
    previous = await get_development(connection, development_id)
    revision = previous.verification_policy.revision if previous.verification_policy else 0
    if revision != expected_revision:
        raise ServiceError(
            ErrorCode.VERSION_CONFLICT,
            "The verification policy changed; read its current revision before changing it.",
            412,
            details={"expected_revision": expected_revision, "current_revision": revision},
        )
    return await save(
        connection,
        previous,
        verification_policy=VerificationPolicy(
            strategy=strategy, revision=revision + 1, source_id=source_id
        ),
    )
