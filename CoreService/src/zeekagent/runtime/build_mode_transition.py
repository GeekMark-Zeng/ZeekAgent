"""Transfer settled UltraBuild assignments to the DeepBuild primary writer."""

from typing import TYPE_CHECKING, Any

from sqlalchemy import or_, select

from zeekagent.domain.agent_tasks import AgentTask
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.persistence.agent_task_repository import AgentTaskRepository
from zeekagent.persistence.agent_task_tables import agent_tasks
from zeekagent.persistence.file_ownership import records, temporary_main_execution
from zeekagent.persistence.operation_tables import operations
from zeekagent.persistence.process_tables import processes

if TYPE_CHECKING:
    from zeekagent.runtime.file_tools import FileToolMiddleware


async def enter_deepbuild(tools: "FileToolMiddleware") -> list[dict[str, Any]]:
    """Establish primary ownership before dispatching a new DeepBuild run."""
    configuration = tools.configuration
    if (
        configuration.collaboration_mode != "deepbuild"
        or configuration.development_id is None
        or tools.files is None
    ):
        return []
    development_id, root = configuration.development_id, tools.files.root
    repository = AgentTaskRepository(tools.journal.database, development_id)

    def uncertain() -> ServiceError:
        return ServiceError(
            ErrorCode.OPERATION_RESULT_UNKNOWN,
            "Settle and reconcile the prior development tasks before entering DeepBuild.",
            409,
            details={"recovery_required": True},
        )

    async with tools.file_lock:
        async with tools.journal.database.transaction() as transaction:
            connection = transaction.connection
            values = await connection.scalars(
                select(agent_tasks.c.snapshot_json).where(
                    agent_tasks.c.development_id == development_id,
                )
            )
            tasks = [AgentTask.model_validate(value) for value in values]
            ownership = await records(connection, development_id, root)
            tasks_by_id = {task.id: task for task in tasks}
            if any(
                task.status not in {"accepted", "succeeded", "blocked", "failed", "cancelled"}
                and not (task.status == "queued" and task.invocation_id is None)
                for task in tasks
            ) or any(row["active"] or row["task_id"] not in tasks_by_id for row in ownership):
                raise uncertain()
            invocation_ids = [task.invocation_id for task in tasks if task.invocation_id]
            prior_runs = list({task.run_id for task in tasks})
            if tasks:
                pending_operation = await connection.scalar(
                    select(operations.c.id)
                    .where(
                        or_(
                            operations.c.run_id.in_(prior_runs),
                            operations.c.snapshot_json["invocation_id"]
                            .as_string()
                            .in_(invocation_ids),
                        ),
                        operations.c.status.in_(["running", "unknown"]),
                    )
                    .limit(1)
                )
                pending_process = await connection.scalar(
                    select(processes.c.id)
                    .where(
                        or_(
                            processes.c.run_id.in_(prior_runs),
                            processes.c.snapshot_json["invocation_id"]
                            .as_string()
                            .in_(invocation_ids),
                        ),
                        processes.c.status.in_(
                            ["starting", "running", "stopping", "recovery_required"]
                        ),
                    )
                    .limit(1)
                )
                if pending_operation is not None or pending_process is not None:
                    raise uncertain()
            for task in tasks:
                owned = [row for row in ownership if row["task_id"] == task.id]
                if not owned or all(row["main_takeover"] for row in owned):
                    continue
                epochs = {row["epoch"] for row in owned}
                if len(epochs) != 1:
                    raise uncertain()
                await temporary_main_execution(
                    connection, development_id, task.id, root, enabled=True
                )
            await repository.temporary_execution(connection, tasks, enabled=True)
            return [
                {
                    "task_id": task.id,
                    "previous_status": task.status,
                    "task": task.contract.task,
                    "acceptance_criteria": task.contract.acceptance_criteria,
                    "writable_paths": task.contract.writable_paths,
                    "summary": task.result.get("summary", ""),
                }
                for task in tasks
                if not task.result.get("main_takeover")
            ]


async def enter_ultrabuild(tools: "FileToolMiddleware") -> list[dict[str, Any]]:
    """Return implementation to the original developer on a current, stable input."""
    from zeekagent.persistence.development_repository import require_settled
    from zeekagent.runtime.task_file_policy import rebase_development_baseline

    configuration = tools.configuration
    if (
        configuration.collaboration_mode != "ultrabuild"
        or not configuration.development_id
        or tools.files is None
    ):
        return []
    development_id = configuration.development_id
    repository = AgentTaskRepository(tools.journal.database, development_id)
    async with tools.file_lock:
        tasks = [task for task in await repository.list() if task.result.get("temporary_main")]
        if not tasks:
            return []
        async with tools.journal.database.transaction() as transaction:
            await require_settled(transaction.connection, development_id)
        baseline = await rebase_development_baseline(tools)
        async with tools.journal.database.transaction() as transaction:
            await require_settled(transaction.connection, development_id)
            for task in tasks:
                await temporary_main_execution(
                    transaction.connection, development_id, task.id, tools.files.root, enabled=False
                )
            await repository.temporary_execution(
                transaction.connection, tasks, enabled=False, baseline_snapshot_id=baseline
            )
        return [
            {
                "task_id": task.id,
                "task": task.contract.task,
                "writable_paths": task.contract.writable_paths,
                "baseline_snapshot_id": baseline,
            }
            for task in tasks
        ]
