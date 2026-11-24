"""Locate explicit substitutions in the user's own coordination instructions."""

import re
from collections import defaultdict
from collections.abc import Iterator
from dataclasses import dataclass

from zeekagent.domain.hyper_source_text import prose_sentences

_HINT = re.compile(r"\breplace\b|\bchange\b|\u66ff\u6362\u4e3a|\u6539[\u4e3a\u6210]", re.I)
_EN = re.compile(
    r"(?:please\s+)?(?:replace\s+(.+?)\s+with\s+(.+)|change\s+(.+?)\s+to\s+(.+))", re.I
)
_ZH = re.compile(
    r"(?:\u8bf7)?(?:\u628a|\u5c06)(.+?)(?:\u66ff\u6362\u4e3a|\u6539[\u4e3a\u6210])(.+)"
)
_COMMAND = re.compile(
    r"(?:(?:please )?(?:publish|produce|deliver|create|generate|prepare|provide|supply|issue|"
    r"export|write|print|send|inspect|verify|check) +|"
    r"(?:\u8bf7)?(?:\u53d1\u5e03|\u751f\u6210|\u4ea4\u4ed8|\u521b\u5efa|\u63d0\u4f9b|"
    r"\u5bfc\u51fa|\u68c0\u67e5|\u6253\u5370|\u7f16\u5199))(.+)",
    re.I,
)
_ARTICLE = re.compile(r"^(?:(?:the|a|an|one)\s+|\u4e00[\u4efd\u5f20\u4e2a])", re.I)
_CLAUSE = re.compile(
    r"\b(?:if|unless|or|and|but|also|except|keep|retain|preserve|without|instead|must|"
    r"should|shall|when|whether)\b|[,;:?!\uff0c\uff1b\uff1a\uff1f\uff01]|"
    r"\u5982\u679c|\u4f46|\u4fdd\u7559|\u9664\u975e|\u540c\u65f6|\u5e76|\u6216",
    re.I,
)
_QUOTES = {'"': '"', "'": "'", "\u201c": "\u201d", "\u300c": "\u300d"}
_KEEP_EARLIER = re.compile(
    r"(?:(?:also|still)\s+)?(?:keep|retain|preserve)\s+(?:the\s+)?(?:original|previous|earlier|old)\b|"
    r"(?:\u4ecd|\u4e5f|\u540c\u65f6)?\u4fdd\u7559(?:\u539f|\u65e7|\u4e4b\u524d)",
    re.I,
)


def _text(value: str) -> str:
    return " ".join(value.strip().rstrip(".\u3002").split()).casefold()


def _literal(value: str) -> str | None:
    if len(value) >= 2 and _QUOTES.get(value[0]) == value[-1]:
        return _text(value[1:-1])
    return None


def _subject(value: str) -> str:
    return _ARTICLE.sub("", _text(value))


@dataclass(frozen=True)
class UserReplacement:
    start: int
    end: int
    selector: str
    target: str
    literal: bool


def _substitution(sentence: str) -> tuple[str, str, bool] | None:
    match = _EN.fullmatch(sentence) or _ZH.fullmatch(sentence)
    if not match:
        return None
    old, new = (part.strip() for part in match.groups() if part is not None)
    literal = _literal(old)
    if (literal is None and _CLAUSE.search(old)) or _CLAUSE.search(new):
        return None
    selector = literal if literal is not None else _subject(old)
    target = _literal(new) or _subject(new)
    if not selector or not target or selector == target:
        return None
    return selector, target, literal is not None


def requested_replacements(text: str) -> list[UserReplacement]:
    if not _HINT.search(text):
        return []
    edits = []
    for start, stop, end in prose_sentences(text):
        raw = text[start:stop]
        if raw.startswith(("    ", "\t")) or text[stop:end] in {"?", "\uff1f"}:
            continue
        if _KEEP_EARLIER.match(raw.strip()):
            return []
        if change := _substitution(raw.strip()):
            left = start + len(raw) - len(raw.lstrip())
            right = end if text[stop:end].strip() else start + len(raw.rstrip())
            edits.append(UserReplacement(left, right, *change))
    return edits


def matching_originals(text: str, edits: list[UserReplacement]) -> Iterator[tuple[int, int, int]]:
    """An unquoted subject must name an entire deliverable, never a word inside a larger duty."""
    indices: dict[tuple[bool, str], list[int]] = defaultdict(list)
    for i, edit in enumerate(edits):
        indices[edit.literal, edit.selector].append(i)
    for start, stop, end in prose_sentences(text):
        raw = text[start:stop]
        if raw.startswith(("    ", "\t")) or text[stop:end] in {"?", "\uff1f"}:
            continue
        sentence = raw.strip()
        if not sentence:
            continue
        full = _text(sentence)
        previous = _substitution(sentence)
        command = _COMMAND.fullmatch(sentence)
        subject = previous[1] if previous else ""
        if command and not _CLAUSE.search(command[1]):
            subject = _subject(command[1])
        left = start + len(raw) - len(raw.lstrip())
        right = end if text[stop:end].strip() else start + len(raw.rstrip())
        for key in ((True, full), (False, subject)):
            for index in indices.get(key, ()):
                yield index, left, right
