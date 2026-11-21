"""Recognize explicit user requests to manage confirmed workspace aliases."""

import re
from dataclasses import dataclass
from typing import Literal

from pydantic import TypeAdapter, ValidationError

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.models import PositiveInt, StrictModel
from zeekagent.domain.workspace_profile import WorkspaceAlias

AliasAction = Literal["add", "rename", "remove"]


class HyperProfileEdit(StrictModel):
    workspace_id: str
    workspace_name: str
    workspace_version: PositiveInt
    action: AliasAction
    alias: str
    previous_alias: str | None = None


@dataclass(frozen=True)
class AliasCommand:
    action: AliasAction
    alias: str
    previous: str | None
    workspace: str | None


def quoted(name: str) -> str:
    return rf"""["'\u201c\u300c](?P<{name}>[^"'\u201c\u201d\u300c\u300d\r\n]+)["'\u201d\u300d]"""


_alias, _old, _space = quoted("alias"), quoted("previous"), quoted("workspace")
_owner = rf"(?:this workspace|it|workspace\s+{_space})"
_rules: list[tuple[AliasAction, str]] = [
    ("add", rf"call\s+{_owner}\s+{_alias}\s+from now on"),
    ("add", rf"(?:from now on,?\s+)?(?:remember|save)\s+{_alias}\s+as an alias for\s+{_owner}"),
    ("remove", rf"(?:forget|remove) the alias\s+{_alias}(?:\s+for\s+{_owner})?"),
    ("rename", rf"rename (?:the )?alias\s+{_old}\s+to\s+{_alias}(?:\s+for\s+{_owner})?"),
    ("add", rf"(?:\u4ee5\u540e|\u4eca\u540e)\s*\u53eb\u5b83\s*{_alias}"),
    ("add", r"(?:\u4ee5\u540e|\u4eca\u540e)\s*\u53eb\u5b83\s*(?P<alias>[\w -]{1,200})"),
    ("add", rf"\u4ee5\u540e\u628a\s*{_space}\s*\u53eb(?:\u4f5c|\u505a)?\s*{_alias}"),
    (
        "remove",
        rf"(?:\u5220\u9664|\u5fd8\u8bb0)(?:\u8fd9\u4e2a\u5de5\u4f5c\u533a\u7684)?\u522b\u540d\s*{_alias}",
    ),
    ("rename", rf"(?:\u628a|\u5c06)\u522b\u540d\s*{_old}\s*\u6539\u4e3a\s*{_alias}"),
]
_commands = [(action, re.compile(pattern, re.IGNORECASE)) for action, pattern in _rules]
_label = TypeAdapter(WorkspaceAlias)


def alias_command(text: str) -> AliasCommand | None:
    original = text.strip().rstrip(".!\u3002\uff01").rstrip()
    for action, pattern in _commands:
        if match := pattern.fullmatch(original):
            fields = match.groupdict()
            try:
                alias = _label.validate_python(fields["alias"])
            except ValidationError as error:
                raise ServiceError(
                    ErrorCode.INVALID_REQUEST, "Enter a valid workspace alias.", 422
                ) from error
            return AliasCommand(action, alias, fields.get("previous"), fields.get("workspace"))
    return None
