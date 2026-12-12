"""Frozen and live configuration ceilings for tool dispatch."""

from pydantic import Field, field_validator

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.models import PositiveInt, StrictModel
from zeekagent.domain.resources import NonemptyString
from zeekagent.modules.contracts.api.permissions import HardLimit, PermissionLevel


def narrower_permission(first: PermissionLevel, second: PermissionLevel) -> PermissionLevel:
    order = ("workspace_readonly", "workspace_full", "full")
    return min((first, second), key=order.index)


class RunExecutionLimit(StrictModel):
    """Host-issued workspace authority retained by the Run across changes of management."""

    id: NonemptyString
    work_item_id: NonemptyString
    mandate_id: NonemptyString
    mandate_revision: PositiveInt
    permission_level: PermissionLevel
    source_passages_verified: bool = Field(
        default=False, strict=True, exclude_if=lambda value: not value
    )
    development_history_only: bool = Field(
        default=False, strict=True, exclude_if=lambda value: not value
    )
    permission_epoch: int = Field(default=0, ge=0, strict=True, exclude_if=lambda value: value == 0)
    authorized_permission: PermissionLevel | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    allowed_model_routes: dict[str, str] | None = Field(
        default=None, exclude_if=lambda value: value is None
    )


def require_permission_epoch(prepared: int, current: int) -> None:
    if prepared != current:
        raise ServiceError(
            ErrorCode.PERMISSION_DENIED,
            "The work-item permission changed after this action was prepared.",
            403,
            details={"reason": "work_item_permission_changed"},
        )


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

    def limit(self, source: str) -> HardLimit:
        return HardLimit(source, self.permission, frozenset(self.allowed_tools))


class ToolPermissionSnapshot(StrictModel):
    session: ToolPermissionSettings = Field(default_factory=ToolPermissionSettings)
    run_ceiling: PermissionLevel | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    agent: AgentToolLimit | None = None
    parent: AgentToolLimit | None = None
    ancestors: list[AgentToolLimit] = Field(
        default_factory=list, exclude_if=lambda value: not value
    )

    def limits(self, prefix: str) -> tuple[HardLimit, ...]:
        return (
            *(
                (HardLimit("run authorization", self.run_ceiling),)
                if self.run_ceiling is not None
                else ()
            ),
            *(() if prefix == "frozen" else (self.session.limit("session"),)),
            *((self.agent.limit(prefix + " agent"),) if self.agent is not None else ()),
            *((self.parent.limit(prefix + " parent"),) if self.parent is not None else ()),
            *(item.limit(prefix + " ancestor") for item in self.ancestors),
        )

    def permits_task_start(self, *, service_verification: bool) -> bool:
        """Check frozen roles without conflating a workflow's own review with a model tool."""
        roles = [self.parent, *self.ancestors]
        if not service_verification:
            roles.append(self.agent)
        return all(role is None or "start_agent_task" in role.allowed_tools for role in roles)

    def automatic_settings(self, *, frozen: bool = False) -> tuple[ToolPermissionSettings, ...]:
        return () if frozen else (self.session,)
