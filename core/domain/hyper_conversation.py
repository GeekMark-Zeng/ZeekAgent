"""Conversation turns are durable before and independently of an execution objective."""

import re
from collections.abc import Iterable
from datetime import datetime
from typing import Literal

from pydantic import Field

from zeekagent.domain.hyper_drafts import CurrentPlan
from zeekagent.domain.hyper_inquiries import HyperInquiryReceipt
from zeekagent.domain.hyper_message_quote import HyperMessageQuote
from zeekagent.domain.hyper_planning import HyperPlanningReceipt
from zeekagent.domain.hyper_source_text import (
    mask_quoted_examples,
    prose_sentences,
    requests_independent_task,
    unquoted_ranges,
)
from zeekagent.domain.hyper_workspace_registration import HyperWorkspaceRegistrationState
from zeekagent.domain.models import StrictModel
from zeekagent.domain.resources import NonemptyString


class ConversationAnswer(StrictModel):
    kind: Literal["reply", "clarify"]
    text: NonemptyString


class DiscussionOptions(StrictModel):
    first: NonemptyString
    second: NonemptyString

    def answer(self) -> ConversationAnswer:
        items = [
            f"{number}. " + "\n   ".join(value.strip().splitlines())
            for number, value in enumerate((self.first, self.second), 1)
        ]
        return ConversationAnswer(kind="reply", text="\n".join(items))


class ConversationDelegation(StrictModel):
    kind: Literal["delegate"]
    authorization: NonemptyString
    destination: Literal["current", "new"] | None = None
    plan: CurrentPlan


class ConversationDecision(StrictModel):
    decision: ConversationAnswer | ConversationDelegation


class ConversationOptionResolution(StrictModel):
    option_quote: NonemptyString | None
    text: NonemptyString


