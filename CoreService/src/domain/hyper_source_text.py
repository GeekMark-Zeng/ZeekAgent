"""Locate original obligations by Unicode character offsets, independent of work-item prose."""

import re
from collections.abc import Iterable, Iterator, Sequence
from itertools import pairwise

from zeekagent.domain.hyper_planning import HyperSourceAssignment

_ADDRESS = re.compile(
    r"(?im)(?:^|(?<=[.!?;\u3002\uff01\uff1f\uff1b]))[^\S\r\n]*"
    r"(?:(?:for|to|workspace)\s+|(?:\u7ed9|\u8ba9|\u53d1\u7ed9|\u5de5\u4f5c\u533a)\s*)?"
    r"(?:[\"'`\u201c](?P<quoted>[^\"'`\u201d\r\n]+)[\"'`\u201d]"
    r"|(?P<bare>(?:[a-z]:[\\/]|/|(?:workspace|ws)_)[^\r\n;]*?))[^\S\r\n]*[:\uff1a]"
)


def addressed_ranges(text: str) -> Iterator[tuple[int, int, str]]:
    """An explicit 'For workspace: ...' on a line also covers quotes within that clause."""
    labels = iter(_ADDRESS.finditer(text))
    current = next(labels, None)
    while current is not None:
        following = next(labels, None)
        end = following.start() if following else len(text)
        newline = text.find("\n", current.end(), end)
        yield (
            current.start(),
            newline if newline >= 0 else end,
            (current.group("quoted") or current.group("bare")).strip(),
        )
        current = following


def source_passages(
    text: str,
    assignments: Sequence[HyperSourceAssignment] = (),
    prior_boundaries: Iterable[int] = (),
) -> list[tuple[int, int, HyperSourceAssignment | None]]:
    matches: list[tuple[int, int, HyperSourceAssignment]] = []
    for assignment in assignments:
        quote = assignment.quote
        if not quote.strip():
            raise ValueError("source_quote_missing")
        start = text.find(quote)
        if assignment.occurrence is None:
            if start >= 0 and text.find(quote, start + 1) >= 0:
                raise ValueError("source_quote_ambiguous")
        else:
            for _ in range(1, assignment.occurrence):
                if start < 0:
                    break
                start = text.find(quote, start + 1)
        if start < 0:
            raise ValueError("source_quote_missing")
        matches.append((start, start + len(quote), assignment))
    matches.sort(key=lambda match: match[0])
    if any(previous[1] > current[0] for previous, current in pairwise(matches)):
        raise ValueError("source_quotes_overlap")
    # Preserve user line breaks and previously distinguished obligations during replanning.
    # Unquoted words always remain visible, including a shared result missing from every task.
    cuts = {0, len(text), *prior_boundaries}
    cuts.update(match.end() for match in re.finditer(r"\r\n|[\r\n]", text))
    for begin, end, _assignment in matches:
        cuts.update((begin, end))
    boundaries = sorted(cuts)
    result = []
    index = 0
    for left, right in pairwise(boundaries):
        while left < right and text[left].isspace():
            left += 1
        while right > left and text[right - 1].isspace():
            right -= 1
        if left == right:
            continue
        while index < len(matches) and matches[index][1] <= left:
            index += 1
        bound = matches[index] if index < len(matches) else None
        result.append((left, right, bound[2] if bound and bound[0] <= left < bound[1] else None))
    return result
