"""Locate original obligations by Unicode character offsets, independent of work-item prose."""

import re
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from itertools import groupby, pairwise
from pathlib import PurePosixPath, PureWindowsPath

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.hyper_independent_checks import combine_checks
from zeekagent.domain.hyper_planning import HyperSourceAssignment

_PREFIX = (
    r"(?:(?:for|to|workspace)[^\S\r\n]+|"
    r"(?:\u7ed9|\u8ba9|\u53d1\u7ed9|\u5de5\u4f5c\u533a)[^\S\r\n]*|@)"
)
_EXECUTION_ID = r"(?:session|development|run|turn|hreport|msg)_[0-9a-f]{32}"
_NATIVE_ID = re.compile(_EXECUTION_ID, re.ASCII)
_SESSION_ID = r"session_[0-9a-f]{32}"
_NEW_WORK = (
    r"(?:new(?:[ \t]+independent)?|independent(?:[ \t]+new)?|separate|another)"
    r"[ \t]+(?:task|goal|development)"
)
_NEW_COMMAND = rf"(?:start|create|begin|open)[ \t]+(?:(?:a|an)[ \t]+)?{_NEW_WORK}"
_NEW_CHINESE = (
    r"(?:(?:\u65b0\u5efa|\u65b0\u589e|\u53e6\u5f00)(?:\u4e00\u4e2a|\u4e00\u9879)?"
    r"(?:\u72ec\u7acb\u7684?|\u65b0\u7684?)?|(?:\u521b\u5efa|\u5f00\u59cb)(?:\u4e00\u4e2a|\u4e00\u9879)?"
    r"(?:\u65b0\u7684?(?:\u72ec\u7acb\u7684?)?|\u72ec\u7acb\u7684?))(?:\u4efb\u52a1|\u76ee\u6807)"
)
_FRESH_SESSION = (
    rf"(?:please[ \t]+)?{_NEW_COMMAND}[ \t]+in[ \t]+(?:(?:the|this|existing|original)[ \t]+)*"
    r"(?:(?:session|conversation|chat)[ \t]+)?[\"'\x60\u201c]?"
    rf"(?P<new_en>{_SESSION_ID})(?![a-z0-9_])"
    r"[\"'\x60\u201d]?[ \t]*[,\uff0c:\uff1a]?[ \t]*"
    r"|(?:\u8bf7[ \t]*)?\u5728[ \t]*(?:(?:\u5df2\u6709|\u73b0\u6709|\u539f)?"
    rf"(?:\u4f1a\u8bdd|\u5bf9\u8bdd)[ \t]*)?[\"'\x60\u201c]?(?P<new_zh>{_SESSION_ID})(?![a-z0-9_])"
    rf"[\"'\x60\u201d]?[ \t]*(?:\u4e2d|\u91cc)?[ \t]*{_NEW_CHINESE}[ \t]*[,\uff0c:\uff1a]?[ \t]*"
)
_FRESH_ACTION = re.compile(
    rf"[ \t]*(?:(?:please[ \t]+)?{_NEW_COMMAND}\b|(?:\u8bf7)?{_NEW_CHINESE})", re.I
)
_CONTINUE = (
    r"(?:(?:please[ \t]+)?(?:continue|resume)[ \t]+"
    r"(?:(?:session|run|task|report|turn|development)[ \t]+)?"
    r"|(?:\u8bf7[ \t]*)?(?:\u7ee7\u7eed|\u63a5\u7eed|\u6062\u590d)[ \t]*"
    r"(?:(?:\u4f1a\u8bdd|\u4efb\u52a1|\u6267\u884c|"
    r"\u6c47\u62a5|\u62a5\u544a)[ \t]*)?)"
    rf"[\"'`\u201c]?(?P<native>{_EXECUTION_ID})(?![a-z0-9_])[\"'`\u201d]?"
    r"[ \t]*[,\uff0c:\uff1a]?[ \t]*"
)
_LABEL = (
    rf"(?:(?:{_PREFIX})?(?:[\"'`\u201c](?P<quoted>[^\"'`\u201d\r\n]+)[\"'`\u201d]"
    rf"|(?P<bare>{_EXECUTION_ID}|(?:[a-z]:[\\/]|/|(?:workspace|ws|hitem)_)[^\r\n;]*?))"
    rf"|{_PREFIX}(?P<named>[\w][\w .-]{{0,199}}?))[^\S\r\n]*[:\uff1a]"
)
_ASK = r"(?:please[ \t]+)?(?:ask|tell)[ \t]+(?P<english>[\w][\w .-]{0,199}?)[ \t]+to(?=[ \t]+\S)"
_REQUEST = (
    r"(?:\u8bf7\s*)?(?:\u5728|\u8ba9|\u8bf7|\u9ebb\u70e6)[ \t]*"
    r"(?P<chinese>[\w][\w .-]{0,199}?)[ \t]*(?:\u4e2d)?"
    r"(?=\u6838\u5bf9|\u68c0\u67e5|\u590d\u6838|\u9a8c\u8bc1|\u4fee\u590d|\u8865\u5145|\u786e\u8ba4)"
)
_ADDRESS = re.compile(
    r"(?im)(?:^|(?<=[.!?;\u3002\uff01\uff1f\uff1b]))[^\S\r\n]*"
    rf"(?:{_FRESH_SESSION}|{_CONTINUE}|{_LABEL}|{_ASK}|{_REQUEST})"
)
_SENTENCE_END = re.compile(r"[!?;\u3002\uff01\uff1f\uff1b]|\.(?=\s|$)")
_INLINE_QUOTE = re.compile(
    r""""[^"\r\n]*"|(?<!\w)'[^'\r\n]*'|\x60+[^\x60\r\n]*\x60+|\u201c[^\u201d\r\n]*\u201d"""
    r"|\u300c[^\u300d\r\n]*\u300d"
)
_PROSE_BOUNDARIES = re.compile(
    rf"(?P<quoted>{_INLINE_QUOTE.pattern})"
    r"|(?P<end>[.;!?](?=\s|$)|[\u3002\uff01\uff1f\uff1b]|\r\n|[\r\n])"
)
_QUOTED_LINE = re.compile(r"(?m)^ {0,3}(?:(?P<fence>`{3,}|~{3,})(?P<tail>[^\n]*)|>[^\n]*)")
_LOCATION_PREFIX = (
    r"(?:in(?:side)?[ \t]+(?:the[ \t]+)?(?:workspace[ \t]+)?|(?:\u8bf7)?\u5728[ \t]*)"
)
_LEADING_PATH = re.compile(
    rf"""^(?:{_PREFIX}|{_LOCATION_PREFIX})?["'\x60\u201c]?(?:[a-z]:[\\/]|/|\\\\)""", re.I
)
_TITLE_LOCATION = re.compile(
    rf"{_LOCATION_PREFIX}(?P<quoted>{_INLINE_QUOTE.pattern})"
    r"[ \t]*(?:\u5de5\u4f5c\u533a)?[\u4e2d\u5185]?[ \t]*[,:\uff0c\uff1a]?[ \t]*",
    re.I,
)
_AUDIT_ACTION = re.compile(
    r"(?:please\s+)?(?:audit|review|inspect|verify|check|compare|examine|read)\b"
    r"|(?:\u6838\u5bf9|\u5bf9\u7167|\u5ba1\u8ba1|\u590d\u6838|\u68c0\u67e5|\u67e5\u9605|\u9a8c\u8bc1)",
    re.I,
)
_SHARED_DUTY = re.compile(
    r"\b(?:joint(?:ly)?|together|coordinator|private|unassigned|delegate|instead|handoff to"
    r"|ask|tell|forward|send to|share with)\b"
    r"|\u8054\u5408|\u5171\u540c|\u534f\u540c|\u79c1\u6709|\u4e0d\u5206\u6d3e|\u6539\u7531|\u8f6c\u4ea4"
    r"|\u4ea4\u7ed9|\u53d1\u7ed9|\u53d1\u9001\u7ed9|\u5e76\u8ba9",
    re.I,
)
TITLE_LIMIT = 120


