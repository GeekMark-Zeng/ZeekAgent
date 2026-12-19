"""Bind an independent follow-up's observations to its existing Goal requirements."""

import json
import re
from collections import Counter
from dataclasses import dataclass, field
from typing import Annotated, Any

from pydantic import Field

from zeekagent.domain.acceptance_outcomes import VIEWPORT_SUFFIX
from zeekagent.domain.agent_tasks import AgentTask
from zeekagent.domain.models import StrictModel
from zeekagent.domain.verification import AcceptanceEvidence, VerificationReport
from zeekagent.modules.agent.internal.verification.assigned_observation_parts import (
    AssignedSourcePatch,
    ObservedPart,
    combine_observations,
    combine_source_map,
    exact_assignment,
    source_passages,
)
from zeekagent.modules.agent.internal.verification.coverage_identity import coverage_identities
from zeekagent.modules.agent.internal.verification.evidence_index import EvidenceIndex
from zeekagent.modules.agent.internal.verification.report_local_references import LocalReferences
from zeekagent.modules.agent.internal.verification.sim_observations import explicit_gap
from zeekagent.modules.agent.internal.verification.verification_delta import parse_review_context
from zeekagent.modules.storage.api.artifacts import ArtifactService


@dataclass
class RetainedCriteria:
    requirements: dict[str, str] = field(default_factory=dict)
    coverage: dict[str, str] = field(default_factory=dict)
    assigned: frozenset[str] = frozenset()
    coverage_labels: dict[str, str] = field(default_factory=dict)
    execution_minimums: dict[str, int] = field(default_factory=dict)


def presented_review_context(context: str, *, formal: bool) -> str:
    """Keep composition metadata in the contract, outside the model's local slot table."""
    metadata = ("assigned_original_ids", "issued_coverage", "execution_minimums", "review_refs")
    if not formal or not any(key in context for key in metadata):
        return context
    value = parse_review_context(context)
    if not any(key in value for key in metadata):
        return context
    refs = value.get("review_refs")
    entries = value.get("unchanged_acceptance_items")
    if isinstance(refs, list) and isinstance(entries, list) and len(refs) == len(entries):
        value["unchanged_acceptance_items"] = [
            {**item, "review_ref": key} if key else item
            for item, key in zip(entries, refs, strict=True)
        ]
    for key in metadata:
        value.pop(key, None)
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def presented_criterion(index: int, criterion: str, formal: bool) -> str:
    identifier, separator, wording = criterion.partition("\n")
    if formal and separator and re.fullmatch(r"criterion:[a-f0-9]{64}", identifier):
        # The current report schema publishes the one authoritative local reference table.
        return "Required: " + wording
    return f"criterion-{index}: {criterion}"


async def retained_requirements(
    task: AgentTask | None, artifacts: ArtifactService
) -> RetainedCriteria:
    if not task or task.managed_by != "verification":
        return RetainedCriteria()
    declared = {}
    for value in task.contract.acceptance_criteria:
        identifier, separator, requirement = value.partition("\n")
        if separator and re.fullmatch(r"criterion:[a-f0-9]{64}", identifier):
            declared[identifier] = requirement
    context = parse_review_context(task.contract.context)
    tagged = context.get("assigned_original_ids")
    assigned = (
        frozenset(value for value in tagged if isinstance(value, str) and value in declared)
        if isinstance(tagged, list)
        else frozenset()
    )
    issued = context.get("issued_coverage")
    labels = (
        {
            key: text
            for key, text in issued.items()
            if isinstance(text, str) and 0 < len(text) <= 2048
        }
        if isinstance(issued, dict)
        else {}
    )
    limits = context.get("execution_minimums")
    minimums = (
        {
            key: count
            for key, count in limits.items()
            if key in declared and type(count) is int and 1 <= count <= 32
        }
        if isinstance(limits, dict)
        else {}
    )
    initial = RetainedCriteria(
        declared, assigned=assigned, coverage_labels=labels, execution_minimums=minimums
    )
    if task.verification_strategy != "goal":
        return initial
    review = context.get("review", context)
    if not isinstance(review, dict) or review.get("review_mode") != "follow_up":
        return initial
    previous = review.get("previous_report")
    if previous is None and review.get("previous_report_available"):
        artifact_id = review.get("details_artifact_id")
        if not isinstance(artifact_id, str) or artifact_id not in task.contract.input_artifact_ids:
            return initial
        metadata = await artifacts.get(artifact_id)
        if (
            metadata.digest != review.get("details_digest")
            or metadata.origin.get("kind") != "context"
            or metadata.origin.get("run_id") != task.run_id
            or metadata.origin.get("purpose") != "tool_input"
        ):
            return initial
        _, data = await artifacts.content(artifact_id)
        previous = json.loads(data).get("previous_report")
    if previous is None:
        return initial
    reusable = {item.get("criterion_id") for item in review.get("unchanged_acceptance_items", [])}
    items = VerificationReport.model_validate(previous).acceptance_items
    required = {
        **{
            item.criterion_id: item.requirement
            for item in items
            if item.criterion_id and item.criterion_id not in reusable
        },
        **declared,
    }
    coverage = coverage_identities(item.model_dump(mode="json") for item in items)
    return RetainedCriteria(
        required,
        {key: value for key, value in coverage.items() if value in required},
        assigned,
        labels,
        minimums,
    )


