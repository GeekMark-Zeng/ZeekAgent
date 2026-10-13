"""Resolve user mentions while excluding quoted examples and email addresses."""

import re

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.resources import UserInput
from zeekagent.domain.runs import SubagentBinding

MENTION = re.compile(r"(?<![A-Za-z0-9._%+@\\-])@([\w:.-]+)")
URL = re.compile(r"(?:https?://|mailto:)\S+")
FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})")
INLINE = re.compile(
    r"(`+).*?\1|\"[^\"\n]*\"|'[^'\n]*'|\u201c[^\u201d]*\u201d|\u2018[^\u2019]*\u2019"
)


def visible_mentions(text: str) -> list[str]:
    result = []
    fence: str | None = None
    for line in text.splitlines():
        marker = FENCE.match(line)
        if marker:
            value = marker.group(1)
            if fence is None:
                fence = value
            elif value[0] == fence[0] and len(value) >= len(fence):
                fence = None
            continue
        if fence is not None or line.lstrip().startswith(">") or line.startswith(("    ", "\t")):
            continue
        visible = URL.sub("", INLINE.sub("", line))
        for match in MENTION.finditer(visible):
            if visible[match.end() :].startswith("@"):
                continue
            value = match.group(1).rstrip(".")
            if value not in result:
                result.append(value)
    return result


def requested_delegates(
    input: UserInput, children: list[SubagentBinding], known: set[str]
) -> list[str]:
    references = list(input.mentioned_agents)
    for block in input.content_blocks:
        if block.type == "text":
            references.extend(ref for ref in visible_mentions(block.text) if ref in known)
    selected = []
    for reference in references:
        child = select_specialist(children, reference)
        if child.agent.id not in selected:
            selected.append(child.agent.id)
    return selected


def select_specialist(children: list[SubagentBinding], reference: str) -> SubagentBinding:
    for child in children:
        if reference in {child.agent.id, child.agent.source.qualified_name}:
            return child
    matches = [child for child in children if child.agent.definition.name == reference]
    if len(matches) == 1:
        return matches[0]
    raise ServiceError(
        ErrorCode.DEPENDENCY_CONFLICT if matches else ErrorCode.PERMISSION_DENIED,
        "Use a qualified specialist reference to resolve the ambiguous name."
        if matches
        else "The specialist is not available within the parent scope.",
        409 if matches else 403,
        details={
            "agent_ref": reference,
            "candidates": [child.agent.source.qualified_name for child in matches],
        },
    )
