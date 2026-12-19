"""Use one durable task execution channel for immediate and deferred specialists."""

from zeekagent.adapters.storage.api.agent_task_repository import AgentTaskRepository
from zeekagent.domain.agent_tasks import AgentTask
from zeekagent.domain.errors import ErrorCode, ServiceError


async def existing_verification_task(
    repository: AgentTaskRepository, logical_key: str, run_id: str, generation: int
) -> AgentTask | None:
    """Only a service-owned check replay can retain its previously admitted contract."""
    if not logical_key.startswith("verify:"):
        return None
    existing = next(
        (
            task
            for task in await repository.list()
            if task.logical_key == logical_key and task.run_id == run_id
        ),
        None,
    )
    if existing is not None and (
        existing.managed_by != "verification"
        or existing.generation != generation
        or existing.contract.result_format != "verification"
        or existing.contract.writable_paths
        or existing.baseline_snapshot_id is None
    ):
        raise ServiceError(
            ErrorCode.IDEMPOTENCY_CONFLICT,
            "The saved verification identity has a different execution scope.",
            409,
        )
    return existing
