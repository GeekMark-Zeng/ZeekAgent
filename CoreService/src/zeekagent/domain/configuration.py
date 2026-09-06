"""Explicit resource source and write scope contracts."""

from typing import Literal, Self

from pydantic import model_validator

from zeekagent.domain.models import StrictModel
from zeekagent.domain.resources import NonemptyString


class WriteScope(StrictModel):
    scope: Literal["user", "workspace"]
    workspace_id: NonemptyString | None = None

    @model_validator(mode="after")
    def workspace_is_scoped(self) -> Self:
        if self.scope == "workspace" and self.workspace_id is None:
            raise ValueError("A workspace write scope requires workspace_id.")
        if self.scope == "user" and self.workspace_id is not None:
            raise ValueError("A user write scope cannot name a workspace.")
        return self


class ResourceSource(StrictModel):
    scope: Literal[
        "builtin",
        "legacy",
        "user_common",
        "user_zeek",
        "workspace_common",
        "workspace_zeek",
        "plugin",
    ]
    scope_id: str | None = None
    path: str | None = None
    qualified_name: str
    writable: bool
    digest: str | None = None
