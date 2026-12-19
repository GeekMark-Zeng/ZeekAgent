"""Complete missing scenario descriptions while keeping observed native citations immutable."""

from collections import Counter
from copy import deepcopy
from typing import Annotated, Any

from pydantic import Field, TypeAdapter, ValidationError

from zeekagent.adapters.engines.langgraph.verification.assigned_observation_parts import (
    AssignedSourcePatch,
    ObservedPart,
    source_passages,
)
from zeekagent.adapters.engines.langgraph.verification.evidence_index import EvidenceIndex
from zeekagent.domain.models import StrictModel
from zeekagent.domain.verification import (
    SCENARIO_GAP_PREFIX,
    SCENARIO_GAP_SUFFIX,
    VerificationReport,
)
from zeekagent.domain.verification_coverage import (
    AssertionReference,
    BehaviorScenario,
    ScenarioText,
)
from zeekagent.verification.behavior_coverage import assertion_identity
from zeekagent.verification.report_references import (
    complete_verification_references,
)


class ScenarioDescription(StrictModel):
    given: ScenarioText
    when: ScenarioText
    then: ScenarioText
    oracle: ScenarioText = Field(
        description="Why the user's contract independently predicts this result."
    )


class ScenarioBinding(StrictModel):
    item_index: Annotated[int, Field(strict=True, ge=0, le=63)]
    assertion_ids: list[Annotated[str, Field(pattern=r"^E[a-f0-9]{12}$")]] = Field(
        default_factory=list, max_length=32
    )
    scenario_index: Annotated[int, Field(strict=True, ge=0, le=63)] | None = Field(
        description="Zero-based scenario index, or null for insufficient evidence."
    )


class ObservationScenarioPatch(StrictModel):
    scenarios: Annotated[list[ScenarioDescription], Field(max_length=64)]
    bindings: Annotated[list[ScenarioBinding], Field(min_length=1, max_length=64)]


class AssignedScenarioPatch(ObservationScenarioPatch):
    original_parts: list[ObservedPart] = Field(
        default_factory=list,
        max_length=64,
        description="Optional exact ordered parts of assigned_original with their observation "
        "references. Only when multiple observations together cover the entire original.",
    )


class MappedScenarioPatch(ObservationScenarioPatch, AssignedSourcePatch):
    """Bind already observed scenarios and all issued source passages in one correction."""


