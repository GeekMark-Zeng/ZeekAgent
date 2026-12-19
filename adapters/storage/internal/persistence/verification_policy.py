"""Atomic independent-review admission uses the existing task and development ledger."""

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


async def require_review_admission(
    connection: AsyncConnection, task: AgentTask
) -> VerificationPolicy | None:
    cost = review_cost(task)
    if not cost:
        return None
    development = await get_development(connection, task.development_id)
    policy = development.verification_policy
    if policy is None or policy.strategy == "goal":
        return policy
    used = await review_usage(connection, task.development_id, exclude_task_id=task.id)
    if used + cost > STANDARD_REVIEW_LIMIT:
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
