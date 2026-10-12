"""Immutable proposals, exact review selections, and target preconditions."""

from typing import Annotated, Literal, Self

from pydantic import Field, StrictBool, field_validator, model_validator

from zeekagent.domain.file_snapshots import Digest, ImmutableManifestModel, validate_snapshot_path
from zeekagent.domain.models import StrictModel
from zeekagent.domain.resources import NonemptyString, Page, Resource


class FileState(ImmutableManifestModel):
    kind: Literal["file", "directory"]
    digest: Digest | None = None
    byte_length: Annotated[int, Field(ge=0)] | None = None
    executable: bool | None = None

    @model_validator(mode="after")
    def fields_match_kind(self) -> Self:
        values = (self.digest, self.byte_length, self.executable)
        if self.kind == "file" and any(value is None for value in values):
            raise ValueError("File states require content length, digest and executable flag.")
        if self.kind == "directory" and any(value is not None for value in values):
            raise ValueError("Directory states do not contain file attributes.")
        return self


class ChangeFile(StrictModel):
    id: NonemptyString
    path: str
    old_path: str | None = None
    kind: Literal["add", "modify", "delete", "rename", "binary"]
    before_hash: Digest | None
    after_hash: Digest | None
    binary: bool = False
    before_state: FileState | None
    after_state: FileState | None
    dependency_file_ids: list[str] = Field(default_factory=list)
    diff_artifact_id: str | None = None
    before_artifact_id: str | None = None
    after_artifact_id: str | None = None
    diff_omitted_reason: Literal["binary", "size_limit", "line_limit", "metadata_only"] | None = (
        None
    )

    _path = field_validator("path")(validate_snapshot_path)


class ChangeSet(Resource):
    working_copy_id: str
    base_snapshot_id: str
    proposal_snapshot_id: str
    digest: Digest
    status: Literal["ready"]
    file_count: Annotated[int, Field(ge=0)]


class ChangeSetCreate(StrictModel):
    base_snapshot_id: str | None = None
    refresh_target_base: StrictBool = False

    @model_validator(mode="after")
    def one_baseline_strategy(self) -> Self:
        if self.refresh_target_base and self.base_snapshot_id is not None:
            raise ValueError("Refreshing the target baseline cannot name an existing baseline.")
        return self


ChangeSetPage = Page[ChangeSet]
ChangeFilePage = Page[ChangeFile]
