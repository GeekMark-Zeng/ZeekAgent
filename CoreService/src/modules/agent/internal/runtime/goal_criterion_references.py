"""Bind an independent follow-up's observations to its existing Goal requirements."""

import json
from typing import Annotated, Any

from pydantic import Field

from zeekagent.domain.agent_tasks import AgentTask
from zeekagent.domain.models import StrictModel
from zeekagent.domain.verification import VerificationReport
from zeekagent.modules.agent.internal.runtime.verification_delta import parse_review_context
from zeekagent.modules.storage.api.artifacts import ArtifactService


async def retained_criteria(task: AgentTask | None, artifacts: ArtifactService) -> dict[str, str]:
    if not task or task.managed_by != "verification" or task.verification_strategy != "goal":
        return {}
    context = parse_review_context(task.contract.context)
    review = context.get("review", context)
    if not isinstance(review, dict) or review.get("review_mode") != "follow_up":
        return {}
    previous = review.get("previous_report")
    if previous is None and review.get("previous_report_available"):
        identifier = review.get("details_artifact_id")
        if not isinstance(identifier, str) or identifier not in task.contract.input_artifact_ids:
            return {}
        metadata = await artifacts.get(identifier)
        if (
            metadata.digest != review.get("details_digest")
            or metadata.origin.get("kind") != "context"
            or metadata.origin.get("run_id") != task.run_id
            or metadata.origin.get("purpose") != "tool_input"
        ):
            return {}
        _, data = await artifacts.content(identifier)
        previous = json.loads(data).get("previous_report")
    if previous is None:
        return {}
    reusable = {item.get("criterion_id") for item in review.get("unchanged_acceptance_items", [])}
    return {
        item.criterion_id: item.requirement
        for item in VerificationReport.model_validate(previous).acceptance_items
        if item.criterion_id and item.criterion_id not in reusable
    }


class CriterionBinding(StrictModel):
    criterion_id: str
    item_index: Annotated[int, Field(strict=True, ge=0, le=63)] | None = Field(
        description="Existing item whose evidence demonstrates the entire original requirement. "
        "Use null when no such observation exists; the requirement stays unverified."
    )


class GoalCriterionPatch(StrictModel):
    bindings: Annotated[list[CriterionBinding], Field(max_length=64)]


class GoalCriterionGuard:
    def __init__(self, required: dict[str, str]) -> None:
        self.required = required
        self.original: VerificationReport | None = None
        self.missing: dict[str, str] = {}

    def check(self, report: VerificationReport) -> VerificationReport:
        if not self.required or report.status != "passed":
            return report
        by_name = {" ".join(text.casefold().split()): key for key, text in self.required.items()}
        items = []
        covered = set()
        for item in report.acceptance_items:
            key = by_name.get(" ".join(item.requirement.casefold().split()))
            if key and item.criterion_id in {None, key}:
                item = item.model_copy(
                    update={"criterion_id": key, "requirement": self.required[key]}
                )
                covered.add(key)
            items.append(item)
        result = report.model_copy(update={"acceptance_items": items})
        self.missing = {key: value for key, value in self.required.items() if key not in covered}
        if self.missing:
            self.original = result
            raise ValueError(
                "The passing report does not identify every retained Goal requirement."
            )
        return result

    def context(self) -> dict[str, Any]:
        assert self.original is not None
        return {
            "required": self.missing,
            "observed_items": [
                {"item_index": i, "requirement": item.requirement, "evidence": item.evidence}
                for i, item in enumerate(self.original.acceptance_items)
                if (item.criterion_id is None or item.criterion_id in self.missing)
                and item.obligation_id is None
            ],
        }

    def patch(self, value: Any) -> VerificationReport:
        assert self.original is not None
        bindings = GoalCriterionPatch.model_validate(value).bindings
        if len(bindings) != len(self.missing) or {b.criterion_id for b in bindings} != set(
            self.missing
        ):
            raise ValueError("Account for each missing service-issued criterion exactly once.")
        items = list(self.original.acceptance_items)
        unsupported = []
        for binding in bindings:
            index = binding.item_index
            if index is None:
                unsupported.append(binding.criterion_id)
                continue
            if (
                index >= len(items)
                or items[index].criterion_id not in {None, binding.criterion_id}
                or items[index].obligation_id
            ):
                raise ValueError(
                    "A criterion may bind only to a distinct, previously unassigned observation."
                )
            items[index] = items[index].model_copy(
                update={
                    "criterion_id": binding.criterion_id,
                    "requirement": self.missing[binding.criterion_id],
                }
            )
        if unsupported:
            return self.original.model_copy(
                update={
                    "status": "blocked",
                    "user_answer": None,
                    "summary": "Current evidence does not cover all retained Goal requirements. "
                    + " ".join(unsupported),
                    "acceptance_items": items,
                }
            )
        return self.original.model_copy(update={"acceptance_items": items})
