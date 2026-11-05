"""Passive, bounded content for the Studio workspace file inspector."""

from typing import Literal

from pydantic import Field

from zeekagent.domain.change_views import ChangeTextPage
from zeekagent.domain.models import StrictModel


class WorkspacePreviewEntry(StrictModel):
    path: str
    kind: Literal["directory", "file"]


class WorkspacePreview(StrictModel):
    path: str
    kind: Literal["directory", "text", "image", "binary"]
    entries: list[WorkspacePreviewEntry] = Field(default_factory=list)
    next_offset: int | None = None
    text: str | None = None
    page: ChangeTextPage | None = None
    media_type: str | None = None
    content_base64: str | None = None
    byte_length: int = 0
    truncated: bool = False
