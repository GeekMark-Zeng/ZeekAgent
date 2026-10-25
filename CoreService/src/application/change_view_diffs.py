"""Bound text comparisons without scanning or mutating current project files."""

import difflib

from zeekagent.application.change_diffs import binary_content
from zeekagent.application.delivery_line_stats import count_lines
from zeekagent.domain.change_views import FileChangePreview

MAX_PREVIEW_BYTES = 256 * 1024
MAX_INPUT_BYTES = 4 * 1024 * 1024
MAX_INPUT_LINES = 20000


def text_preview(path: str, before: bytes, after: bytes) -> FileChangePreview:
    result = FileChangePreview(path=path)
    if len(before) + len(after) > MAX_INPUT_BYTES:
        result.omitted_reason = "size_limit"
        return result
    if binary_content(before) or binary_content(after):
        result.binary, result.omitted_reason = True, "binary"
        return result
    left, right = [value.decode("utf-8").splitlines(keepends=True) for value in (before, after)]
    if len(left) + len(right) > MAX_INPUT_LINES:
        result.omitted_reason = "line_limit"
        return result
    counts = count_lines(before, after)
    if counts.get("line_stats_unavailable"):
        result.omitted_reason = "comparison_limit"
        return result
    result.added_lines, result.deleted_lines = counts["added_lines"], counts["deleted_lines"]
    chunks: list[str] = []
    size = 0
    for line in difflib.unified_diff(left, right, fromfile="a/" + path, tofile="b/" + path):
        rendered = line if line.endswith("\n") else line + "\n\\ No newline at end of file\n"
        size += len(rendered.encode("utf-8"))
        if size > MAX_PREVIEW_BYTES:
            result.truncated = True
            break
        chunks.append(rendered)
    result.diff = "".join(chunks)
    if before == after:
        result.omitted_reason = "metadata_only"
    return result
