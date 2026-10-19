"""Project a delivery-only request without changing the durable execution transcript."""

from collections.abc import Awaitable, Callable
from typing import Any

from langchain.agents.middleware import AgentMiddleware, ModelRequest, ModelResponse
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage

from zeekagent.runtime.context_partition import runtime_context


class FinalResponseContext(AgentMiddleware[Any, Any]):
    async def awrap_model_call(
        self,
        request: ModelRequest[Any],
        handler: Callable[[ModelRequest[Any]], Awaitable[ModelResponse[Any]]],
    ) -> ModelResponse[Any]:
        # The implementation handoff and service verification summary are the last two
        # conclusions. Keep every user instruction and compressed memory verbatim.
        # Raw tool output remains in its original journal and checkpoint for recovery.
        conclusions = [
            message
            for message in request.messages
            if isinstance(message, AIMessage)
            and not message.tool_calls
            and not message.invalid_tool_calls
            and not runtime_context(message)
            and message.text.strip()
        ][-2:]
        retained = {id(message) for message in conclusions}
        messages = [
            message
            for message in request.messages
            if message.additional_kwargs.get("zeek_runtime_context") != "verification_repair"
            and (
                isinstance(message, (HumanMessage, SystemMessage))
                or runtime_context(message)
                or id(message) in retained
            )
        ]
        return await handler(request.override(messages=messages, tools=[]))
