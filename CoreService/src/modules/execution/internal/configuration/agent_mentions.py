"""Resolve user mentions while excluding quoted examples and email addresses."""

import re

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.resources import UserInput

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


def requested_templates(input: UserInput, allowed: list[str]) -> list[str]:
    references = list(input.mentioned_agents)
    known = {name for ref in allowed for name in (ref, ref.rsplit(":", 1)[-1])}
    for block in input.content_blocks:
        if block.type == "text":
            references.extend(ref for ref in visible_mentions(block.text) if ref in known)
    selected = []
    for reference in references:
        matches = [ref for ref in allowed if reference in {ref, ref.rsplit(":", 1)[-1]}]
        if len(matches) != 1:
            raise ServiceError(
                ErrorCode.PERMISSION_DENIED,
                "Use an available qualified user task template reference; "
                "built-in worker roles are retired.",
                403,
                details={"template_ref": reference, "candidates": [item for item in matches]},
            )
        if matches[0] not in selected:
            selected.append(matches[0])
    return selected