def audit_workspace(clause: str) -> str | None:
    """Recognize a local audit explicitly addressed to one quoted absolute directory."""
    location = _TITLE_LOCATION.match(clause)
    if (
        not location
        or clause.endswith(("?", "\uff1f"))
        or not _AUDIT_ACTION.match(clause, location.end())
    ):
        return None
    if _TITLE_LOCATION.search(clause, location.end()) or _SHARED_DUTY.search(
        clause, location.end()
    ):
        return None
    path = location["quoted"][1:-1]
    if not (PurePosixPath(path).is_absolute() or PureWindowsPath(path).is_absolute()):
        return None
    return path.replace("\\", "/")


def original_title(text: str) -> str:
    return " ".join(text.lstrip()[:TITLE_LIMIT].split())


def may_hide_action(title: str) -> bool:
    return len(title) >= TITLE_LIMIT // 2 and _LEADING_PATH.match(title) is not None


def objective_title(text: str) -> str:
    """Keep the requested action visible when a leading workspace path occupies the title."""
    short = original_title(text)
    if not may_hide_action(short):
        return short
    source = text.lstrip()
    if len(source) <= TITLE_LIMIT:
        return short
    address = _ADDRESS.match(source)
    if address:
        path = next(value for value in address.groups() if value).strip()
    elif location := _TITLE_LOCATION.match(source):
        address = location
        path = location["quoted"][1:-1]
    else:
        return short
    if address.end() < TITLE_LIMIT // 2:
        return short
    label = "/".join(re.split(r"[\\/]+", path.rstrip("\\/"))[-2:])
    action = " ".join(
        source[address.end() : address.end() + TITLE_LIMIT * 2].partition("\n")[0].split()
    )
    if not label or not action:
        return short
    label = label if len(label) <= 42 else "\u2026" + label[-41:]
    available = TITLE_LIMIT - len(label) - 3
    if len(action) > available:
        action = action[: available - 1].rstrip() + "\u2026"
    return f"{action} \u00b7 {label}"


