"""Validate ordered exact replacements in memory before committing any file bytes."""

from collections.abc import Callable
from typing import Any

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.file_tools import BatchedEditFileInput


def _match_positions(content: str, needle: str) -> str:
    positions = []
    offset = 0
    for _ in range(5):
        start = content.find(needle, offset)
        if start < 0:
            break
        line = content.count("\n", 0, start) + 1
        column = start - content.rfind("\n", 0, start)
        positions.append(f"{line}:{column}")
        offset = start + len(needle)
    return ", ".join(positions)


def _indentation_hint(content: str, old_text: str) -> str:
    first_line = old_text.partition("\n")[0].removesuffix("\r")
    body = first_line.lstrip(" \t")
    if not body:
        return ""
    position = content.find(body)
    if position < 0 or content.find(body, position + 1) >= 0:
        return ""
    start = content.rfind("\n", 0, position) + 1
    prefix = content[start:position]
    end = position + len(body)
    if prefix.strip(" \t") or prefix + body == first_line:
        return ""
    if end < len(content) and not content.startswith(("\n", "\r\n"), end):
        return ""
    line = content.count("\n", 0, start) + 1
    indent = f"{len(prefix)} spaces" if "\t" not in prefix else repr(prefix[:64])
    return f"The first line's text occurs at line {line} with indentation {indent}. "


def apply_text_edits(
    content: str,
    arguments: dict[str, Any],
    max_bytes: int,
    check: Callable[[], None] | None = None,
) -> str:
    request = BatchedEditFileInput.model_validate(arguments)
    byte_length = len(content.encode("utf-8"))
    for index, edit in enumerate(request.edits, start=1):
        if check is not None:
            check()
        count = content.count(edit.old_text)
        if count == 0 or (count != 1 and not edit.replace_all):
            if count:
                hint = (
                    "Matching starts at 1-based line:column "
                    f"{_match_positions(content, edit.old_text)}"
                    + (" (first 5). " if count > 5 else ". ")
                    + "Use surrounding text for one unique match, or replace_all only when "
                    "every occurrence should change. "
                )
            else:
                hint = "Check exact whitespace and the text produced by earlier edits in memory. "
                hint += _indentation_hint(content, edit.old_text)
            if index > 1 and count:
                hint += "Positions refer to the text after earlier edits in memory. "
            raise ServiceError(
                ErrorCode.MERGE_CONFLICT,
                f"Edit {index} matches {count} locations; it must match once unless replace_all "
                "is true. No changes were written; expected_digest is unchanged. " + hint,
                409,
                details={
                    "reason": "edit_match_conflict",
                    "edit_index": index,
                    "matches": count,
                    "file_changed": False,
                },
            )
        try:
            byte_length += count * (
                len(edit.new_text.encode("utf-8")) - len(edit.old_text.encode("utf-8"))
            )
        except UnicodeEncodeError:
            raise ServiceError(
                ErrorCode.INVALID_REQUEST, "The edit is not valid UTF-8 text.", 422
            ) from None
        if byte_length > max_bytes:
            raise ServiceError(
                ErrorCode.CAPACITY_EXCEEDED,
                f"Edit {index} exceeds the file limit. No changes were written.",
                413,
                details={"reason": "edit_size_limit", "edit_index": index, "file_changed": False},
            )
        content = content.replace(edit.old_text, edit.new_text)
    return content