_GREETING = re.compile(
    r"(?:hi|hey|hello|thanks|thank you|good (?:morning|evening)|\u4f60\u597d|\u60a8\u597d|"
    r"\u8c22\u8c22|\u65e9\u4e0a\u597d)[\s!.?,\u3002\uff01\uff1f]*",
    re.IGNORECASE,
)
_NO_DELEGATION = re.compile(
    r"(?:^|[.,;!?\n\u3002\uff0c\uff1b\uff01\uff1f])\s*(?:"
    r"(?:please\s+)?(?:do not|don't|never)\s+(?:delegate|dispatch|start a task|take any action)\b|"
    r"(?:discussion only|just discuss|only discuss)\b|(?:\u5148)?"
    r"(?:\u4e0d\u8981|\u4e0d\u7528|\u522b)(?:\u6d3e\u5de5|\u59d4\u6258|\u6307\u6d3e\u4efb\u52a1|"
    r"\u52a8\u624b|\u5f00\u59cb\u6267\u884c)|"
    r"(?:\u53ea|\u4ec5)(?:\u8ba8\u8bba|\u804a\u804a))",
    re.IGNORECASE,
)
_BARE_CONTINUATION = re.compile(
    r"(?:(?:please\s+)?(?:continue|go on|keep going)|"
    r"(?:\u8bf7)?(?:\u7ee7\u7eed|\u63a5\u7740\u8bf4)(?:\u5427)?)"
    r"[\s.!?,\u3002\uff01\uff1f]*",
    re.IGNORECASE,
)
_ENGLISH_TASK = r"(?:this|the (?:current|same|selected|original))\s+(?:task|goal)"
_ENGLISH_WORK = r"(?:add|check|verify|review|inspect|audit|read|test|update|fix|implement)\b"
_CHINESE_TASK = r"(?:\u5f53\u524d|\u8fd9\u4e2a|\u539f)(?:\u4efb\u52a1|\u76ee\u6807)"
_CHINESE_WORK = (
    r"(?:\u8865\u67e5|\u8865\u5145|\u68c0\u67e5|\u6838\u5bf9|\u590d\u6838|\u9a8c\u8bc1|"
    r"\u4fee\u6539|\u4fee\u590d|\u6d4b\u8bd5|\u5b9e\u73b0)"
)
_CURRENT_TASK_REQUEST = re.compile(
    rf"(?:please\s+)?(?:"
    rf"(?:continue|follow up on)\s+{_ENGLISH_TASK}(?:\s*[:,]\s*.+|\s+(?:and|by|with)\s+.+)?|"
    rf"(?:in|for|on)\s+{_ENGLISH_TASK}[,:]?\s+(?:also\s+)?{_ENGLISH_WORK}\s+.+|"
    rf"(?:also\s+)?{_ENGLISH_WORK}\s+.+\s+(?:in|for|on|to)\s+{_ENGLISH_TASK})"
    rf"|(?:\u8bf7)?(?:"
    rf"(?:\u7ee7\u7eed|\u8ddf\u8fdb){_CHINESE_TASK}(?:\s*[,\uff0c:\uff1a]?\s*{_CHINESE_WORK}.+)?|"
    rf"\u5728{_CHINESE_TASK}(?:\u91cc|\u4e2d|\u5185)?\s*(?:\u518d|\u4e5f)?{_CHINESE_WORK}.+|"
    rf"(?:\u628a|\u5c06).+(?:\u52a0\u5230|\u5e76\u5165){_CHINESE_TASK})",
    re.IGNORECASE,
)
_TWO_DISCUSSION_OPTIONS = re.compile(
    r"(?:(?:just|only)\s+discuss\s+(?:two|2)\s+\w|"
    r"(?:\u53ea|\u4ec5)(?:\u8ba8\u8bba|\u804a\u804a)\s*(?:\u4e24|\u4e8c|2)"
    r"\s*[\u79cd\u4e2a\u9879]\s*\w)",
    re.IGNORECASE,
)
_CHINESE_OPTION = (
    r"\u7b2c([1-9][0-9]?|[\u4e00\u4e8c\u4e09\u56db\u4e94\u516d\u4e03\u516b\u4e5d\u5341])"
    r"[\u79cd\u4e2a\u9879](?:\u65b9\u6848|\u9009\u9879)?"
)
_EXECUTE_OPTION = re.compile(
    r"(?:(?:please\s+)?(?:implement|build|execute|apply|proceed with)\s+(?:the\s+)?"
    r"(?:option\s+(one|two|three|four|five|[1-9][0-9]?)|"
    r"(first|second|third|fourth|fifth|[1-9][0-9]?(?:st|nd|rd|th))\s+(?:option|plan|approach))"
    rf"|(?:\u8bf7)?(?:(?:\u5b9e\u65bd|\u6267\u884c|\u5b9e\u73b0){_CHINESE_OPTION}"
    rf"|\u6309{_CHINESE_OPTION}(?:\u5b9e\u65bd|\u6267\u884c|\u5b9e\u73b0)))"
    r"[\s.!\u3002\uff01]*",
    re.IGNORECASE,
)
_OPTION_WORDS = {
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "first": 1,
    "second": 2,
    "third": 3,
    "fourth": 4,
    "fifth": 5,
    **{
        label: number
        for number, label in enumerate(
            "\u4e00\u4e8c\u4e09\u56db\u4e94\u516d\u4e03\u516b\u4e5d\u5341", 1
        )
    },
}
_NUMBERED_PREFIX = r"([1-9][0-9]?)(?:[.)][ \t]+|\u3001[ \t]*)"
_NUMBERED_LINE = re.compile(
    rf"(?m)^{_NUMBERED_PREFIX}(\S[^\r\n]*(?:\r?\n(?:[ \t]*\r?\n)*[ \t]+\S[^\r\n]*)*)"
)
_INLINE_NUMBERED_MARKER = re.compile(rf"(?:^|(?<=[:;\uff1a\uff1b]))[ \t]*{_NUMBERED_PREFIX}(?=\S)")


def is_conversation_only(message: str, *, selected_result: bool) -> bool:
    """Keep explicit discussion and unaddressed continuation out of task planning."""
    prose = mask_quoted_examples(message)
    return bool(_NO_DELEGATION.search(prose) or not selected_result and is_bare_continuation(prose))


def is_bare_continuation(prose: str) -> bool:
    return _BARE_CONTINUATION.fullmatch(prose.strip()) is not None


