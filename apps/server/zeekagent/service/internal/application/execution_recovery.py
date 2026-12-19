"""Seal orphaned local attempts while preserving unknown effects and retained native state."""

from typing import Any, Literal

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.types import Interrupt
from sqlalchemy import select

from zeekagent.adapters.engines.langgraph.agent.api.runs import RunService
from zeekagent.adapters.engines.langgraph.execution.api import (
    workflow_questions as workflow_questions,
)
from zeekagent.adapters.engines.langgraph.execution.api.mcp_elicitation import publish_questions
from zeekagent.adapters.engines.langgraph.execution.api.mcp_elicitation import (
    question_id as mcp_question_id,
)
from zeekagent.adapters.engines.langgraph.execution.api.run_inputs import RunInputService
from zeekagent.adapters.engines.runtime.agent.api.application_agent_task_recovery import (
    reconcile_interrupted_tasks,
)
from zeekagent.adapters.storage.api import conversation_tables as conversation_tables
from zeekagent.adapters.storage.api import execution_tables as execution_tables
from zeekagent.adapters.storage.api import run_tables as run_tables
from zeekagent.adapters.storage.api.agent_task_recovery import AgentTaskRecoveryRepository
from zeekagent.adapters.storage.api.approval_tables import approvals
from zeekagent.adapters.storage.api.interrupted_executions import InterruptedExecutions
from zeekagent.adapters.storage.api.operation_tables import operations
from zeekagent.adapters.storage.api.restore_guard import pending_restored_runs
from zeekagent.adapters.storage.api.run_repository import (
    run_event,
    run_record,
    run_row,
    save_run,
    transition,
)
from zeekagent.domain.errors import ServiceError
from zeekagent.domain.runs import CheckpointRef


class ExecutionRecovery:
    def __init__(self, runs: RunService, saver: BaseCheckpointSaver[Any] | None) -> None:
        self.runs, self.saver, self.database = runs, saver, runs.database

    async def seal_interrupted(self) -> None:
        await InterruptedExecutions(self.database).seal_on_startup()
        await reconcile_interrupted_tasks(AgentTaskRecoveryRepository(self.database))

    async def reconcile(self) -> None:
        await self.seal_interrupted()
        if self.saver is None:
            return
        async with self.database.engine.connect() as connection:
            restored = await pending_restored_runs(connection)
            identifiers = list(
                await connection.scalars(
                    select(run_tables.runs.c.id).where(
                        run_tables.runs.c.status == "recovery_required"
                    )
                )
            )
        for identity in identifiers:
            await self.reconcile_run(identity, restored)

    async def reconcile_run(self, run_id: str, restored_ids: set[str]) -> None:
        if self.saver is None:
            return
        current = await self.runs.get(run_id)
        if current.status != "recovery_required":
            return
        try:
            saved = await self.saver.aget_tuple(
                {
                    "configurable": {
                        "thread_id": current.thread_id,
                        "checkpoint_ns": "",
                    }
                }
            )
        except Exception:
            async with self.database.transaction() as transaction:
                live = run_record(await run_row(transaction.connection, current.id))
                if (
                    live.version == current.version
                    and live.status == "recovery_required"
                    and live.checkpoint_sync != "mismatch"
                ):
                    current = await save_run(
                        transaction, current.model_copy(update={"checkpoint_sync": "mismatch"})
                    )
                    await run_event(
                        transaction,
                        current,
                        "recovery.required",
                        {
                            "operation_ids": [],
                            "available_actions": ["reconcile", "abort"],
                            "reason": "The retained checkpoint could not be read; "
                            "other runs remain available.",
                        },
                    )
            return
        if saved is None:
            return
        values = saved.checkpoint["channel_values"]
        step = saved.metadata.get("step")
        if (
            (values.get("run_id"), values.get("generation"), values.get("config_digest"))
            != (
                current.id,
                current.generation,
                current.config_digest,
            )
            or not isinstance(step, int)
            or step < 0
        ):
            return
        current = await self.runs.confirm_checkpoint(
            current.id,
            current.generation,
            CheckpointRef(
                thread_id=current.thread_id,
                checkpoint_ns="",
                checkpoint_id=saved.checkpoint["id"],
                graph_version=current.graph_version,
                config_digest=current.config_digest,
            ),
            step,
            expected_version=current.version,
        )
        async with self.database.transaction() as transaction:
            row = await run_row(transaction.connection, current.id)
            if (
                current.id in restored_ids
                or row["status"] != "recovery_required"
                or row["generation"] != current.generation
                or row["version"] != current.version
            ):
                return
            unknown = await transaction.connection.scalar(
                select(operations.c.id)
                .where(
                    operations.c.run_id == current.id,
                    operations.c.status.in_(["running", "unknown"]),
                )
                .limit(1)
            )
            if unknown is not None:
                return
            groups = [
                payload
                for _, channel, payload in saved.pending_writes or []
                if channel == "__interrupt__"
            ]
            if any(not isinstance(group, (tuple, list)) for group in groups):
                return
            interrupts = [item for group in groups for item in group if isinstance(item, Interrupt)]
            if interrupts:
                inputs = RunInputService(self.database)
                try:
                    async with transaction.connection.begin_nested():
                        await publish_questions(
                            inputs, current, interrupts, recovery=True, within=transaction
                        )
                        await workflow_questions.publish_questions(
                            inputs, current, interrupts, recovery=True, within=transaction
                        )
                except (ServiceError, ValueError, TypeError, KeyError, RecursionError):
                    return
            waiting: Literal["paused", "waiting_input", "waiting_approval"] = "paused"
            valid = True
            for payload in groups:
                for item in payload:
                    if not isinstance(item, Interrupt) or not isinstance(item.value, dict):
                        valid = False
                        continue
                    kind = item.value.get("kind")
                    is_mcp = item.value.get("type") == "mcp_elicitation"
                    is_workflow = item.value.get("type") in workflow_questions.KINDS
                    if kind == "question" or is_mcp or is_workflow:
                        exists = await transaction.connection.scalar(
                            select(run_tables.run_questions.c.id).where(
                                run_tables.run_questions.c.id
                                == (
                                    mcp_question_id(current.id, current.generation, item.id)
                                    if is_mcp
                                    else workflow_questions.question_id(
                                        current.id, current.generation, item.id
                                    )
                                    if is_workflow
                                    else item.value.get("question_id")
                                ),
                                run_tables.run_questions.c.run_id == current.id,
                                run_tables.run_questions.c.generation == current.generation,
                            )
                        )
                        if waiting != "waiting_approval":
                            waiting = "waiting_input"
                    elif kind == "approval":
                        exists = await transaction.connection.scalar(
                            select(approvals.c.id).where(
                                approvals.c.id == item.value.get("approval_id"),
                                approvals.c.run_id == current.id,
                                approvals.c.snapshot_json["generation"].as_integer()
                                == current.generation,
                            )
                        )
                        waiting = "waiting_approval"
                    else:
                        exists = None
                    valid = valid and exists is not None
            if valid:
                # This transaction may have advanced the Run version when publishing a question.
                row = await run_row(transaction.connection, current.id)
                await transition(
                    transaction,
                    row,
                    waiting,
                    "The saved execution identity was verified after worker recovery.",
                )