def native_execution_reference(label: str) -> bool:
    return _NATIVE_ID.fullmatch(label) is not None


def requests_independent_task(text: str) -> bool:
    return any(_FRESH_ACTION.search(text, left, right) for left, right in unquoted_ranges(text))


def unquoted_ranges(text: str) -> Iterator[tuple[int, int]]:
    """Return original prose outside Markdown block quotes and fenced examples."""
    start, fence = 0, ""
    for line in _QUOTED_LINE.finditer(text):
        marker = line["fence"] or ""
        if not fence:
            if start < line.start():
                yield start, line.start()
            fence = marker
            start = line.end()
        elif marker.startswith(fence) and not line["tail"].strip():
            fence, start = "", line.end()
    if not fence and start < len(text):
        yield start, len(text)


def prose_sentences(text: str) -> Iterator[tuple[int, int, int]]:
    """Yield start, punctuation and end offsets outside quoted examples and code fences."""
    for left, right in unquoted_ranges(text):
        start = left
        for match in _PROSE_BOUNDARIES.finditer(text, left, right):
            if match["quoted"]:
                continue
            yield start, match.start(), match.end()
            start = match.end()
        if start < right:
            yield start, right, right


def mask_quoted_examples(text: str) -> str:
    """Keep the offsets of user prose while masking quoted examples and fenced code."""
    parts = []
    cursor = 0
    for left, right in unquoted_ranges(text):
        parts.append(" " * (left - cursor))
        parts.append(_INLINE_QUOTE.sub(lambda match: " " * len(match[0]), text[left:right]))
        cursor = right
    parts.append(" " * (len(text) - cursor))
    return "".join(parts)


@dataclass(frozen=True)
class _Address:
    start: int
    end: int
    instruction: int
    reference: str
    fresh: bool


def _addresses(text: str) -> Iterator[_Address]:
    for start, end in unquoted_ranges(text):
        matches = _ADDRESS.finditer(text, start, end)
        current = next(matches, None)
        while current:
            following = next(matches, None)
            stop = following.start() if following else end
            ref = next(value for value in current.groups() if value).strip()
            action = (
                _FRESH_ACTION.match(text, current.end(), stop)
                if ref.startswith("session_")
                else None
            )
            fresh = bool(current["new_en"] or current["new_zh"] or action)
            body = action.end() if action else current.end()
            newline = text.find("\n", body, stop)
            if newline >= 0 and not (
                fresh and not text[body:newline].strip(" \t\r:;,.-\uff1a\uff0c\u3002")
            ):
                stop = newline
            yield _Address(current.start(), stop, body, ref, fresh)
            current = following


