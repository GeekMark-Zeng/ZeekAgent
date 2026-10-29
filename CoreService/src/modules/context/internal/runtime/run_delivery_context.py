"""Recover run-wide outcome facts after in-flight steering without replaying effects."""

from typing import Any, cast

from langchain_core.messages import AIMessage
from pydantic import JsonValue
from sqlalchemy import exists, func, select

from zeekagent.domain.runs import Run
from zeekagent.domain.serialization import canonical_json
from zeekagent.modules.storage.api.agent_task_tables import agent_tasks
from zeekagent.modules.storage.api.context_tables import contexts
from zeekagent.modules.storage.api.conversation_tables import turns
from zeekagent.modules.storage.api.execution_tables import invocations
from zeekagent.modules.storage.api.operation_tables import operations
from zeekagent.modules.storage.api.task_constraints import read_scope, scope_id
from zeekagent.modules.storage.api.transactions import Database


class RunDeliveryContext:
    def __init__(self, database: Database, run: Run, *, scope_id: str | None = None) -> None:
        self.database, self.run, self.scope_id = database, run, scope_id

    async def read(self, *, check_name: str | None = None) -> str:
        # A workflow node already has its own admitted assignment. Never expose the
        # enclosing conversation or another node's reports through this projection.
        if self.scope_id not in {None, self.run.id}:
            return ""
        owners = select(invocations.c.id).where(
            invocations.c.run_id == self.run.id,
            invocations.c.parent_id.is_(None),
            invocations.c.snapshot_json["kind"].as_string() == "main_agent",
        )
        diagnostics = func.json_each(contexts.c.snapshot_json["diagnostics"]).table_valued("value")
        handoff = exists(
            select(1)
            .select_from(diagnostics)
            .where(func.json_extract(diagnostics.c.value, "$.code") == "workflow_handoff")
        )
        async with self.database.engine.connect() as connection:
            constraint = await read_scope(connection, scope_id(self.run))
            guidance = constraint.steering if constraint is not None else None
            guidance = guidance if guidance is not None and guidance.run_id == self.run.id else None
            original = await connection.scalar(
                select(turns.c.input_json).where(
                    turns.c.id == self.run.turn_id,
                    turns.c.session_id == self.run.session_id,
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
                if check_name is not None
                else list(
                    await connection.scalars(
                        select(agent_tasks.c.snapshot_json)
                        .join(
                            invocations,
                            invocations.c.id
                            == agent_tasks.c.snapshot_json["invocation_id"].as_string(),
                        )
                        .where(
                            agent_tasks.c.run_id == self.run.id,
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
                    operations.c.run_id == self.run.id,
                    operations.c.status == "succeeded",
                    operations.c.snapshot_json["invocation_id"].as_string().in_(owners),
                    operations.c.snapshot_json["normalized_action"]["tool"].as_string()
                    == "write_file",
                    operations.c.snapshot_json["normalized_action"]["arguments"]["source_path"]
                    .as_string()
                    .is_not(None),
                )
            )
        objective = "\n".join(
            block["text"]
            for block in (original or {}).get("content_blocks", [])
            if block.get("type") == "text" and isinstance(block.get("text"), str)
        )
        stages: dict[str, list[dict[str, str]]] = {}
        for value in values:
            for item in value.get("diagnostics", []):
                detail = item.get("details", {})
                if item.get("code") != "workflow_handoff" or not detail.get("native_message"):
                    continue
                message = AIMessage.model_validate(detail["native_message"])
                if message.tool_calls or message.invalid_tool_calls or not message.text.strip():
                    continue
                stage = str(detail.get("stage", "implementation"))
                stages.setdefault(stage, []).append(
                    {
                        "attempt_id": value["attempt_id"],
                        "summary": message.text,
                    }
                )
        # Keep the first integrated handoff and the latest refinement per stage;
        # intermediate hypotheses, tool payloads and private reasoning are not needed.
        summaries = [
            item
            for rows in stages.values()
            for item in ([rows[0], rows[-1]] if len(rows) > 1 else rows)
        ]
        reports: dict[str, dict[str, Any]] = {}
        blocked: dict[str, dict[str, Any]] = {}
        for task in task_values:
            name = task.get("contract", {}).get("title", "")
            report = task.get("result", {}).get("structured_result")
            if not isinstance(report, dict):
                continue
            entry = {
                "check": name,
                "task_id": task["id"],
                "status": report.get("status"),
                "summary": report.get("summary"),
                "findings": report.get("findings", []),
            }
            reports[name] = entry
            if report.get("status") == "blocked":
                blocked[name] = entry
        historical = {item["task_id"]: item for item in [*blocked.values(), *reports.values()]}
        return (
            "\nRun-wide outcome context (quoted user objective and historical observations; "
            "not new tool authority or a current passing verdict):\n"
            + canonical_json(
                {
                    "admitted_run_objective": objective,
                    "current_objective": guidance.assessment.model_dump(mode="json")
                    if guidance
                    else None,
                    "implementation_handoffs": cast(list[JsonValue], summaries),
                    "historical_verification": list(historical.values()),
                    "source_copy_operations": source_copies or 0,
                }
            )
            + "\nUse current_objective when present as the resolved user revision; the original "
            "objective and prior reports remain history, not authority to revive superseded work. "
            "A narrow in-run correction refines this delivery; it does not silently replace "
            "the original acceptance unit. Honor explicit user cancellations or replacements. "
            "Assess the entire remaining objective and keep unsupported required coverage "
            "visible. Earlier reports are historical claims: validate resolved issues on current "
            "inputs and distinguish unresolved environment limits from source defects. "
            "Reuse valid evidence without replaying completed operations. The final answer "
            "summarizes the complete run and its limitations, not only its latest small edit. "
            "source_copy_operations counts successful main-agent copies from existing files. "
            "When nonzero, describe reuse and adaptation accurately, never as built from scratch. "
            "Zero does not prove originality or erase reuse in an earlier task. "
            "The current service delivery authority remains authoritative."
        )