class ObservationScenarioGuard:
    def __init__(self) -> None:
        self.original: VerificationReport | None = None
        self.sites: dict[int, list[AssertionReference]] = {}
        self.choices: dict[int, dict[str, AssertionReference]] = {}
        self.minimums: dict[int, int] = {}
        self.assignment: str | None = None
        self.original_parts: list[ObservedPart] = []
        self.source_patch: dict[str, Any] | None = None
        self.pending = False

    def capture_missing(
        self,
        report: VerificationReport,
        required: dict[str, str],
        minimums: dict[str, int],
        index: EvidenceIndex,
        *,
        partial: bool = False,
    ) -> bool:
        """Only offer current citations within the observation's own receipt and path scope."""
        if self.original is not None or not index.references:
            return False
        if report.status != "passed" and not partial:
            return False
        counts = Counter(required.values())
        labels = {label: key for key, label in required.items() if counts[label] == 1}
        for i, item in enumerate(report.acceptance_items):
            key = item.criterion_id or labels.get(item.requirement)
            if (
                not key
                or key not in minimums
                or required.get(key) != item.requirement
                or item.status != "passed"
                or item.evidence_kind != "execution"
                or item.scenario is not None
                or item.obligation_id
                or len(item.evidence) > 2048
            ):
                continue
            options = {
                code: AssertionReference.model_validate(ref)
                for code, ref in index.references.items()
                if ref["process_id"] in item.process_ids
                and (
                    ref.get("browser_step") is not None
                    or ref.get("test_path") in item.dependency_paths
                )
            }
            if len({assertion_identity(ref) for ref in options.values()}) >= minimums[key]:
                self.sites[i] = []
                self.choices[i] = options
                self.minimums[i] = minimums[key]
        if not self.sites:
            return False
        self.original, self.pending = report, True
        return True

    def capture(self, value: Any, error: ValidationError) -> bool:
        if self.original is not None or not isinstance(value, dict):
            return False
        items = value.get("acceptance_items")
        if not isinstance(items, list) or not 0 < len(items) <= 64:
            return False
        if not any(
            d["type"] == "extra_forbidden" and d["loc"][-1:] == ("assertions",)
            for d in error.errors()
        ):
            return False
        result = deepcopy(value)
        sites: dict[int, list[AssertionReference]] = {}
        index = result.get("process_ids")
        if not isinstance(index, list) or not all(isinstance(key, str) for key in index):
            return False
        for i, item in enumerate(result["acceptance_items"]):
            if not isinstance(item, dict) or "assertions" not in item:
                continue
            flat = item.pop("assertions")
            if "scenario" in item or not isinstance(flat, list) or len(flat) > 32:
                return False
            if not flat:
                continue
            try:
                refs = TypeAdapter(list[AssertionReference]).validate_python(flat)
            except ValidationError:
                refs = []
            declared = item.get("process_ids")
            if declared is None and refs and all(ref.process_id in index for ref in refs):
                declared = item["process_ids"] = list(dict.fromkeys(ref.process_id for ref in refs))
            if not isinstance(declared, list) or not all(
                ref.process_id in declared for ref in refs
            ):
                refs = []
            # A bad citation is never supplied by the formatter. The affected outcome stays unmet.
            sites[i] = refs
        try:
            original = VerificationReport.model_validate(complete_verification_references(result))
        except ValidationError:
            return False
        if not sites:
            return False
        self.original, self.sites, self.pending = original, sites, True
        return True

    @property
    def schema(self) -> type[ObservationScenarioPatch]:
        if self.assignment and source_passages(self.assignment):
            return MappedScenarioPatch
        return AssignedScenarioPatch if self.assignment else ObservationScenarioPatch

    def restrict_schema(self, schema: dict[str, Any]) -> None:
        """Already observed items may support the assignment, but cannot be patched."""
        properties = schema["properties"]
        binding = schema["$defs"]["ScenarioBinding"]["properties"]
        binding["item_index"]["enum"] = sorted(self.sites)
        properties["bindings"].update(minItems=len(self.sites), maxItems=len(self.sites))
        if self.assignment and "source_bindings" in properties:
            passages = len(source_passages(self.assignment))
            properties["source_bindings"].update(minItems=passages, maxItems=passages)

    def context(self) -> dict[str, Any]:
        assert self.original is not None
        parts = source_passages(self.assignment) if self.assignment else []
        return {
            **(
                {
                    "assigned_original": self.assignment,
                    "summary": self.original.summary,
                    "findings": self.original.findings,
                    **({"source_passages": parts} if parts else {}),
                    "other_observations": [
                        {
                            **(
                                {"item_index": i}
                                if parts
                                else {"observation_ref": f"observation:{i + 1}"}
                            ),
                            "requirement": item.requirement,
                            "dependency_paths": item.dependency_paths,
                            "process_ids": item.process_ids,
                            "observed": item.evidence,
                            "status": item.status,
                        }
                        for i, item in enumerate(self.original.acceptance_items)
                        if i not in self.sites and not item.obligation_id
                    ],
                }
                if self.assignment
                else {}
            ),
            "available_assertions": {
                code: ref.model_dump(mode="json", exclude_none=True)
                for options in self.choices.values()
                for code, ref in options.items()
            },
            "observations": [
                {
                    "item_index": i,
                    **(
                        {"observation_ref": f"observation:{i + 1}"}
                        if self.assignment and not parts
                        else {}
                    ),
                    "requirement": self.original.acceptance_items[i].requirement,
                    "observed": self.original.acceptance_items[i].evidence,
                    **(
                        {
                            "dependency_paths": self.original.acceptance_items[i].dependency_paths,
                            "process_ids": self.original.acceptance_items[i].process_ids,
                        }
                        if self.assignment
                        else {}
                    ),
                    **(
                        {
                            "allowed_assertion_ids": list(self.choices[i]),
                            "minimum_distinct_assertions": self.minimums[i],
                        }
                        if i in self.choices
                        else {}
                    ),
                    "pinned_assertions": [
                        ref.model_dump(mode="json", exclude_none=True) for ref in refs
                    ],
                }
                for i, refs in self.sites.items()
            ],
        }

    def _finish(
        self,
        bindings: dict[int, ScenarioDescription | None],
        selected: dict[int, list[AssertionReference]],
    ) -> VerificationReport:
        assert self.original is not None
        items = list(self.original.acceptance_items)
        blocked = []
        for i, refs in selected.items():
            item, description = items[i], bindings.get(i)
            if refs and description is not None:
                scenario = BehaviorScenario(
                    **description.model_dump(), observed=item.evidence[:2048], assertions=refs
                )
                items[i] = item.model_copy(update={"scenario": scenario})
            else:
                blocked.append(i)
                items[i] = item.model_copy(
                    update={
                        "status": "failed" if item.status == "failed" else "blocked",
                        "evidence": item.evidence,
                    }
                )
        value = self.original.model_dump(mode="json")
        value["acceptance_items"] = [item.model_dump(mode="json") for item in items]
        if blocked:
            value.update(
                status="failed"
                if self.original.status == "failed" or any(i.status == "failed" for i in items)
                else "blocked",
                user_answer=None,
                summary=(
                    self.original.summary
                    + SCENARIO_GAP_PREFIX
                    + ", ".join(map(str, blocked))
                    + SCENARIO_GAP_SUFFIX
                )[:32768],
            )
        return VerificationReport.model_validate(value)

    def patch(self, candidate: Any) -> VerificationReport:
        schema = self.schema
        if isinstance(candidate, MappedScenarioPatch):
            candidate = candidate.model_dump()
        source_patch = None
        if schema is MappedScenarioPatch and isinstance(candidate, dict):
            # Validate the citation map only after freezing valid scenario repairs. A missing
            # or malformed map must cost at most a reference-only correction, not another review.
            scenario_data = dict(candidate)
            source_patch = {"source_bindings": scenario_data.pop("source_bindings", None)}
            value = ObservationScenarioPatch.model_validate(scenario_data)
        else:
            value = schema.model_validate(candidate)
        indices = [binding.item_index for binding in value.bindings]
        if len(set(indices)) != len(indices) or set(indices) != self.sites.keys():
            raise ValueError(
                "Address each listed observation exactly once; other rows are immutable."
            )
        bindings = {}
        selected = dict(self.sites)
        for binding in value.bindings:
            n = binding.scenario_index
            i = binding.item_index
            codes = binding.assertion_ids
            if codes:
                choices = self.choices.get(i, {})
                if n is None or not set(codes) <= choices.keys():
                    raise ValueError("Select only assertion IDs offered for this observation.")
                selected[i] = [choices[code] for code in codes]
                unique = {assertion_identity(ref) for ref in selected[i]}
                if len(unique) < self.minimums[i] or len(unique) != len(codes):
                    raise ValueError("Use distinct assertions meeting the required minimum.")
            if n is not None and (n >= len(value.scenarios) or not selected[i]):
                raise ValueError(
                    "A scenario must use existing pinned citations and a supplied description."
                )
            bindings[binding.item_index] = value.scenarios[n] if n is not None else None
        result = self._finish(bindings, selected)
        if isinstance(value, AssignedScenarioPatch):
            self.original_parts = value.original_parts
        self.source_patch = source_patch
        self.pending = False
        return result

    def incomplete(self) -> VerificationReport:
        return self._finish({}, self.sites)
