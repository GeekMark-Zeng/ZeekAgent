"""Explicit Git mutations against registered repositories and managed working copies."""

from typing import Annotated, Literal

from pydantic import Field, StrictBool, model_validator

from zeekagent.domain.file_snapshots import SnapshotBlob
from zeekagent.domain.models import StrictModel
from zeekagent.domain.resources import NonemptyString, _nonnullable_schema


class GitOperationCreate(StrictModel):
    action: Literal["commit", "push", "pull"]
    target: NonemptyString
    branch: Annotated[str, Field(min_length=1, max_length=255)]
    expected_head: Annotated[str, Field(pattern=r"^(?:[a-f0-9]{40}|[a-f0-9]{64}|unborn)$")]
    message: Annotated[str, Field(min_length=1, max_length=8192)] | None = Field(
        default=None, exclude_if=lambda value: value is None, json_schema_extra=_nonnullable_schema
    )
    remote: Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")] | None = Field(
        default=None, exclude_if=lambda value: value is None, json_schema_extra=_nonnullable_schema
    )
    force: StrictBool = False

    @model_validator(mode="after")
    def action_fields(self) -> "GitOperationCreate":
        if self.branch.startswith("-") or any(ord(character) < 32 for character in self.branch):
            raise ValueError("Use a literal branch name.")
        if any(
            name in self.model_fields_set and getattr(self, name) is None
            for name in ("message", "remote")
        ):
            raise ValueError("Omit unused Git parameters instead of setting them to null.")
        if self.action == "commit" and (not self.message or not self.message.strip()):
            raise ValueError("A commit requires a nonblank message.")
        if self.action != "commit" and self.remote is None:
            raise ValueError("Push and pull require an explicit configured remote.")
        if self.force and self.action != "push":
            raise ValueError("Only push supports force.")
        if self.action != "commit" and self.expected_head == "unborn":
            raise ValueError("Create an initial commit before synchronizing a remote.")
        return self


class GitTarget(StrictModel):
    workspace_id: str
    root: str
    git_directory: str
    common_directory: str
    device: int
    inode: int
    head: str
    local_branch: str | None
    working_copy_id: str | None = None
    session_id: str | None = None
    remote_url: str | None = None
    remote_head: str | None = None
    index_digest: str
    index_bytes: int
    index_artifact_id: str | None = None


class GitJobPayload(StrictModel):
    request: GitOperationCreate
    target: GitTarget
    prepared_index_digest: str | None = None
    prepared_index_bytes: int | None = None
    tree: str | None = None
    commit: str | None = None
    copy_snapshot: SnapshotBlob | None = None
