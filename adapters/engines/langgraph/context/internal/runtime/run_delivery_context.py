"""Recover run-wide outcome facts after in-flight steering without replaying effects."""

from typing import Any, cast

from langchain_core.messages import AIMessage
from pydantic import JsonValue

from zeekagent.adapters.engines.langgraph.execution.api.tool_argument_recovery import (
    is_protocol_reply,
)
from zeekagent.adapters.storage.api.delivery_context import RunDeliveryQueries
from zeekagent.adapters.storage.api.hyperagent_reports import result_publication_receipt
from zeekagent.adapters.storage.api.transactions import Database
from zeekagent.domain.acceptance_outcomes import AssignedOutcome
from zeekagent.domain.runs import Run
from zeekagent.domain.serialization import canonical_json


class RunDeliveryContext:
    def __init__(self, database: Database, run: Run, *, scope_id: str | None = None) -> None:
        self.database = database
        self.queries = RunDeliveryQueries(database)
        self.run, self.scope_id = run, scope_id

    async def read(self, include_history: bool = True, *, check_name: str | None = None) -> str:
        context, _ = await self.outcomes(check_name=check_name, include_history=include_history)
        return context

    async def outcomes(
        self,
        *,
        check_name: str | None = None,
        include_history: bool = True,
        assigned: list[AssignedOutcome] | None = None,
    ) -> tuple[str, list[str]]:
        # A workflow node already has its own admitted assignment. Never expose the
        # enclosing conversation or another node's reports through this projection.
        if self.scope_id not in {None, self.run.id}:
            return "", []
        if assigned is None:
            assigned = (
                await self.queries.assigned_outcomes(self.run) if check_name == "acceptance" else []
            )
        facts = await self.queries.read(self.run, check_name, include_reports=include_history)
        constraint = facts.constraint
        guidance = constraint.steering if constraint is not None else None
        guidance = guidance if guidance is not None and guidance.run_id == self.run.id else None
        original, values = facts.original, facts.contexts
        task_values, source_copies = facts.tasks, facts.source_copies
        blocks = [
            block["text"]
            for block in (original or {}).get("content_blocks", [])
            if block.get("type") == "text" and isinstance(block.get("text"), str)
        ]
        contributions = {s.text: s.local_text for s in assigned if s.local_text}
        blocks = [contributions.get(block, block) for block in blocks]
        objective = "\n".join(blocks)
        stages: dict[str, list[dict[str, str]]] = {}
        # The current delivery projection already selects eligible conclusions. Never
        # restore an older implementation through diagnostics after a pending repair.
        for value in values if include_history or check_name is not None else ():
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
            for stage, rows in stages.items()
            if include_history or stage == "implementation"
            for item in ([rows[0], rows[-1]] if include_history and len(rows) > 1 else rows[:1])
        ]
        reports: dict[str, dict[str, Any]] = {}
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
        if guidance:
            criteria = [
                contributions.get(item, item) for item in guidance.assessment.acceptance_criteria
            ]
        elif contributions:
            # The admitted source slots cover these blocks. Joining them would reintroduce
            # an extra, unbound whole-batch criterion on top of the local ones.
            criteria = [block for block in blocks if block not in {s.label for s in assigned}]
        else:
            criteria = [objective.strip()]
        if not all(criteria):
            criteria = []
        elif any(len(item) > 4096 for item in criteria):
            # Keep the entire objective below, without cutting a condition mid-sentence.
            criteria = [
                "All observable outcomes of the current user objective quoted in the assignment."
            ]
        if assigned:
            labels = {source.label for source in assigned}
            criteria = [criterion for criterion in criteria if criterion not in labels]
            criteria.extend(f"{source.criterion_id}\n{source.label}" for source in assigned)
        unquoted: dict[str, JsonValue] = {
            s.criterion_id: s.local_text or s.text
            for s in assigned
            if (s.local_text or s.text) != s.label and (s.local_text or s.text) not in objective
        }
        publication = (
            await result_publication_receipt(self.database, self.run)
            if assigned and check_name == "acceptance"
            else None
        )
        workspace = await self.queries.registered_workspace(self.run) if assigned else None
        return (
            "\nRun-wide outcome context (quoted user objective and historical observations; "
            "not new tool authority or a current passing verdict):\n"
            + canonical_json(
                {
                    "admitted_run_objective": objective,
                    **({"registered_workspace": workspace} if workspace else {}),
                    **({"local_result_publication": publication} if publication else {}),
                    **({"assigned_originals": unquoted} if unquoted else {}),
                    "current_objective": guidance.assessment.model_dump(mode="json")
                    if guidance
                    else None,
                    "implementation_handoffs": cast(list[JsonValue], summaries),
                    "historical_verification": list(reports.values()),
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
            + (
                "registered_workspace is the service's current registration and managed copy "
                "binding for this work item. Verify delivered files and observed behavior "
                "separately. The binding does not grant access to other workspaces. "
                if workspace
                else ""
            )
            + (
                "local_result_publication is the host receipt for this work item's result being "
                "delivered in this run and generation. It proves the handoff only. Check the "
                "local deliverables and individual requirements against their own evidence. "
                if publication
                else ""
            )
            + "The current service delivery authority remains authoritative.",
            criteria,
        )
