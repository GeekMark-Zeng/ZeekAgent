"""Recognize a user-issued work order per workspace without inferring authority from examples."""

import re
from typing import TYPE_CHECKING

from zeekagent.domain.hyper_conversation import is_conversation_only
from zeekagent.domain.hyper_source_text import (
    audit_workspace,
    mask_quoted_examples,
    prose_sentences,
)
from zeekagent.domain.hyper_synthesis import readonly_synthesis, synthesis_passages

if TYPE_CHECKING:
    from zeekagent.domain.resources import ContentBlock, Message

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
_FACTUAL_TAIL = re.compile(
    r"(?:finally|lastly)[, ]+(?:please )?(?:report|list|summari[sz]e)\s+"
    r"(?:the\s+)?(?:tested deliveries|deliverables|workspace results|test results)"
    r"(?:[, ]+(?:and )?(?:arte?fact locations|test results|(?:known |remaining )?limitations))*\.?"
    r"|(?:\u6700\u540e|\u6700\u7ec8)[ \uff0c,]*(?:\u8bf7)?(?:\u5206\u522b)?"
    r"(?:\u5217\u51fa|\u6c47\u603b)"
    r"(?:[\w]{1,4}\u9879)?\u4ea7\u7269\u7684?\u4f4d\u7f6e"
    r"[\u3001\uff0c,](?:\u771f\u5b9e|\u5b9e\u9645)?\u6d4b\u8bd5\u7ed3\u679c"
    r"(?:[\u548c\u3001\uff0c,](?:\u5269\u4f59|\u5df2\u77e5)?\u5c40\u9650)?"
    r"(?:[\uff0c,]\s*\u7ed9\u51fa\u8de8\u5de5\u4f5c\u533a\u7684?\u4ea4\u4ed8\u7ed3\u8bba)?"
    r"(?:[\uff0c,]\s*\u5e76?\u5bfc\u51fa(?:\u6b63\u5f0f)?(?:\u9a8c\u6536)?\u62a5\u544a)?\u3002?",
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


def complete_batch_report(text: str) -> tuple[int, int] | None:
    """A reporting tail accounts for all text outside the issuing and local paragraphs."""
    header, tail = explicit_batch_order(text), batch_report_range(text)
    sections = batch_sections(text)
    if not header or not tail or len(sections) < 2:
        return None
    paragraphs = re.split(r"\r?\n[ \t]*\r?\n", text.strip())
    if [p.strip() for p in paragraphs] != [header, *sections.values(), text[slice(*tail)]]:
        return None
    return tail


def factual_batch_report(text: str) -> str | None:
    tail = complete_batch_report(text)
    if tail and _FACTUAL_TAIL.fullmatch(report := text[slice(*tail)]):
        return report
    return None


_ISSUE_AUDIT = re.compile(
    r"^(?:(?:please\s+)?(?:dispatch|assign)\b|(?:\u8bf7)?(?:\u73b0\u5728|\u5b9e\u9645)\u6d3e\u5de5"
    r"(?=[\s,\uff0c:\uff1a\u3002]|$))",
    re.I,
)
_QUALIFIED = re.compile(
    r"[?\uff1f]|\b(?:if|unless|until|example|draft|suppose|pretend|hypothetical)\b"
    r"|\u5982\u679c|\u5047\u5982|\u5047\u8bbe|\u793a\u4f8b|\u4f8b\u5982|\u8349\u7a3f|\u6682\u7f13\u6d3e\u5de5",
    re.I,
)


def explicit_readonly_audits(text: str) -> bool:
    """Skip chat classification only for complete, immediately issued local audit orders.

    The normal planner still splits responsibility, resolves the addresses against the
    registry and enforces the same read-only ceiling from the same synthesis request.
    """
    if text.count("\n") < 2 or is_conversation_only(text, selected_result=False):
        return False
    prose = mask_quoted_examples(text)
    if _HOLD.search(prose) or _QUALIFIED.search(prose):
        return False
    scope = synthesis_passages(text)
    if not readonly_synthesis([request for _, _, request in scope if request]):
        return False
    if not any(_ISSUE_AUDIT.match(prose[start:end].strip()) for start, end, _ in scope):
        return False
    cursor = 0
    for start, end, _ in scope:
        if text[cursor:start].strip():
            return False
        cursor = end
    remaining = text[cursor:]
    sentences = {remaining[a:b].strip() for a, _, b in prose_sentences(remaining)}
    targets: set[str] = set()
    for raw in remaining.splitlines():
        line = raw.strip()
        if not line:
            continue
        address = audit_workspace(line)
        if not address or line not in sentences or address.casefold() in targets:
            return False
        targets.add(address.casefold())
    return len(targets) >= 2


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


_EN_NUMBERS = "zero one two three four five six seven eight nine ten eleven twelve".split()
_ZH_DIGITS = "\u96f6\u4e00\u4e8c\u4e09\u56db\u4e94\u516d\u4e03\u516b\u4e5d"
_NUMBER = r"\d+|" + "|".join(_EN_NUMBERS) + "|[" + _ZH_DIGITS + "\u4e24\u5341]+"
_COHORT = re.compile(
    r"(?P<en>\b(?P<en_n>" + _NUMBER + r")\s+(?P<mods>(?:(?:independent|offline|separate|"
    r"registered|local)\s+)*)(?P<noun>projects|workspaces)\b)|"
    r"(?P<zh>(?P<zh_n>" + _NUMBER + r")\u4e2a(?P<zh_mods>(?:(?:\u72ec\u7acb|\u79bb\u7ebf|"
    r"\u5df2\u6ce8\u518c|\u672c\u5730|\s))*)(?P<zh_noun>\u5de5\u4f5c\u533a|\u9879\u76ee))",
    re.I,
)
_PER_MEMBER = re.compile(
    r"\b(?:each|per|at least|at most|minimum|maximum|combined|jointly)\b|"
    r"\u6bcf|\u81f3\u5c11|\u81f3\u591a|\u5408\u8ba1|\u8054\u5408",
    re.I,
)


def _member_count(value: str) -> int | None:
    if value.isascii() and value.isdecimal() and len(value) < 6:
        return int(value)
    if value.lower() in _EN_NUMBERS:
        return _EN_NUMBERS.index(value.lower())
    value = value.replace("\u4e24", "\u4e8c")
    if len(value) == 1 and value in _ZH_DIGITS:
        return _ZH_DIGITS.index(value)
    tens, ten, units = value.partition("\u5341")
    if ten and len(tens) <= 1 and tens in _ZH_DIGITS and len(units) <= 1 and units in _ZH_DIGITS:
        return (10 * (_ZH_DIGITS.index(tens) if tens else 1)) + (
            _ZH_DIGITS.index(units) if units else 0
        )
    return None


def batch_contribution(original: str, passage: str, participants: int) -> str | None:
    """Project only a confirmed cohort quantifier. Keep every project-level constraint verbatim."""
    if (
        participants < 2
        or passage != explicit_batch_order(original)
        or len(batch_sections(original)) != participants
    ):
        return None
    return workspace_order_text(passage, participants)


def workspace_order_text(passage: str, participants: int) -> str | None:
    """Render an admitted source excerpt without storing another instruction in history."""
    if participants < 2:
        return None
    masked = mask_quoted_examples(passage)
    marker = _ORDER.search(masked)
    if not marker:
        return None
    prefix = masked[: marker.start()]
    if _PER_MEMBER.search(prefix):
        return None
    result: list[str] = []
    previous = 0
    for match in _COHORT.finditer(prefix):
        if _member_count(match["en_n"] or match["zh_n"]) != participants:
            return None
        lead = prefix[: match.start()].rstrip()
        cut = match.start()
        if match["en"]:
            if not re.search(
                r"\b(?:assign|dispatch|start|build|implement|develop|create|following|these|across|in|all)$",
                lead,
                re.I,
            ):
                return None
            demonstrative = re.search(r"\b(?:the following|these)$", lead, re.I)
            if demonstrative:
                cut = demonstrative.start()
            local = ("this " if demonstrative else "one ") + match["mods"] + match["noun"][:-1]
        else:
            if not lead.endswith(
                ("\u4ee5\u4e0b", "\u8fd9", "\u5f00\u53d1", "\u5b9e\u73b0", "\u521b\u5efa")
            ):
                return None
            local = "\u4e00\u4e2a" + match["zh_mods"] + match["zh_noun"]
            if demonstrative_zh := re.search(r"(?:\u4ee5\u4e0b|\u8fd9)$", lead):
                cut = demonstrative_zh.start()
                local = "\u8fd9\u4e2a" + match["zh_mods"] + match["zh_noun"]
        result.extend((passage[previous:cut], local))
        previous = match.end()
    result.append(passage[previous : marker.start()])
    order = marker[0]
    if order.lower().startswith("one "):
        result.append(
            re.split(r"\s+(?:per|for each)\s+", order, flags=re.I)[0] + " for this workspace"
        )
    else:
        result.append("\u672c\u5de5\u4f5c\u533a" + order[order.index("\u4e00") :])
    result.append(passage[marker.end() :])
    return "".join(result)


def workspace_message_text(message: "Message", block: "ContentBlock") -> str:
    wording = block.text or ""
    if (
        message.role == "user"
        and isinstance(block.data, dict)
        and block.data.get("kind") == "coordination_source_excerpt"
        and block.data.get("input_id") in message.source_ids
        and type(participants := block.data.get("separate_participants")) is int
    ):
        return workspace_order_text(wording, participants) or wording
    return wording
