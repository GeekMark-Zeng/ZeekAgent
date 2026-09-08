"""Explicit previews for a new run on a retained execution thread."""

from datetime import datetime
from typing import Literal

from pydantic import Field

from zeekagent.domain.changes import ChangeFile
from zeekagent.domain.models import PositiveInt, StrictModel
from zeekagent.domain.operations import Digest, Operation
from zeekagent.domain.resources import Resource
from zeekagent.domain.runs import CheckpointRef


class PreparedReplayRequest(StrictModel):
    expected_version: PositiveInt
    expected_generation: PositiveInt
    checkpoint_ref: CheckpointRef


class ResumePreviewCreate(StrictModel):
    expected_generation: PositiveInt
    checkpoint_ref: CheckpointRef


class ResumePreview(Resource):
    preview_id: str
    side_effects: list[Operation]
    file_differences: list[ChangeFile]
    source_run_id: str
    source_version: PositiveInt
    session_id: str
    checkpoint_ref: CheckpointRef
    checkpoint_generation: PositiveInt
    impact_digest: Digest
    expires_at: datetime
    filesystem_action: Literal["keep_current_copy"] = "keep_current_copy"
    working_copy_id: str | None = None
    current_snapshot_id: str | None = None
    comparison_snapshot_id: str | None = None
    comparison_kind: Literal["run_baseline", "copy_baseline", "no_workspace"]
    changed_paths: list[str] = Field(default_factory=list)
    prior_operation_ids: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
