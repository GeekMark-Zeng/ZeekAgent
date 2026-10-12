"""Agent declarations preserve omission, explicit replacement, and immutable source identity."""

from typing import Any, ClassVar, Literal, Self

from pydantic import (
    ConfigDict,
    Field,
    SerializerFunctionWrapHandler,
    StrictBool,
    field_validator,
    model_serializer,
    model_validator,
)

from zeekagent.domain.configuration import ResourceSource, WriteScope
from zeekagent.domain.models import Diagnostic, PositiveInt, StrictModel
from zeekagent.domain.operations import Digest
from zeekagent.domain.resources import (
    NonemptyString,
    Page,
    PatchModel,
    Resource,
    _nonnullable_schema,
)
from zeekagent.security.permissions import PermissionLevel


class AgentDefinition(StrictModel):
    model_config = ConfigDict(
        json_schema_extra={
            "allOf": [
                {
                    "if": {"not": {"required": ["extends"]}},
                    "then": {"required": ["description", "system_prompt"]},
                }
            ]
        },
    )
    name: NonemptyString
    type: Literal["main", "sub"]
    description: str = ""
    extends: Literal["builtin"] | None = Field(
        default=None, exclude_if=lambda value: value is None, json_schema_extra=_nonnullable_schema
    )
    system_prompt: str = ""
    model_ref: str | None = None
    tools: list[str] = Field(default_factory=list, json_schema_extra={"uniqueItems": True})
    skills: list[str] = Field(default_factory=list, json_schema_extra={"uniqueItems": True})
    sub_agents: list[str] = Field(default_factory=list, json_schema_extra={"uniqueItems": True})
    permission: PermissionLevel = "workspace_full"
    collaboration_mode: Literal["none", "ultrabuild", "deepbuild"] = Field(default="none")

    @model_validator(mode="before")
    @classmethod
    def declarations_are_complete(cls, value: Any) -> Any:
        if isinstance(value, dict):
            if "extends" in value and value["extends"] is None:
                raise ValueError("extends cannot be null.")
            if "extends" not in value and not {"description", "system_prompt"} <= value.keys():
                raise ValueError("A standalone agent requires description and system_prompt.")
        return value

    @field_validator("tools", "skills", "sub_agents")
    @classmethod
    def references_are_unique(cls, value: list[str]) -> list[str]:
        if len(value) != len(set(value)):
            raise ValueError("References must be unique.")
        return value

    @model_validator(mode="after")
    def subagents_cannot_delegate(self) -> Self:
        delegation_tools = {
            "delegate_task",
            "start_agent_task",
            "reply_agent_task",
            "cancel_agent_task",
            "wait_agent_tasks",
            "get_agent_tasks",
            "send_agent_task_message",
        }
        if self.type == "sub" and (self.sub_agents or delegation_tools.intersection(self.tools)):
            raise ValueError("V1 subagents cannot delegate to other agents.")
        if self.type == "sub" and self.collaboration_mode != "none":
            raise ValueError("Only main agents can select a collaboration strategy.")
        return self

    @model_serializer(mode="wrap")
    def preserve_inheritance_omission(self, handler: SerializerFunctionWrapHandler):  # type: ignore[no-untyped-def]
        # No replacement return schema: preserve the native model fields in OpenAPI.
        value: dict[str, Any] = handler(self)
        if self.extends is not None:
            return {key: item for key, item in value.items() if key in self.model_fields_set}
        return value


class Agent(Resource):
    definition: AgentDefinition
    source: ResourceSource
    enabled: StrictBool
    effective_tools: list[str] = Field(default_factory=list)
    diagnostics: list[Diagnostic] = Field(default_factory=list)


class AgentCreate(StrictModel):
    definition: AgentDefinition
    write_scope: WriteScope
    enabled: StrictBool = True


class AgentPatch(PatchModel):
    nullable_fields: ClassVar[frozenset[str]] = frozenset()
    definition: AgentDefinition | None = None
    enabled: StrictBool | None = None


class AgentPage(Page[Agent]):
    pass


class AgentBindingSource(StrictModel):
    id: str
    version: PositiveInt
    digest: Digest


class AgentBinding(StrictModel):
    id: str
    version: PositiveInt
    definition: AgentDefinition
    source: ResourceSource
    sources: list[AgentBindingSource]
    policy_mode: Literal["build", "plan"]
