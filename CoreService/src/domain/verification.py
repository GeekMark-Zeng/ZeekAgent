"""Configuration and durable evidence for bounded verification and repair stages."""

from typing import Annotated, Literal, Self

from pydantic import Field, StrictBool, field_validator, model_validator

from zeekagent.domain.acceptance_outcomes import OutcomeRequirement
from zeekagent.domain.agent_reports import AgentReport
from zeekagent.domain.file_snapshots import validate_snapshot_path
from zeekagent.domain.models import StrictModel
from zeekagent.domain.processes import CommandInput
from zeekagent.domain.serialization import content_digest
from zeekagent.domain.verification_coverage import BehaviorScenario, CoverageId, CoverageRequirement

Text = Annotated[str, Field(min_length=1, max_length=32768)]

# Stable annotations in the retained review summary. These describe a rejected
# evidence shape, never a change to an observation or a product verdict.
SCENARIO_GAP_PREFIX = "\nExisting observations without a complete supported scenario: "
SCENARIO_GAP_SUFFIX = ". Their recorded evidence is retained."


def inspection_key(requirement: str, evidence: str) -> str:
    """Identify the observation across criterion binding and dependency-scope collection."""
    return content_digest([requirement, evidence])


class VerificationCheck(StrictModel):
    name: Annotated[str, Field(pattern=r"^[a-zA-Z0-9_-]{1,64}$")]
    executor: Literal["command", "worker"] = "worker"
    template_ref: Annotated[str, Field(min_length=1, max_length=512)] | None = None
    command: CommandInput | None = None
    stage: Literal["test", "review", "lint"]
    instructions: Text
    paths: Annotated[list[str], Field(max_length=256)] = Field(default_factory=lambda: ["**"])
    requires_process: StrictBool = False
    required: StrictBool = True
    enabled: StrictBool = True
    coverage_requirements: Annotated[list[CoverageRequirement], Field(max_length=12)] = Field(
        default_factory=list, exclude_if=lambda value: not value
    )
    outcome_requirements: Annotated[list[OutcomeRequirement], Field(max_length=40)] = Field(
        default_factory=list, exclude_if=lambda value: not value
    )

    @model_validator(mode="after")
    def execution_contract(self) -> Self:
        if self.executor == "command" and (self.command is None or self.template_ref is not None):
            raise ValueError("Command checks require a command and cannot select a task template.")
        if self.executor == "worker" and self.command is not None:
            raise ValueError("Worker checks cannot contain an unexecuted command declaration.")
        if self.executor == "command" and not self.requires_process:
            self.requires_process = True
        return self

    @field_validator("paths")
    @classmethod
    def positive_patterns(cls, values: list[str]) -> list[str]:
        if any(not value or value.startswith(("!", "#")) or "\n" in value for value in values):
            raise ValueError("Check selectors must be positive, nonempty gitwildmatch patterns.")
        return values


class VerificationSettings(StrictModel):
    enabled: StrictBool = True
    automatic: StrictBool = True
    max_repairs: Annotated[int, Field(strict=True, ge=0, le=3)] = 3
    checks: Annotated[list[VerificationCheck], Field(max_length=32)] = Field(default_factory=list)

    @model_validator(mode="after")
    def unique_names(self) -> Self:
        if len({item.name for item in self.checks}) != len(self.checks):
            raise ValueError("Verification check names must be unique.")
        return self


