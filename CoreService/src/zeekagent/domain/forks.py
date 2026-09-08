"""Frozen message-prefix previews and explicitly selected isolated fork boundaries."""

from datetime import datetime
from typing import Literal

from pydantic import Field

from zeekagent.domain.models import Diagnostic, PositiveInt, StrictModel
from zeekagent.domain.operations import Digest
from zeekagent.domain.resources import NonemptyString, Resource, Session


class ForkSettings(StrictModel):
    preview_ttl_seconds: PositiveInt = 1800
    max_preview_messages: PositiveInt = 10000
    max_preview_bytes: PositiveInt = 16 * 1024 * 1024
    max_tree_sessions: PositiveInt = 1000


class ForkPreviewCreate(StrictModel):
    message_id: NonemptyString
    expected_message_version: PositiveInt


class FileBoundary(StrictModel):
    snapshot_id: NonemptyString
    message_id: NonemptyString | None
    message_version: PositiveInt | None
    message_ordinal: int = Field(ge=0)
    at_requested_message: bool
    digest: Digest
    captured_at: datetime
    kind: Literal["worktree", "snapshot"]
    head: str | None
    manifest_artifact_id: NonemptyString | None
    content_url: str | None


class ForkPreview(Resource):
    preview_id: NonemptyString
    history_prefix_hash: Digest
    requested_message_id: NonemptyString
    projection_boundary: NonemptyString | None
    omitted_open_group_ids: list[NonemptyString]
    omitted_message_ids: list[NonemptyString] = Field(default_factory=list)
    file_snapshot_ref: NonemptyString | None
    available_snapshot_ids: list[NonemptyString]
    available_snapshots: list[FileBoundary] = Field(default_factory=list)
    diagnostics: list[Diagnostic] = Field(default_factory=list)
    expires_at: datetime


class ForkCreate(StrictModel):
    preview_id: NonemptyString
    history_prefix_hash: Digest
    file_snapshot_ref: NonemptyString | None
    title: str = ""


class SessionTree(StrictModel):
    root_session_id: NonemptyString
    sessions: list[Session]
    snapshot_cursor: NonemptyString
