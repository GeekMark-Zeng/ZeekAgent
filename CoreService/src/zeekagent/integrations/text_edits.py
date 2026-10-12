"""Validate ordered exact replacements in memory before committing any file bytes."""

from collections.abc import Callable
from typing import Any

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.file_tools import BatchedEditFileInput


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
            raise ServiceError(
                ErrorCode.MERGE_CONFLICT,
                f"Edit {index} matches {count} locations; it must match once unless replace_all "
                "is true. No changes were written. Check the current text and resubmit the batch.",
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
