"""Run-owned MCP dispatch with frozen schemas, current gates, and durable receipts."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING, Any

from langchain_core.messages import ToolMessage
from langgraph.errors import GraphInterrupt
from sqlalchemy import select

from zeekagent.adapters.engines.langgraph.execution.api.agent_policy import AgentPolicy
from zeekagent.adapters.engines.langgraph.execution.api.approvals import ApprovalService
from zeekagent.adapters.engines.langgraph.execution.api.file_mutations import FileMutationCall
from zeekagent.adapters.engines.langgraph.execution.api.mcp_connections import McpConnectionService
from zeekagent.adapters.engines.langgraph.execution.api.mcp_rounds import McpRounds
from zeekagent.adapters.engines.langgraph.execution.api.policy import SteeringBoundary
from zeekagent.adapters.engines.langgraph.execution.api.review_dispatch import reviewed_result
from zeekagent.adapters.engines.langgraph.execution.api.session_permissions import (
    current_permissions,
)
from zeekagent.adapters.engines.langgraph.execution.api.tool_artifacts import publish_tool_artifact
from zeekagent.adapters.engines.runtime.execution.api.mcp_bindings import permits
from zeekagent.adapters.engines.runtime.execution.api.model_selection import ModelResolver
from zeekagent.adapters.mcp.api.mcp_receipts import decode_receipt
from zeekagent.adapters.mcp.api.mcp_rounds import round_hook
from zeekagent.adapters.storage.api.mcp_tables import mcp_connections, mcp_tools
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.mcp import McpConnection, McpConnectionCreate, McpTool, McpToolBinding
from zeekagent.domain.models import Limits
from zeekagent.domain.operations import ExecutionContext
from zeekagent.domain.runs import Run, RunConfiguration
from zeekagent.domain.schema_validation import schema_validation_message
from zeekagent.domain.serialization import content_digest
from zeekagent.domain.tool_permissions import ToolPermissionSnapshot
from zeekagent.ports.api.cleanup import complete_cleanup

if TYPE_CHECKING:
    from zeekagent.adapters.mcp.api.mcp_session import McpSession


def writable_container(binding: McpToolBinding) -> bool:
    return (
        binding.server.connection.transport == "stdio"
        and binding.server.connection.execution_mode == "isolated"
        and binding.server.connection.workspace_access == "workspace_full"
    )


class McpTools:
    def __init__(
        self,
        manager: McpConnectionService,
        run: Run,
        configuration: RunConfiguration,
        invocation_id: str,
    ) -> None:
        self.manager, self.run, self.configuration = manager, run, configuration
        self.invocation_id = invocation_id
        self.operations = manager.operations
        self.artifacts = self.operations.artifacts
        self.reviews = ApprovalService(manager.database)
        self.policy = AgentPolicy(manager.database, manager.settings, configuration)
        self.resolver = ModelResolver(manager.database, manager.settings)
        self.frozen = ToolPermissionSnapshot.model_validate(configuration.tool_permissions)

    def eligible(self, binding: McpToolBinding) -> bool:
        agent = self.configuration.agent_binding
        writable_mount = writable_container(binding)
        return (
            (self.configuration.parent_agent_binding is None or self.configuration.workflow_parent)
            and (agent is None or agent.definition.type == "main")
            and all(
                permits(limit.allowed_tools, binding.tool) for limit in self.frozen.limits("frozen")
            )
            and (agent is None or permits(agent.definition.tools, binding.tool))
            and (
                not writable_mount
                or all(
                    item.permission != "workspace_readonly" for item in self.frozen.limits("frozen")
                )
            )
        )

    async def authorize(
        self,
        binding: McpToolBinding,
        *,
        connect_key: str | None = None,
        arguments: dict[str, Any] | None = None,
    ) -> tuple[McpConnection, McpSession]:
        if not self.eligible(binding):
            raise ServiceError(
                ErrorCode.PERMISSION_DENIED, "This agent cannot use the MCP tool.", 403
            )
        limit = await self.policy.current_limit(binding.tool.id)
        live = await current_permissions(
            self.resolver,
            self.run.session_id,
            self.run.id,
        )
        live.agent = limit
        if any(not permits(item.allowed_tools, binding.tool) for item in live.limits("live")):
            raise ServiceError(
                ErrorCode.PERMISSION_DENIED, "Current permissions exclude this MCP tool.", 403
            )
        if any(
            item.permission == "workspace_readonly"
            for item in (*live.limits("live"), *self.frozen.limits("frozen"))
        ) and (
            binding.tool.annotations.get("read_only_hint") is not True
            or writable_container(binding)
        ):
            raise ServiceError(
                ErrorCode.PERMISSION_DENIED, "Read-only permissions exclude this MCP tool.", 403
            )
        async with self.manager.database.engine.connect() as database:
            value = await database.scalar(
                select(mcp_tools.c.snapshot_json).where(
                    mcp_tools.c.id == binding.tool.id,
                    mcp_tools.c.deleted.is_(False),
                )
            )
            connection_value = await database.scalar(
                select(mcp_connections.c.snapshot_json).where(
                    mcp_connections.c.server_id == binding.server.id,
                    mcp_connections.c.session_id == self.run.session_id,
                )
            )
        current = McpTool.model_validate(value) if value else None
        if (
            current is None
            or not current.enabled
            or not current.catalog_approved
            or current.catalog_digest != binding.tool.catalog_digest
        ):
            raise ServiceError(
                ErrorCode.PERMISSION_DENIED, "The MCP tool catalog changed or was disabled.", 403
            )
        connection = McpConnection.model_validate(connection_value) if connection_value else None
        if connect_key is not None and (
            connection is None or connection.status in {"disconnected", "failed"}
        ):
            self.validate_arguments(binding, arguments or {})
            server = await self.manager.servers.get(binding.server.id)
            if not server.enabled or server.connection != binding.server.connection:
                raise ServiceError(
                    ErrorCode.PERMISSION_DENIED,
                    "The frozen MCP server target changed or was disabled; start a new run.",
                    403,
                )
            accepted = await self.manager.create(
                binding.server.id,
                McpConnectionCreate(
                    session_id=self.run.session_id,
                    execution_context=ExecutionContext(mode=self.configuration.execution_mode),
                ),
                content_digest(
                    ["lazy-mcp", self.run.id, self.run.generation, connect_key, binding.server.id]
                ),
                expected_server=binding.server,
            )
            connection = McpConnection.model_validate(accepted.body)
        if connection is None:
            raise ServiceError(
                ErrorCode.DEPENDENCY_UNAVAILABLE,
                "Connect the MCP server for this session first.",
                503,
            )
        actor = self.manager.live.get(connection.id)
        if connection.status != "ready" or actor is None:
            raise ServiceError(
                ErrorCode.DEPENDENCY_UNAVAILABLE,
                f"MCP connection {connection.id} is not ready. "
                f"Review startup job {connection.job_id} at /api/v1/jobs/{connection.job_id}, "
                "then retry after it completes; "
                "do not repeatedly retry while approval is pending.",
                503,
                details={
                    "connection_id": connection.id,
                    "job_id": connection.job_id,
                    "available_actions": ["inspect_job", "approve_connection", "retry_tool"],
                },
            )
        await self.manager.authorize(connection.id, binding.server)
        if connection.execution_context.mode != self.configuration.execution_mode:
            raise ServiceError(
                ErrorCode.PERMISSION_DENIED, "The MCP execution context changed.", 403
            )
        return connection, actor

    @staticmethod
    def validate_arguments(binding: McpToolBinding, arguments: dict[str, Any]) -> None:
        # Use the advertised schema directly; remote references are never fetched.
        problem = schema_validation_message(binding.tool.input_schema, arguments)
        if problem is not None:
            raise ServiceError(
                ErrorCode.INVALID_REQUEST,
                "The MCP arguments do not satisfy the frozen schema. " + problem,
                422,
            )

    async def execute(
        self,
        binding: McpToolBinding,
        call: FileMutationCall,
        arguments: dict[str, Any],
        boundary: Callable[[], Awaitable[None]],
    ) -> ToolMessage:
        self.validate_arguments(binding, arguments)
        connection, actor = await self.authorize(
            binding,
            connect_key=(call.logical_key),
            arguments=arguments,
        )
        operation = await self.operations.register(
            call.logical_key + ":mcp",
            {"kind": "mcp_tool", "tool_id": binding.tool.id, "arguments": arguments},
            {"server_id": binding.server.id, "catalog_digest": binding.tool.catalog_digest},
            connection.execution_context,
            run_id=self.run.id,
            generation=self.run.generation,
            invocation_id=self.invocation_id,
        )
        call.operation = operation
        from zeekagent.adapters.engines.langgraph.execution.api.human_tools import review_operation

        await review_operation(self.reviews, operation, True)
        if operation.status == "succeeded" and isinstance(operation.result, dict):
            artifact_id = operation.result.get("artifact_id")
            if isinstance(artifact_id, str):
                _, data = await self.artifacts.content(artifact_id)
                result = await asyncio.to_thread(decode_receipt, operation, operation.result, data)
                assert isinstance(result, ToolMessage)
                return result.model_copy(update={"tool_call_id": call.tool_call_id})
        if operation.status != "not_started":
            raise ServiceError(
                ErrorCode.OPERATION_RESULT_UNKNOWN,
                "Reconcile the previous MCP effect before continuing.",
                409,
                details={"recovery_required": True},
            )
        await boundary()
        _, actor = await self.authorize(binding)

        async def authorize_round() -> None:
            await boundary()
            _, current_actor = await self.authorize(binding)
            if current_actor is not actor:
                raise ServiceError(
                    ErrorCode.PERMISSION_DENIED, "The MCP connection was replaced.", 403
                )
            approval = await self.reviews.request(operation.id, high_risk=True)
            if approval.status != "approved":
                raise ServiceError(
                    ErrorCode.PERMISSION_DENIED, "The MCP approval was revoked.", 403
                )

        rounds = McpRounds(self.operations, operation, self.run, authorize_round)
        token = round_hook.set(rounds.invoke)
        lease = None
        try:
            async with asyncio.timeout(
                Limits.model_validate(self.configuration.limits).tool_timeout_seconds
            ):
                result = await actor.invoke(binding.tool.name, arguments, call.tool_call_id)
            result.name = binding.tool.id
            result = reviewed_result(result)
            lease = await self.operations.record_start(operation.id, operation.version)
            artifact = await publish_tool_artifact(
                self.artifacts,
                operation,
                self.run,
                result.model_dump_json().encode(),
                "application/json",
                "mcp-result.json",
            )
            call.operation = await self.operations.record_result(
                lease, "succeeded", {"artifact_id": artifact.id}
            )
            return result
        except GraphInterrupt:
            raise
        except BaseException as error:
            if lease is None and isinstance(error, (ServiceError, SteeringBoundary)):
                raise
            if lease is not None:
                await complete_cleanup(
                    self.operations.record_result(
                        lease, "unknown", {"reason": "mcp_result_incomplete"}
                    )
                )
            if isinstance(error, asyncio.CancelledError):
                raise
            raise ServiceError(
                ErrorCode.OPERATION_RESULT_UNKNOWN,
                "The MCP operation needs reconciliation before any retry.",
                409,
                details={
                    "recovery_required": True,
                },
            ) from error
        finally:
            round_hook.reset(token)
