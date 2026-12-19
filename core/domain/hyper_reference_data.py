"""Separate user-labelled reference records from obligations without editing the original."""

import re
from bisect import bisect_right
from collections.abc import Iterable, Mapping, Sequence

from zeekagent.domain.hyper_planning import HyperSourceAssignment
from zeekagent.domain.hyper_source_text import source_passages, unquoted_ranges

Extent = tuple[int, int]
_PRIVATE_LABEL = re.compile(
    r"(?:private planning (?:comment|note)|(?:global|coordinator)[- ]only (?:comment|note))"
    r"(?:[ \t]+[A-Z][A-Z0-9_]*_[A-Z0-9_]+)?[.]?",
    re.I,
)
_FAMILY = (
    r"(?:archiv(?:e|ed)|historical|reference|background|sample|example|source|"
    r"\u5f52\u6863|\u5386\u53f2|\u53c2\u8003|\u80cc\u666f|\u793a\u4f8b|\u539f\u59cb)"
)
_NOUN = (
    r"(?:annotations?|observations?|records?|entries|entry|notes?|samples?|data|metadata|"
    r"materials?|\u8d44\u6599|\u6570\u636e|\u8bb0\u5f55|\u6ce8\u91ca|\u6837\u672c)"
)
_HINT = re.compile(rf"{_FAMILY}|context only", re.I)
_LABEL = rf"{_FAMILY}(?:[ \t]*{_NOUN})?"
_HEADING = re.compile(
    rf"(?:#{{1,6}}[ \t]+{_LABEL}[ \t]*[:\uff1a]?|{_LABEL}[ \t]*[:\uff1a]|{_FAMILY}[ \t]*{_NOUN})",
    re.I,
)
_RECORD = re.compile(rf"{_LABEL}(?:[ \t]*#?[0-9]+)?", re.I)
_FIELD = re.compile(r"(?:[-*][ \t]+)?([\w][\w #.-]{0,79})[ \t]*[:\uff1a][ \t]*(.+)")
# A sentence, list of steps or question is never inferred to be a scalar data value.
_SCALAR = re.compile(r"[\w][\w./-]*[.\u3002]?")
_UNSEGMENTED = re.compile(r"[\u0e00-\u0e7f\u3040-\u30ff\u3400-\u9fff]")
_ENUM_FIELD = re.compile(
    r"(?:region|country|language|status|category|\u5730\u533a|\u533a\u57df|\u56fd\u5bb6|"
    r"\u8bed\u8a00|\u72b6\u6001|\u7c7b\u522b)",
    re.I,
)
_CONTEXT_ONLY = re.compile(
    r"(?:for (?:reference|context) only|context only|\u4ec5\u4f9b\u53c2\u8003)"
    r"[ \t]*[:\uff1a][ \t]*(.*)",
    re.I,
)
# Restrict prose to one factual statement. An imperative under a reference label may still
# be an actual request; in doubt the checklist retains it.
_STATEMENT = re.compile(r"[^.;!?,:\u3002\uff0c\uff1f\uff01\uff1b\uff1a]+[.\u3002]?")
_PAST_SUBJECT = re.compile(r"(?:the|our|this|that|there|it|we)\b", re.I)
_PAST_VERB = re.compile(r"\b(?:was|were|had|used to)\b", re.I)
_PAST_ZH = re.compile(
    r"(?:\u65e7\u7248|\u4ee5\u524d|\u6b64\u524d|\u4e4b\u524d|\u539f\u5148|\u5f53\u65f6)"
)
_ANOTHER_CLAUSE = re.compile(
    r"\b(?:and|or|but|then|now|also|instead|please|so that)\b|"
    r"\u5e76|\u4f46|\u7136\u540e|\u4e4b\u540e|\u73b0\u5728|\u540c\u65f6|\u7136\u800c",
    re.I,
)
_DIRECTIVE = re.compile(
    r"\b(?:must|shall|should|need|required|requirements?|expected|acceptance|verify|check|"
    r"ensure|test|implement|deliver|save|delete)\b|"
    r"\u5fc5\u987b|\u9700\u8981|\u5e94\u5f53|\u52a1\u5fc5|\u8981\u6c42|\u9a8c\u6536|"
    r"\u9a8c\u8bc1|\u786e\u4fdd|\u5b9e\u73b0|\u6821\u9a8c|\u8bf7|\u4e0d\u5f97|"
    r"\u6253\u5f00|\u4fdd\u5b58|\u5220\u9664|\u6838\u5bf9|\u91cd\u65b0",
    re.I,
)
_EACH_RECORD = re.compile(
    r"\b(?:every|each|all)\s+(?:(?:of\s+)?(?:the|these|following|archived|reference|data)\s+)*"
    r"(?:lines?|rows?|records?|entries|entry|annotations?|observations?|notes?|samples?|items?)\b|"
    r"(?:\u6bcf|\u6240\u6709|\u5168\u90e8)(?:\u4e00)?(?:\u6761|\u884c|\u9879|\u7b14|\u8bb0\u5f55)",
    re.I,
)
_LINE = re.compile(r"[^\r\n]+")
_SEPARATORS = " ,.;:!?\t\r\n\u3001\u3002\uff0c\uff1a\uff1b\uff01\uff1f"
_CONNECTIVES = frozenset(
    {
        "",
        "and",
        "or",
        "then",
        "and then",
        "\u548c",
        "\u53ca",
        "\u4e0e",
        "\u4ee5\u53ca",
        "\u6216",
        "\u6216\u8005",
        "\u5e76",
        "\u5e76\u4e14",
    }
)


