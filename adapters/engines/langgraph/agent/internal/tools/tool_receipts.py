"""Turn a tool observation into one durable attempt, message and event boundary."""

import json
from typing import TYPE_CHECKING, Any

from langchain_core.messages import ToolCall, ToolMessage
from pydantic import JsonValue

from zeekagent.adapters.engines.langgraph.execution.api.failure_diagnostics import (
    execution_failure_diagnostic,
    finalization_failure,
)
from zeekagent.adapters.engines.langgraph.execution.api.file_mutations import FileMutationCall
from zeekagent.adapters.storage.api.execution import AttemptOutcome
from zeekagent.domain.contexts import ContextSource
from zeekagent.domain.models import Diagnostic
from zeekagent.domain.resources import ContentBlock

if TYPE_CHECKING:
    from zeekagent.adapters.engines.langgraph.agent.internal.tools.file_tools import (
        FileToolMiddleware,
    )


def tool_event(call: ToolCall, state: FileMutationCall | None, status: str) -> dict[str, JsonValue]:
    return {
        "tool_call_id": call["id"],
        "tool_name": call["name"],
        "operation_id": state.operation.id if state and state.operation else None,
        "status": status,
        "input": call["args"],
    }


def result_block(
    call: ToolCall,
    state: FileMutationCall,
    result: ToolMessage,
    *,
    mcp: bool,
    failure_data: dict[str, Any],
    edited_from: str | None,
) -> ContentBlock:
    receipt = state.operation.result if state.operation else None
    metadata = result.artifact if isinstance(result.artifact, dict) else {}
    native = metadata.get("native_tool_result") is True
    native_id = (
        metadata.get("artifact_id") if native or metadata.get("native_mcp_result") is True else None
    )
    artifact_id = native_id
    if not artifact_id and isinstance(receipt, dict):
        artifact_id = (
            receipt.get("artifact_id")
            or receipt.get("after_file_artifact_id")
            or receipt.get("before_file_artifact_id")
        )
    data = {
        "status": result.status,
        **failure_data,
        "operation_id": state.operation.id if state.operation else None,
    }
    if edited_from is not None:
        data["edited_from_approval_id"] = edited_from
    if call["name"] == "manage_context":
        from zeekagent.adapters.engines.langgraph.context.api.working_context import MARKER

        if MARKER in result.additional_kwargs:
            data[MARKER] = result.additional_kwargs[MARKER]
    if (mcp or native_id) and artifact_id:
        data["native_tool_result" if native_id and native else "native_mcp_result"] = True
        preview = metadata.get("preview") if native_id else None
        text = (
            preview
            if isinstance(preview, str)
            else json.dumps(result.content, ensure_ascii=False)[:2000]
        )
    else:
        text = (
            result.content
            if isinstance(result.content, str)
            else json.dumps(result.content, ensure_ascii=False)
        )
    return ContentBlock(
        type="tool_result",
        tool_call_id=call["id"],
        tool_name=call["name"],
        artifact_id=artifact_id if isinstance(artifact_id, str) else None,
        text=text,
        data=data,
    )


async def settle_tool(
    host: "FileToolMiddleware",
    call: ToolCall,
    state: FileMutationCall,
    result: ToolMessage | None,
    *,
    cancelled: bool,
    suspended: bool,
    failure_data: dict[str, Any],
    edited_from: str | None,
) -> None:
    status: AttemptOutcome = "failed"
    if cancelled:
        status = "cancelled"
    elif result is not None and result.status == "success":
        status = "succeeded"
    diagnostic = None
    if status != "succeeded":
        diagnostic = Diagnostic(
            code="tool_suspended" if suspended else "tool_" + status,
            message="The tool is suspended at a native interrupt."
            if suspended
            else "The tool did not complete successfully.",
            severity="info" if suspended else "error",
        )
    unknown = state.operation is not None and state.operation.status == "unknown"
    event_status = "unknown" if unknown else "succeeded" if status == "succeeded" else "failed"
    try:
        # Snapshot and serialization may perform expensive work. Never hold the journal writer.
        block = None
        if result is not None:
            if result.status == "success" and call["name"] not in {
                "search_tools",
                "manage_context",
            }:
                await host.capture_boundary(lock_held=host.uses_file_lock(call["name"]))
            block = result_block(
                call,
                state,
                result,
                mcp=call["name"] in host.mcp_bindings,
                failure_data=failure_data,
                edited_from=edited_from,
            )
        message = await host.journal.finish_tool(
            state.attempt_id,
            status,
            run_id=host.run.id,
            invocation_id=host.observer.invocation_id,
            agent_name=host.configuration.agent_ref,
            error=diagnostic,
            result=block,
            event=None if suspended else tool_event(call, state, event_status),
        )
    except Exception as failure:
        # A file effect may already be durable. Never repeat the handler to rebuild a receipt.
        error = finalization_failure(None, failure)
        try:
            await host.journal.finish_tool(
                state.attempt_id,
                "failed",
                run_id=host.run.id,
                invocation_id=host.observer.invocation_id,
                agent_name=host.configuration.agent_ref,
                error=execution_failure_diagnostic(error),
                result=None,
                event=tool_event(call, state, "unknown" if unknown else "failed"),
            )
        except Exception as cleanup:
            raise finalization_failure(error, cleanup) from cleanup
        raise error from failure
    if message is not None and result is not None:
        result.id = message.id
        host.observer.message_sources.append(
            ContextSource(id=message.id, version=message.version, digest=message.content_digest)
        )
