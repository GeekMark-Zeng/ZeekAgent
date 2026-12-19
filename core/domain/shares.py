"""Exact local publication previews and explicit GitHub publication requests."""

from datetime import datetime
from typing import Literal

from zeekagent.domain.exports import ExportOptions
from zeekagent.domain.models import StrictModel
from zeekagent.domain.operations import Digest
from zeekagent.domain.resources import NonemptyString, Resource

Visibility = Literal["public", "secret"]


class ShareFile(StrictModel):
    name: str
    content: str


class SharePreview(Resource):
    preview_id: NonemptyString
    visibility: Visibility = "public"
    description: str = ""
    content_digest: Digest
    files: list[ShareFile]
    excluded_artifact_ids: list[str]
    expires_at: datetime


class SharePreviewCreate(StrictModel):
    visibility: Visibility = "public"
    description: str = ""
    options: ExportOptions


class ShareCreate(StrictModel):
    preview_id: NonemptyString
    content_digest: Digest
    visibility: Visibility = "public"
    credential_ref: NonemptyString
