"""Primary verification is an evidence proposal, never a grant of delivery authority."""

from typing import Annotated, Literal, Self

from pydantic import Field, model_validator

from zeekagent.domain.models import StrictModel
from zeekagent.domain.verification import VerificationReport

VerificationRisk = Literal[
    "permissions", "credentials", "isolation", "data_integrity", "recovery", "destructive_effects"
]


class VerificationSubmission(StrictModel):
    executor: Literal["main"]
    change_scope: Literal["documentation", "presentation", "localized"]
    reason: Annotated[str, Field(min_length=1, max_length=4096)]
    risks: Annotated[list[VerificationRisk], Field(max_length=6)] = Field(
        default_factory=list,
        description="Sensitive effects of this changed acceptance unit and its dependencies; "
        "preserve existing required guarantees. Do not classify an unchanged historical "
        "coverage limitation as a new effect.",
    )
    report: VerificationReport | None = Field(
        default=None,
        description="The single outcome contract: acceptance_items account for the current "
        "required outcomes and affected dependencies. Actual missing evidence is blocked, never "
        "passed; use the existing independent handoff instead of this tool in that case. "
        "Unrequested, unchanged platform coverage limits belong in summary, not new requirements.",
    )

    @model_validator(mode="after")
    def main_requires_outcome_evidence(self) -> Self:
        if (
            self.report is None
            or self.report.status != "passed"
            or not self.report.acceptance_items
        ):
            raise ValueError(
                "Main verification requires a passed report with acceptance_items covering the "
                "actual required outcomes. Cite real process receipts for executed behavior; "
                "Otherwise return a natural handoff to the existing independent review; "
                "do not call this tool just to request that default route."
            )
        return self
