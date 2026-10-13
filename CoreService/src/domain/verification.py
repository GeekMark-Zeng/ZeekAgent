"""Configuration and durable evidence for bounded verification and repair stages."""

from typing import Annotated, Literal, Self

from pydantic import Field, StrictBool, field_validator, model_validator

from zeekagent.domain.file_snapshots import validate_snapshot_path
from zeekagent.domain.models import StrictModel

Text = Annotated[str, Field(min_length=1, max_length=32768)]


class VerificationCheck(StrictModel):
    name: Annotated[str, Field(pattern=r"^[a-zA-Z0-9_-]{1,64}$")]
    agent: Annotated[str, Field(min_length=1, max_length=512)]
    stage: Literal["test", "review", "lint"]
    instructions: Text
    paths: Annotated[list[str], Field(max_length=256)] = Field(default_factory=lambda: ["**"])
    requires_process: StrictBool = False
    required: StrictBool = True
    enabled: StrictBool = True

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


class VerificationReport(StrictModel):
    status: Literal["passed", "failed", "blocked", "skipped"]
    summary: Text
    findings: Annotated[list[Text], Field(max_length=64)]
    affected_paths: Annotated[list[str], Field(max_length=256)]
    dependency_paths: Annotated[list[str], Field(max_length=1024)]
    process_ids: Annotated[list[str], Field(max_length=256)]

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
        return self


def enforce_check_requirement(
    check: VerificationCheck, report: VerificationReport
) -> VerificationReport:
    """Only configured optional checks can be waived by a specialist."""
    if check.required and report.status == "skipped":
        return report.model_copy(
            update={
                "status": "blocked",
                "summary": ("This required check cannot be skipped. " + report.summary)[:32768],
            }
        )
    return report
