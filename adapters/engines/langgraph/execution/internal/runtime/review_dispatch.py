"""Replay edited single-effect reviews in native interrupt order before preparing new arguments."""

import json

from langchain.agents.middleware.types import ToolCallRequest
from langchain_core.messages import ToolMessage
from langchain_core.tools import BaseTool
from langgraph.types import interrupt
from pydantic import BaseModel

from zeekagent.adapters.engines.langgraph.execution.internal.runtime.input_schemas import (
    model_schema,
)
from zeekagent.adapters.engines.runtime.execution.internal.application.approval_editing import (
    EditableToolReview,
    editable_review,
    saved_edit,
)
from zeekagent.adapters.storage.api.transactions import Database
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.runs import Run


async def prepare_reviewed_call(
    database: Database,
    run: Run,
    invocation_id: str,
    request: ToolCallRequest,
    logical_key: str,
    tool: BaseTool,
    *,
    mcp: bool,
) -> tuple[ToolCallRequest, str, EditableToolReview]:
    schema = tool.args_schema
    if isinstance(schema, type) and issubclass(schema, BaseModel):
        argument_schema = model_schema(schema)
    elif isinstance(schema, dict):
        argument_schema = schema
    else:
        fallback = tool.get_input_schema()
        argument_schema = (
            model_schema(fallback) if issubclass(fallback, BaseModel) else fallback.schema()
        )
    version = 1
    predecessor = None
    while saved := await saved_edit(database, run.id, invocation_id, logical_key, mcp=mcp):
        approval, arguments = saved
        if (
            approval.generation != run.generation
            or approval.editable_tool_name != request.tool_call["name"]
        ):
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT, "The saved edit has another execution scope.", 409
            )
        value = interrupt({"kind": "approval", "approval_id": approval.id})
        if value != {"approval_id": approval.id, "status": "superseded"}:
            raise ServiceError(
                ErrorCode.PERMISSION_DENIED, "The native resume does not match the saved edit.", 403
            )
        call = request.tool_call.copy()
        call["args"] = arguments
        request = request.override(tool_call=call)
        logical_key += ":edit:" + approval.id
        version = approval.request_version + 1
        predecessor = approval.id
    return (
        request,
        logical_key,
        EditableToolReview(
            run.id,
            invocation_id,
            request.tool_call["name"],
            request.tool_call["args"],
            argument_schema,
            version,
            predecessor,
        ),
    )


def reviewed_result(message: ToolMessage) -> ToolMessage:
    review = editable_review.get()
    if (
        review is None
        or review.edited_from is None
        or message.additional_kwargs.get("zeek_reviewed_args")
    ):
        return message
    notice = (
        "The user replaced the proposed tool arguments. These are the actual reviewed arguments: "
    )
    notice += json.dumps(review.arguments, ensure_ascii=False)
    notice += ". Use the following result; do not repeat the original proposal."
    content = message.content
    if isinstance(content, str):
        try:
            decoded = json.loads(content)
        except (ValueError, RecursionError):
            decoded = None
        if isinstance(decoded, dict):
            content = json.dumps(
                {**decoded, "reviewed_arguments": review.arguments, "review_notice": notice},
                ensure_ascii=False,
            )
        else:
            content = notice + "\n" + content
    else:
        content = [{"type": "text", "text": notice}, *content]
    return message.model_copy(
        update={
            "content": content,
            "additional_kwargs": {
                **message.additional_kwargs,
                "zeek_reviewed_args": True,
                "edited_from_approval_id": review.edited_from,
            },
        }
    )
