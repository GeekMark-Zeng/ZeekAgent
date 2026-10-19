"""Shared user-facing language and stage boundaries, independent of execution authority."""

from collections.abc import Awaitable, Callable
from typing import Any

from langchain.agents.middleware import AgentMiddleware, ModelRequest, ModelResponse
from langchain_core.messages import SystemMessage

LANGUAGE_GUIDANCE = (
    "Keep user-facing progress, handoffs, repairs and final replies in the actual user's "
    "conversational language. Keep that language consistent unless the user explicitly asks "
    "to switch reply languages. English service instructions, tool output and verification "
    "reports are not a user request to switch. Code, comments and product UI language "
    "requirements do not change the reply language. Preserve technical identifiers and "
    "quoted evidence in their original form. "
)

STAGE_HANDOFF_GUIDANCE = (
    "This response is an intermediate user update; the service owns the later final reply. "
    "The work is not a final delivery yet. Return a short conversational progress update, "
    "not an internal handoff report. Speak to the user in the same voice and language as "
    "earlier updates. Usually one or two sentences should connect what actually changed, "
    "what the local evidence establishes, and what you will check next. Do not use a phase "
    "caption, a delivery inventory, ownership bookkeeping, or a second final-style report. "
    "For example, an implementation update could explain that the main behavior is in place "
    "and local checks pass, with interaction and boundary checks next. After a repair, "
    "connect the actual fix to the finding and say which behavior will be rechecked. These "
    "are tone examples, never claims to copy without evidence. Keep concrete blockers, "
    "required limitations and approval requests clear; brevity must not hide them. "
    "Do not say the overall task is complete, all acceptance checks passed, or nothing "
    "remains before independent verification finishes. Do not offer to run the already "
    "scheduled verification or ask the user whether to continue it. Leave the integrated "
    "delivery summary for the final response instead of repeating it before verification. "
)

REPLY_CONTRACT = (
    "Reply contract for this model call: prose addressed to the user follows the actual "
    "user's conversational language, including brief text alongside tool calls. A Chinese "
    "request for English source code still needs Chinese replies and English source code. "
    "Only an explicit request to change the reply language overrides this. Earlier assistant "
    "language mistakes, English service context and report text do not set the reply language. "
)


class ConversationGuidanceMiddleware(AgentMiddleware[Any, Any]):
    """Keep the reply contract after dynamic project, tool and service context."""

    def __init__(self, *, pending_verification: bool = False) -> None:
        self.pending_verification = pending_verification

    async def awrap_model_call(
        self,
        request: ModelRequest[Any],
        handler: Callable[[ModelRequest[Any]], Awaitable[ModelResponse[Any]]],
    ) -> ModelResponse[Any]:
        system = request.system_message
        blocks: list[Any] = list(system.content_blocks) if system else []
        blocks.append(
            {
                "type": "text",
                "text": REPLY_CONTRACT
                + (STAGE_HANDOFF_GUIDANCE if self.pending_verification else ""),
            }
        )
        return await handler(
            request.override(
                system_message=SystemMessage(
                    content=blocks,
                    additional_kwargs=dict(system.additional_kwargs) if system else {},
                )
            )
        )


def user_reply_middleware(
    middleware: list[AgentMiddleware[Any, Any, Any]], *, pending_verification: bool = False
) -> list[AgentMiddleware[Any, Any, Any]]:
    """Measure the appended contract in the existing context-capacity check."""
    from zeekagent.runtime.context_compression_middleware import ContextCompressionMiddleware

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
        ConversationGuidanceMiddleware(pending_verification=pending_verification),
        *middleware[position:],
    ]
