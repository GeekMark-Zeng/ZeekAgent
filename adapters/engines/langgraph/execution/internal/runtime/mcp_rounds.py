"""Journal protocol rounds so native interrupt replay never repeats confirmed remote work."""

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any

from pydantic import TypeAdapter

from zeekagent.adapters.engines.langgraph.execution.internal.application.operations import (
    OperationService,
)
from zeekagent.adapters.engines.langgraph.execution.internal.application.tool_artifacts import (
    publish_tool_artifact,
)
from zeekagent.adapters.mcp.api.mcp_receipts import decode_receipt
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.operations import Operation
from zeekagent.domain.runs import Run
from zeekagent.domain.serialization import content_digest
from zeekagent.ports.api.cleanup import complete_cleanup


class McpRounds:
    def __init__(
        self,
        operations: OperationService,
        parent: Operation,
        run: Run,
        authorize: Callable[[], Awaitable[None]],
    ) -> None:
        self.operations, self.parent, self.run, self.authorize = operations, parent, run, authorize
        self.index = 0

    async def invoke(
        self,
        send: Callable[..., Awaitable[Any]],
        args: tuple[Any, ...],
        kwargs: dict[str, Any],
    ) -> Any:
        from mcp.types import CallToolResult, InputRequiredResult

        encoded = TypeAdapter(dict[str, Any]).dump_python(
            {"args": list(args), "kwargs": kwargs}, mode="json"
        )
        index, self.index = self.index, self.index + 1
        if index >= 100:
            raise ServiceError(
                ErrorCode.CAPACITY_EXCEEDED, "An MCP call exceeded 100 protocol rounds.", 429
            )
        operation = await self.operations.register(
            f"{self.parent.id}:round:{index}",
            {
                "kind": "mcp_round",
                "parent_operation_id": self.parent.id,
                "round": index,
                "request_digest": content_digest(encoded),
            },
            self.parent.target,
            self.parent.execution_context,
            run_id=self.run.id,
            generation=self.run.generation,
            invocation_id=self.parent.invocation_id,
        )
        await self.authorize()
        if operation.status == "succeeded" and isinstance(operation.result, dict):
            artifact_id = operation.result.get("artifact_id")
            if isinstance(artifact_id, str):
                _, data = await self.operations.artifacts.content(artifact_id)
                return await asyncio.to_thread(decode_receipt, operation, operation.result, data)
        if operation.status != "not_started":
            raise ServiceError(
                ErrorCode.OPERATION_RESULT_UNKNOWN,
                "Reconcile the unknown MCP protocol round.",
                409,
                details={"recovery_required": True},
            )
        lease = await self.operations.record_start(operation.id, operation.version)
        try:
            result = await send(*args, **kwargs)
            if not isinstance(result, (CallToolResult, InputRequiredResult)):
                raise ValueError("The native MCP session returned an unsupported round result.")
            artifact = await publish_tool_artifact(
                self.operations.artifacts,
                operation,
                self.run,
                result.model_dump_json().encode(),
                "application/json",
                "mcp-round.json",
            )
            await self.operations.record_result(
                lease,
                "succeeded",
                {
                    "artifact_id": artifact.id,
                    "input_required": isinstance(result, InputRequiredResult),
                },
            )
            return result
        except BaseException as error:
            await complete_cleanup(
                self.operations.record_result(lease, "unknown", {"reason": "mcp_round_incomplete"})
            )
            if isinstance(error, asyncio.CancelledError):
                raise
            raise ServiceError(
                ErrorCode.OPERATION_RESULT_UNKNOWN,
                "The MCP protocol round has an unknown result; reconcile it before retrying.",
                409,
                details={"recovery_required": True, "operation_id": operation.id},
            ) from error
