"""Index prior source observations only when both immutable manifests still match."""

import json
from typing import Any

from sqlalchemy import select

from zeekagent.domain.file_snapshots import FileManifest
from zeekagent.domain.resources import Message
from zeekagent.modules.storage.api.context_tables import contexts
from zeekagent.modules.storage.api.history_queries import message_view
from zeekagent.modules.storage.api.transactions import Database


def observed_sources(records: list[dict[str, Any]]) -> set[tuple[str, int, str]]:
    result: set[tuple[str, int, str]] = set()
    for record in records:
        diagnostics = record.get("diagnostics", [])
        if record.get("kind") != "observed" or any(
            item.get("code")
            in {"context_compressed", "context_summary_reused", "context_manual_summary_applied"}
            for item in diagnostics
        ):
            continue
        previewed = {
            item.get("details", {}).get("message_id")
            for item in diagnostics
            if item.get("code") == "tool_output_preview"
        }
        result.update(
            (source["id"], source["version"], source["digest"])
            for source in record.get("message_sources", [])
            if source["id"] not in previewed
        )
    return result


async def unchanged_review_sources(
    database: Database,
    session_id: str,
    invocation_id: str | None,
    before: FileManifest,
    after: FileManifest,
) -> list[dict[str, Any]]:
    """Metadata supports retained judgments; it does not establish a new passing check."""
    if not invocation_id:
        return []
    left, right = ({entry.path: entry for entry in tree.files} for tree in (before, after))
    unchanged = {path: entry for path, entry in left.items() if right.get(path) == entry}
    if not unchanged:
        return []
    async with database.engine.connect() as connection:
        values = await connection.scalars(
            message_view(session_id, invocation_id=invocation_id, role="tool")
        )
        messages = [Message.model_validate(value) for value in values]
        records = list(
            await connection.scalars(
                select(contexts.c.snapshot_json).where(
                    contexts.c.session_id == session_id,
                    contexts.c.invocation_id == invocation_id,
                )
            )
        )
    visible = observed_sources(records)
    ranges: dict[tuple[str, int], list[tuple[int, int]]] = {}
    observed: dict[str, dict[str, Any]] = {}
    for message in messages:
        if (message.id, message.version, message.content_digest) not in visible:
            continue
        for block in message.content_blocks:
            if (
                block.type != "tool_result"
                or block.tool_name != "read_file"
                or not isinstance(block.data, dict)
                or block.data.get("status") != "success"
                or not block.text
            ):
                continue
            try:
                data = json.loads(block.text)
            except ValueError:
                continue
            if not isinstance(data, dict) or not isinstance(data.get("path"), str):
                continue
            entry = unchanged.get(data["path"])
            total, text, start = data.get("total_lines"), data.get("text"), data.get("start_line")
            if (
                entry is None
                or data.get("digest") != entry.digest
                or type(start) is not int
                or start < 1
                or type(total) is not int
                or total < 0
                or not isinstance(text, str)
            ):
                continue
            end = start + len(text.splitlines()) - 1
            if end > total or data.get("next_line", True) != (end + 1 if end < total else None):
                continue
            ranges.setdefault((entry.path, total), []).append((start, end))
    for (path, total), pages in ranges.items():
        next_line = 1
        for start, end in sorted(pages):
            if start > next_line:
                break
            next_line = max(next_line, end + 1)
        if next_line == total + 1:
            observed[path] = {
                "path": path,
                "digest": unchanged[path].digest,
                "complete": True,
                "line_count": total,
            }
    return [observed[path] for path in sorted(observed)]
