"""User-owned workspace labels and their normalized lookup keys."""

import re
import unicodedata
from datetime import timedelta
from typing import Annotated

from pydantic import AfterValidator, Field, StringConstraints

PROFILE_CHECK_INTERVAL = timedelta(days=7)
RECENT_WORK_PERIOD = timedelta(days=30)


def label_key(value: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", value).casefold().split())


def valid_alias(value: str) -> str:
    key = label_key(value)
    if not key or any(unicodedata.category(c).startswith("C") for c in value):
        raise ValueError("Enter a visible, single-line workspace alias.")
    if (
        key.isdecimal()
        or key in {"former", "latter", "\u524d\u8005", "\u540e\u8005"}
        or "/" in key
        or "\\" in key
        or re.fullmatch(r"(?:workspace|ws|hitem)_[0-9a-f]{32}", key)
    ):
        raise ValueError("A workspace alias must differ from a path, resource ID or choice number.")
    return value


def distinct_aliases(values: list[str]) -> list[str]:
    if len({label_key(a) for a in values}) != len(values):
        raise ValueError("Workspace aliases must be distinct after normalization.")
    return values


WorkspaceAlias = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=200),
    AfterValidator(valid_alias),
]
WorkspaceAliases = Annotated[
    list[WorkspaceAlias], Field(max_length=32), AfterValidator(distinct_aliases)
]
WorkspaceDescription = Annotated[str, StringConstraints(strip_whitespace=True, max_length=2048)]
