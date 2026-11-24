"""Recognize a user's explicit optional delivery clauses at their original offsets."""

import re
from bisect import bisect_right
from collections.abc import Iterable, Iterator, Sequence

from zeekagent.domain.hyper_source_text import addressed_instructions, prose_sentences

_LABEL = (
    r"(?:optional(?:\s+(?:item|outcome))?|nice[- ]to[- ]have|\u53ef\u9009(?:\u9879|\u9700\u6c42)?)"
)
_HINT = re.compile(r"optional|nice[- ]to|time|\u53ef\u9009|\u65f6\u95f4|\u4f59\u529b", re.I)
_MARKER = re.compile(
    rf"(?:{_LABEL}\s*[:\uff1a]|\[{_LABEL}\]|"
    r"(?:if\s+time\s+(?:permits|allows)|if\s+there(?:'s|\s+is)\s+time|time\s+permitting)\s*[,\uff0c:]|"
    r"(?:(?:\u5982\u679c|\u82e5)?(?:\u65f6\u95f4\u5141\u8bb8|\u6709\u4f59\u529b|\u6709\u65f6\u95f4))"
    r"(?:\u7684\u8bdd)?\s*[,\uff0c:\uff1a])\s*",
    re.I,
)
_BULLET = re.compile(r"(?:[-*+]|\d+[.)])\s+")
_NUMBERED_PREFIX = re.compile(r" {0,3}\d+\.[ \t]+")
_OBLIGATION = re.compile(
    r"\b(?:but|however|must|mandatory|required)\b|\u4f46|\u5fc5\u987b|\u52a1\u5fc5|\u4e00\u5b9a\u8981",
    re.I,
)


def _declarations(text: str) -> Iterator[tuple[int, int, int, int]]:
    if not _HINT.search(text):
        return
    addressed = {start: body for _, start, body, _ in addressed_instructions(text)}
    line_start = previous = 0
    for start, stop, end in prose_sentences(text):
        raw = text[start:stop]
        newline = text.rfind("\n", previous, start)
        if newline >= 0:
            line_start = newline + 1
        previous = start
        if text.startswith(("    ", "\t"), line_start) or text[stop:end] in ("?", "\uff1f"):
            continue
        left = start + len(raw) - len(raw.lstrip())
        body = addressed.get(start, addressed.get(left, left))
        while body < stop and text[body].isspace():
            body += 1
        if bullet := _BULLET.match(text, body, stop):
            body = bullet.end()
        marker = _MARKER.match(text, body, stop)
        if (
            marker
            and text[marker.end() : stop].strip()
            and not _OBLIGATION.search(text, marker.end(), stop)
        ):
            if _NUMBERED_PREFIX.fullmatch(text, line_start, left):
                numbered = text[line_start:left]
                left = line_start + len(numbered) - len(numbered.lstrip())
            body_end = stop - (len(raw) - len(raw.rstrip()))
            right = end if text[stop:end].strip() else body_end
            yield left, marker.end(), body_end, right


def optional_ranges(text: str) -> list[tuple[int, int]]:
    return [(left, right) for left, _, _, right in _declarations(text)]


def optional_quote_ranges(
    text: str, recorded: set[tuple[int, int]]
) -> dict[tuple[int, int], tuple[int, int]]:
    """Keep a quoted optional outcome with its original label and punctuation."""
    aliases = {}
    if recorded:
        for left, body, stop, right in _declarations(text):
            if (left, right) in recorded:
                for quote in ((body, stop), (body, right), (left, stop)):
                    aliases[quote] = (left, right)
    return aliases


def split_optional_ranges(
    text: str, ranges: Iterable[tuple[int, int]], optional: Sequence[tuple[int, int]]
) -> Iterator[tuple[int, int]]:
    """Split within the recipient's granted range, without adding neighbouring instructions."""
    cuts = [bound for extent in optional for bound in extent]
    for start, end in ranges:
        cursor = start
        for stop in cuts[bisect_right(cuts, start) : bisect_right(cuts, end - 1)]:
            value = text[cursor:stop]
            if value.strip():
                yield cursor + len(value) - len(value.lstrip()), cursor + len(value.rstrip())
            cursor = stop
        if cursor == start:
            yield start, end
        elif (value := text[cursor:end]).strip():
            yield cursor + len(value) - len(value.lstrip()), cursor + len(value.rstrip())
