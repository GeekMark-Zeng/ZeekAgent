"""Index prior source observations only when both immutable manifests still match."""

import json
from typing import Any

from zeekagent.domain.file_snapshots import FileManifest
from zeekagent.domain.resources import Message
from zeekagent.persistence.history_queries import message_view
from zeekagent.persistence.transactions import Database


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
    observed: dict[str, dict[str, Any]] = {}
    for message in messages:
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
            total, text = data.get("total_lines"), data.get("text")
            if (
                entry is None
                or data.get("digest") != entry.digest
                or type(data.get("start_line")) is not int
                or data["start_line"] != 1
                or data.get("next_line", True) is not None
                or type(total) is not int
                or total < 0
                or not isinstance(text, str)
                or len(text.splitlines()) != total
            ):
                continue
            observed[entry.path] = {"path": entry.path, "digest": entry.digest, "complete": True}
    return [observed[path] for path in sorted(observed)]