def explicitly_follows_current_task(message: str) -> bool:
    """Recognize a user's explicit work instruction addressed to the selected task."""
    prose = mask_quoted_examples(message).strip()
    clauses = [span for span in prose_sentences(prose) if prose[span[0] : span[1]].strip()]
    if len(clauses) != 1 or _NO_DELEGATION.search(prose) or requests_independent_task(prose):
        return False
    start, stop, end = clauses[0]
    return bool(
        prose[stop:end] not in ("?", "\uff1f")
        and _CURRENT_TASK_REQUEST.fullmatch(prose[start:stop].strip())
    )


def requests_two_discussion_options(message: str) -> bool:
    return _TWO_DISCUSSION_OPTIONS.match(mask_quoted_examples(message).lstrip()) is not None


def requested_option_number(message: str) -> int | None:
    match = _EXECUTE_OPTION.fullmatch(mask_quoted_examples(message).strip())
    if match is None:
        return None
    label = next(group.lower() for group in match.groups() if group)
    number = re.match(r"[0-9]+", label)
    return int(number[0]) if number else _OPTION_WORDS[label]


def _sequential_options(items: list[re.Match[str]]) -> bool:
    return len(items) >= 2 and all(int(item[1]) == index for index, item in enumerate(items, 1))


def _inline_options(line: str) -> list[str]:
    markers = list(_INLINE_NUMBERED_MARKER.finditer(line))
    if not _sequential_options(markers):
        return []
    options = []
    for index, marker in enumerate(markers, 1):
        last = index == len(markers)
        end = len(line) if last else markers[index].start()
        option = line[marker.end() : end].strip(" \t:;\uff1a\uff1b")
        if last and option.endswith(("?", "\uff1f")):
            sentences = list(prose_sentences(option))
            if sentences:
                option = option[: sentences[-1][0]].rstrip()
        if not re.search(r"\w", option):
            return []
        options.append(option)
    return options


def recent_numbered_options(replies: Iterable[str]) -> list[str]:
    """Use the nearest explicitly numbered list outside examples and quoted passages."""
    for reply in replies:
        ranges = list(unquoted_ranges(reply))
        items = [
            item for start, end in ranges for item in _NUMBERED_LINE.finditer(reply, start, end)
        ]
        if _sequential_options(items):
            return [item[2].strip() for item in items]
        for start, end in reversed(ranges):
            for line in reversed(reply[start:end].splitlines()):
                if options := _inline_options(line):
                    return options
    return []


def confirms_delegation(message: str, quote: str) -> bool:
    """Require a current user passage and respect explicit conversation-only scope."""
    if not quote.strip() or quote not in message:
        return False
    prose = mask_quoted_examples(message)
    if _GREETING.fullmatch(prose.strip()) or _NO_DELEGATION.search(prose):
        return False
    return any(
        re.search(r"\w", prose[match.start() : match.end()])
        for match in re.finditer(re.escape(quote), message)
    )


class HyperConversationReceipt(StrictModel):
    conversation_id: NonemptyString
    turn_id: NonemptyString


class _InputReceipts(StrictModel):
    """Opt-in projections attached to the user input, never to an unrelated later goal."""

    planning: HyperPlanningReceipt | None = Field(
        default=None, exclude_if=lambda item: item is None
    )
    workspace_registrations: list[HyperWorkspaceRegistrationState] = Field(
        default_factory=list, exclude_if=lambda items: not items
    )


class HyperConversationTurn(_InputReceipts):
    id: NonemptyString
    conversation_id: NonemptyString
    text: str
    reply_to: HyperMessageQuote | None = Field(default=None, exclude_if=lambda value: value is None)
    status: Literal["pending", "reply", "clarify", "delegated", "failed"]
    created_at: datetime
    responded_at: datetime | None = None
    reply: str | None = None
    model_ref: str | None = None
    reason: str | None = None
    objective_id: str | None = None
    input_id: str | None = None
    activity: Literal["queued", "running", "cancelling"] | None = None


class HyperConversationTurnPage(StrictModel):
    items: list[HyperConversationTurn]
    next_cursor: str | None = Field(default=None)


class HyperConversationInput(_InputReceipts):
    id: NonemptyString
    objective_id: NonemptyString
    text: str
    created_at: datetime
    inquiry: HyperInquiryReceipt | None = Field(
        default=None, exclude_if=lambda value: value is None
    )


class HyperConversationInputPage(StrictModel):
    items: list[HyperConversationInput]
    next_cursor: str | None = None