def execution_addresses(text: str) -> Iterator[tuple[str, bool]]:
    """Distinguish selecting a conversation for fresh work from continuing its original task."""
    for address in _addresses(text):
        if address.fresh and not re.search(r"\w", text[address.instruction : address.end]):
            raise ServiceError(
                ErrorCode.INVALID_REQUEST,
                "Describe the task to start in the selected session.",
                422,
                details={"reason": "new_session_instruction_missing"},
            )
        if address.reference.startswith("hitem_") or native_execution_reference(address.reference):
            yield address.reference, address.fresh


def addressed_instructions(text: str) -> Iterator[tuple[str, int, int, int]]:
    """Return the explicit recipient and the original address, instruction and end offsets."""
    for address in _addresses(text):
        yield address.reference, address.start, address.instruction, address.end


def addressed_ranges(
    text: str, *, single_sentence: bool = False, keep_execution_line: bool = False
) -> Iterator[tuple[int, int, str]]:
    """An explicit 'For workspace: ...' on a line also covers quotes within that clause."""
    for address in _addresses(text):
        end, reference = address.end, address.reference
        explicit = keep_execution_line and (
            reference.startswith("hitem_") or native_execution_reference(reference)
        )
        if (
            single_sentence
            and not explicit
            and (stop := _SENTENCE_END.search(text, address.instruction, end))
        ):
            end = stop.end()
        yield address.start, end, reference


def locate_source_quote(text: str, quote: str, occurrence: int | None) -> tuple[int, int]:
    """Resolve an original quote, counting overlapping matches from one."""
    if not quote.strip():
        raise ValueError("source_quote_missing")
    start = text.find(quote)
    if occurrence is None:
        if start >= 0 and text.find(quote, start + 1) >= 0:
            raise ValueError("source_quote_ambiguous")
    else:
        for _ in range(1, occurrence):
            if start < 0:
                break
            start = text.find(quote, start + 1)
    if start < 0:
        raise ValueError("source_quote_missing")
    return start, start + len(quote)


def source_passages(
    text: str,
    assignments: Sequence[HyperSourceAssignment] = (),
    prior_boundaries: Iterable[int] = (),
    quote_ranges: Mapping[tuple[int, int], tuple[int, int]] | None = None,
) -> list[tuple[int, int, HyperSourceAssignment | None]]:
    matches: list[tuple[int, int, HyperSourceAssignment]] = []
    for assignment in assignments:
        start, end = locate_source_quote(text, assignment.quote, assignment.occurrence)
        matches.append((start, end, assignment))
    matches.sort(key=lambda match: (match[0], match[1]))
    if any(pair[:2] == following[:2] for pair, following in pairwise(matches)):
        from zeekagent.domain.hyper_batch_orders import batch_sections, explicit_batch_order

        issued = explicit_batch_order(text)
        batch_size = len(batch_sections(text)) if issued else 0
        normalized = []
        for (start, end), group in groupby(matches, key=lambda match: (match[0], match[1])):
            claims = [claim for _, _, claim in group]
            normalized.append(
                (
                    start,
                    end,
                    claims[0]
                    if len(claims) == 1
                    else combine_checks(
                        claims,
                        batch_header=issued is not None
                        and len(claims) == batch_size
                        and text[start:end] == issued,
                    ),
                )
            )
        matches = normalized
    if any(previous[1] > current[0] for previous, current in pairwise(matches)):
        raise ValueError("source_quotes_overlap")
    if quote_ranges:
        for index, (start, end, assignment) in enumerate(matches):
            extent = quote_ranges.get((start, end))
            if (
                extent
                and (index == 0 or matches[index - 1][1] <= extent[0])
                and (index + 1 == len(matches) or extent[1] <= matches[index + 1][0])
            ):
                matches[index] = (*extent, assignment)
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
