"""Frozen and live configuration ceilings for tool dispatch."""

from pydantic import Field, field_validator

from zeekagent.domain.models import StrictModel
from zeekagent.security.permissions import HardLimit, PermissionLevel


class ToolPermissionSettings(StrictModel):
    automatic_level: PermissionLevel = "workspace_full"
    max_level: PermissionLevel = "full"
    allowed_tools: list[str] | None = Field(default=None, json_schema_extra={"uniqueItems": True})

    @field_validator("allowed_tools")
    @classmethod
    def unique_tools(cls, value: list[str] | None) -> list[str] | None:
        if value is not None and len(value) != len(set(value)):
            raise ValueError("Tool selectors must be unique.")
        return value

    def limit(self, source: str) -> HardLimit:
        return HardLimit(
            source,
            self.max_level,
            None if self.allowed_tools is None else frozenset(self.allowed_tools),
        )


class AgentToolLimit(StrictModel):
    permission: PermissionLevel
    allowed_tools: list[str]
    plan_write_exception: bool = False

    def limit(self, source: str) -> HardLimit:
        return HardLimit(
            source, self.permission, frozenset(self.allowed_tools), self.plan_write_exception
        )


class ToolPermissionSnapshot(StrictModel):
    session: ToolPermissionSettings | None = None
    user: ToolPermissionSettings = Field(default_factory=ToolPermissionSettings)
    workspace: ToolPermissionSettings = Field(default_factory=ToolPermissionSettings)
    agent: AgentToolLimit | None = None
    parent: AgentToolLimit | None = None
    ancestors: list[AgentToolLimit] = Field(
        default_factory=list, exclude_if=lambda value: not value
    )

    def limits(self, prefix: str) -> tuple[HardLimit, ...]:
        configured = (
            (() if prefix == "frozen" else (self.session.limit("session"),))
            if self.session is not None
            else (self.user.limit(prefix + " user"), self.workspace.limit(prefix + " workspace"))
        )
        return (
            *configured,
            *((self.agent.limit(prefix + " agent"),) if self.agent is not None else ()),
            *((self.parent.limit(prefix + " parent"),) if self.parent is not None else ()),
            *(item.limit(prefix + " ancestor") for item in self.ancestors),
        )

    def automatic_settings(self, *, frozen: bool = False) -> tuple[ToolPermissionSettings, ...]:
        if self.session is not None:
            return () if frozen else (self.session,)
        return self.user, self.workspace
