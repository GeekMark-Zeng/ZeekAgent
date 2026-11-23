"""Recognize explicit workspace exclusions before publishing a model's recipient suggestion."""

import re

from zeekagent.domain.workspace_profile import label_key

_EXCLUSION = re.compile(
    r"(?:\b(?:avoid|exclude|except(?: for)?|instead of|rather than|not in)\s+"
    r"|\b(?:do not|don['\u2019]t|must not|should not|never)\s+"
    r"(?:(?:use|choose|select|modify|ask|tell|touch|create|make|register|open)\s+|work (?:in|on)\s+"
    r"|(?:send|assign|delegate)(?: (?:the )?(?:work|task))? to\s+)"
    r"|(?:\u4e0d\u8981|\u522b|\u8bf7\u52ff|\u7981\u6b62|\u4e0d\u5f97)\s*"
    r"(?:\u5728|\u8ba9|\u7528|\u4f7f\u7528|\u9009\u62e9|\u4ea4\u7ed9"
    r"|\u53d1\u7ed9|\u6d3e\u7ed9|\u4fee\u6539|\u64cd\u4f5c|\u521b\u5efa|\u65b0\u5efa|\u6ce8\u518c)\s*"
    r"|(?:\u6392\u9664|\u4e0d\u7528|\u800c\u975e)\s*)"
    r"(?P<article>(?:the|an?)\s+)?(?P<qualifier>(?:empty\s+)?(?:workspace|project|directory|folder)\s+"
    r"|(?:\u7a7a)?(?:\u5de5\u4f5c\u533a|\u9879\u76ee|\u76ee\u5f55|\u6587\u4ef6\u5939)\s*)?"
    r"(?P<quote>[\x22'\x60\u201c\u300c])?\s*"
)
_END = re.compile(
    r"(?=$|[.,](?:\s|$)|[^\w./\\:\-]|(?:\u4e2d)?"
    r"(?:\u4fee\u590d|\u6838\u5bf9|\u68c0\u67e5|\u5b9e\u73b0|\u9a8c\u8bc1|\u5b8c\u6210"
    r"|\u5f00\u53d1|\u6267\u884c|\u5de5\u4f5c\u533a|\u9879\u76ee))"
)
_CLOSE = {'"': '"', "'": "'", "\x60": "\x60", "\u201c": "\u201d", "\u300c": "\u300d"}


def workspace_exclusions(message: str) -> tuple[re.Match[str], ...]:
    # Keep offsets into one normalized string, shared by all proposals for this input.
    return tuple(_EXCLUSION.finditer(label_key(message).replace("\\", "/")))


def explicitly_excluded(exclusions: tuple[re.Match[str], ...], *identities: str) -> bool:
    if not exclusions:
        return False
    terms = {label_key(term).replace("\\", "/") for term in identities if term}
    for mark in exclusions:
        message, start = mark.string, mark.end()
        if closing := _CLOSE.get(mark.group("quote")):
            for term in terms:
                end = start + len(term)
                if message.startswith(term, start) and message.startswith(
                    (closing, " " + closing), end
                ):
                    return True
            continue
        # A name can itself begin with "the" or "workspace".
        for pos in {start, mark.start("article"), mark.start("qualifier")}:
            if pos >= 0 and any(
                message.startswith(term, pos) and _END.match(message, pos + len(term))
                for term in terms
            ):
                return True
    return False
