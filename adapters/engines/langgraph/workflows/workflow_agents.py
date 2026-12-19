"""Execute typed workflow Agent nodes through the existing observed native Agent runner."""

import asyncio
from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING, Any

from langchain.agents.structured_output import StructuredOutputError

from zeekagent.adapters.engines.langgraph.agent.internal.tasks.agent_invocation import (
    AgentAssignment,
    ObservedAgentInvocation,
)
from zeekagent.adapters.engines.langgraph.agent.internal.tools.file_tools import FileToolMiddleware
from zeekagent.adapters.engines.langgraph.execution.api.agent_policy import AgentPolicy
from zeekagent.adapters.engines.langgraph.execution.api.file_mutations import FileMutationCall
from zeekagent.adapters.engines.langgraph.execution.api.model_scope import ModelCallScope
from zeekagent.adapters.engines.runtime.execution.api.mcp_bindings import permits
from zeekagent.domain.agents import AgentBinding
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.mcp import McpToolBinding
from zeekagent.domain.providers import ModelBinding
from zeekagent.domain.runs import RunConfiguration
from zeekagent.domain.serialization import canonical_json
from zeekagent.domain.skills import FrozenSkill
from zeekagent.domain.tool_permissions import AgentToolLimit, ToolPermissionSnapshot
from zeekagent.domain.workflows import AgentNode
from zeekagent.ports.api.threads import joined_thread
from zeekagent.workflows.workflow_values import WorkflowNodeFailure

if TYPE_CHECKING:
    from zeekagent.adapters.engines.langgraph.driver import RunDriver