class AcceptanceEvidence(StrictModel):
    coverage_id: CoverageId | None = Field(default=None, exclude_if=lambda value: value is None)
    scenario: BehaviorScenario | None = Field(default=None, exclude_if=lambda value: value is None)
    evidence_kind: Literal["execution", "inspection"] = Field(
        default="execution",
        exclude_if=lambda value: value == "execution",
        description="Use inspection only for source/documentation observations. Required "
        "behavioral "
        "outcomes need execution. An explicitly permitted inapplicable coverage dimension needs "
        "concrete inspected source paths and an explanation, never a nominal passing test.",
    )
    criterion_id: Annotated[str, Field(pattern=r"^criterion:[a-f0-9]{64}$")] | None = Field(
        default=None,
        exclude_if=lambda value: value is None,
        description="Copy the service-issued criterion identity when rechecking an existing "
        "Goal requirement. Keep the original requirement; update only its evidence and result.",
    )
    failure_origin: Literal["product", "test_harness"] | None = Field(
        default=None,
        exclude_if=lambda value: value is None,
        description="For a failed item only: product means required behavior is defective; "
        "test_harness means observed fixture, selector or probe code is wrong and has not "
        "established a product defect. Explain the concrete diagnosis in evidence. Unknown "
        "origins retain conservative source-repair routing. This never grants a pass or "
        "waives the requirement; corrected evidence must still be independently assessed.",
    )
    obligation_id: Annotated[str, Field(pattern=r"^test-change:[a-f0-9]{64}$")] | None = Field(
        default=None,
        exclude_if=lambda value: value is None,
        description="Copy the service-supplied regression obligation ID when accounting for an "
        "existing test change. Explain removed/disabled behavior and the current replacement "
        "assertions in evidence; cite their test paths and matching executed receipts.",
    )
    requirement: Annotated[str, Field(min_length=1, max_length=2048)]
    status: Literal["passed", "failed", "blocked"]
    evidence: Annotated[str, Field(min_length=1, max_length=4096)]
    dependency_paths: Annotated[list[str], Field(max_length=256)]
    process_ids: Annotated[list[str], Field(max_length=64)] = Field(default_factory=list)

    @model_validator(mode="after")
    def failure_classification(self) -> Self:
        if self.failure_origin is not None and self.status != "failed":
            raise ValueError("Only failed acceptance items can declare a failure origin.")
        if self.scenario and not {ref.process_id for ref in self.scenario.assertions} <= set(
            self.process_ids
        ):
            raise ValueError("Scenario assertions must reference this item's process receipts.")
        return self

    @field_validator("dependency_paths")
    @classmethod
    def exact_dependencies(cls, paths: list[str]) -> list[str]:
        for path in paths:
            validate_snapshot_path(path)
        return paths


class VerificationReport(AgentReport):
    status: Literal["passed", "failed", "blocked", "skipped"]
    summary: Text = Field(
        description="Concise coordinator verdict and material coverage limits, separate from "
        "user_answer. Put requirement-specific evidence in acceptance_items and actionable "
        "defects in findings; do not repeat their full inventories, logs or source text here."
    )
    findings: Annotated[list[Text], Field(max_length=64)] = Field(
        description="Actionable gaps in required outcomes, with concrete evidence and affected "
        "paths. Keep completed coverage in acceptance_items and non-blocking limitations in "
        "summary, not in this repair list. Do not invent a defect to populate findings."
    )
    affected_paths: Annotated[list[str], Field(max_length=256)]
    dependency_paths: Annotated[list[str], Field(max_length=1024)]
    process_ids: Annotated[list[str], Field(max_length=256)] = Field(
        description="Managed process receipts supporting this verdict. For passed, cite only "
        "successful completed checks. Explain superseded harness failures in summary, not as "
        "passing evidence. Never omit an unresolved relevant failure to claim success."
    )
    acceptance_items: Annotated[list[AcceptanceEvidence], Field(max_length=64)] = Field(
        default_factory=list,
        exclude_if=lambda value: not value,
        description="Evidence for distinct required outcomes. Keep each item's actual dependencies "
        "and cited process IDs so unaffected evidence can be reused after a focused repair. "
        "Describe each requirement's evidence once, without duplicating the full summary. "
        "This refines one report and does not request additional agents or test layers.",
    )

    @field_validator("affected_paths", "dependency_paths")
    @classmethod
    def relative_paths(cls, paths: list[str]) -> list[str]:
        for path in paths:
            validate_snapshot_path(path)
        if len(set(paths)) != len(paths):
            raise ValueError("Evidence paths must be unique.")
        return paths

    @model_validator(mode="after")
    def failed_checks_explain_the_failure(self) -> Self:
        if self.status == "failed" and not self.findings:
            raise ValueError("A failed verification requires actionable findings.")
        dependencies = set(self.affected_paths) | set(self.dependency_paths)
        for item in self.acceptance_items:
            if self.status == "passed" and item.status != "passed":
                raise ValueError("A passing report cannot contain failed or blocked requirements.")
            if not set(item.process_ids).issubset(self.process_ids):
                raise ValueError("Item evidence must cite the report's validated process receipts.")
            if not set(item.dependency_paths).issubset(dependencies):
                raise ValueError("Declare item dependencies in the report's dependency paths.")
        return self


def enforce_check_requirement(
    check: VerificationCheck, report: VerificationReport
) -> VerificationReport:
    """Preserve required checks and prioritize observed failures over missing evidence."""
    if check.required and report.status == "skipped":
        report = report.model_copy(
            update={
                "status": "blocked",
                "summary": ("This required check cannot be skipped. " + report.summary)[:32768],
            }
        )
    failed = [item for item in report.acceptance_items if item.status == "failed"]
    if report.status == "blocked" and failed:
        # Missing environment cannot mask a demonstrated defect or consume its repair chance.
        # Keep every blocked item, receipt and source constraint; this never grants a pass.
        return report.model_copy(
            update={
                "status": "failed",
                "findings": report.findings
                or [item.requirement + ": " + item.evidence for item in failed],
            }
        )
    return report
