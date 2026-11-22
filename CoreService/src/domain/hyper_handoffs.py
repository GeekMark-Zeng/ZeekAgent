"""An exact workspace file and recipient selected by the local user."""

from typing import Literal, Self

from pydantic import Field, field_validator, model_validator

from zeekagent.domain.file_snapshots import Digest, validate_snapshot_path
from zeekagent.domain.models import PositiveInt, StrictModel
from zeekagent.domain.resources import NonemptyString


class HyperFileHandoff(StrictModel):
    producer_workspace_id: NonemptyString
    recipient_workspace_id: NonemptyString
    path: NonemptyString
    required_result: NonemptyString | None = None

    @field_validator("path")
    @classmethod
    def workspace_file(cls, value: str) -> str:
        return validate_snapshot_path(value)

    @field_validator("required_result")
    @classmethod
    def named_result(cls, value: str | None) -> str | None:
        if value is not None and not value.strip():
            raise ValueError("The delivery purpose cannot be blank.")
        return value.strip() if value else None

    @model_validator(mode="after")
    def directed(self) -> Self:
        if self.producer_workspace_id == self.recipient_workspace_id:
            raise ValueError("Select two different workspaces.")
        return self


class HyperHandoffReference(StrictModel):
    id: NonemptyString
    path: NonemptyString
    digest: Digest
    publication_version: PositiveInt


class HyperHandoffFileSource(StrictModel):
    workspace_id: NonemptyString
    session_id: NonemptyString
    run_id: NonemptyString
    generation: PositiveInt
    message_id: NonemptyString
    path: NonemptyString
    digest: Digest
    revalidated: bool


class HyperFileHandoffState(HyperFileHandoff):
    id: NonemptyString
    version: PositiveInt
    status: Literal["active", "revoked", "review_required", "superseded"]
    producer_name: str
    recipient_name: str


class ReadHandoffInput(StrictModel):
    handoff_id: NonemptyString
    offset: int = Field(default=0, ge=0, strict=True)
    length: int = Field(default=16384, ge=1, le=32768, strict=True)
    encoding: Literal["utf8", "base64"] = "utf8"


class ListHandoffsInput(StrictModel):
    after: NonemptyString | None = None
    limit: int = Field(default=50, ge=1, le=100, strict=True)
