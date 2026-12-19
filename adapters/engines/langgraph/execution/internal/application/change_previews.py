"""Bounded text diffs plus complete immutable before/after content references."""

import difflib

from sqlalchemy import select

from zeekagent.adapters.engines.langgraph.execution.internal.application.working_copies import (
    WorkingCopyService,
    owned_thread,
)
from zeekagent.adapters.filesystem.api.workspace_git import CaptureControl
from zeekagent.adapters.storage.api.artifact_tables import artifacts
from zeekagent.adapters.storage.api.operation_tables import retention_pins
from zeekagent.adapters.storage.api.transactions import Transaction
from zeekagent.domain.changes import ChangeFile
from zeekagent.domain.serialization import content_digest


async def publish_diffs(
    copies: WorkingCopyService,
    files: list[ChangeFile],
    changeset_id: str,
    session_id: str,
    job_id: str,
    control: CaptureControl,
) -> None:
    settings = copies.settings.working_copies
    for item in files:
        control.check()
        if item.binary:
            item.diff_omitted_reason = "binary"
            continue
        if item.before_hash == item.after_hash:
            item.diff_omitted_reason = "metadata_only"
            continue
        size = sum(
            state.byte_length or 0 for state in (item.before_state, item.after_state) if state
        )
        if size > settings.max_diff_bytes:
            item.diff_omitted_reason = "size_limit"
            continue

        def render(item: ChangeFile = item) -> bytes | None:
            texts = []
            for state in (item.before_state, item.after_state):
                data = (
                    copies.store.blobs.read(state.digest, state.byte_length)
                    if state and state.digest is not None and state.byte_length is not None
                    else b""
                )
                texts.append(data.decode("utf-8").splitlines(keepends=True))
            if sum(map(len, texts)) > settings.max_diff_lines:
                return None
            lines = difflib.unified_diff(
                texts[0],
                texts[1],
                fromfile="a/" + (item.old_path or item.path),
                tofile="b/" + item.path,
            )
            return "".join(
                line if line.endswith("\n") else line + "\n\\ No newline at end of file\n"
                for line in lines
            ).encode("utf-8")

        data = await owned_thread(render, control)
        if data is None:
            item.diff_omitted_reason = "line_limit"
        elif len(data) > settings.max_diff_bytes:
            item.diff_omitted_reason = "size_limit"
        else:
            identifier = "artifact_" + content_digest([changeset_id, item.id, "diff"])[7:]
            artifact = await copies.artifacts.publish_generated(
                identifier, job_id, session_id, data, "text/x-diff", "change.diff"
            )
            item.diff_artifact_id = artifact.id


async def link_contents(
    transaction: Transaction, before_id: str, after_id: str, files: list[ChangeFile]
) -> None:
    rows = (
        await transaction.connection.execute(
            select(retention_pins.c.owner_id, artifacts.c.id, artifacts.c.snapshot_json)
            .join(artifacts, artifacts.c.id == retention_pins.c.target_id)
            .where(
                retention_pins.c.owner_kind == "snapshot",
                retention_pins.c.target_kind == "artifact",
                retention_pins.c.owner_id.in_([before_id, after_id]),
            )
        )
    ).all()
    lookup = {(row.owner_id, row.snapshot_json["digest"]): row.id for row in rows}
    for item in files:
        item.before_artifact_id = lookup.get((before_id, item.before_hash))
        item.after_artifact_id = lookup.get((after_id, item.after_hash))
