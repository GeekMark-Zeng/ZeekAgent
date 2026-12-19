"""Read explicit execution settings from an addressed user's original words."""

import re

from pydantic import Field

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.hyper_objectives import HyperExecutionPreferences
from zeekagent.domain.hyper_source_text import addressed_instructions, unquoted_ranges
from zeekagent.domain.models import StrictModel


class ReceiverDirective(StrictModel):
    recipient: str | None = None
    start: int
    end: int
    settings: HyperExecutionPreferences
    needs_choice: bool = Field(default=False, exclude_if=lambda value: not value)
    settings_only: bool = Field(default=False, exclude_if=lambda value: not value)
    immediate: bool = Field(default=False, exclude_if=lambda value: not value)


def merged_settings(choices: list[ReceiverDirective]) -> dict[str, str] | None:
    values: dict[str, str] = {}
    for choice in choices:
        if choice.needs_choice:
            return None
        for name, value in choice.settings.model_dump(exclude_none=True).items():
            if name in values and values[name] != value:
                return None
            values[name] = value
    return values


_MODELS = (
    r"""(?:\x60[^\x60\r\n]+\x60|"[^"\r\n]+"|'[^'\r\n]+'|\u201c[^\u201d\r\n]+\u201d"""
    r"|[\w%+@:-]+(?:[./-][\w%+@:-]+)*)"
)
_MODEL_VERB = (
    r"(?:(?:use|using|select|choose|run\s+with|switch\s+to)\s+(?:the\s+)?"
    r"|(?:\u4f7f\u7528|\u9009\u7528|\u7528|\u91c7\u7528|\u5207\u6362\u5230)\s*)"
)
_MODEL_LABEL = r"(?:(?:execution\s+)?model\b|(?:\u6267\u884c)?\u6a21\u578b)"
_SET_TO = (
    r"\s*(?:(?:set\s+to|to|is)\s+"
    r"|(?:\u8bbe\u4e3a|\u8bbe\u7f6e\u4e3a|\u5207\u6362[\u4e3a\u5230]|\u6539\u4e3a|\u4e3a|[=:\uff1a])\s*)?"
)
_MODEL = re.compile(
    rf"(?:(?:{_MODEL_VERB}{_MODEL_LABEL}{_SET_TO}|{_MODEL_LABEL}\s*[:=\uff1a]\s*"
    rf"|(?:change|set|switch)\s+(?:the\s+)?{_MODEL_LABEL}\s+to\s+"
    rf"|(?:\u5c06|\u628a)\s*{_MODEL_LABEL}\s*(?:\u5207\u6362[\u4e3a\u5230]|\u8bbe\u4e3a|\u6539\u4e3a)\s*"
    rf"|(?:execution\s+model|\u6267\u884c\u6a21\u578b){_SET_TO})(?P<labelled>{_MODELS})"
    rf"|{_MODEL_VERB}(?P<before>{_MODELS})\s*{_MODEL_LABEL})",
    re.I,
)
_EFFORT_TAG = r"(?:reasoning\s+(?:effort|level)|\u63a8\u7406(?:\u5f3a\u5ea6|\u7b49\u7ea7))"
_EFFORTS = {
    "\u4f4e": "low",
    "\u4e2d": "medium",
    "\u9ad8": "high",
    "\u6700\u4f4e": "minimal",
    "\u6781\u9ad8": "xhigh",
    "\u8d85\u9ad8": "xhigh",
    "\u6700\u9ad8": "max",
}
_LEVEL = (
    r"(?:[a-z][a-z0-9_-]{0,31}|\u6700\u4f4e|\u6781\u9ad8|\u8d85\u9ad8"
    r"|\u6700\u9ad8|[\u4f4e\u4e2d\u9ad8])"
)
_EFFORT = re.compile(
    rf"(?:{_EFFORT_TAG}{_SET_TO}(?P<after>{_LEVEL})"
    rf"|(?P<before>{_LEVEL})\s*(?:{_EFFORT_TAG}|reasoning\b))",
    re.I,
)
_PERMISSIONS = {
    "workspace_readonly": (
        r"workspace_readonly|(?:workspace\s+)?read[- ]only(?:\s+(?:access|permission))?"
        r"|(?:\u5de5\u4f5c\u533a)?\u53ea\u8bfb(?:\u6743\u9650)?"
    ),
    "workspace_full": (
        r"workspace_full|workspace\s+(?:(?:read[-/]write|write)\s+)?access"
        r"|\u5de5\u4f5c\u533a(?:\u8bfb\u5199|\u8bbf\u95ee)(?:\u6743\u9650)?"
    ),
    "full": r"full(?:\s+access)?|\u5b8c\u5168\u8bbf\u95ee(?:\u6743\u9650)?",
}
_PERMISSION = re.compile(
    r"(?P<prefix>(?:(?:grant|allow)\s+|(?:permission(?:\s+level)?|\u6743\u9650)"
    + _SET_TO
    + r"|(?:\u6388\u4e88|\u5141\u8bb8|\u4ee5)\s*))?"
    + "(?:"
    + "|".join(f"(?P<{key}>{token})" for key, token in _PERMISSIONS.items())
    + ")"
    + r"(?![a-z0-9_-])",
    re.I,
)
_SEPARATOR = re.compile(
    r"[\s,.;\uff0c\u3001\u3002\uff1b]+|(?:with|and)\b\s*"
    r"|(?:\u5e76\u4e14|\u4ee5\u53ca|\u5e76|\u548c|\u4e14)",
    re.I,
)
_PLEASE = re.compile(r"^(?:please\s+|\u8bf7\s*)", re.I)
_NOW = re.compile(
    r"[ \t]*(?:now\b|immediately\b|\u7acb\u5373|\u9a6c\u4e0a|\u73b0\u5728)[ \t]*", re.I
)
_END_MARKS = " \t\r\n,.;:\uff0c\u3001\u3002\uff1b\uff1a"
_UNCERTAIN = re.compile(
    r"^(?:or\b|unless\b|if\b|when\b|after\b|once\b|only\s+(?:if|when|after)\b"
    r"|subject\s+to\b|is\s+(?:not|forbidden)|should\s+not\b"
    r"|\u6216|\u4ec5\u5f53|\u5982\u679c|\u7981\u6b62|\u662f\u5426|\u7b49\u5f85|\u5f85\u6279\u51c6)",
    re.I,
)
_QUALIFIED_GRANT = re.compile(
    r"^(?:only\b|except\b|excluding\b|limited\s+to\b|for\s+(?!(?:this|the)\s+(?:task|work\s+item)\b)"
    r"|\u4ec5(?:\u9650|\u7528|\u5bf9)|\u53ea\u5141\u8bb8|\u9664\u4e86)",
    re.I,
)
_INLINE_EXAMPLE = re.compile(
    r"""\x60+[^\x60\r\n]*\x60+|"[^"\r\n]*"|'[^'\r\n]*'|\u201c[^\u201d\r\n]*\u201d"""
)
_TRAILING_DIRECTIVE = re.compile(
    r"(?:[,;\uff0c\uff1b\u3002]\s*|\.\s+)(?=(?:please\s+)?(?:use\b|using\b|select\b"
    r"|choose\b|grant\b|permission\b|reasoning\s+effort\b|model\s*[:=]"
    r"|\u4f7f\u7528|\u9009\u7528|\u91c7\u7528|\u6388\u4e88|\u63a8\u7406\u5f3a\u5ea6|\u6743\u9650))"
    r"|\s+(?=using\s+(?:the\s+)?(?:execution\s+)?model\b)",
    re.I,
)
_CONDITIONAL = re.compile(
    r"\b(?:unless|only\s+(?:if|after|when)|subject\s+to\s+(?:\w+\s+)?approval"
    r"|(?:if|when|once|after)\s+(?:i|you|we|the\s+user)\s+(?:approve|confirm|allow))\b"
    r"|(?:^|[,;.]\s*)if\b|\u5982\u679c|\u53ea\u6709|\u83b7\u6279\u540e|\u6279\u51c6\u540e|\u786e\u8ba4\u540e",
    re.I,
)
_ACCESS_LIMIT = re.compile(
    r"\b(?:requir(?:e[sd]?|ing)|wait\s+for|without|pending)\s+(?:(?:my|user|prior|explicit|manual)\s+)*"
    r"approval\b|\b(?:must\s+(?:stay|be|remain)\s+read[- ]only|do\s+not\s+(?:write|edit|modify))\b"
    r"|(?:\u9700\u8981?|\u987b|\u5fc5\u987b|\u7b49\u5f85|\u672a\u7ecf)(?:\u6211|\u7528\u6237)?"
    r"(?:\u6279\u51c6|\u786e\u8ba4|\u540c\u610f)|\u6240\u6709(?:\u5de5\u5355|\u4efb\u52a1)"
    r"(?:\u5747|\u90fd|\u5fc5\u987b)?\u53ea\u8bfb",
    re.I,
)
_CITED = re.compile(
    r"\b(?:for\s+example|(?:the|this|an?)\s+(?:example|phrase|literal|quotation)|"
    r"do\s+not\s+(?:use|grant)|never\s+grant)\b|\u4f8b\u5982|\u793a\u4f8b|\u4e0d\u8981\u6388\u4e88",
    re.I,
)


