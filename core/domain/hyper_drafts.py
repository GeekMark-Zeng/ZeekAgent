"""Separate model-visible quotations from the coordinator's versioned plan."""

from collections.abc import Mapping

from pydantic import Field
from pydantic.json_schema import SkipJsonSchema

from zeekagent.domain.hyper_plan_graph import invalid_plan
from zeekagent.domain.hyper_planning import (
    HyperPlanDependency,
    HyperPlanningOutput,
    HyperSourceAssignment,
    ProposedWork,
    SourceAssignment,
)
from zeekagent.domain.models import PositiveInt


class QuotedOutcome(SourceAssignment[PositiveInt | None]):
    input_revision: PositiveInt | None = Field(
        default=None, description="Only disambiguate a quote repeated in different inputs."
    )


class CurrentOutcome(QuotedOutcome):
    # Do not request a revision for a single input. Any unsolicited number still goes
    # through the same conflict and exact-source checks as an explicitly cited source.
    input_revision: SkipJsonSchema[PositiveInt | None] = None


class DraftPlan[Claim: QuotedOutcome](ProposedWork):
    dependencies: list[HyperPlanDependency]
    source_assignments: list[Claim] | None = None

    def bind(self, inputs: Mapping[int, str]) -> HyperPlanningOutput:
        """Resolve identity only. Coverage, participants and visible ranges remain mandatory."""
        claims = None
        if self.source_assignments is not None:
            claims = [
                HyperSourceAssignment(
                    input_revision=_revision(claim, inputs),
                    quote=claim.quote,
                    occurrence=claim.occurrence,
                    owner_index=claim.owner_index,
                    participant_indices=claim.participant_indices,
                )
                for claim in self.source_assignments
            ]
        return HyperPlanningOutput(
            summary=self.summary,
            proposals=self.proposals,
            dependencies=self.dependencies,
            source_assignments=claims,
        )


class CurrentPlan(DraftPlan[CurrentOutcome]):
    """Proposals based on one current user message."""


class HistoryPlan(DraftPlan[QuotedOutcome]):
    """Proposals based on multiple original user inputs."""


def draft_schema(count: int) -> type[CurrentPlan | HistoryPlan]:
    return CurrentPlan if count == 1 else HistoryPlan


def _revision(claim: QuotedOutcome, inputs: Mapping[int, str]) -> int:
    if claim.input_revision is not None:
        return claim.input_revision
    if len(inputs) == 1:
        return next(iter(inputs))
    matches = (key for key, text in inputs.items() if claim.quote in text)
    selected = next(matches, None)
    if selected is None:
        raise invalid_plan("source_quote_missing")
    if next(matches, None) is not None:
        raise invalid_plan("source_quote_ambiguous")
    return selected
