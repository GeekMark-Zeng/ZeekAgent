"""Shared user-facing language and stage boundaries, independent of execution authority."""

from collections.abc import Awaitable, Callable
from typing import Any

from langchain.agents.middleware import AgentMiddleware, ModelRequest, ModelResponse
from langchain_core.messages import HumanMessage, SystemMessage

from zeekagent.resources.prompts.conversation import REPLY_CONTRACT, STAGE_HANDOFF_GUIDANCE


class ConversationGuidanceMiddleware(AgentMiddleware[Any, Any]):
    """Keep the reply contract after dynamic project, tool and service context."""

    def __init__(
        self,
        *,
        pending_verification: bool = False,
        concise: bool = False,
        repair_assignment: str = "",
    ) -> None:
        self.pending_verification = pending_verification
        self.concise = concise
        self.repair_assignment = repair_assignment

    async def awrap_model_call(
        self,
        request: ModelRequest[Any],
        handler: Callable[[ModelRequest[Any]], Awaitable[ModelResponse[Any]]],
    ) -> ModelResponse[Any]:
        system = request.system_message
        blocks: list[Any] = list(system.content_blocks) if system else []
        # Older checkpoints stored the assignment as a runtime message.
        repair = self.repair_assignment or "\n".join(
            message.text
            for message in request.messages
            if isinstance(message, HumanMessage)
            and message.additional_kwargs.get("zeek_runtime_context") == "verification_repair"
        )
        if repair:
            blocks.append(
                {
                    "type": "text",
                    "text": "Runtime repair assignment and quoted evidence:\n" + repair,
                }
            )
        guidance = REPLY_CONTRACT + (STAGE_HANDOFF_GUIDANCE if self.pending_verification else "")
        if self.concise:
            guidance = (
                "Reply contract for this model call: Keep user-facing progress, handoffs, repairs "
                "and final replies in the user's language, including alongside tools. "
                "A Chinese request for English source code still needs Chinese replies. "
                "Only an explicit user language choice overrides this. "
            ) + (
                "This call is an intermediate execution stage. After submitting complete "
                "primary verification evidence, draft the final answer for gated publication. "
                "Otherwise hand off for any required review."
                if self.pending_verification
                else ""
            )
        blocks.append(
            {
                "type": "text",
                "text": guidance,
            }
        )
        messages = [
            message
            for message in request.messages
            if message.additional_kwargs.get("zeek_runtime_context")
            not in {"progress_reply", "verification_repair"}
        ]
        return await handler(
            request.override(
                messages=messages,
                system_message=SystemMessage(
                    content=blocks,
                    additional_kwargs=dict(system.additional_kwargs) if system else {},
                ),
            )
        )


def user_reply_middleware(
    middleware: list[AgentMiddleware[Any, Any, Any]],
    *,
    concise: bool = False,
    pending_verification: bool = False,
    repair_assignment: str = "",
    stage: AgentMiddleware[Any, Any, Any] | None = None,
) -> list[AgentMiddleware[Any, Any, Any]]:
    """Measure the appended contract in the existing context-capacity check."""
    from zeekagent.adapters.engines.langgraph.context.api.context_compression_middleware import (
        ContextCompressionMiddleware,
    )

    position = next(
        (
            index
            for index, item in enumerate(middleware)
            if isinstance(item, ContextCompressionMiddleware)
        ),
        len(middleware),
    )
    return [
        *middleware[:position],
        *([stage] if stage is not None else []),
        ConversationGuidanceMiddleware(
            pending_verification=pending_verification,
            concise=concise,
            repair_assignment=repair_assignment,
        ),
        *middleware[position:],
    ]