def unclear() -> ServiceError:
    return ServiceError(
        ErrorCode.INVALID_REQUEST,
        "Choose one explicit setting for the addressed work item.",
        422,
        details={"reason": "receiver_settings_unclear"},
    )


def _preferences(clause: str) -> tuple[dict[str, str], bool, bool]:
    clause = clause.lstrip(" \t\r\n:\uff1a")
    clause = _PLEASE.sub("", clause, count=1)
    values: dict[str, str] = {}
    timing = _NOW.match(clause)
    pos = timing.end() if timing else 0
    immediate = False
    connector = ""
    while pos < len(clause):
        if match := _MODEL.match(clause, pos):
            field = "model_ref"
            value = (match["before"] or match["labelled"]).strip("\x60'\"\u201c\u201d").strip()
        elif match := _EFFORT.match(clause, pos):
            field = "reasoning_effort"
            value = (match["before"] or match["after"]).lower()
            value = _EFFORTS.get(value, value)
        elif match := _PERMISSION.match(clause, pos):
            field = "permission_level"
            assert match.lastgroup is not None
            value = match.lastgroup
            if (
                value != "workspace_readonly"
                and not match["prefix"]
                and (
                    not values
                    or set(connector.lower().split()).isdisjoint({"with", "and"})
                    or match.group().lower() == "full"
                )
            ):
                break
        else:
            break
        if field in values and value != values[field]:
            raise unclear()
        values[field] = value
        pos = match.end()
        if field in ("model_ref", "reasoning_effort"):
            immediate = immediate or bool(timing)
            suffix = _NOW.match(clause, pos)
            if suffix:
                immediate, pos = True, suffix.end()
        while separator := _SEPARATOR.match(clause, pos):
            pos = separator.end()
        connector = clause[match.end() : pos]
        if _UNCERTAIN.match(clause[pos:]):
            raise unclear()
        if (
            value in ("workspace_full", "full")
            and field == "permission_level"
            and _QUALIFIED_GRANT.match(clause[pos:])
        ):
            raise unclear()
    return values, not clause[pos:].strip(_END_MARKS), immediate


