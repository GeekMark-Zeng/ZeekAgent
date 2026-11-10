"""Complete missing scenario descriptions while keeping observed native citations immutable."""

from copy import deepcopy
from typing import Annotated, Any

from pydantic import Field, TypeAdapter, ValidationError

from zeekagent.domain.models import StrictModel
from zeekagent.domain.verification import VerificationReport
from zeekagent.domain.verification_coverage import (
    AssertionReference,
    BehaviorScenario,
    ScenarioText,
)
from zeekagent.modules.agent.internal.runtime.report_references import (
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
    scenario_index: Annotated[int, Field(strict=True, ge=0, le=63)] | None = Field(
        description="Zero-based scenario index, or null for insufficient evidence."
    )


class ObservationScenarioPatch(StrictModel):
    scenarios: Annotated[list[ScenarioDescription], Field(max_length=64)]
    bindings: Annotated[list[ScenarioBinding], Field(min_length=1, max_length=64)]


class ObservationScenarioGuard:
    def __init__(self) -> None:
        self.original: VerificationReport | None = None
        self.sites: dict[int, list[AssertionReference]] = {}
        self.pending = False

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

    def context(self) -> dict[str, Any]:
        assert self.original is not None
        return {
            "observations": [
                {
                    "item_index": i,
                    "requirement": self.original.acceptance_items[i].requirement,
                    "observed": self.original.acceptance_items[i].evidence,
                    "pinned_assertions": [
                        ref.model_dump(mode="json", exclude_none=True) for ref in refs
                    ],
                }
                for i, refs in self.sites.items()
            ]
        }

    def _finish(self, bindings: dict[int, ScenarioDescription | None]) -> VerificationReport:
        assert self.original is not None
        items = list(self.original.acceptance_items)
        blocked = []
        for i, refs in self.sites.items():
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
                    + "\nExisting observations without a complete supported scenario: "
                    + ", ".join(map(str, blocked))
                    + ". Their recorded evidence is retained."
                )[:32768],
            )
        return VerificationReport.model_validate(value)

    def patch(self, candidate: Any) -> VerificationReport:
        value = ObservationScenarioPatch.model_validate(candidate)
        indices = [binding.item_index for binding in value.bindings]
        if len(set(indices)) != len(indices) or set(indices) != self.sites.keys():
            raise ValueError(
                "Address each listed observation exactly once; other rows are immutable."
            )
        bindings = {}
        for binding in value.bindings:
            n = binding.scenario_index
            if n is not None and (n >= len(value.scenarios) or not self.sites[binding.item_index]):
                raise ValueError(
                    "A scenario must use existing pinned citations and a supplied description."
                )
            bindings[binding.item_index] = value.scenarios[n] if n is not None else None
        result = self._finish(bindings)
        self.pending = False
        return result

    def incomplete(self) -> VerificationReport:
        return self._finish({})
