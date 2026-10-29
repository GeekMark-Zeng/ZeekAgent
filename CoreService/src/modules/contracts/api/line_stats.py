"""Deterministic line comparisons for immutable byte pairs."""

import codecs
import difflib
from collections import Counter
from typing import Any

MAX_MATCHES = 2_000_000


def text_lines(data: bytes) -> list[str]:
    """Decode Unicode text by its explicit BOM, never by its filename extension."""
    encoding = (
        "utf-32"
        if data.startswith((codecs.BOM_UTF32_LE, codecs.BOM_UTF32_BE))
        else "utf-16"
        if data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE))
        else "utf-8-sig"
    )
    value = data.decode(encoding)
    if any(ord(char) < 32 and char not in "\t\r\n\f" for char in value):
        raise ValueError("Binary content")
    return value.splitlines(keepends=True)


def count_lines(before: bytes, after: bytes) -> dict[str, Any]:
    try:
        left, right = (text_lines(value) for value in (before, after))
    except (UnicodeError, ValueError):
        return {"line_stats_unavailable": "binary_or_non_utf8"}
    # Trim unchanged edges before bounding repetitive-content matching work.
    start = 0
    while start < min(len(left), len(right)) and left[start] == right[start]:
        start += 1
    left, right = left[start:], right[start:]
    end = 0
    while end < min(len(left), len(right)) and left[-end - 1] == right[-end - 1]:
        end += 1
    if end:
        left, right = left[:-end], right[:-end]
    counts = Counter(right)
    if sum(counts[line] for line in left) > MAX_MATCHES:
        return {"line_stats_unavailable": "comparison_limit"}
    added = deleted = 0
    for kind, a, b, c, d in difflib.SequenceMatcher(
        None, left, right, autojunk=False
    ).get_opcodes():
        if kind != "equal":
            added += d - c
            deleted += b - a
    return {"added_lines": added, "deleted_lines": deleted}
