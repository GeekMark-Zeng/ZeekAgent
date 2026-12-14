"""Expose the current caller's validated model history, never a filesystem or replay API."""

import asyncio
from contextvars import ContextVar
from typing import TYPE_CHECKING, Any

from langchain_core.messages import AIMessage, AnyMessage, ToolMessage

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.modules.context.api.working_context import (
    CONTROL,
    EDITABLE,
    ContextAction,
    ContextOwner,
    WorkingContext,
)
from zeekagent.modules.execution.api.file_mutations import FileMutationCall

if TYPE_CHECKING:
    from zeekagent.modules.agent.internal.runtime.file_tools import FileToolMiddleware

active_history: ContextVar[list[AnyMessage] | None] = ContextVar("working_history", default=None)


def register_context_tool(host: "FileToolMiddleware") -> None:
    policy = host.configuration.harness
    if not policy or not policy.enables("working_context"):
        return

    async def manage(call: FileMutationCall, arguments: dict[str, Any]) -> ToolMessage:
        messages = active_history.get()
        latest = next(
            (item for item in reversed(messages or []) if isinstance(item, AIMessage)), None
        )
        if (
            not messages
            or not latest
            or len(latest.tool_calls) != 1
            or latest.tool_calls[0].get("id") != call.tool_call_id
            or latest.tool_calls[0]["name"] != CONTROL
        ):
            raise ServiceError(
                ErrorCode.INVALID_REQUEST,
                "Call manage_context alone so groups and revision describe a settled boundary.",
                422,
            )
        action = ContextAction.model_validate(arguments)
        authorized = await host.feedback.permitted(set(EDITABLE) | {CONTROL})
        allowed = frozenset(tool.name for tool in authorized)
        if CONTROL not in allowed:
            raise ServiceError(ErrorCode.PERMISSION_DENIED, "Context access was revoked.", 403)
        epoch = host.configuration.context_epoch
        records, scope = await host.web.artifacts.history.compression_inputs(host.run, epoch)
        view = await asyncio.to_thread(
            WorkingContext.read,
            messages,
            ContextOwner.current(host.run, host.observer.invocation_id, epoch, scope),
            records,
            dict(host.observer.source_aliases),
            allowed,
        )
        result = await asyncio.to_thread(view.respond, action, call.tool_call_id)
        await host.check_generation()
        return result

    host.catalog.register(
        name=CONTROL,
        handler=manage,
        args_schema=ContextAction,
        description="Edit only your working view, one call alone. Inspect for group IDs, cost and "
        "revision. Pass that revision and groups to archive completed results, summarize them "
        "with a short factual summary, pin, unpin or restore the originals. No re-execution. "
        "Never cite summaries as proof. User input, active work and errors are protected.",
        examples=[{"action": "inspect"}],
    )
