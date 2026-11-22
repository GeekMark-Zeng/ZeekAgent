"""Seal orphaned local attempts while preserving unknown effects and retained native state."""

from typing import Any, Literal

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.types import Interrupt
from sqlalchemy import select, update

from zeekagent.domain.errors import ServiceError
from zeekagent.domain.models import Diagnostic
from zeekagent.domain.runs import CheckpointRef
from zeekagent.modules.agent.api.application_agent_task_recovery import reconcile_interrupted_tasks
from zeekagent.modules.agent.api.runs import RunService
from zeekagent.modules.execution.api import workflow_questions as workflow_questions
from zeekagent.modules.execution.api.mcp_elicitation import publish_questions
from zeekagent.modules.execution.api.mcp_elicitation import question_id as mcp_question_id
from zeekagent.modules.execution.api.run_inputs import RunInputService
from zeekagent.modules.storage.api import conversation_tables as conversation_tables
from zeekagent.modules.storage.api import execution_tables as execution_tables
from zeekagent.modules.storage.api import run_tables as run_tables
from zeekagent.modules.storage.api.agent_task_recovery import AgentTaskRecoveryRepository
from zeekagent.modules.storage.api.approval_tables import approvals
from zeekagent.modules.storage.api.continuation_tables import run_continuations
from zeekagent.modules.storage.api.execution import ExecutionJournal
from zeekagent.modules.storage.api.execution_repository import execution_event, get_invocation
from zeekagent.modules.storage.api.history import HistoryService
from zeekagent.modules.storage.api.history_queries import latest_message
from zeekagent.modules.storage.api.operation_tables import operations
from zeekagent.modules.storage.api.restore_guard import pending_restored_runs
from zeekagent.modules.storage.api.run_repository import (
    run_event,
    run_record,
    run_row,
    save_run,
    transition,
)


class ExecutionRecovery:
    def __init__(self, runs: RunService, saver: BaseCheckpointSaver[Any] | None) -> None:
        self.runs, self.saver, self.database = runs, saver, runs.database
        self.journal = ExecutionJournal(self.database)

    async def seal_interrupted(self) -> None:
        # Finish the previous service's orphaned writers before allowing any new workers.
        async with self.database.engine.connect() as connection:
            attempts = list(
                (
                    await connection.scalars(
                        select(execution_tables.attempts.c.id).where(
                            execution_tables.attempts.c.status == "running"
                        )
                    )
                ).all()
            )
        diagnostic = Diagnostic(
            code="worker_interrupted",
            severity="error",
            message="The previous worker exited without a confirmed attempt result.",
        )
        for identifier in attempts:
            await self.journal.finish_attempt(identifier, "failed", error=diagnostic)
        async with self.database.transaction() as transaction:
            identifiers = list(
                (
                    await transaction.connection.scalars(
                        select(conversation_tables.messages.c.id).where(
                            conversation_tables.messages.c.status == "streaming"
                        )
                    )
                ).all()
            )
            for identifier in identifiers:
                message = await latest_message(transaction.connection, identifier)
                if message.invocation_id is None:
                    continue
                invocation = await get_invocation(transaction.connection, message.invocation_id)
                run = run_record(await run_row(transaction.connection, invocation.run_id))
                await HistoryService(self.database).update_message(
                    transaction,
                    identifier,
                    message.content_blocks,
                    "superseded" if invocation.generation != run.generation else "failed",
                )
                await execution_event(
                    transaction,
                    run,
                    invocation,
                    "message.failed",
                    {
                        "message_id": identifier,
                        "error": diagnostic.model_dump(mode="json"),
                        "effective_attempt_id": None,
                    },
                    message.attempt_id,
                )
            await transaction.connection.execute(
                update(run_continuations)
                .where(
                    run_continuations.c.status == "claimed",
                )
                .values(status="consumed")
            )
        async with self.database.engine.connect() as connection:
            invocation_ids = list(
                (
                    await connection.scalars(
                        select(execution_tables.invocations.c.id).where(
                            execution_tables.invocations.c.status == "running"
                        )
                    )
                ).all()
            )
        for identifier in invocation_ids:
            await self.journal.finish_invocation(
                identifier, "failed", "The worker was interrupted."
            )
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
        async with self.database.engine.connect() as connection:
            unknown_effect = await connection.scalar(
                select(operations.c.id)
                .where(
                    operations.c.run_id == current.id,
                    operations.c.status.in_(["running", "unknown"]),
                )
                .limit(1)
            )
        if unknown_effect is not None:
            return
        try:
            await publish_questions(
                RunInputService(self.database),
                current,
                (
                    item
                    for _, channel, payload in saved.pending_writes or []
                    if channel == "__interrupt__"
                    for item in payload
                    if isinstance(item, Interrupt)
                ),
                recovery=True,
            )
            await workflow_questions.publish_questions(
                RunInputService(self.database),
                current,
                (
                    item
                    for _, channel, payload in saved.pending_writes or []
                    if channel == "__interrupt__"
                    for item in payload
                    if isinstance(item, Interrupt)
                ),
                recovery=True,
            )
        except (ServiceError, ValueError, TypeError, KeyError, RecursionError):
            return
        async with self.database.transaction() as transaction:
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
            waiting: Literal["paused", "waiting_input", "waiting_approval"] = "paused"
            valid = True
            for _, channel, payload in saved.pending_writes or []:
                if channel != "__interrupt__":
                    continue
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
            row = await run_row(transaction.connection, current.id)
            if (
                valid
                and current.id not in restored_ids
                and row["status"] == "recovery_required"
                and row["generation"] == current.generation
                and row["version"] == current.version
            ):
                await transition(
                    transaction,
                    row,
                    waiting,
                    "The saved execution identity was verified after worker recovery.",
                )
