"""Choose truthful interrupted child states without rescheduling previous effects."""

from typing import Literal

from zeekagent.adapters.storage.api.agent_task_recovery import AgentTaskRecoveryRepository


async def reconcile_interrupted_tasks(repository: AgentTaskRecoveryRepository) -> None:
    """Run under the service's exclusive startup lock, before any worker can start."""
    for task in await repository.interrupted():
        uncertain = await repository.uncertain_operation(task)
        status: Literal["unknown", "cancelled", "blocked"] = (
            "unknown" if uncertain else "cancelled" if task.status == "cancelling" else "blocked"
        )
        summary = (
            "Execution was interrupted. Reconcile the recorded effect before continuing."
            if uncertain
            else "Execution was interrupted. Progress is retained for explicit continuation."
        )
        await repository.settle(
            task,
            status,
            {
                **task.result,
                "summary": summary,
                "service_shutdown": True,
                **({"operation_id": uncertain} if uncertain else {}),
            },
        )
