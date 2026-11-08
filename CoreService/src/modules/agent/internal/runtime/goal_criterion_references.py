"""Bind an independent follow-up's observations to its existing Goal requirements."""

import json
from typing import Annotated, Any

from pydantic import Field

from zeekagent.domain.agent_tasks import AgentTask
from zeekagent.domain.models import StrictModel
from zeekagent.domain.verification import VerificationReport
from zeekagent.modules.agent.internal.runtime.report_local_references import LocalReferences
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
    criterion_id: str = Field(
        description="Copy the short criterion reference from required, e.g. criterion:1. "
        "It is resolved only within this review; do not invent or edit identifiers."
    )
    item_index: Annotated[int, Field(strict=True, ge=0, le=63)] | None = Field(
        description="Existing item whose evidence demonstrates the entire original requirement. "
        "Use null when no such observation exists; the requirement stays unverified."
    )
    evidence_quote: Annotated[str, Field(min_length=1, max_length=4096)] | None = Field(
        default=None,
        description="To share an already attributed observation, quote the part of its evidence "
        "that demonstrates this entire original requirement. Never infer coverage from its title.",
    )


class GoalCriterionPatch(StrictModel):
    bindings: Annotated[list[CriterionBinding], Field(max_length=64)]


class GoalCriterionGuard:
    def __init__(self, required: dict[str, str]) -> None:
        self.required = required
        self.references = LocalReferences("criterion", required)
        self.original: VerificationReport | None = None
        self.missing: dict[str, str] = {}

    def check(self, report: VerificationReport) -> VerificationReport:
        if not self.required:
            return report
        by_name = {" ".join(text.casefold().split()): key for key, text in self.required.items()}
        items = []
        covered = set()
        for item in report.acceptance_items:
            reference = self.references.resolve(item.requirement)
            key = (
                reference
                if reference in self.required
                else by_name.get(" ".join(item.requirement.casefold().split()))
            )
            if item.requirement.startswith("criterion:") and (
                not key or item.criterion_id not in {None, key}
            ):
                raise ValueError(
                    "A requirement reference must identify its original service-issued criterion."
                )
            if key and item.criterion_id in {None, key}:
                item = item.model_copy(
                    update={"criterion_id": key, "requirement": self.required[key]}
                )
                covered.add(key)
            items.append(item)
        result = report.model_copy(update={"acceptance_items": items})
        self.missing = {key: value for key, value in self.required.items() if key not in covered}
        if self.missing and (
            report.status == "passed"
            or any(item.criterion_id is None and not item.obligation_id for item in items)
        ):
            self.original = result
            raise ValueError(
                "Identify which retained Goal requirements the current observations cover."
            )
        return result

    def context(self) -> dict[str, Any]:
        assert self.original is not None
        return {
            "required": {self.references.short(key): text for key, text in self.missing.items()},
            "references": self.references.references,
            "observed_items": [
                {"item_index": i, **item.model_dump(mode="json")}
                for i, item in enumerate(self.original.acceptance_items)
                if item.obligation_id is None
            ],
        }

    def patch(self, value: Any) -> VerificationReport:
        assert self.original is not None
        bindings = [
            binding.model_copy(
                update={"criterion_id": self.references.resolve(binding.criterion_id)}
            )
            for binding in GoalCriterionPatch.model_validate(value).bindings
        ]
        if len(bindings) != len(self.missing) or {b.criterion_id for b in bindings} != set(
            self.missing
        ):
            raise ValueError("Account for each missing service-issued criterion exactly once.")
        items = list(self.original.acceptance_items)
        unsupported = []
        for binding in bindings:
            index = binding.item_index
            if index is None:
                unsupported.append(self.missing[binding.criterion_id])
                continue
            if index >= len(self.original.acceptance_items) or items[index].obligation_id:
                raise ValueError("Choose an observed product item from the submitted report.")
            observed = items[index]
            shared = observed.criterion_id not in {None, binding.criterion_id}
            quote = (binding.evidence_quote or "").strip()
            if (shared or binding.evidence_quote is not None) and (
                not quote or quote not in observed.evidence
            ):
                raise ValueError(
                    "To share an observation, quote supporting text from its current evidence."
                )
            attributed = observed.model_copy(
                update={
                    "criterion_id": binding.criterion_id,
                    "requirement": self.missing[binding.criterion_id],
                }
            )
            if shared:
                items.append(attributed)
            else:
                items[index] = attributed
        result = self.original.model_dump(mode="json")
        result["acceptance_items"] = [item.model_dump(mode="json") for item in items]
        if unsupported and result["status"] == "passed":
            result.update(
                status="blocked",
                user_answer=None,
                summary=("Current evidence does not cover: " + " | ".join(unsupported))[:32768],
            )
        return VerificationReport.model_validate(result)
