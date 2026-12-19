"""Read run-wide delivery facts without exposing storage queries to context policy."""

from dataclasses import dataclass
from typing import Any

from pydantic import JsonValue
from sqlalchemy import exists, func, select

from zeekagent.adapters.storage.internal.persistence.agent_task_tables import (
    agent_tasks,
    executing_run_id,
)
from zeekagent.adapters.storage.internal.persistence.context_tables import contexts
from zeekagent.adapters.storage.internal.persistence.conversation_tables import (
    sessions,
    turns,
    workspaces,
)
from zeekagent.adapters.storage.internal.persistence.execution_tables import invocations
from zeekagent.adapters.storage.internal.persistence.hyperagent.report_sources import (
    live_owner,
    registered_location,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.tables import (
    assignments,
    inputs,
    target_resolutions,
    work_items,
)
from zeekagent.adapters.storage.internal.persistence.operation_tables import operations
from zeekagent.adapters.storage.internal.persistence.run_tables import runs
from zeekagent.adapters.storage.internal.persistence.task_constraints import read_scope, scope_id
from zeekagent.adapters.storage.internal.persistence.transactions import Database
from zeekagent.adapters.storage.internal.persistence.working_copy_tables import working_copies
from zeekagent.domain.acceptance_outcomes import AssignedOutcome
from zeekagent.domain.runs import Run
from zeekagent.domain.task_constraints import TaskConstraintState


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
        from zeekagent.adapters.storage.internal.persistence.hyperagent import (
            native_source_outcomes,
        )

        async with self._database.engine.connect() as connection:
            return await native_source_outcomes.native_source_outcomes(connection, run)

    async def registered_workspace(self, run: Run) -> dict[str, JsonValue] | None:
        """Describe the currently admitted workspace and copy for this assignment alone."""
        limit = run.execution_limit
        if not limit or not limit.source_passages_verified:
            return None
        copy = working_copies.c
        a, w, t, h = assignments.c, work_items.c, target_resolutions.c, inputs.c
        # A live binding also exists on continuations. Only the initial, delivered
        # coordinator instruction can attest to dispatch in this execution.
        delivered = (
            select(h.id)
            .where(
                w.dispatch_state == "dispatched",
                a.input_revision == w.input_revision,
                a.mandate_revision == limit.mandate_revision,
                h.objective_id == w.objective_id,
                h.work_item_id == w.id,
                h.parent_input_id == t.source_input_id,
                h.client_request_id == a.dispatch_key,
                h.mandate_revision == a.mandate_revision,
                h.control_epoch == a.control_epoch,
                h.issuer_kind == "coordinator",
                h.issuer_ref == "hyperagent",
                h.delivery_state == "delivered",
            )
            .correlate(work_items, assignments, target_resolutions)
            .exists()
        )
        async with self._database.engine.connect() as connection:
            row = (
                (
                    await connection.execute(
                        live_owner()
                        .join(target_resolutions, registered_location())
                        .join(
                            working_copies,
                            (copy.id == sessions.c.working_copy_id)
                            & (copy.session_id == sessions.c.id)
                            & (copy.workspace_id == workspaces.c.id),
                        )
                        .with_only_columns(
                            work_items.c.id.label("work_item_id"),
                            workspaces.c.id.label("workspace_id"),
                            workspaces.c.display_name.label("name"),
                            workspaces.c.canonical_root.label("registered_root"),
                            copy.id.label("working_copy_id"),
                            copy.snapshot_json["root_path"].as_string().label("working_copy_root"),
                            delivered.label("delivered"),
                            t.basis,
                        )
                        .where(
                            runs.c.id == run.id,
                            runs.c.generation == run.generation,
                            work_items.c.session_id == run.session_id,
                            work_items.c.id == limit.work_item_id,
                            assignments.c.run_limit_ref == limit.id,
                            target_resolutions.c.state == "registered",
                            target_resolutions.c.workspace["root_path"].as_string()
                            == workspaces.c.canonical_root,
                            copy.status == "ready",
                        )
                    )
                )
                .mappings()
                .one_or_none()
            )
        if row is None:
            return None
        workspace = dict(row)
        basis = workspace.pop("basis")
        if workspace.pop("delivered"):
            receipt: dict[str, JsonValue] = {
                "work_item": "dispatched",
                "coordinator_instruction": "delivered",
                "generation": run.generation,
            }
            if basis in {"id", "path", "alias", "user_choice", "binding"}:
                receipt["destination"] = "new_session"
            elif basis in {"native_task", "native_run", "existing_session"}:
                receipt["destination"] = basis
            workspace["dispatch_receipt"] = receipt
        return workspace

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
                            executing_run_id == run.id,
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
