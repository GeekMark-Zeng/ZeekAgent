"""Versioned continuation and replay request contracts."""

from typing import Literal, Self

from pydantic import Field, JsonValue, model_validator

from zeekagent.domain.models import PositiveInt, StrictModel
from zeekagent.domain.operations import Digest
from zeekagent.domain.resources import NonemptyString, _nonnullable_schema
from zeekagent.domain.runs import CheckpointRef


class RunResume(StrictModel):
    expected_version: PositiveInt
    expected_generation: PositiveInt
    action: Literal["continue", "replay"]
    checkpoint_ref: CheckpointRef
    resume_values: dict[str, JsonValue] = Field(default_factory=dict)
    preview_id: NonemptyString | None = Field(
        default=None, exclude_if=lambda value: value is None, json_schema_extra=_nonnullable_schema
    )
    impact_digest: Digest | None = Field(
        default=None, exclude_if=lambda value: value is None, json_schema_extra=_nonnullable_schema
    )

    @model_validator(mode="before")
    @classmethod
    def optional_fields_cannot_be_null(cls, value: object) -> object:
        if isinstance(value, dict) and any(
            name in value and value[name] is None for name in ("preview_id", "impact_digest")
        ):
            raise ValueError("Optional preview fields cannot be explicitly null.")
        return value

    @model_validator(mode="after")
    def replay_requires_preview(self) -> Self:
        if self.action == "replay" and (self.preview_id is None or self.impact_digest is None):
            raise ValueError("Replay requires its preview and impact digest.")
        return self
