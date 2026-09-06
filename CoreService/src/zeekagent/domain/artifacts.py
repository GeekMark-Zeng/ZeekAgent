"""Immutable byte artifacts and bounded upload metadata."""

from typing import Annotated, Literal

from pydantic import Field, JsonValue

from zeekagent.domain.models import StrictModel
from zeekagent.domain.resources import Page, Resource


class ArtifactUploadMetadata(StrictModel):
    purpose: Literal["message", "import", "evidence"] = "message"
    session_id: Annotated[str, Field(min_length=1)] | None = None
    filename: str | None = None


class Artifact(Resource):
    digest: Annotated[str, Field(pattern=r"^sha256:[a-f0-9]{64}$")]
    media_type: str
    byte_length: Annotated[int, Field(ge=0)]
    filename: str | None = None
    status: Literal["preparing", "ready", "unavailable"]
    content_url: str
    origin: dict[str, JsonValue]


ArtifactPage = Page[Artifact]
