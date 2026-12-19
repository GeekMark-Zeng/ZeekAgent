"""Identify requests for the original task in the user's own instructions."""

import re
from collections.abc import Callable

from zeekagent.domain.hyper_planning import HyperPlan
from zeekagent.domain.hyper_source_text import addressed_ranges, source_passages, unquoted_ranges
from zeekagent.domain.workspace_profile import label_key

_QUOTED = re.compile(
    r'"[^"\n]*"|(?<!\w)\'[^\'\n]+\'(?!\w)|\x60[^\x60\n]*\x60'
    r"|\u201c[^\u201d\n]*\u201d|\u300c[^\u300d\n]*\u300d"
)
_EN = (
    r"(?:please\s+|(?:can|could|would)\s+you\s+)?"
    r"(?:continue|resume|pick\s+up|return\s+to|reopen)\s+"
    r"(?:(?:the|that|an?|our|my)\s+)?"
    r"(?:(?:previous|last|earlier|existing|original|unfinished|prior|same)\s+"
    r"(?:[\w-]+\s+){0,3}?(?:work|task|session|thread|conversation|fix|investigation|report)\b"
    r"|(?:work|task|session)\s+from\s+(?:earlier|last\s+time)\b|\" +\")"
)
_ZH = (
    r"(?:\u8bf7(?:\u5e2e\u6211)?|\u9ebb\u70e6)?[ \t]*"
    r"(?:\u5728[^,:;\n\uff0c\u3002\uff1b]{1,256}?(?:\u4e2d|\u5185)?[ \t]*)?"
    r"(?:\u7ee7\u7eed|\u63a5\u7eed|\u63a5\u7740|\u6062\u590d|\u56de\u5230)[ \t]*"
    r"(?:(?:\u4e0a\u6b21|\u4e0a\u4e00|\u4e4b\u524d|\u5148\u524d|\u539f\u6765|\u539f\u6709|"
    r"\u539f\u5148|\u5df2\u6709|\u73b0\u6709|\u521a\u624d|\u90a3\u4e2a|\u8fd9\u4e2a)"
    r"|\" +\"|(?!\u521b\u5efa|\u65b0\u5efa|\u65b0\u589e|\u6dfb\u52a0|\u5b9e\u73b0|\u7f16\u5199)"
    r"[\u3400-\u9fff]{1,16}?(?:\u4fee\u590d|\u4efb\u52a1|\u4f1a\u8bdd|\u6392\u67e5))"
)
_DIRECTIVE = re.compile(
    r"(?im)(?:^|(?<=[.!?;:,\u3002\uff01\uff1f\uff1b\uff1a\uff0c]))[ \t]*"
    r"(?:[-*][ \t]+|\d+[.)][ \t]+)?"
    r"(?:(?:and(?:[ \t]+then)?|then)[ \t]+|\u7136\u540e|\u5e76\u4e14|\u5e76|\u518d)?"
    r"(?P<request>" + _EN + "|" + _ZH + ")"
)
_END = re.compile(r"\n|[!?;\u3002\uff01\uff1f\uff1b]|\.(?=\s|$)")
_EXAMPLE = re.compile(
    r"(?:\b(?:example|for instance|sample (?:sentence|instruction)|quote)"
    r"|\u4f8b\u5982|\u793a\u4f8b|\u6bd4\u5982)[ \t]*[:\uff1a,]?[ \t]*$",
    re.I,
)


def continuation_positions(message: str) -> list[int]:
    # Keep offsets in the original message. A quoted example cannot be a directive, but a
    # directive can itself name a quoted workspace or a previous task.
    positions = []
    for left, right in unquoted_ranges(message):
        visible = _QUOTED.sub(lambda m: '"' + " " * (len(m[0]) - 2) + '"', message[left:right])
        for match in _DIRECTIVE.finditer(visible):
            pos = match.start("request")
            if not _EXAMPLE.search(visible, visible.rfind("\n", 0, pos) + 1, pos):
                positions.append(left + pos)
    return positions


def resumed_proposals(
    message: str,
    revision: int,
    plan: HyperPlan,
    mentioned: Callable[[str, str], bool],
    *,
    positions: list[int] | None = None,
) -> set[int]:
    if positions is None:
        positions = continuation_positions(message)
    if not positions:
        return set()
    if len(plan.proposals) == 1:
        return {0}

    addressed = list(addressed_ranges(message, single_sentence=True))
    passages = source_passages(
        message, [a for a in plan.source_assignments or () if a.input_revision == revision]
    )
    scopes = [(i, p.workspace_reference or "") for i, p in enumerate(plan.proposals)]
    held: set[int] = set()
    for pos in positions:
        recipient = next((label for start, end, label in addressed if start <= pos < end), None)
        if recipient:
            name = label_key(recipient.replace("\\", "/"))
            matches = {i for i, ref in scopes if label_key(ref.replace("\\", "/")) == name}
        else:
            end = _END.search(message, pos)
            clause = message[pos : end.start() if end else len(message)]
            matches = {i for i, ref in scopes if ref and mentioned(ref, clause)}
        claim = next((a for start, end, a in passages if start <= pos < end), None)
        if (
            claim is not None
            and claim.owner_index is not None
            and (not matches or claim.owner_index in matches)
        ):
            held.add(claim.owner_index)
        else:
            # An unattributed continuation must not silently turn into independent new work.
            held.update(matches or range(len(scopes)))
    return held
