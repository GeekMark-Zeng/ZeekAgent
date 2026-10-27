"""Bounded developer delivery claims, separate from authoritative execution evidence."""

from typing import Annotated, Literal, Self

from pydantic import Field, model_validator

from zeekagent.domain.agent_reports import AgentReport
from zeekagent.domain.models import StrictModel
from zeekagent.domain.serialization import canonical_json

ReportText = Annotated[str, Field(min_length=1, max_length=2048)]


class CriterionOutcome(StrictModel):
    criterion_id: Annotated[str, Field(pattern=r"^criterion-[1-9][0-9]*$")]
    status: Literal["passed", "failed", "blocked"]
    evidence: Annotated[list[ReportText], Field(max_length=8)]


class DeliveryReport(AgentReport):
    status: Literal["ready", "failed", "blocked"]
    summary: ReportText = Field(
        description="Technical handoff to the coordinator: evidence, scope and remaining work."
    )
    criteria: Annotated[list[CriterionOutcome], Field(min_length=1, max_length=64)]
    process_ids: Annotated[
        list[ReportText],
        Field(
            max_length=128,
            description="Owned current successful validation receipts supporting the criteria. "
            "Describe exploratory failures in the summary rather than citing them as passing "
            "evidence. A completed failure may be retained here as "
            "history only when a later matching successful rerun proves the repaired inputs. "
            "Unresolved, unrelated or unknown results cannot support ready delivery.",
        ),
    ]
    findings: Annotated[list[ReportText], Field(max_length=64)]
    risks: Annotated[list[ReportText], Field(max_length=64)]

    @model_validator(mode="after")
    def coherent_delivery(self) -> Self:
        identifiers = [item.criterion_id for item in self.criteria]
        if len(set(identifiers)) != len(identifiers):
            raise ValueError("Each criterion must be reported once.")
        if len(set(self.process_ids)) != len(self.process_ids):
            raise ValueError("Process evidence must be unique.")
        if self.status == "ready" and any(
            item.status != "passed" or not item.evidence for item in self.criteria
        ):
            raise ValueError("Ready delivery requires evidence for every passed criterion.")
        if self.status == "failed" and not self.findings:
            raise ValueError("Failed delivery requires actionable findings.")
        if (
            len(
                canonical_json(self.model_dump(mode="json", exclude={"user_answer"})).encode(
                    "utf-8"
                )
            )
            > 65536
        ):
            raise ValueError("Delivery must be bounded; reference detailed evidence by identifier.")
        return self


def validate_criteria(report: DeliveryReport, criteria: list[str]) -> DeliveryReport:
    expected = {f"criterion-{index}" for index in range(1, len(criteria) + 1)}
    if {item.criterion_id for item in report.criteria} != expected:
        raise ValueError("Delivery must account for every assigned criterion, without additions.")
    return report
