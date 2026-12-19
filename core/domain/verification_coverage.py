"""Explicit behavior obligations and references to executed assertions."""

from typing import Annotated, Literal, Self

from pydantic import ConfigDict, Field, field_validator, model_validator

from zeekagent.domain.file_snapshots import validate_snapshot_path
from zeekagent.domain.models import StrictModel

CoverageId = Literal[
    "input_types",
    "entity_identity",
    "relationship_integrity",
    "accepted_transition",
    "failure_recovery",
    "saved_backup_recovery",
    "independent_composition",
]
ScenarioText = Annotated[str, Field(min_length=1, max_length=2048)]


class CoverageRequirement(StrictModel):
    id: CoverageId
    requirement: ScenarioText
    browser_required: bool = False
    inspection_allowed: bool = False


class AssertionReference(StrictModel):
    # Expose the same mutually exclusive shapes to report and correction tools as
    # the runtime validator. A receipt on its own is never an assertion.
    model_config = ConfigDict(
        json_schema_extra={
            "anyOf": [
                {
                    "required": ["test_path", "test_name"],
                    "properties": {
                        "test_path": {"type": "string", "minLength": 1},
                        "test_name": {"type": "string"},
                        "browser_step": {"type": "null"},
                    },
                },
                {
                    "required": ["browser_step"],
                    "properties": {
                        "browser_step": {"type": "integer"},
                        "test_path": {"type": "null"},
                        "test_name": {"type": "null"},
                    },
                },
            ]
        }
    )
    process_id: Annotated[str, Field(min_length=1, max_length=256)]
    browser_step: Annotated[int, Field(strict=True, ge=0)] | None = Field(
        default=None,
        description="Zero-based index in the recorded run_browser calls array, pointing to an "
        "actual browser_verify_* assertion, not evaluate, snapshot or screenshot. Reuse a valid "
        "existing step; a new execution is not required just to label old evidence.",
    )
    test_path: str | None = Field(
        default=None,
        description="For a command receipt, the executed test source within its input snapshot.",
    )
    test_name: ScenarioText | None = Field(
        default=None,
        description="Exact test or assertion name in that source; inspect actual execution output "
        "to confirm it ran. A command exit code alone does not establish this assertion.",
    )

    @model_validator(mode="after")
    def one_execution_reference(self) -> Self:
        if self.browser_step is not None:
            if self.test_path is not None or self.test_name is not None:
                raise ValueError("A browser assertion cannot also be a command test reference.")
        elif self.test_path is None or self.test_name is None:
            raise ValueError(
                "Command assertions require both test_path and test_name from an executed "
                "snapshot test file. An inline probe description has no test_path. Cite an "
                "existing browser_step or an actual test file; never invent a source path."
            )
        return self

    @field_validator("test_path")
    @classmethod
    def relative_test_path(cls, value: str | None) -> str | None:
        if value is not None:
            validate_snapshot_path(value)
        return value


class BehaviorScenario(StrictModel):
    given: ScenarioText = Field(
        description="Concrete input and prior state, including boundary values."
    )
    when: ScenarioText = Field(
        description="Actual entry point and ordered downstream actions exercised."
    )
    then: ScenarioText = Field(
        description="Expected observable result, derived from the requirement."
    )
    observed: ScenarioText = Field(
        description="Actual values and outcome from the cited execution."
    )
    oracle: ScenarioText = Field(
        description="Why the expected result follows from the public contract or business "
        "invariant; "
        "do not derive the expected value by calling the implementation being checked."
    )
    assertions: Annotated[list[AssertionReference], Field(min_length=1, max_length=32)]