class CriterionBinding(StrictModel):
    criterion_id: str = Field(
        description="Copy the short criterion reference from required, e.g. criterion:1. "
        "It is resolved only within this review; do not invent or edit identifiers."
    )
    item_index: Annotated[int, Field(strict=True, ge=0, le=63)] | None = Field(
        description="Existing item whose evidence demonstrates the entire original requirement. "
        "Use null when no single observation suffices. A composable original may use parts."
    )
    evidence_quote: Annotated[str, Field(min_length=1, max_length=4096)] | None = Field(
        default=None,
        description="Optional exact excerpt from the selected observation. Prefer evidence_ref "
        "to cite its complete existing evidence without recopying it. Never write a new claim.",
    )
    evidence_ref: Annotated[str, Field(pattern=r"^observation:[1-9][0-9]*$")] | None = Field(
        default=None,
        description="Copy this selected item's observation_ref when its entire existing evidence "
        "demonstrates the full original requirement. The service retains that exact evidence, "
        "verdict, dependencies and receipts. It cannot refer to another item or create evidence.",
    )
    parts: Annotated[list[ObservedPart], Field(max_length=64)] = Field(
        default_factory=list,
        description="Only for composable originals: quote consecutive source parts covering the "
        "entire original, including punctuation. Bind each to an exact excerpt in this review.",
    )


class GoalCriterionPatch(StrictModel):
    bindings: Annotated[list[CriterionBinding], Field(max_length=64)]


