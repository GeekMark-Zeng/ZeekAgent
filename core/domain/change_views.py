"""Read-only projections for live Git changes and recorded execution changes."""

from datetime import datetime
from typing import Annotated, Literal

from pydantic import Field, field_validator

from zeekagent.domain.file_snapshots import Digest, validate_snapshot_path
from zeekagent.domain.models import StrictModel
from zeekagent.domain.runs import RunStatus

GitChangeArea = Literal["staged", "unstaged", "untracked", "conflicted"]
ChangeOmission = Literal[
    "binary",
    "size_limit",
    "line_limit",
    "comparison_limit",
    "metadata_only",
    "snapshot_unavailable",
    "intervening_changes",
    "conflict",
]
LineCount = Annotated[int, Field(ge=0)]
ChangeView = Literal["diff", "full", "before", "after"]
RowKind = Literal["normal", "added", "removed", "context"]
ChangeSpan = tuple[str, int, int, int, int]
ReviewRange = Annotated[list[LineCount], Field(min_length=5, max_length=5)]


class ChangeTextRow(StrictModel):
    number: LineCount | None
    content: str
    kind: RowKind
    continuation: bool = False
    no_newline: bool = False


class ChangeTextPage(StrictModel):
    document_id: str
    view: ChangeView
    offset: LineCount
    total_rows: LineCount
    page_size: LineCount
    rows: list[ChangeTextRow]
    comparison_status: Literal["ready", "pending", "unavailable"]
    change_spans: list[ReviewRange] | None = Field(
        default=None,
        max_length=4096,
        exclude_if=lambda value: value is None,
        description=(
            "Optional first-page change index. Each entry contains the zero-based display "
            "offset, removed rows, added rows, removed source lines and added source lines."
        ),
    )


class GitChangedFile(StrictModel):
    path: str
    area: GitChangeArea
    status: str
    added_lines: LineCount | None = None
    deleted_lines: LineCount | None = None
    binary: bool = False


class WorkspaceGitChanges(StrictModel):
    workspace_id: str
    state: Literal["ready", "not_repository"]
    branch: str | None = None
    head: str | None = None
    revision: Digest | None = None
    files: list[GitChangedFile] = Field(default_factory=list)
    total: LineCount = 0
    next_offset: LineCount | None = None
    checked_at: datetime


class RecordedFileChange(StrictModel):
    path: str
    kind: Literal["add", "modify", "delete"]
    before_hash: Digest | None = None
    after_hash: Digest | None = None
    before_artifact_id: str | None = None
    after_artifact_id: str | None = None
    continuous: bool = True
    added_lines: LineCount | None = None
    deleted_lines: LineCount | None = None
    line_stats_unavailable: str | None = None

    _path = field_validator("path")(validate_snapshot_path)


class RunChanges(StrictModel):
    run_id: str
    session_id: str
    status: RunStatus
    revision: Digest
    files: list[RecordedFileChange]
    total: LineCount
    next_offset: LineCount | None = None
    unknown_operations: LineCount = 0
    active_operations: LineCount = 0


class FileChangePreview(StrictModel):
    path: str
    page: ChangeTextPage | None = None
    diff: str = ""
    added_lines: LineCount | None = None
    deleted_lines: LineCount | None = None
    binary: bool = False
    truncated: bool = False
    omitted_reason: ChangeOmission | None = None
    before_artifact_id: str | None = None
    after_artifact_id: str | None = None
