"""Conversation turns are durable before and independently of an execution objective."""

import re
from datetime import datetime
from typing import Literal

from pydantic import Field

from zeekagent.domain.hyper_planning import HyperPlanningOutput
from zeekagent.domain.hyper_source_text import mask_quoted_examples
from zeekagent.domain.models import StrictModel
from zeekagent.domain.resources import NonemptyString


class ConversationAnswer(StrictModel):
    kind: Literal["reply", "clarify"]
    text: NonemptyString


class ConversationDelegation(StrictModel):
    kind: Literal["delegate"]
    authorization: NonemptyString
    destination: Literal["current", "new"] = "current"
    plan: HyperPlanningOutput


class ConversationDecision(StrictModel):
    decision: ConversationAnswer | ConversationDelegation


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


class HyperConversationTurn(StrictModel):
    id: NonemptyString
    conversation_id: NonemptyString
    text: str
    status: Literal["pending", "reply", "clarify", "delegated", "failed"]
    created_at: datetime
    responded_at: datetime | None = None
    reply: str | None = None
    model_ref: str | None = None
    reason: str | None = None
    objective_id: str | None = None
    input_id: str | None = None


class HyperConversationTurnPage(StrictModel):
    items: list[HyperConversationTurn]
    next_cursor: str | None = Field(default=None)
