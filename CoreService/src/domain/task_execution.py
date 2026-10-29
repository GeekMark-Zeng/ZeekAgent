"""Frozen task execution profiles are not catalog agents or permission grants."""

from typing import Any, Self

from pydantic import Field, model_validator

from zeekagent.domain.agent_tasks import TaskCapability, TaskPurpose
from zeekagent.domain.agents import AgentBinding, AgentDefinition
from zeekagent.domain.models import StrictModel
from zeekagent.domain.providers import ModelBinding
from zeekagent.domain.serialization import content_digest
from zeekagent.domain.task_constraints import ScopeTarget
from zeekagent.domain.tool_permissions import ToolPermissionSnapshot
from zeekagent.modules.contracts.api.permissions import PermissionLevel


class TaskExecutionBinding(StrictModel):
    task_id: str
    contract_digest: str
    parent: AgentBinding
    ancestors: list[AgentBinding] = Field(default_factory=list)
    parent_permissions: ToolPermissionSnapshot
    parent_invocation_id: str
    purpose: TaskPurpose
    title: str
    role_brief: str = Field(default="", exclude_if=lambda value: not value)
    read_paths: list[ScopeTarget] | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    requested_capabilities: list[TaskCapability] | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    authority_digest: str | None = Field(default=None, exclude_if=lambda value: value is None)
    service_verification: bool = Field(default=False, exclude_if=lambda value: not value)
    system_prompt: str
    tools: list[str]
    permission: PermissionLevel
    model: ModelBinding
    fallbacks: list[ModelBinding] = Field(default_factory=list)
    template: AgentBinding | None = None
    digest: str

    @model_validator(mode="after")
    def intact(self) -> Self:
        if self.digest != content_digest(self.model_dump(mode="json", exclude={"digest"})):
            raise ValueError("The frozen task execution binding digest does not match.")
        if self.purpose != "implementation" and self.permission != "workspace_readonly":
            raise ValueError("Read-only tasks cannot acquire source write permission.")
        if len(set(self.tools)) != len(self.tools):
            raise ValueError("Task tools must be unique.")
        return self

    @classmethod
    def seal(cls, values: dict[str, Any]) -> Self:
        payload = {key: value for key, value in values.items() if key != "digest"}
        return cls.model_validate({**payload, "digest": content_digest(payload)})

    def for_task(self, identifier: str) -> Self:
        return self.seal({**self.model_dump(mode="json"), "task_id": identifier})

    @property
    def text_only(self) -> bool:
        return (
            self.purpose == "analysis"
            and self.read_paths == []
            and self.requested_capabilities == []
            and set(self.tools) <= {"report_agent_blocked"}
        )

    @property
    def definition(self) -> AgentDefinition:
        return AgentDefinition(
            name=self.title,
            type="sub",
            description="One frozen bounded task.",
            system_prompt=self.system_prompt,
            tools=self.tools,
            permission=self.permission,
            skills=self.template.definition.skills if self.template else ["*"],
            model_ref=self.model.model_ref,
        )
