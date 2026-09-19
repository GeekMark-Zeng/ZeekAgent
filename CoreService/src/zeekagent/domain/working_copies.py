"""Working copy resources and bounded capture settings."""

from datetime import datetime
from typing import Literal

from pydantic import Field, field_validator

from zeekagent.domain.file_snapshots import validate_snapshot_path
from zeekagent.domain.models import Diagnostic, PositiveInt, StrictModel
from zeekagent.domain.resources import Resource


class WorkingCopySettings(StrictModel):
    max_file_bytes: PositiveInt = 64 * 1024 * 1024
    max_files: PositiveInt = 100000
    max_total_bytes: PositiveInt = 2 * 1024 * 1024 * 1024
    prepare_timeout_seconds: PositiveInt = 300
    capture_attempts: PositiveInt = 3
    max_diff_bytes: PositiveInt = 1024 * 1024
    max_diff_lines: PositiveInt = 10000
    exclude: list[str] = Field(default_factory=list)
    include: list[str] = Field(default_factory=list)

    @field_validator("exclude")
    @classmethod
    def additive_exclusions(cls, values: list[str]) -> list[str]:
        if any(not value or value.startswith("!") for value in values):
            raise ValueError("Exclusions must be nonempty additive patterns.")
        return values

    @field_validator("include")
    @classmethod
    def exact_includes(cls, values: list[str]) -> list[str]:
        for value in values:
            validate_snapshot_path(value)
            if any(char in value for char in "*?["):
                raise ValueError("Include exceptions require exact relative file paths.")
        return values


class WorkingCopy(Resource):
    storage_mode: Literal["managed", "workspace"] = "managed"
    workspace_id: str
    session_id: str
    root_path: str
    kind: Literal["worktree", "snapshot"]
    base_snapshot_id: str
    base_head: str | None = None
    status: Literal["preparing", "ready", "failed", "unavailable"] = "preparing"
    job_id: str
    captured_at: datetime | None = None
    capture_job_id: str | None = None
    initial_snapshot_id: str | None = None
    diagnostics: list[Diagnostic] = Field(default_factory=list)
