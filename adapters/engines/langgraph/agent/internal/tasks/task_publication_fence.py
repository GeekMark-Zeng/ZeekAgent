"""Bind a persisted publication intent to the exact task decision that admitted it."""

from typing import TYPE_CHECKING, Any

from zeekagent.adapters.storage.api.agent_task_repository import AgentTaskRepository
from zeekagent.domain.agent_tasks import AgentTask
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.serialization import content_digest

if TYPE_CHECKING:
    from zeekagent.adapters.engines.langgraph.agent.internal.tools.file_tools import (
        FileToolMiddleware,
    )


def publication_decision(
    task: AgentTask, snapshot: dict[str, Any], revision: int | None, action: str | None
) -> dict[str, Any]:
    if revision is None:
        return {}
    return {
        "action": action,
        "revision": revision,
        "epoch": task.execution_epoch,
        "contract_digest": content_digest(task.contract.model_dump(mode="json")),
        "binding_digest": (task.execution_binding or {}).get("digest"),
        "delivery": snapshot,
    }


async def require_decision(
    tools: "FileToolMiddleware", task: AgentTask, intent: dict[str, Any]
) -> None:
    if not intent:
        return
    current = await AgentTaskRepository(tools.journal.database, task.development_id).get(task.id)
    if (
        current.revision != intent["revision"]
        or current.execution_epoch != intent["epoch"]
        or current.run_id != task.run_id
        or current.generation != task.generation
        or content_digest(current.contract.model_dump(mode="json")) != intent["contract_digest"]
        or (current.execution_binding or {}).get("digest") != intent["binding_digest"]
        or intent["action"] == "accept"
        and current.result.get("delivery") != intent["delivery"]
    ):
        raise ServiceError(
            ErrorCode.VERSION_CONFLICT,
            "The admitted task decision changed before publication. Completed file receipts "
            "are retained; read the current assignment before continuing remaining files.",
            409,
            details={"task_id": task.id, "revision": current.revision},
        )
    from zeekagent.adapters.engines.langgraph.agent.internal.planning.steering_tasks import (
        require_current_assignment,
    )

    async with tools.journal.database.engine.connect() as connection:
        await require_current_assignment(connection, current)
