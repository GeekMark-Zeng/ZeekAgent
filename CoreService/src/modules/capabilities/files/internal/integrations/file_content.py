"""Project bounded UTF-8 pages from verified immutable bytes."""

from typing import Any

from zeekagent.domain.encoded_files import MAX_READ_LINES
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.modules.contracts.api.blob_identity import content_digest


def read_text_page(
    data: bytes, path: str, start_line: int, max_lines: int | None, max_output_bytes: int
) -> dict[str, Any]:
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise ServiceError(ErrorCode.INVALID_REQUEST, "The file is not UTF-8 text.", 422) from None
    if "\x00" in text:
        raise ServiceError(ErrorCode.INVALID_REQUEST, "The file contains binary content.", 422)
    lines = text.splitlines(keepends=True)
    if max_lines is None:
        remaining = len(lines) - start_line + 1
        max_lines = (
            MAX_READ_LINES
            if remaining <= MAX_READ_LINES
            and len("".join(lines[start_line - 1 :]).encode("utf-8")) <= max_output_bytes
            else 200
        )
    selected: list[str] = []
    size = 0
    for line in lines[start_line - 1 : start_line - 1 + max_lines]:
        size += len(line.encode("utf-8"))
        if size > max_output_bytes:
            if not selected:
                raise ServiceError(
                    ErrorCode.CAPACITY_EXCEEDED, "One line exceeds the output limit.", 413
                )
            break
        selected.append(line)
    next_line = start_line + len(selected)
    return {
        "path": path,
        "digest": content_digest(data),
        "text": "".join(selected),
        "start_line": start_line,
        "total_lines": len(lines),
        "next_line": next_line if next_line <= len(lines) else None,
    }
