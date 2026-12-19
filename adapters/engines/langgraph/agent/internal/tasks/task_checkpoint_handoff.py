"""Re-enter a task's model without replaying pending tools from a revoked execution."""

from typing import Any

from langchain_core.messages import AIMessage, ToolMessage
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import StateSnapshot
from sqlalchemy import select

from zeekagent.adapters.storage.api.conversation_tables import messages as message_table
from zeekagent.adapters.storage.api.operation_tables import operations
from zeekagent.adapters.storage.api.transactions import Database
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.operations import Operation
from zeekagent.domain.serialization import canonical_json


async def retained_receipt(
    database: Database, invocation_id: str, parent: AIMessage, identifier: str, name: str
) -> ToolMessage | None:
    calls = [
        {"id": item["id"], "name": item["name"], "args": item["args"]} for item in parent.tool_calls
    ]
    async with database.engine.connect() as connection:
        sources = (
            await connection.execute(
                select(message_table.c.attempt_id, message_table.c.content_json)
                .where(
                    message_table.c.invocation_id == invocation_id,
                    message_table.c.role == "assistant",
                )
                .order_by(message_table.c.created_at.desc(), message_table.c.id.desc())
            )
        ).all()
        attempt = next(
            (
                row.attempt_id
                for row in sources
                if calls
                == [
                    {
                        "id": block["tool_call_id"],
                        "name": block["tool_name"],
                        "args": block.get("data") or {},
                    }
                    for block in row.content_json
                    if block["type"] == "tool_call"
                ]
            ),
            None,
        )
        if attempt is None:
            raise ServiceError(
                ErrorCode.OPERATION_RESULT_UNKNOWN,
                "The pending tool's model owner cannot be reconstructed safely.",
                409,
                details={"recovery_required": True},
            )
        key = f"{invocation_id}:{attempt}:{identifier}"
        value = await connection.scalar(
            select(operations.c.snapshot_json).where(
                operations.c.logical_key == key,
                operations.c.snapshot_json["invocation_id"].as_string() == invocation_id,
            )
        )
    if value is None:
        return None
    operation = Operation.model_validate(value)
    if operation.status in {"running", "unknown"}:
        raise ServiceError(
            ErrorCode.OPERATION_RESULT_UNKNOWN,
            "The pending tool has an unsettled effect; reconcile its receipt before continuing.",
            409,
            details={"recovery_required": True, "operation_id": operation.id},
        )
    if operation.status == "not_started":
        return None
    return ToolMessage(
        tool_call_id=identifier,
        name=name,
        status="success" if operation.status == "succeeded" else "error",
        content=canonical_json(
            {
                "operation_id": operation.id,
                "status": operation.status,
                "result": operation.result,
                "restored_receipt": True,
            }
        ),
    )


async def discard_pending_dispatch(
    graph: CompiledStateGraph[Any, Any, Any, Any],
    config: Any,
    saved: StateSnapshot,
    invocation_id: str,
    *,
    database: Database,
    source_invocation_id: str,
) -> None:
    """Preserve history while explicitly resolving only calls that never completed.

    The caller has already reconciled operations and acquired a new task file lease.
    This is a new model decision on a fresh baseline, never a retry of old tool inputs.
    """
    messages = list(saved.values.get("messages", []))
    outstanding: dict[str, tuple[str, AIMessage]] = {}
    for message in messages:
        if isinstance(message, AIMessage):
            for call in message.tool_calls:
                if call["id"] is not None:
                    outstanding[call["id"]] = (call["name"], message)
        elif isinstance(message, ToolMessage):
            outstanding.pop(message.tool_call_id, None)
    discarded = []
    for identifier, (name, parent) in outstanding.items():
        receipt = await retained_receipt(database, source_invocation_id, parent, identifier, name)
        discarded.append(
            receipt
            or ToolMessage(
                tool_call_id=identifier,
                name=name,
                status="error",
                content="Not executed: this dispatch belonged to a superseded execution. "
                "Inspect the current baseline and make a new decision before using tools.",
            )
        )
    await graph.aupdate_state(
        config, {"messages": discarded, "zeek_invocation_id": invocation_id}, as_node="tools"
    )
