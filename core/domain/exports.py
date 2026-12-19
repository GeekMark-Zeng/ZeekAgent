"""Conversation export options and public transcript inputs."""

from datetime import datetime
from typing import Literal

from pydantic import Field, StrictBool

from zeekagent.domain.artifacts import Artifact
from zeekagent.domain.execution import Attempt, Invocation
from zeekagent.domain.models import PositiveInt, StrictModel
from zeekagent.domain.operations import Operation
from zeekagent.domain.resources import Message, Session

ExportFormat = Literal["html", "markdown", "json"]


class ExportSettings(StrictModel):
    max_bytes: PositiveInt = 64 * 1024 * 1024
    gist_file_bytes: PositiveInt = 1024 * 1024
    gist_total_bytes: PositiveInt = 5 * 1024 * 1024
    gist_max_files: PositiveInt = 20
    preview_ttl_seconds: PositiveInt = 1800


class ExportOptions(StrictModel):
    format: ExportFormat
    include_subagent_details: StrictBool = False
    include_artifacts: StrictBool = False
    include_images: StrictBool = False


class ExportDocument(StrictModel):
    schema_version: Literal["1.0"] = "1.0"
    captured_at: datetime
    session: Session
    messages: list[Message]
    invocations: list[Invocation] = Field(default_factory=list)
    attempts: list[Attempt] = Field(default_factory=list)
    operations: list[Operation] = Field(default_factory=list)


class ExportPayload(StrictModel):
    document: ExportDocument
    options: ExportOptions
    artifacts: list[Artifact]
    excluded_artifact_ids: list[str]
    artifact_id: str