class WorkflowAgentRunner(ObservedAgentInvocation):
    leaf_graph = False
    component: Any = None
    agent_runtime: Any = None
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

    def tool_connections(self) -> Any:
        return self.driver.mcp_connections

    def node_configuration(
        self,
        node: AgentNode,
        agent: AgentBinding,
        model: ModelBinding,
        mcp: list[McpToolBinding],
        fallbacks: list[ModelBinding] | None = None,
        skills: list["FrozenSkill"] | None = None,
    ) -> RunConfiguration:
        permissions = ToolPermissionSnapshot.model_validate(self.configuration.tool_permissions)
        if permissions.parent is not None:
            permissions.ancestors.append(permissions.parent)
        permissions.parent = permissions.agent
        levels = ["workspace_readonly", "workspace_full", "full"]
        allowed = [*node.tools, *(item.tool.id for item in mcp if permits(node.tools, item.tool))]
        permissions.agent = AgentToolLimit(
            permission=min(
                [agent.definition.permission, node.permission or "full"], key=levels.index
            ),
            allowed_tools=allowed,
        )
        if node.write_scope is None:
            permissions.agent.permission = "workspace_readonly"
        return self.configuration.model_copy(
            update={
                "agent_binding": agent,
                "parent_agent_binding": self.configuration.agent_binding,
                "workflow_parent": True,
                "workflow_write_scope": node.write_scope.model_dump(mode="json")
                if node.write_scope is not None
                else None,
                "ancestor_agent_bindings": [
                    *self.configuration.ancestor_agent_bindings,
                    *(
                        [self.configuration.parent_agent_binding]
                        if self.configuration.parent_agent_binding is not None
                        else []
                    ),
                ],
                "model_ref": model.model_ref,
                "model_binding": model,
                "fallback_bindings": self.configuration.fallback_bindings
                if fallbacks is None
                else fallbacks,
                "mcp_tools": mcp,
                "task_binding": None,
                "required_delegations": [],
                "delegated_write_paths": None if node.write_scope is not None else [],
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
        skills: list["FrozenSkill"] | None = None,
    ) -> Any:
        configuration = self.node_configuration(node, agent, model, mcp, fallbacks, skills)
        self.node_configuration_value = configuration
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
            failure = result.get("error") or {}
            raise WorkflowNodeFailure(
                str(failure.get("code", "workflow_agent_failed")),
                str(
                    failure.get("message")
                    or result.get("summary")
                    or "The workflow Agent did not complete successfully. Progress is retained."
                ),
            )
        structured = result.get("structured_result")
        if not isinstance(structured, dict) or "output" not in structured:
            raise ServiceError(
                ErrorCode.MODEL_CAPABILITY_UNSUPPORTED,
                "The workflow Agent returned no validated output.",
                422,
            )
        from zeekagent.adapters.engines.langgraph.workflows.workflow_snapshot_inputs import (
            integrate_output,
        )

        await integrate_output(self.parent, result["invocation_id"])
        return structured["output"]

    async def prepare_invocation(self, invocation: Any) -> None:
        configuration = self.node_configuration_value
        configuration.execution_scope_id = invocation.id
        if configuration.task_scope_required and self.parent.files is not None:
            from zeekagent.adapters.engines.langgraph.workflows.workflow_snapshot_inputs import (
                admitted_input,
            )

            configuration.baseline_snapshot_id = await admitted_input(self.parent, invocation)

    async def prepare_tools(self, tools: FileToolMiddleware) -> None:
        from zeekagent.adapters.engines.langgraph.agent.internal.tasks.agent_task_scope import (
            AgentTaskScope,
        )
        from zeekagent.adapters.engines.langgraph.agent.internal.tasks.task_executor import (
            TaskExecutor,
        )
        from zeekagent.adapters.engines.langgraph.execution.api.file_mutations import mutated_paths
        from zeekagent.adapters.engines.langgraph.workflows.workflow_scope import reserve_node_scope

        await reserve_node_scope(tools)
        self.delegation = TaskExecutor(self.driver, tools, self.scope)
        self.delegation.capacity = self.child_capacity
        self.nested.append(self.delegation)
        # One scheduler owns the run. Node adapters cannot rebind its live workers.
        async with self.parent.file_lock:
            tasks = self.driver.task_scheduler.entries.get(tools.run.id)
            if tasks is None:
                coordinator = TaskExecutor(self.driver, self.parent, self.scope)
                coordinator.capacity = self.child_capacity
                await coordinator.register()
                tasks = coordinator.tasks
                self.nested.append(coordinator)
        if tasks is not None:
            self.delegation.tasks = AgentTaskScope(tasks, tools)
            tasks.register(tools, self.delegation.tasks)
        copy = await tools.copy()
        if tools.read_view is not None and copy is not None:
            own_paths = list(
                await mutated_paths(
                    tools.journal.database, copy.id, invocation_id=tools.observer.invocation_id
                )
            )
            if self.delegation.tasks is not None:
                for task in await self.delegation.tasks.repository.list():
                    if task.status == "accepted":
                        own_paths.extend(task.contract.writable_paths)
            tools.read_view.owned_paths = tuple(dict.fromkeys(own_paths))
        tools.initial_snapshot = await tools.capture_boundary(fresh=True)

    async def execute_component(
        self,
        graph: Any,
        inputs: dict[str, Any],
        model: Any,
        middleware: list[Any],
        tools: FileToolMiddleware,
        output_schema: Any,
    ) -> dict[str, Any]:
        from langchain.agents.structured_output import AutoStrategy
        from langchain_core.messages import AIMessage

        from zeekagent.adapters.engines.langgraph.agent.internal.planning.intent import IntentStage
        from zeekagent.adapters.engines.langgraph.agent_execution import (
            prepare_agent_execution,
        )
        from zeekagent.adapters.engines.langgraph.agent_runtime import ZeekRuntime
        from zeekagent.adapters.engines.langgraph.execution.api.graph_budgets import (
            agent_config,
            budget_boundary,
        )
        from zeekagent.adapters.engines.langgraph.verification.repair import RepairRunner
        from zeekagent.adapters.engines.langgraph.verification.verification_execution import (
            VerificationExecutionRunner,
        )
        from zeekagent.adapters.engines.langgraph.verification.verification_stage import (
            VerificationStage,
        )
        from zeekagent.adapters.engines.langgraph.zeek_agent import create_zeek_agent
        from zeekagent.domain.pipeline import IntentDecision, PipelineSettings

        from ..agent.internal.tasks.task_constraint_intent import (
            ScopeResolutionMiddleware,
        )

        configuration = tools.configuration
        pipeline = PipelineSettings.model_validate(configuration.pipeline)
        intent = IntentStage(
            self.driver,
            tools.run,
            configuration,
            tools.observer,
            self.scope,
            self.driver.factory_builder(self.driver.policy.authorize),
        )
        middleware = [ScopeResolutionMiddleware(intent), *middleware]
        from zeekagent.adapters.engines.langgraph.verification.primary_collection import (
            PrimaryEvidenceCollector,
        )

        verification = (
            VerificationStage(
                self.delegation,
                pipeline.verification,
                RepairRunner(tools, model, middleware, self.delegation.tasks),
                VerificationExecutionRunner(tools, model, middleware),
                PrimaryEvidenceCollector(tools, model, middleware),
            )
            if pipeline.enabled and self.delegation.tasks is not None
            else None
        )
        execution = await joined_thread(
            prepare_agent_execution,
            model,
            tools.run,
            configuration,
            tools.journal,
            tools.observer,
            None,
            middleware,
            verification_stage=verification,
            task_coordinator=self.delegation.tasks,
            input_messages=inputs["messages"],
            response_format=AutoStrategy(output_schema.schema)
            if output_schema is not None
            else None,
            scope_id=tools.observer.invocation_id,
            initial={
                "intent": IntentDecision(
                    intent="code_change" if configuration.workflow_write_scope else "question",
                    complexity="moderate",
                    estimated_files=0,
                    needs_verification=bool(configuration.workflow_write_scope),
                    reason="Workflow node effects are explicitly declared by its frozen contract.",
                ).model_dump(mode="json"),
            },
        )
        runtime = self.agent_runtime or ZeekRuntime()
        admitted = await runtime.admit(execution)
        try:
            component = self.component or await joined_thread(
                create_zeek_agent,
                definition=configuration.agent_binding,
                runtime=runtime,
                name="zeekagent_workflow_node",
            )
            selected = agent_config()
            with budget_boundary("agent", selected["recursion_limit"]):
                result = await component.ainvoke(admitted.input, selected, context=admitted.context)
        finally:
            runtime.release(admitted)
        if result.get("__interrupt__"):
            from langgraph.errors import GraphInterrupt

            raise GraphInterrupt(tuple(result["__interrupt__"]))
        if result["status"] != "completed":
            raise WorkflowNodeFailure(
                "workflow_agent_incomplete",
                "The Agent retained progress but did not satisfy all node delivery obligations.",
            )
        from zeekagent.adapters.engines.langgraph.workflows.workflow_snapshot_inputs import (
            capture_output,
        )

        await capture_output(tools)
        return {
            "messages": [AIMessage(content=result["summary"])],
            "structured_response": result["data"],
        }