def _instruction_settings(clause: str) -> tuple[HyperExecutionPreferences | None, bool, bool]:
    visible = _INLINE_EXAMPLE.sub(lambda m: " " * len(m.group()), clause)
    values: dict[str, str] = {}
    settings_only = immediate = False
    for offset in (0, *(m.end() for m in _TRAILING_DIRECTIVE.finditer(visible))):
        if offset and _CITED.search(visible, 0, offset):
            continue
        parsed, only, now = _preferences(clause[offset:])
        if not parsed:
            continue
        settings_only |= offset == 0 and only
        immediate |= now
        if _CONDITIONAL.search(visible):
            raise unclear()
        for name, value in parsed.items():
            if name in values and values[name] != value:
                raise unclear()
            values[name] = value
    if values.get("permission_level") in ("workspace_full", "full") and _ACCESS_LIMIT.search(
        visible
    ):
        raise unclear()
    return (
        HyperExecutionPreferences.model_validate(values) if values else None,
        settings_only,
        immediate,
    )


def receiver_directives(text: str) -> list[ReceiverDirective]:
    addresses: list[tuple[str | None, int, int, int]] = list(addressed_instructions(text))
    if not addresses:
        # A single undirected instruction can be bound only after one receiver is known.
        first = next(unquoted_ranges(text), None)
        if not first or first[0] or first[1] != len(text):
            return []
        addresses = [(None, 0, 0, len(text))]
    result = []
    for recipient, start, body, end in addresses:
        try:
            settings, only, immediate = _instruction_settings(text[body:end])
        except ServiceError as error:
            if len(addresses) == 1 or error.details.get("reason") != "receiver_settings_unclear":
                raise
            result.append(
                ReceiverDirective(
                    recipient=recipient,
                    start=start,
                    end=end,
                    settings=HyperExecutionPreferences(),
                    needs_choice=True,
                )
            )
            continue
        if settings:
            result.append(
                ReceiverDirective(
                    recipient=recipient,
                    start=start,
                    end=end,
                    settings=settings,
                    settings_only=only,
                    immediate=immediate,
                )
            )
    elevated = [d for d in result if d.settings.permission_level in ("workspace_full", "full")]
    if elevated:
        # Unaddressed conditions apply to the whole instruction. A peer's own conditions do not.
        prior = 0
        for start, end in [*((a, b) for _, a, _, b in addresses), (len(text), len(text))]:
            gap = text[prior:start]
            for left, right in unquoted_ranges(gap):
                words = _INLINE_EXAMPLE.sub(" ", gap[left:right])
                if _CONDITIONAL.search(words) or _ACCESS_LIMIT.search(words):
                    if len(addresses) == 1:
                        raise unclear()
                    for decision in elevated:
                        decision.needs_choice = True
                    return result
            prior = end
    return result
