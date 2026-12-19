"""Separate explicit instructions about the final coordination report from project work."""

import re
from bisect import bisect_right
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Literal

from pydantic import Field

from zeekagent.domain.hyper_delivery_scope import delivery_scope
from zeekagent.domain.hyper_source_text import prose_sentences
from zeekagent.domain.models import StrictModel

ReportField = Literal["outcomes", "versions", "verification", "limitations"]


class HyperDeliveryReporting(StrictModel):
    fields: list[ReportField] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)
    synthesis: list[str] = Field(default_factory=list, exclude_if=lambda v: not v)

    @classmethod
    def combined(cls, requests: Iterable["HyperDeliveryReporting"]) -> "HyperDeliveryReporting":
        fields: dict[ReportField, None] = {}
        notes: dict[str, None] = {}
        synthesis: dict[str, None] = {}
        for request in requests:
            fields.update(dict.fromkeys(request.fields))
            notes.update(dict.fromkeys(request.notes))
            synthesis.update(dict.fromkeys(request.synthesis))
        return cls(fields=list(fields), notes=list(notes), synthesis=list(synthesis))


@dataclass(frozen=True)
class ReportPassage:
    start: int
    end: int
    request: HyperDeliveryReporting


_REPORT = r"(?:(?:the|my|your|our)\s+)?(?:final|overall)\s+(?:coordination\s+)?(?:report|summary)"
_ZH_REPORT = (
    r"(?:\u6700\u7ec8|\u603b\u4f53)(?:\u534f\u8c03|\u4ea4\u4ed8)?"
    r"(?:\u6c47\u603b|\u62a5\u544a|\u603b\u7ed3)"
)
_REPORT_WORD = re.compile(r"\b(?:final|overall)\b|\u6700\u7ec8|\u603b\u4f53", re.I)
_VERB = r"(?:show|include|list|give|state|mention)"
_PREFIX = re.compile(
    rf"(?:(?:in|for)\s+{_REPORT}(?:\s*[,:]\s*|\s+)(?:please\s+)?|{_REPORT}\s+(?:should\s+|must\s+)?)"
    rf"{_VERB}\s+"
    rf"|(?:\u8bf7)?(?:\u5728)?{_ZH_REPORT}(?:\u4e2d|\u91cc|\u65f6)?[ \t,:\uff0c\uff1a]*"
    r"(?:\u8bf7)?(?:\u5217\u660e|\u5217\u51fa|\u9644\u4e0a|\u5305\u542b|"
    r"\u6ce8\u660e|\u6807\u660e|\u663e\u793a)\s*",
    re.I,
)
_START_VERB = re.compile(rf"(?:please\s+)?{_VERB}\s+", re.I)
_END_REPORT = re.compile(rf"\bin\s+{_REPORT}$", re.I)
_FIELDS: dict[ReportField, re.Pattern[str]] = {
    "outcomes": re.compile(
        r"(?:verified\s+)?(?:outcomes|deliverables|results)|\u6210\u679c|\u4ea4\u4ed8\u7269", re.I
    ),
    "versions": re.compile(
        r"(?:(?:file|reply|snapshot|artifact)\s+)?versions?|"
        r"(?:\u6587\u4ef6|\u7b54\u590d|\u5feb\u7167|\u4ea7\u7269)?\u7248\u672c(?:\u53f7)?",
        re.I,
    ),
    "verification": re.compile(
        r"(?:verification|acceptance)(?:\s+(?:results|evidence))?|"
        r"\u9a8c\u6536(?:\u7ed3\u679c|\u8bc1\u636e)?",
        re.I,
    ),
    "limitations": re.compile(
        r"(?:known\s+)?limitations|\u5df2\u77e5\u9650\u5236|\u9650\u5236", re.I
    ),
}
_FIELD_SEPARATOR = re.compile(
    r",\s*(?:and\s+)?|\band\s+|\u4ee5\u53ca|[\uff0c\u3001\u548c\u53ca]", re.I
)
_NOTE = re.compile(
    r"(?:(?:the\s+)?note\s*[:=]?\s*|\u5907\u6ce8\s*[:\uff1a]?\s*)"
    r"""(?:"([^"\n]+)"|'([^'\n]+)'|\u201c([^\u201d\n]+)\u201d)""",
    re.I,
)
_KEEP = re.compile(rf"keep\s+(?:the final coordination note\s+)?([\w.-]+)\s+in\s+{_REPORT}", re.I)