class GoalCriterionGuard:
    def __init__(
        self,
        required: dict[str, str],
        coverage: dict[str, str] | None = None,
        *,
        assigned: frozenset[str] = frozenset(),
        coverage_labels: dict[str, str] | None = None,
    ) -> None:
        self.coverage_labels = coverage_labels or {}
        self.required = required
        self.assigned = assigned
        self.coverage = coverage or {}
        self.references = LocalReferences("criterion", required)
        self.original: VerificationReport | None = None
        self.missing: dict[str, str] = {}

    def normalize(self, candidate: Any, *, allow_unbound: bool = False) -> Any:
        if (
            not (self.required or self.coverage_labels)
            or not isinstance(candidate, dict)
            or not isinstance(candidate.get("acceptance_items"), list)
        ):
            return candidate
        counts = Counter(self.required.values())
        unique = {text: key for key, text in self.required.items() if counts[text] == 1}
        items = []
        for item in candidate["acceptance_items"]:
            if isinstance(item, dict) and isinstance(ref := item.get("criterion_id"), str):
                text = item.get("requirement")
                if isinstance(text, str):
                    for suffix in VIEWPORT_SUFFIX.values():
                        if text.endswith(suffix.lstrip()):
                            text = text.removesuffix(suffix.lstrip()).rstrip() + suffix
                            break
                key = self.references.references.get(ref, ref)
                if key in self.required:
                    canonical = self.required[key]
                    labels = {
                        canonical.removesuffix(suffix) + f" [{viewport}]"
                        for viewport, suffix in VIEWPORT_SUFFIX.items()
                        if canonical.endswith(suffix)
                    }
                    if "requirement" not in item or (
                        isinstance(text, str) and text in {ref, key, canonical, *labels}
                    ):
                        item = {**item, "criterion_id": key, "requirement": canonical}
                    elif isinstance(text, str) and text in unique:
                        # Exact wording identifies this observation without lending it to
                        # the mistyped slot. That slot still needs its own evidence.
                        item = {**item, "criterion_id": unique[text], "requirement": text}
                    elif allow_unbound and isinstance(text, str):
                        # Keep the observation, but leave the mismatched requirement open
                        # for the reference-only correction path, even in a blocked report.
                        item = {
                            field: value for field, value in item.items() if field != "criterion_id"
                        }
                elif (
                    re.fullmatch(r"criterion:[a-f0-9]{16,128}", ref)
                    and len(ref) != len("criterion:") + 64
                    and isinstance(text, str)
                ):
                    if text in unique:
                        item = {**item, "criterion_id": unique[text], "requirement": text}
                    elif allow_unbound:
                        # This observation has no admissible identity. Keep its original
                        # text and verdict for an explicit binding or a blocked obligation.
                        item = {k: v for k, v in item.items() if k != "criterion_id"}
            elif (
                isinstance(item, dict)
                and "requirement" not in item
                and item.get("criterion_id") is None
                and item.get("obligation_id") is None
                and isinstance(coverage_id := item.get("coverage_id"), str)
                and coverage_id in self.coverage_labels
            ):
                # Every guard must freeze the same canonical text, even if a later
                # assertion needs repair. Never derive evidence or a verdict here.
                item = {**item, "requirement": self.coverage_labels[coverage_id]}
            items.append(item)
        return {**candidate, "acceptance_items": items}

    def check(
        self,
        report: VerificationReport,
        *,
        issued: EvidenceIndex | None = None,
        minimums: dict[str, int] | None = None,
        original_parts: list[ObservedPart] | None = None,
        source_patch: dict[str, Any] | None = None,
    ) -> VerificationReport:
        if not self.required:
            return report
        names = {key: " ".join(text.casefold().split()) for key, text in self.required.items()}
        counts = Counter(names.values())
        by_name = {value: key for key, value in names.items() if counts[value] == 1}
        items = []
        covered = set()
        for item in report.acceptance_items:
            reference = self.references.resolve(item.requirement)
            key = (
                reference
                if reference in self.required
                else by_name.get(" ".join(item.requirement.casefold().split()))
            )
            if (
                item.criterion_id in self.required
                and self.required[item.criterion_id] == item.requirement
            ):
                # A service-issued slot plus its exact label is unique even when two
                # different obligations happen to use the same display wording.
                key = item.criterion_id
            if key is None and item.coverage_id is not None and item.coverage_id in self.coverage:
                # The fixed service contract, not the reviewer's translated wording,
                # identifies this obligation. Ownership and behavior still get gated.
                mapped = self.coverage[item.coverage_id]
                if mapped in self.required and item.criterion_id in {None, mapped}:
                    key = mapped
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
        if self.assigned and explicit_gap(source_patch):
            # A direct aggregate or an exact textual match cannot cancel an explicit gap.
            self.original = result.model_copy(
                update={
                    "acceptance_items": [
                        item.model_copy(update={"status": "blocked"})
                        if item.criterion_id in self.assigned and item.status == "passed"
                        else item
                        for item in items
                    ]
                }
            )
            incomplete = self.incomplete(gap=source_patch)
            assert incomplete is not None
            return incomplete
        if (
            source_patch is not None
            and result.status in {"failed", "blocked"}
            and len(self.missing) == 1
            and self.missing.keys() == self.assigned
            and len(items) < 64
        ):
            # A valid, nonpassing map already identifies the original and its gap.
            # Asking for a single item instead discards the other cited observations.
            key, original = next(iter(self.missing.items()))
            try:
                partial = combine_source_map(
                    key, original, AssignedSourcePatch.model_validate(source_patch), items
                )
                if partial.status != "passed":
                    bound = VerificationReport.model_validate(
                        {**result.model_dump(mode="json"), "acceptance_items": [*items, partial]}
                    )
                    self.original = None
                    self.missing.clear()
                    return bound
            except ValueError:
                # Invalid or oversized maps retain the normal bounded correction path.
                pass
        if (
            result.status == "passed"
            and len(self.missing) == 1
            and self.missing.keys() == self.assigned
        ):
            key, original = next(iter(self.missing.items()))
            combined = None
            if source_patch is not None:
                self.original = result
                return self.patch_sources(source_patch)
            if original_parts:
                # On a bad binding retain the repaired scenarios for reference-only correction.
                self.original = result
                combined = combine_observations(key, original, original_parts, items)
            elif (
                issued
                and issued.references
                and minimums
                and all(
                    a.requirement == b.requirement
                    for a, b in zip(report.acceptance_items, items, strict=True)
                )
            ):
                combined = exact_assignment(result, key, original, minimums, issued)
            if combined is not None:
                result = VerificationReport.model_validate(
                    {
                        **result.model_dump(mode="json"),
                        "acceptance_items": [*items, combined],
                    }
                )
                self.original = None
                self.missing.clear()
                return result
        if (
            issued is not None
            and result.status != "passed"
            and self.missing
            and self.missing.keys() == self.assigned
            and all(item.criterion_id or item.coverage_id or item.obligation_id for item in items)
        ):
            # Service coverage rows are already bound. A partial report cannot establish
            # the complete original assignment by relabeling one of them.
            return result
        if self.missing and (
            report.status == "passed"
            or any(item.criterion_id is None and not item.obligation_id for item in items)
        ):
            self.original = result
            raise ValueError(
                "Identify which retained Goal requirements the current observations cover."
            )
        return result

    def passages(self) -> list[str]:
        if (
            self.original is None
            or self.original.status != "passed"
            or len(self.missing) != 1
            or self.missing.keys() != self.assigned
            or not 2 <= len(self.original.acceptance_items) < 64
        ):
            return []
        return source_passages(next(iter(self.missing.values())))

    def patch_sources(self, candidate: Any) -> VerificationReport:
        if not self.passages() or self.original is None:
            raise ValueError("No single assigned original is available for source binding.")
        ((key, original),) = self.missing.items()
        patch = AssignedSourcePatch.model_validate(candidate)
        if any(not row for row in patch.source_bindings):
            # An explicit gap must never be filled by a guess or another formatting attempt.
            unresolved = self.incomplete(gap=patch.model_dump())
            assert unresolved is not None
            return unresolved
        items = self.original.acceptance_items
        combined = combine_source_map(key, original, patch, items)
        return VerificationReport.model_validate(
            {**self.original.model_dump(mode="json"), "acceptance_items": [*items, combined]}
        )

    def context(
        self, *, compact: bool = False, passages: list[str] | None = None
    ) -> dict[str, Any]:
        assert self.original is not None
        return {
            "required": {self.references.short(key): text for key, text in self.missing.items()},
            **({"source_passages": passages} if passages else {}),
            **(
                {
                    "verdict": self.original.status,
                    "summary": self.original.summary,
                    "findings": self.original.findings,
                }
                if compact
                else {"references": self.references.references}
            ),
            **(
                {
                    "composable_originals": [
                        self.references.short(key) for key in self.missing if key in self.assigned
                    ]
                }
                if self.assigned and not passages
                else {}
            ),
            "observed_items": [
                {
                    "item_index": i,
                    **({} if passages else {"observation_ref": f"observation:{i + 1}"}),
                    **item.model_dump(mode="json"),
                }
                for i, item in enumerate(self.original.acceptance_items)
                if item.obligation_id is None
            ],
        }

    def incomplete(self, *, gap: dict[str, Any] | None = None) -> VerificationReport | None:
        if self.original is None:
            return None
        items = list(self.original.acceptance_items)
        for identifier, requirement in self.missing.items():
            if len(items) == 64:
                break
            evidence = "No existing observation was bound to this required outcome."
            if gap and self.assigned == {identifier}:
                # Locate missing excerpts without inferring support from neighboring rows.
                passages = source_passages(requirement)
                rows = gap.get("source_bindings")
                if isinstance(rows, list) and len(rows) == len(passages):
                    missing = [i for i, row in enumerate(rows) if row == []]
                    if missing:
                        positions = ", ".join(f"passage {i + 1}" for i in missing)
                        excerpts = json.dumps(
                            [passages[i][:200] for i in missing], ensure_ascii=False
                        )
                        evidence = (
                            f"Unbound {positions}. Ordered excerpts (quoted data): {excerpts}"[
                                :4096
                            ]
                        )
            items.append(
                AcceptanceEvidence(
                    criterion_id=identifier,
                    requirement=requirement,
                    status="blocked",
                    evidence=evidence,
                    dependency_paths=[],
                    process_ids=[],
                )
            )
        return self.original.model_copy(
            update={
                "status": "failed" if self.original.status == "failed" else "blocked",
                "acceptance_items": items,
                "user_answer": None,
                "summary": (
                    self.original.summary
                    + (
                        "\nThe reviewer reported a gap in the assigned source evidence."
                        if gap
                        else "\nRequirement binding remains unresolved after "
                        "bounded formatting retries: " + " | ".join(self.missing.values())
                    )
                )[:32768],
            }
        )

    def patch(self, value: Any) -> VerificationReport:
        assert self.original is not None
        bindings = [
            binding.model_copy(
                update={"criterion_id": self.references.resolve(binding.criterion_id)}
            )
            for binding in GoalCriterionPatch.model_validate(value).bindings
        ]
        identities = {binding.criterion_id for binding in bindings}
        if (
            len(identities) != len(bindings)
            or not self.missing.keys() <= identities <= self.required.keys()
        ):
            raise ValueError("Account for each missing service-issued criterion exactly once.")
        items = list(self.original.acceptance_items)
        unsupported = []
        for binding in bindings:
            index = binding.item_index
            if binding.parts:
                if (
                    binding.criterion_id not in self.assigned
                    or binding.criterion_id not in self.missing
                    or index is not None
                    or binding.evidence_ref is not None
                    or binding.evidence_quote is not None
                ):
                    raise ValueError("Only an unbound assigned original can combine observations.")
                items.append(
                    combine_observations(
                        binding.criterion_id,
                        self.missing[binding.criterion_id],
                        binding.parts,
                        self.original.acceptance_items,
                    )
                )
                continue
            if binding.criterion_id not in self.missing:
                # Some formatters also repeat bindings that are already resolved.
                # Accept only an exact acknowledgment; it cannot reassign evidence,
                # waive an obligation or change the existing observation's verdict.
                if index is None or index >= len(self.original.acceptance_items):
                    raise ValueError("An existing criterion must retain its observed item.")
                existing = self.original.acceptance_items[index]
                if (
                    existing.criterion_id != binding.criterion_id
                    or existing.requirement != self.required[binding.criterion_id]
                    or binding.evidence_ref not in {None, f"observation:{index + 1}"}
                    or binding.evidence_quote is not None
                    and (
                        not binding.evidence_quote.strip()
                        or binding.evidence_quote.strip() not in existing.evidence
                    )
                ):
                    raise ValueError("An existing criterion binding cannot change its evidence.")
                continue
            if index is None:
                if binding.evidence_ref is not None:
                    raise ValueError("An observation reference requires its observed item index.")
                unsupported.append(self.missing[binding.criterion_id])
                continue
            if index >= len(self.original.acceptance_items) or items[index].obligation_id:
                raise ValueError("Choose an observed product item from the submitted report.")
            observed = items[index]
            shared = observed.criterion_id not in {None, binding.criterion_id}
            quote = (binding.evidence_quote or "").strip()
            if (
                binding.evidence_ref is not None
                and binding.evidence_ref != f"observation:{index + 1}"
            ):
                raise ValueError("Copy the observation_ref belonging to the selected current item.")
            if (shared and binding.evidence_ref is None or binding.evidence_quote is not None) and (
                not quote or quote not in observed.evidence
            ):
                raise ValueError(
                    "To share an observation, select its observation_ref or quote exact supporting "
                    "text from its current evidence. Neither option can add facts or waive checks."
                )
            attributed = observed.model_copy(
                update={
                    "criterion_id": binding.criterion_id,
                    "requirement": self.missing[binding.criterion_id],
                }
            )
            if shared:
                # Multiple product requirements can cite the same complete observation.
                # Its service coverage contract remains on the original item exactly once;
                # attributing another criterion cannot establish another coverage obligation.
                items.append(attributed.model_copy(update={"coverage_id": None}))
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
