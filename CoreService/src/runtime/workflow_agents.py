"""Execute typed workflow Agent nodes through the existing observed native Agent runner."""

import asyncio
from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING, Any

from langchain.agents.structured_output import StructuredOutputError

from zeekagent.application.file_mutations import FileMutationCall
from zeekagent.configuration.mcp_bindings import permits
from zeekagent.domain.agents import AgentBinding
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.mcp import McpToolBinding
from zeekagent.domain.providers import ModelBinding
from zeekagent.domain.runs import RunConfiguration, SubagentBinding
from zeekagent.domain.serialization import canonical_json
from zeekagent.domain.skills import FrozenSkill
from zeekagent.domain.tool_permissions import AgentToolLimit, ToolPermissionSnapshot
from zeekagent.domain.workflow_resources import WorkflowDelegateBinding
from zeekagent.domain.workflows import AgentNode
from zeekagent.runtime.agent_capacity import agent_capacity
from zeekagent.runtime.agent_policy import AgentPolicy
from zeekagent.runtime.delegation import AgentAssignment, Delegation
from zeekagent.runtime.file_tools import FileToolMiddleware
from zeekagent.runtime.model_scope import ModelCallScope
from zeekagent.runtime.workflow_values import WorkflowNodeFailure

if TYPE_CHECKING:
    from zeekagent.runtime.driver import RunDriver


class WorkflowAgentRunner(Delegation):
    invocation_prefix = "workflow-agent:"
    assignment_instruction = (
        "Return the workflow result using the required structured output schema."
    )

    def __init__(
        self,
        driver: "RunDriver",
        parent: FileToolMiddleware,
        scope: ModelCallScope,
        authorize: Callable[[], Awaitable[None]],
        capacity: asyncio.Semaphore,
        output_schema: dict[str, Any],
    ) -> None:
        super().__init__(driver, parent, scope)
        self.authorize_workflow = authorize
        self.capacity = capacity
        self.child_capacity = capacity
        self.response_schema = {
            "title": "WorkflowOutput",
            "type": "object",
            "properties": {"output": output_schema},
            "required": ["output"],
            "additionalProperties": False,
        }

    async def authorize_parent(self) -> None:
        await self.authorize_workflow()

    def prompt_mode(self, configuration: RunConfiguration) -> str:
        return configuration.policy_mode

    def tool_connections(self) -> Any:
        return self.driver.mcp_connections

    def node_configuration(
        self,
        node: AgentNode,
        agent: AgentBinding,
        model: ModelBinding,
        mcp: list[McpToolBinding],
        fallbacks: list[ModelBinding] | None = None,
        delegates: list[WorkflowDelegateBinding] | None = None,
        skills: list["FrozenSkill"] | None = None,
    ) -> RunConfiguration:
        permissions = ToolPermissionSnapshot.model_validate(self.configuration.tool_permissions)
        permissions.parent = permissions.agent
        levels = ["workspace_readonly", "workspace_full", "full"]
        allowed = [*node.tools, *(item.tool.id for item in mcp if permits(node.tools, item.tool))]
        permissions.agent = AgentToolLimit(
            permission=min(
                [agent.definition.permission, node.permission or "full"], key=levels.index
            ),
            allowed_tools=allowed,
            plan_write_exception=agent.policy_mode == "plan"
            and node.permission != "workspace_readonly",
        )
        if self.configuration.collaboration_mode != "none":
            permissions.agent.permission = "workspace_readonly"
            permissions.agent.plan_write_exception = False
        return self.configuration.model_copy(
            update={
                "agent_binding": agent,
                "parent_agent_binding": self.configuration.agent_binding,
                "workflow_parent": True,
                "model_ref": model.model_ref,
                "model_binding": model,
                "fallback_bindings": self.configuration.fallback_bindings
                if fallbacks is None
                else fallbacks,
                "mcp_tools": mcp,
                "subagent_bindings": [
                    SubagentBinding(
                        agent=item.agent,
                        model=item.model or model,
                        fallbacks=item.fallbacks
                        if item.model is not None
                        else (
                            self.configuration.fallback_bindings if fallbacks is None else fallbacks
                        ),
                    )
                    for item in delegates or []
                ],
                "forced_agent_ids": [],
                **(
                    {"delegated_write_paths": []}
                    if self.configuration.collaboration_mode != "none"
                    else {}
                ),
                "tool_permissions": permissions.model_dump(mode="json"),
                **(
                    {
                        "skills": [item.skill.model_dump(mode="json") for item in skills],
                        "frozen_skill_resources": {
                            item.skill.id: item.resources for item in skills
                        },
                    }
                    if skills is not None
                    else {}
                ),
            },
            deep=True,
        )

    async def execute_node(
        self,
        node: AgentNode,
        agent: AgentBinding,
        model: ModelBinding,
        mcp: list[McpToolBinding],
        inputs: dict[str, Any],
        native_invocation_id: str,
        fallbacks: list[ModelBinding] | None = None,
        delegates: list[WorkflowDelegateBinding] | None = None,
        skills: list["FrozenSkill"] | None = None,
    ) -> Any:
        configuration = self.node_configuration(
            node, agent, model, mcp, fallbacks, delegates, skills
        )
        if node.tools and not model.profile.tool_calling:
            raise ServiceError(
                ErrorCode.MODEL_CAPABILITY_UNSUPPORTED,
                "The inherited workflow model does not support tools.",
                422,
            )
        policy = AgentPolicy(self.driver.runs.database, self.driver.settings, configuration)
        assignment = AgentAssignment(node.prompt + "\n\nWorkflow input:\n" + canonical_json(inputs))
        call = FileMutationCall(
            logical_key=native_invocation_id,
            tool_call_id=native_invocation_id,
            attempt_id=self.parent.observer.parent_attempt_id or "",
        )
        async with agent_capacity(self.capacity):
            await self.authorize_workflow()
            await policy.current_limit()
            try:
                result = await self.invoke(call, assignment, configuration, policy)
            except StructuredOutputError:
                raise WorkflowNodeFailure(
                    "workflow_output_invalid",
                    "The model did not return the required workflow output.",
                ) from None
            except ServiceError as error:
                if error.code != ErrorCode.MODEL_CAPABILITY_UNSUPPORTED:
                    raise
                raise WorkflowNodeFailure("workflow_output_invalid", error.message) from error
        if result["status"] != "succeeded":
            raise WorkflowNodeFailure(
                "workflow_agent_failed", "The workflow Agent did not complete successfully."
            )
        structured = result.get("structured_result")
        if not isinstance(structured, dict) or "output" not in structured:
            raise ServiceError(
                ErrorCode.MODEL_CAPABILITY_UNSUPPORTED,
                "The workflow Agent returned no validated output.",
                422,
            )
        return structured["output"]