def _request(sentence: str) -> HyperDeliveryReporting | None:
    if kept := _KEEP.fullmatch(sentence):
        return HyperDeliveryReporting(notes=[kept[1]])
    if prefix := _PREFIX.match(sentence):
        words = sentence[prefix.end() :].strip()
    elif (verb := _START_VERB.match(sentence)) and (
        end := _END_REPORT.search(sentence, verb.end())
    ):
        words = sentence[verb.end() : end.start()].strip()
    else:
        return None
    if note := _NOTE.fullmatch(words):
        return HyperDeliveryReporting(notes=[next(value for value in note.groups() if value)])
    fields: list[ReportField] = []
    for name in _FIELD_SEPARATOR.split(words):
        subject = re.sub(r"^the\s+", "", name.strip(), flags=re.I)
        field_name = next(
            (key for key, pattern in _FIELDS.items() if pattern.fullmatch(subject)), None
        )
        if field_name is None:
            return None
        if field_name not in fields:
            fields.append(field_name)
    return HyperDeliveryReporting(fields=fields)


def report_passages(text: str) -> list[ReportPassage]:
    from zeekagent.domain.hyper_synthesis import synthesis_passages

    result = [
        ReportPassage(left, end, HyperDeliveryReporting(synthesis=[value] if value else []))
        for left, end, value in synthesis_passages(text)
    ]
    established = tuple(result)
    ends = [item.end for item in established]
    for left, end, value in delivery_scope(text):
        next_span = bisect_right(ends, left)
        if next_span == len(ends) or end <= established[next_span].start:
            result.append(
                ReportPassage(left, end, HyperDeliveryReporting(synthesis=[value] if value else []))
            )
    if not _REPORT_WORD.search(text):
        return sorted(result, key=lambda item: item.start)
    used = {p.start for p in result}
    for start, stop, end in prose_sentences(text):
        if start not in used and text[stop:end] not in ("?", "!", "\uff1f", "\uff01"):
            if request := _request(text[start:stop].strip()):
                result.append(ReportPassage(start, end, request))
    return sorted(result, key=lambda p: p.start)


def project_text(text: str, ranges: Sequence[tuple[int, int]]) -> str:
    """Preserve original offsets for verified workspace excerpts, including repeated phrases."""
    if not ranges:
        return text
    start = 0
    parts = []
    for left, right in ranges:
        parts.append(text[start:left])
        parts.append(re.sub(r"[^\r\n]", " ", text[left:right]))
        start = right
    parts.append(text[start:])
    return "".join(parts)


def project_ranges(
    text: str,
    spans: Sequence[tuple[int, int]],
    reporting: Sequence[tuple[int, int]],
) -> list[tuple[int, int]]:
    if not reporting:
        return list(spans)
    result = []
    ends = [right for _, right in reporting]
    for start, end in spans:
        for index in range(bisect_right(ends, start), len(reporting)):
            left, right = reporting[index]
            if left >= end:
                break
            stop = min(left, end)
            while start < stop and text[start].isspace():
                start += 1
            while start < stop and text[stop - 1].isspace():
                stop -= 1
            if start < stop:
                result.append((start, stop))
            start = max(start, right)
        while start < end and text[start].isspace():
            start += 1
        while end > start and text[end - 1].isspace():
            end -= 1
        if start < end:
            result.append((start, end))
    return result
