"""Read run-wide delivery facts without exposing storage queries to context policy."""

from dataclasses import dataclass
from typing import Any

from sqlalchemy import exists, func, select

from zeekagent.domain.acceptance_outcomes import AssignedOutcome
from zeekagent.domain.runs import Run
from zeekagent.domain.task_constraints import TaskConstraintState
from zeekagent.modules.storage.internal.persistence.agent_task_tables import agent_tasks
from zeekagent.modules.storage.internal.persistence.context_tables import contexts
from zeekagent.modules.storage.internal.persistence.conversation_tables import turns
from zeekagent.modules.storage.internal.persistence.execution_tables import invocations
from zeekagent.modules.storage.internal.persistence.operation_tables import operations
from zeekagent.modules.storage.internal.persistence.task_constraints import read_scope, scope_id
from zeekagent.modules.storage.internal.persistence.transactions import Database


@dataclass(frozen=True)
class RunDeliveryFacts:
    constraint: TaskConstraintState | None
    original: dict[str, Any] | None
    contexts: list[dict[str, Any]]
    tasks: list[dict[str, Any]]
    source_copies: int


class RunDeliveryQueries:
    def __init__(self, database: Database) -> None:
        self._database = database

    async def assigned_outcomes(self, run: Run) -> list[AssignedOutcome]:
        if not run.execution_limit or not run.execution_limit.source_passages_verified:
            return []
        from zeekagent.modules.storage.internal.persistence.hyperagent import native_source_outcomes

        async with self._database.engine.connect() as connection:
            return await native_source_outcomes.native_source_outcomes(connection, run)

    async def read(
        self, run: Run, check_name: str | None, *, include_reports: bool = True
    ) -> RunDeliveryFacts:
        owners = select(invocations.c.id).where(
            invocations.c.run_id == run.id,
            invocations.c.parent_id.is_(None),
            invocations.c.snapshot_json["kind"].as_string() == "main_agent",
        )
        diagnostics = func.json_each(contexts.c.snapshot_json["diagnostics"]).table_valued("value")
        handoff = exists(
            select(1)
            .select_from(diagnostics)
            .where(func.json_extract(diagnostics.c.value, "$.code") == "workflow_handoff")
        )
        async with self._database.engine.connect() as connection:
            constraint = await read_scope(connection, scope_id(run))
            original = await connection.scalar(
                select(turns.c.input_json).where(
                    turns.c.id == run.turn_id,
                    turns.c.session_id == run.session_id,
                )
            )
            # A formal check already receives its handoff and complete previous
            # report through verification context. Repeating them here can overflow
            # the assignment contract without adding evidence or authority.
            values = (
                []
                if check_name is not None
                else list(
                    await connection.scalars(
                        select(contexts.c.snapshot_json)
                        .where(
                            contexts.c.invocation_id.in_(owners),
                            handoff,
                        )
                        .order_by(contexts.c.ordinal)
                    )
                )
            )
            task_values = (
                []
                if check_name is not None or not include_reports
                else list(
                    await connection.scalars(
                        select(agent_tasks.c.snapshot_json)
                        .join(
                            invocations,
                            invocations.c.id
                            == agent_tasks.c.snapshot_json["invocation_id"].as_string(),
                        )
                        .where(
                            agent_tasks.c.run_id == run.id,
                            invocations.c.parent_id.in_(owners),
                            agent_tasks.c.snapshot_json["managed_by"].as_string() == "verification",
                            agent_tasks.c.snapshot_json["status"].as_string() == "succeeded",
                        )
                        .order_by(invocations.c.ordinal)
                    )
                )
            )
            source_copies = await connection.scalar(
                select(func.count())
                .select_from(operations)
                .where(
                    operations.c.run_id == run.id,
                    operations.c.status == "succeeded",
                    operations.c.snapshot_json["invocation_id"].as_string().in_(owners),
                    operations.c.snapshot_json["normalized_action"]["tool"].as_string()
                    == "write_file",
                    operations.c.snapshot_json["normalized_action"]["arguments"]["source_path"]
                    .as_string()
                    .is_not(None),
                )
            )
        return RunDeliveryFacts(constraint, original, values, task_values, source_copies or 0)