def _past_fact(value: str) -> bool:
    return bool(
        _STATEMENT.fullmatch(value)
        and (_PAST_ZH.match(value) or (_PAST_SUBJECT.match(value) and _PAST_VERB.search(value)))
        and not (_ANOTHER_CLAUSE.search(value) or _DIRECTIVE.search(value))
    )


def reference_records(text: str) -> list[Extent]:
    """Recognize scalar records only where the user supplies a reference label or heading."""
    if not _HINT.search(text):
        return []
    records, headings = [], []
    individual = False
    for left, right in unquoted_ranges(text):
        in_section = False
        for match in _LINE.finditer(text, left, right):
            line = match[0].strip()
            if _EACH_RECORD.search(line) and _DIRECTIVE.search(line):
                individual = True
            start = match.start() + len(match[0]) - len(match[0].lstrip())
            extent = (start, start + len(line))
            if _HEADING.fullmatch(line):
                in_section = True
                headings.append(extent)
            elif marked := _CONTEXT_ONLY.fullmatch(line):
                in_section = False
                if not _past_fact(marked[1]):
                    continue
            else:
                field = _FIELD.fullmatch(line)
                if not field or not (in_section or _RECORD.fullmatch(field[1].rstrip())):
                    in_section = False
                    continue
                if not _SCALAR.fullmatch(field[2]) or _DIRECTIVE.search(line):
                    continue
                # In unsegmented scripts a whitespace-free value can be a whole instruction.
                if _UNSEGMENTED.search(field[2]) and not _ENUM_FIELD.fullmatch(field[1].strip()):
                    continue
            records.append(extent)
    return headings if individual else records


def within(extents: Sequence[Extent], start: int, end: int) -> bool:
    """The supplied ranges are disjoint and ordered."""
    index = bisect_right(extents, start, key=lambda span: span[0]) - 1
    return index >= 0 and end <= extents[index][1]


def outcome_passages(
    text: str,
    assignments: Sequence[HyperSourceAssignment] = (),
    prior_boundaries: Iterable[int] = (),
    quote_ranges: Mapping[Extent, Extent] | None = None,
    *,
    protected: Iterable[Extent] = (),
) -> list[tuple[int, int, HyperSourceAssignment | None]]:
    """Keep actual claims and previously registered obligations, including partial field values."""
    passages = source_passages(text, assignments, prior_boundaries, quote_ranges)
    # Private planning labels stay in the coordinator's original text, outside receiver duties.
    passages = [p for p in passages if not _PRIVATE_LABEL.fullmatch(text[p[0] : p[1]])]
    if assignments:
        # Preserve the original message; bare joiners between claims carry no separate outcome.
        material = [
            text[a:b].strip(_SEPARATORS).casefold() not in _CONNECTIVES for a, b, _ in passages
        ]
        passages = [
            passage
            for index, passage in enumerate(passages)
            if material[index]
            or (
                passage[2] is not None
                and not (
                    0 < index < len(material) - 1 and material[index - 1] and material[index + 1]
                )
            )
        ]
    records = reference_records(text)
    if not records:
        return passages
    kept: list[Extent] = []
    for start, end in sorted(protected):
        if kept and start <= kept[-1][1]:
            kept[-1] = (kept[-1][0], max(end, kept[-1][1]))
        else:
            kept.append((start, end))
    return [
        (start, end, claim)
        for start, end, claim in passages
        if claim is not None or not within(records, start, end) or within(kept, start, end)
    ]
