"""Explicit previews and future context projections without changing observed input facts."""

from datetime import datetime
from typing import Literal

from pydantic import Field, model_validator

from zeekagent.domain.contexts import Context, ContextSource
from zeekagent.domain.models import PositiveInt, StrictModel
from zeekagent.domain.resources import Resource, _nonnullable_schema
from zeekagent.domain.runs import NonnegativeInt, RunConfiguration, Usage


class ContextCompression(StrictModel):
    action: Literal["preview", "apply"]
    expected_context_version: PositiveInt
    preview_id: str | None = Field(
        default=None, min_length=1, json_schema_extra=_nonnullable_schema
    )

    @model_validator(mode="after")
    def require_preview(self) -> "ContextCompression":
        if "preview_id" in self.model_fields_set and self.preview_id is None:
            raise ValueError("preview_id cannot be null.")
        if self.action == "apply" and self.preview_id is None:
            raise ValueError("Applying compression requires preview_id.")
        if self.action == "preview" and self.preview_id is not None:
            raise ValueError("A new preview cannot select an existing preview_id.")
        return self


class CompressionPreview(Resource):
    preview_id: str
    context_version: PositiveInt
    source_message_ids: list[str]
    summary: str
    tokens_before: NonnegativeInt
    tokens_after: NonnegativeInt
    expires_at: datetime
    usage: Usage = Field(default_factory=Usage)


class CompressionPreviewResult(StrictModel):
    action: Literal["preview"] = "preview"
    preview: CompressionPreview


class CompressionApplyResult(StrictModel):
    action: Literal["apply"] = "apply"
    context: Context
    effective_at: Literal["next_turn", "next_model_call"] = "next_turn"


class CompressionCapture(StrictModel):
    session_id: str
    context: Context
    context_epoch: int
    pin_version: int
    history_digest: str
    sources: list[ContextSource]
    retained_ids: list[str]
    selected_text: str
    source_groups: list[list[ContextSource]] = Field(
        default_factory=list, exclude_if=lambda value: not value
    )
    tokens_before: int
    retained_tokens: int
    configuration: RunConfiguration
