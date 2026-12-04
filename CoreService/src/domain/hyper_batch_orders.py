"""Recognize a user-issued work order per workspace without inferring authority from examples."""

import re

from zeekagent.domain.hyper_conversation import is_conversation_only
from zeekagent.domain.hyper_source_text import mask_quoted_examples

_ORDER = re.compile(
    r"\bone (?:independent |separate )?(?:work order|ticket|task) (?:per|for each) "
    r"(?:workspace|project|team)\b|\u6bcf(?:\u7ec4|(?:\u4e2a)?(?:\u5de5\u4f5c\u533a|\u9879\u76ee))"
    r"\s*\u4e00(?:\u5f20|\u4e2a|\u4efd)?(?:\u72ec\u7acb)?(?:\u5de5\u5355|\u4efb\u52a1)",
    re.I,
)
_ISSUE = re.compile(
    r"^(?:please\s+)?(?:assign|dispatch|start|implement|build|develop)\b|"
    r"^(?:\u8bf7)?(?:\u5728[^\n\u3002\uff1f?]{1,300})?"
    r"(?:\u73b0\u5728|\u7acb\u5373|\u5b9e\u9645|\u5206\u522b|\u5e76\u884c)*"
    r"(?:\u5f00\u53d1|\u5b9e\u73b0|\u6d3e\u5de5|\u6d3e\u53d1|\u542f\u52a8)",
    re.I,
)
_HOLD = re.compile(
    r"\b(?:hypothetical|example only|discussion only|if approved|wait for (?:my )?approval)\b"
    r"|\b(?:after|when|once|until|if) (?:I|we|you) (?:have )?(?:approve|confirm|authorize)\b"
    r"|\b(?:only|just) (?:draft|discuss|describe|propose|plan)\b|\bplan only\b"
    r"|\b(?:do not|don't|never)\s+(?:dispatch|assign|implement|start|execute|act)\b"
    r"|(?:\u5148|\u6682\u65f6)?(?:\u4e0d\u8981|\u522b|\u4e0d\u7528|\u6682\u4e0d)"
    r"(?:\u5b9e\u9645|\u7acb\u5373)?(?:\u6267\u884c|\u6d3e\u5de5|\u5f00\u5de5|\u5b9e\u65bd|\u5f00\u53d1)"
    r"|\u7b49(?:\u6211|\u5f85)\u786e\u8ba4|(?:\u786e\u8ba4|\u6279\u51c6)\u540e"
    r"|(?:\u53ea|\u4ec5)(?:\u8349\u62df|\u89c4\u5212|\u8ba8\u8bba|\u63d0\u51fa\u65b9\u6848)",
    re.I,
)
_SECTION = re.compile(
    r"(?m)^[ \t]*(?P<name>[\w][\w .-]{0,150}?)[ \t]*[:\uff1a][ \t]*"
    r"(?:implement|build|develop|create|design|test|audit|verify|fix|update|inspect|review)\b"
    r"|^[ \t]*(?P<zh_name>[\w][\w .-]{0,150}?)[ \t]*[:\uff1a][ \t]*"
    r"(?:\u5b9e\u73b0|\u5f00\u53d1|\u8bbe\u8ba1|\u642d\u5efa|\u6784\u5efa|\u6d4b\u8bd5|\u6838\u5bf9|\u9a8c\u8bc1|\u4fee\u590d)",
    re.I,
)

_FINAL_REPORT = re.compile(
    r"^(?:finally|lastly)[, ]+(?:please )?(?:report|summari[sz]e|list|consolidate)\b"
    r"|^(?:\u6700\u540e|\u6700\u7ec8)[ \uff0c,]*(?:\u8bf7)?(?:\u5206\u522b)?"
    r"(?:\u5217\u51fa|\u6c47\u603b|\u603b\u7ed3|\u62a5\u544a)",
    re.I,
)
_DELIVERY_FACTS = re.compile(
    r"\b(?:deliveries|deliverables|test results|workspace results)\b"
    r"|\u4ea7\u7269|\u4ea4\u4ed8\u7ed3\u8bba|\u6d4b\u8bd5\u7ed3\u679c",
    re.I,
)
_EXTRA_ACTION = re.compile(
    r"\b(?:build|implement|run|execute|deploy|delete|install|edit|fix|create|write|upload|publish)\b"
    r"|\u5b9e\u73b0|\u4fee\u6539|\u4fee\u590d|\u5220\u9664|\u90e8\u7f72|\u5199\u5165|\u4e0a\u4f20|\u53d1\u5e03|\u8fd0\u884c|\u6267\u884c"
    r"|\u5bfc\u51fa(?!\s*(?:\u6b63\u5f0f)?(?:Markdown\s*)?(?:\u9a8c\u6536)?\u62a5\u544a)",
    re.I,
)


def batch_sections(text: str) -> dict[str, str]:
    """Only complete, separately addressed paragraphs have deterministic workspace ownership."""
    result = {}
    prose = mask_quoted_examples(text)
    for block in re.finditer(r"\S.*?(?=\r?\n[ \t]*\r?\n|\Z)", text, re.S):
        if match := _SECTION.match(prose[block.start() : block.end()]):
            name = (match["name"] or match["zh_name"]).strip().casefold()
            if name in result:
                return {}
            result[name] = block[0].strip()
    return result


def batch_report_range(text: str) -> tuple[int, int] | None:
    if not explicit_batch_order(text):
        return None
    tail = re.split(r"\r?\n[ \t]*\r?\n", text.strip())[-1].strip()
    if (
        not _FINAL_REPORT.match(tail)
        or not _DELIVERY_FACTS.search(tail)
        or _EXTRA_ACTION.search(tail)
        or mask_quoted_examples(tail) != tail
        or "?" in tail
        or "\uff1f" in tail
    ):
        return None
    start = text.rfind(tail)
    return start, start + len(tail)


def explicit_batch_order(text: str) -> str | None:
    """Return the exact issuing paragraph; workspace selection and permissions are checked later."""
    if "\n" not in text or is_conversation_only(text, selected_result=False):
        return None
    prose = mask_quoted_examples(text)
    first = re.search(r"\S[^\r\n]*", prose)
    if not first:
        return None
    header = first[0]
    if (
        not _ORDER.search(header)
        or not _ISSUE.match(header)
        or _HOLD.search(prose)
        or any(mark in header for mark in ("?", "\uff1f"))
    ):
        return None
    targets = {
        (m["name"] or m["zh_name"]).strip().casefold()
        for m in _SECTION.finditer(prose, first.end())
    }
    return text[first.start() : first.end()] if len(targets) >= 2 else None
