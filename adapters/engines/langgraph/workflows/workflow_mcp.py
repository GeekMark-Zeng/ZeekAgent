"""Execute MCP workflow nodes through the managed connection and durable effect journal."""

import asyncio
from collections.abc import Awaitable, Callable
from contextlib import nullcontext
from typing import Any

from jsonschema import Draft202012Validator
from langchain_core.messages import ToolMessage
from langgraph.errors import GraphInterrupt

from zeekagent.adapters.engines.langgraph.agent.internal.tools.file_tools import FileToolMiddleware
from zeekagent.adapters.engines.langgraph.agent.internal.tools.mcp_tools import (
    McpTools,
    writable_container,
)
from zeekagent.adapters.engines.langgraph.execution.api.file_mutations import FileMutationCall
from zeekagent.adapters.engines.langgraph.execution.api.mcp_connections import McpConnectionService
from zeekagent.adapters.engines.langgraph.execution.api.policy import SteeringBoundary
from zeekagent.adapters.engines.runtime.agent.internal.tasks.task_results import InvocationOutcome
from zeekagent.adapters.network.api.web_content import response_value
from zeekagent.domain.mcp import McpToolBinding
from zeekagent.domain.serialization import canonical_json, new_id
from zeekagent.domain.tool_permissions import AgentToolLimit, ToolPermissionSnapshot
from zeekagent.domain.workflows import McpToolNode
from zeekagent.ports.api.cleanup import complete_cleanup
from zeekagent.workflows.workflow_values import WorkflowNodeFailure


def workflow_mcp_output(message: ToolMessage, schema: dict[str, Any]) -> Any:
    if message.status == "error":
        raise WorkflowNodeFailure("mcp_tool_error", "The MCP server returned a tool failure.")
    validator = Draft202012Validator(schema)
    if isinstance(message.artifact, dict) and "structured_content" in message.artifact:
        value = message.artifact["structured_content"]
    elif isinstance(message.content, str) or (
        isinstance(message.content, list)
        and len(message.content) == 1
        and isinstance(message.content[0], dict)
        and message.content[0].get("type") == "text"
    ):
        value = message.text
        if not validator.is_valid(value):
            try:
                value = response_value(value.encode("utf-8"))
            except (ValueError, TypeError, RecursionError):
                raise WorkflowNodeFailure(
                    "mcp_output_invalid",
                    "The MCP text is not a valid value for the declared output schema.",
                ) from None
    else:
        value = {"content": message.content}
    try:
        canonical_json(value)
    except (ValueError, TypeError, RecursionError):
        raise WorkflowNodeFailure(
            "mcp_output_invalid", "The MCP output is not finite JSON data."
        ) from None
    if not validator.is_valid(value):
        raise WorkflowNodeFailure(
            "mcp_output_invalid", "The MCP result does not match the workflow output schema."
        )
    return value


class WorkflowMcpRunner:
    def __init__(
        self,
        manager: McpConnectionService,
        parent: FileToolMiddleware,
        authorize: Callable[[], Awaitable[None]],
    ) -> None:
        self.manager, self.parent, self.authorize_workflow = manager, parent, authorize

    async def execute_node(
        self,
        node: McpToolNode,
        binding: McpToolBinding,
        inputs: dict[str, Any],
        native_invocation_id: str,
        output_schema: dict[str, Any],
    ) -> Any:
        journal, run = self.parent.journal, self.parent.run
        await self.authorize_workflow()
        invocation = await journal.begin_invocation(
            run.id,
            run.generation,
            "workflow-mcp:" + native_invocation_id,
            kind="workflow",
            parent_id=self.parent.observer.invocation_id,
        )
        if invocation.status == "succeeded" and invocation.structured_result is not None:
            return invocation.structured_result["output"]
        if invocation.status != "running":
            invocation = await journal.reopen_invocation(invocation.id, run.id, run.generation)
        attempt = await journal.begin_attempt(
            invocation.id,
            new_id("workflow-tool"),
            kind="tool",
            parent_attempt_id=self.parent.observer.parent_attempt_id,
        )
        permissions = ToolPermissionSnapshot.model_validate(
            self.parent.configuration.tool_permissions
        )
        if node.permission is not None:
            permissions.ancestors.append(
                AgentToolLimit(permission=node.permission, allowed_tools=[binding.tool.id])
            )
        configuration = self.parent.configuration.model_copy(
            update={
                "mcp_tools": [binding],
                "tool_permissions": permissions.model_dump(mode="json"),
            },
            deep=True,
        )
        tools = McpTools(self.manager, run, configuration, invocation.id)
        call = FileMutationCall(
            logical_key="workflow:" + native_invocation_id,
            tool_call_id=native_invocation_id,
            attempt_id=attempt.id,
        )
        status: InvocationOutcome = "failed"
        output = None
        artifact_ids = []

        async def boundary() -> None:
            await self.authorize_workflow()
            await self.parent.check_generation()

        try:
            async with self.parent.file_lock if writable_container(binding) else nullcontext():
                result = await tools.execute(binding, call, inputs, boundary)
            if call.operation is not None and isinstance(call.operation.result, dict):
                artifact_id = call.operation.result.get("artifact_id")
                if isinstance(artifact_id, str):
                    artifact_ids.append(artifact_id)
            await self.parent.capture_boundary(fresh=True)
            output = workflow_mcp_output(result, output_schema)
            status = "succeeded"
            return output
        except GraphInterrupt as error:
            status = (
                "waiting_approval"
                if any(
                    isinstance(item.value, dict) and item.value.get("kind") == "approval"
                    for item in error.args[0]
                )
                else "waiting_input"
            )
            raise
        except (asyncio.CancelledError, SteeringBoundary):
            status = "cancelled"
            raise
        finally:

            async def finish() -> None:
                await journal.finish_attempt(
                    attempt.id,
                    "succeeded"
                    if status == "succeeded"
                    else "failed"
                    if status == "failed"
                    else "cancelled",
                )
                await journal.finish_invocation(
                    invocation.id,
                    status,
                    artifact_ids=artifact_ids,
                    structured_result={"output": output} if status == "succeeded" else None,
                )

            await complete_cleanup(finish())
