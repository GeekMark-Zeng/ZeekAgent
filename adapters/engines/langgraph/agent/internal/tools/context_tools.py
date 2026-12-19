"""Expose the current caller's validated model history, never a filesystem or replay API."""

import asyncio
from contextvars import ContextVar
from typing import TYPE_CHECKING, Any

from langchain_core.messages import AIMessage, AnyMessage, ToolMessage

from zeekagent.adapters.engines.langgraph.context.api.working_context import (
    CONTROL,
    EDITABLE,
    ContextAction,
    ContextOwner,
    WorkingContext,
    includes_conversation,
)
from zeekagent.adapters.engines.langgraph.execution.api.file_mutations import FileMutationCall
from zeekagent.domain.errors import ErrorCode, ServiceError

if TYPE_CHECKING:
    from zeekagent.adapters.engines.langgraph.agent.internal.tools.file_tools import (
        FileToolMiddleware,
    )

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
        history = await host.web.artifacts.history.input_history(
            host.run, epoch, prior_turns=includes_conversation(host.configuration)
        )
        view = await asyncio.to_thread(
            WorkingContext.read,
            messages,
            ContextOwner.current(
                host.run, host.observer.invocation_id, epoch, history.scope_version
            ),
            history.records,
            dict(host.observer.source_aliases),
            allowed,
            history.settled_turns,
            model_managed=policy.single_agent,
        )
        result = await asyncio.to_thread(view.respond, action, call.tool_call_id)
        await host.check_generation()
        return result

    host.catalog.register(
        name=CONTROL,
        handler=manage,
        args_schema=ContextAction,
        description="Edit only your working view, one call alone. Use the revision and group IDs "
        "from runtime data or inspect. Archive or summarize completed results and older replies, "
        "pin, unpin or restore originals without re-execution. Never cite summaries as evidence. "
        "User input, active work and errors are protected.",
        examples=[{"action": "inspect"}],
    )
