"""Recover run-wide outcome facts after in-flight steering without replaying effects."""

from typing import Any, cast

from langchain_core.messages import AIMessage
from pydantic import JsonValue

from zeekagent.domain.runs import Run
from zeekagent.domain.serialization import canonical_json
from zeekagent.modules.execution.api.tool_argument_recovery import is_protocol_reply
from zeekagent.modules.storage.api.delivery_context import RunDeliveryQueries
from zeekagent.modules.storage.api.transactions import Database


class RunDeliveryContext:
    def __init__(self, database: Database, run: Run, *, scope_id: str | None = None) -> None:
        self.queries = RunDeliveryQueries(database)
        self.run, self.scope_id = run, scope_id

    async def read(self, *, check_name: str | None = None) -> str:
        context, _ = await self.outcomes(check_name=check_name)
        return context

    async def outcomes(self, *, check_name: str | None = None) -> tuple[str, list[str]]:
        # A workflow node already has its own admitted assignment. Never expose the
        # enclosing conversation or another node's reports through this projection.
        if self.scope_id not in {None, self.run.id}:
            return "", []
        facts = await self.queries.read(self.run, check_name)
        constraint = facts.constraint
        guidance = constraint.steering if constraint is not None else None
        guidance = guidance if guidance is not None and guidance.run_id == self.run.id else None
        original, values = facts.original, facts.contexts
        task_values, source_copies = facts.tasks, facts.source_copies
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
                if (
                    message.tool_calls
                    or message.invalid_tool_calls
                    or not message.text.strip()
                    or is_protocol_reply(message)
                ):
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
        criteria = guidance.assessment.acceptance_criteria if guidance else [objective.strip()]
        if not all(criteria):
            criteria = []
        elif any(len(item) > 4096 for item in criteria):
            # Keep the entire objective below, without cutting a condition mid-sentence.
            criteria = [
                "All observable outcomes of the current user objective quoted in the assignment."
            ]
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
            "The current service delivery authority remains authoritative.",
            criteria,
        )
