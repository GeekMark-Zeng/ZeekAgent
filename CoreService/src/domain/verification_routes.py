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
    remaining_uncertainties: Annotated[
        list[Annotated[str, Field(min_length=1, max_length=1024)]], Field(max_length=16)
    ] = Field(
        default_factory=list,
        description="Unresolved evidence gaps for the current required outcome or affected "
        "dependencies. Do not add unrequested browsers, devices or hypothetical future risks. "
        "Record unchanged coverage limits in report.summary instead. Never omit a gap in an "
        "actual user/project requirement to request primary verification.",
    )
    report: VerificationReport | None = None

    @model_validator(mode="after")
    def main_requires_outcome_evidence(self) -> Self:
        if self.executor == "main" and (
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
