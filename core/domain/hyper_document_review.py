"""Read the explicit scope of a request to check a named workspace document."""

import re
from dataclasses import dataclass

from zeekagent.domain.file_snapshots import validate_snapshot_path
from zeekagent.domain.hyper_source_text import prose_sentences

_NAME = r"(?P<workspace>[\w][\w .-]{0,79}?)"
_FILE = (
    r"(?P<quote>[\x60\"]?)(?P<path>(?:[\w.-]+/)*[\w.-]+\.(?:md|markdown|rst|adoc|txt))"
    r"(?P=quote)"
)
_ZH_ACTION = (
    r"(?:\u6838\u5bf9|\u590d\u6838|\u786e\u8ba4|\u68c0\u67e5|"
    r"\u68b3\u7406|\u5217\u51fa|\u8bf4\u660e)"
)
_ZH = re.compile(
    r"(?:(?P<topic>(?:\u6574\u7406|\u603b\u7ed3|" + _ZH_ACTION + r")[^,\uff0c\r\n]+)[,\uff0c]\s*)?"
    r"(?:\u6839\u636e|\u4f9d\u636e|\u53c2\u7167|\u57fa\u4e8e)\s*"
    + _NAME
    + r"\s*\u7684\s*"
    + _FILE
    + r"\s*(?P<request>"
    + _ZH_ACTION
    + r".+)",
    re.IGNORECASE,
)
_EN = re.compile(
    r"(?:(?P<topic>(?:review|audit|summarize|check|verify)\s+[^,\r\n]+),\s*)?"
    r"(?:based on|according to|using)\s+"
    + _NAME
    + r"['\u2019]s\s+"
    + _FILE
    + r",\s*(?P<request>(?:check|verify|confirm|summarize|list|explain)\b.+)",
    re.IGNORECASE,
)
# A preceding request for a specific deliverable or command can carry obligations of its own.
_TOPIC_REQUIREMENT = re.compile(
    r"[;!?/\uff1b\uff01\uff1f\u3002]|\b(?:commands?|steps?|execute|run|write|edit|create|test)\b|"
    r"\u547d\u4ee4|\u6b65\u9aa4|\u5199\u5165|\u4fee\u6539|\u6267\u884c|\u8fd0\u884c",
    re.IGNORECASE,
)
_EXTRA_ACTION = re.compile(
    r"[;\uff1b]|\b(?:and|then|also)\s+(?:run|execute|launch|deploy|install|edit|write|delete)\s|"
    r"(?:[\uff0c\u3001,]|\u5e76|\u7136\u540e|\u518d)"
    r"\s*(?:\u5b9e\u9645|\u8fd0\u884c|\u6267\u884c|\u542f\u52a8|\u4fee\u6539|\u5199\u5165|\u5220\u9664)",
    re.IGNORECASE,
)


@dataclass(frozen=True, slots=True)
class DocumentReview:
    workspace: str
    path: str
    request: str


def document_review(text: str) -> DocumentReview | None:
    """Recognize one document-backed request with its own explicit subject clause."""
    text = text.strip()
    if len(text) > 2048 or "\n" in text or "\r" in text:
        return None
    match = _ZH.fullmatch(text) or _EN.fullmatch(text)
    if match is None:
        return None
    topic, request = match["topic"] or "", match["request"].strip()
    if _TOPIC_REQUIREMENT.search(topic) or _EXTRA_ACTION.search(request):
        return None
    if len(list(prose_sentences(request))) != 1:
        return None
    try:
        path = validate_snapshot_path(match["path"])
    except ValueError:
        return None
    return DocumentReview(match["workspace"].strip(), path, request)
